"""Restart recovery for the supported single-process API deployment."""
import asyncio
from sqlalchemy import select
from app.database.session import SessionLocal
from app.models.agent_history import WorkflowCheckpoint, AgentExecution
from app.models.curriculum import CurriculumVersion
from app.orchestration.autonomous import CurriculumIntelligenceOrchestrator


async def recover_execution(curriculum_id, execution_id, resume):
    with SessionLocal() as db:
        await CurriculumIntelligenceOrchestrator(db).run_analysis(curriculum_id, execution_id, resume)


def recover_pending_runs():
    """Replay a persisted checkpoint once after restart; stop repeated crash loops."""
    tasks = []
    with SessionLocal() as db:
        checkpoints = db.scalars(select(WorkflowCheckpoint).order_by(WorkflowCheckpoint.created_at.desc())).all()
        grouped = {}
        for checkpoint in checkpoints:
            grouped.setdefault(checkpoint.execution_id, []).append(checkpoint)
        for execution_id, history in grouped.items():
            latest = history[0]
            if latest.stage_name in {"FAILED", "AWAITING_FACULTY_REVIEW"}:
                continue
            curriculum_id = (latest.checkpoint_data or {}).get("curriculum_version_id")
            curr = db.get(CurriculumVersion, curriculum_id) if curriculum_id else None
            if not curr or curr.status != "ANALYSIS_RUNNING":
                continue
            for agent in db.scalars(select(AgentExecution).where(AgentExecution.execution_id == execution_id, AgentExecution.status == "RUNNING")):
                agent.status, agent.error_message = "FAILED", "Server restarted before this attempt completed."
            if any(c.stage_name == "RECOVERING" for c in history):
                curr.status = "ANALYSIS_FAILED"
                db.add(WorkflowCheckpoint(execution_id=execution_id, stage_name="FAILED", checkpoint_data={
                    "curriculum_version_id": curriculum_id, "error": "Repeated server interruption. Start a new analysis run."}))
                continue
            resume = next((c.checkpoint_data for c in history if (c.checkpoint_data or {}).get("state")), None)
            db.add(WorkflowCheckpoint(execution_id=execution_id, stage_name="RECOVERING", checkpoint_data={"curriculum_version_id": curriculum_id}))
            db.commit()
            tasks.append(asyncio.create_task(recover_execution(curriculum_id, execution_id, resume)))
        db.commit()
    return tasks
