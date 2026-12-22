"""
Curriculum Analysis Execution API: Start, monitor, and stream multi-agent execution.
"""

import asyncio
import uuid
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy.orm import Session
from sqlalchemy import select, desc, update

from app.database.session import get_db, SessionLocal
from app.models.users import User, RoleEnum
from app.models.curriculum import CurriculumVersion
from app.models.agent_history import AgentExecution, ExecutionEvent, WorkflowCheckpoint
from app.models.intelligence import GapResult, Recommendation, BenchmarkResult
from app.orchestration.graph import CurriculumIntelligenceOrchestrator
from app.auth.rbac import get_current_user, require_role, log_audit_event
from app.agents.llm import LLMClient, ModelError

router = APIRouter(prefix="/analysis", tags=["Curriculum Analysis"])


async def _run_analysis_background(curriculum_version_id: str, execution_id: str):
    """Background runner for full multi-agent orchestration."""
    with SessionLocal() as db:
        orchestrator = CurriculumIntelligenceOrchestrator(db)
        await orchestrator.run_analysis(curriculum_version_id, execution_id)


@router.post("/start")
async def start_analysis(
    payload: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role([RoleEnum.ADMIN, RoleEnum.FACULTY]))
):
    """Launch full LangGraph multi-agent analysis on a curriculum version."""
    curriculum_version_id = payload.get("curriculum_version_id") or payload.get("curriculum_id")
    if not curriculum_version_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="curriculum_version_id required")

    curr = db.execute(select(CurriculumVersion).where(CurriculumVersion.id == curriculum_version_id)).scalar_one_or_none()
    if not curr:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Curriculum version not found")

    try:
        LLMClient().validate_config()
    except ModelError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    if curr.status in {"APPROVED", "ARCHIVED"}:
        raise HTTPException(status_code=409, detail="Create a new curriculum version before analyzing a signed-off or archived curriculum.")
    reviewed = db.scalars(select(Recommendation).where(Recommendation.curriculum_version_id == curr.id)).all()
    if any(r.status != "DRAFT" or r.approval_records or r.faculty_notes for r in reviewed):
        raise HTTPException(status_code=409, detail="Create a new curriculum version to preserve existing faculty decisions.")
    from app.models.curriculum import Course
    if not db.scalars(select(Course).where(Course.curriculum_version_id == curr.id)).first():
        raise HTTPException(status_code=422, detail="Extract and confirm courses before starting analysis.")

    execution_id = f"EXEC-{uuid.uuid4().hex[:12].upper()}"

    # Update curriculum status
    claimed = db.execute(update(CurriculumVersion).where(
        CurriculumVersion.id == curr.id, CurriculumVersion.status != "ANALYSIS_RUNNING"
    ).values(status="ANALYSIS_RUNNING"))
    if claimed.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Analysis is already running for this curriculum.")
    db.add(WorkflowCheckpoint(execution_id=execution_id, stage_name="QUEUED",
                             checkpoint_data={"curriculum_version_id": curr.id}))
    db.commit()

    log_audit_event(
        db=db,
        action="ANALYSIS_STARTED",
        resource_type="CURRICULUM_VERSION",
        resource_id=curr.id,
        user_id=current_user.id,
        details={"execution_id": execution_id}
    )

    # Start background task
    background_tasks.add_task(_run_analysis_background, curriculum_version_id, execution_id)

    return {
        "id": execution_id,
        "execution_id": execution_id,
        "curriculum_version_id": curr.id,
        "status": "RUNNING",
        "message": "Curriculum analysis launched. Connect to /ws/executions/" + execution_id + " for real-time live events."
    }


@router.get("/{execution_id}/status")
@router.get("/{execution_id}")
def get_analysis_status(
    execution_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get live execution state, checkpoints, and completed agent stages."""
    executions = db.execute(
        select(AgentExecution).where(AgentExecution.execution_id == execution_id).order_by(AgentExecution.created_at)
    ).scalars().all()

    checkpoint = db.execute(
        select(WorkflowCheckpoint)
        .where(WorkflowCheckpoint.execution_id == execution_id)
        .order_by(desc(WorkflowCheckpoint.created_at))
    ).scalars().first()

    events_count = len(db.execute(
        select(ExecutionEvent).where(ExecutionEvent.execution_id == execution_id)
    ).scalars().all())

    if not checkpoint:
        raise HTTPException(status_code=404, detail="Execution not found")
    is_complete = checkpoint.stage_name == "AWAITING_FACULTY_REVIEW"
    failed = checkpoint.stage_name == "FAILED"

    return {
        "id": execution_id,
        "execution_id": execution_id,
        "is_complete": is_complete,
        "status": "COMPLETED" if is_complete else "FAILED" if failed else "RUNNING",
        "current_stage": checkpoint.stage_name,
        "curriculum_id": checkpoint.checkpoint_data.get("curriculum_version_id"),
        "error_message": checkpoint.checkpoint_data.get("error"),
        "total_agent_executions": len(executions),
        "total_events_emitted": events_count,
        "agents": [
            {
                "agent_name": e.agent_name,
                "status": e.status,
                "duration_ms": e.duration_ms,
                "model_used": e.model_used,
                "output": e.output_payload,
                "error_message": e.error_message,
                "created_at": e.created_at.isoformat()
            }
            for e in executions
        ],
        "latest_checkpoint": {"stage": checkpoint.stage_name}
    }


@router.get("/{execution_id}/events")
def get_execution_events(
    execution_id: str,
    limit: int = 500,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve chronological log of all real backend execution events."""
    events = db.execute(
        select(ExecutionEvent)
        .where(ExecutionEvent.execution_id == execution_id)
        .order_by(ExecutionEvent.created_at.asc())
        .limit(min(max(limit, 1), 1000))
    ).scalars().all()

    return [
        {
            "id": ev.id,
            "timestamp": ev.created_at.strftime("%H:%M:%S"),
            "stage": ev.stage,
            "agent_name": ev.agent_name,
            "event_type": ev.event_type,
            "message": ev.message,
            "payload": ev.payload
        }
        for ev in events
    ]


@router.get("/{execution_id}/results")
def get_analysis_results(
    execution_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve complete merged results from all analysis agents."""
    executions = db.execute(
        select(AgentExecution).where(AgentExecution.execution_id == execution_id).order_by(AgentExecution.created_at)
    ).scalars().all()

    checkpoints = db.scalars(select(WorkflowCheckpoint).where(WorkflowCheckpoint.execution_id == execution_id)
                             .order_by(desc(WorkflowCheckpoint.created_at))).all()
    if not checkpoints:
        raise HTTPException(status_code=404, detail="Execution not found")
    results_map = {}
    for ex in executions:
        results_map[ex.agent_name] = ex.output_payload

    return {
        "execution_id": execution_id,
        "agent_outputs": results_map,
        "evidence": next((c.checkpoint_data.get("evidence", {}) for c in checkpoints
                          if (c.checkpoint_data or {}).get("evidence")), {}),
        "curriculum_mapping": results_map.get("Curriculum Mapping Agent"),
        "industry_skills": results_map.get("Industry Skills Agent"),
        "academic_benchmarking": results_map.get("Academic Benchmarking Agent"),
        "gap_analysis": results_map.get("Gap Analysis Agent"),
        "recommendations": results_map.get("Recommendation Agent")
    }


@router.get("/{curriculum_id}/history")
def get_curriculum_analysis_history(
    curriculum_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve history of agent executions for a curriculum."""
    checkpoints = db.scalars(select(WorkflowCheckpoint).order_by(desc(WorkflowCheckpoint.created_at))).all()
    ids = list(dict.fromkeys(c.execution_id for c in checkpoints
                            if (c.checkpoint_data or {}).get("curriculum_version_id") == curriculum_id))[:20]
    return [get_analysis_status(execution_id, db, current_user) for execution_id in ids]
