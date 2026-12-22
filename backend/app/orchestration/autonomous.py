"""LangGraph workflow with parallel specialists and bounded review/revision."""
import asyncio
import json
import time
from datetime import datetime, timezone
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from sqlalchemy import select
from app.agents.contracts import Plan, Findings, Proposals, Review
from app.agents.evidence import EvidenceTools
from app.agents.llm import LLMClient, ModelError
from app.agents.runtime import AgentRuntime
from app.agents.scoring import calculate_gap
from app.core.config import settings
from app.core.ws_manager import ws_manager
from app.models.agent_history import AgentExecution, ExecutionEvent, WorkflowCheckpoint
from app.models.curriculum import CurriculumVersion, Course
from app.models.intelligence import GapResult, Recommendation, BenchmarkResult


AGENTS = {
    "plan": "Coordinator Agent", "mapping": "Curriculum Mapping Agent",
    "industry": "Industry Skills Agent", "benchmarking": "Academic Benchmarking Agent",
    "prerequisites": "Prerequisite Analysis Agent", "gaps": "Gap Analysis Agent",
    "recommendations": "Recommendation Agent", "quality": "Quality Evaluator",
}


class State(TypedDict, total=False):
    plan: dict
    mapping: dict
    industry: dict
    benchmarking: dict
    prerequisites: dict
    gaps: dict
    recommendations: dict
    quality: dict
    revision: int


class CurriculumIntelligenceOrchestrator:
    def __init__(self, db, model=None):
        self.db = db
        self.model = model or LLMClient()
        self.execution_id = None

    async def emit(self, agent, event_type, message, payload=None):
        event = ExecutionEvent(execution_id=self.execution_id, stage=agent, agent_name=agent,
                               event_type=event_type, message=message, payload=payload or {})
        self.db.add(event)
        self.db.commit()
        await ws_manager.broadcast(self.execution_id, {
            "id": event.id, "execution_id": self.execution_id,
            "timestamp": datetime.now(timezone.utc).isoformat(), "stage": agent,
            "agent_name": agent, "event_type": event_type, "message": message,
            "payload": payload or {},
        })

    def checkpoint(self, stage, data):
        self.db.add(WorkflowCheckpoint(execution_id=self.execution_id, stage_name=stage,
                                      checkpoint_data={"curriculum_version_id": self.curriculum_id, **data}))
        self.db.commit()

    async def agent(self, key, task, context, schema, tools=(), validator=None):
        name = AGENTS[key]
        record = AgentExecution(execution_id=self.execution_id, agent_name=name, status="RUNNING",
                                start_time=datetime.now(timezone.utc), model_used=settings.LLM_MODEL,
                                input_payload={"curriculum_version_id": self.curriculum_id})
        self.db.add(record)
        self.db.commit()
        t0 = time.monotonic()
        await self.emit(name, "START", f"{name} started.")
        try:
            result = await self.runtime.run(name, task, context, schema, tools, validator)
            record.status, record.output_payload = "COMPLETED", result
            return result
        except BaseException as error:
            record.status = "FAILED"
            record.error_message = str(error) if isinstance(error, (ValueError, ModelError)) else "Agent execution interrupted or failed."
            raise
        finally:
            record.end_time = datetime.now(timezone.utc)
            record.duration_ms = round((time.monotonic()-t0)*1000, 2)
            self.db.commit()
            await self.emit(name, "COMPLETE" if record.status == "COMPLETED" else "ERROR",
                            f"{name}: {record.status.lower()}.", {"duration_ms": record.duration_ms})

    async def plan(self, state):
        result = await self.agent("plan", "Create a curriculum-specific investigation plan. Choose relevant industry search terms, location and benchmark focus.",
                                  self.tools.curriculum, Plan)
        self.checkpoint("PLANNED", {"plan": result})
        return {"plan": result}

    async def mapping(self, state):
        return {"mapping": await self.agent("mapping", "Analyze course structure, topic redundancy, learning outcomes and theory/practice balance. Every finding must cite course evidence IDs.",
                                             {"plan": state["plan"], "curriculum": self.tools.curriculum}, Findings)}

    async def industry(self, state):
        snapshot = await self.tools.invoke(AGENTS["industry"], "get_industry_snapshot", {})
        live = await self.tools.invoke(AGENTS["industry"], "search_industry_jobs", {
            "query": state["plan"]["industry_query"], "location": state["plan"]["location"]})
        def validate(result):
            for item in result["findings"]:
                if not any(self.tools.evidence[e]["source_type"] in {"stored_industry_snapshot", "live_job_listing", "web_search_excerpt"} for e in item["evidence_ids"]):
                    raise ValueError("Industry findings require industry or external evidence, not just course records.")
        return {"industry": await self.agent("industry", "Compare employer skill demand with this curriculum. Use dated evidence, not invented market totals. If evidence is unavailable, return no findings and explain the limitation. Research further when useful.",
                    {"plan": state["plan"], "curriculum": self.tools.curriculum, "snapshot": snapshot, "live_jobs": live}, Findings,
                    ("search_industry_jobs", "search_web", "get_industry_snapshot"), validate)}

    async def benchmarking(self, state):
        corpus = await self.tools.invoke(AGENTS["benchmarking"], "search_academic_standards", {"query": state["plan"]["benchmark_query"]})
        def validate(result):
            for item in result["findings"]:
                if not any(self.tools.evidence[e]["source_type"] in {"stored_academic_requirement", "web_search_excerpt"} for e in item["evidence_ids"]):
                    raise ValueError("Academic findings require academic or external evidence.")
        return {"benchmarking": await self.agent("benchmarking", "Assess alignment with applicable academic requirements. Include assessed covered requirements with coverage=1 as well as partial/missing ones. Do not claim stored citations are independently verified. Disclose corpus limitations.",
                    {"plan": state["plan"], "curriculum": self.tools.curriculum, "corpus": corpus}, Findings,
                    ("search_academic_standards", "search_web"), validate)}

    async def prerequisites(self, state):
        return {"prerequisites": await self.agent("prerequisites", "Identify prerequisite and semester sequencing problems grounded in supplied courses. Do not invent a prerequisite rule as an institutional requirement; label inferred dependencies in your description.",
                    {"plan": state["plan"], "curriculum": self.tools.curriculum, "mapping": state["mapping"]}, Findings,
                    ("get_curriculum", "search_web"))}

    async def gaps(self, state):
        result = await self.agent("gaps", "Merge specialists' findings, reconcile conflicting coverage estimates, remove duplicate gaps and prioritize actionable deficiencies. Exclude fully covered topics. Importance and coverage are fractions between 0 and 1. Explain evidence and uncertainty in descriptions.",
                    {"curriculum": self.tools.curriculum, "specialists": {k: state[k] for k in ("mapping", "industry", "benchmarking", "prerequisites")}}, Findings)
        result["findings"].sort(key=lambda f: f["importance"]*(1-f["coverage"]), reverse=True)
        for idx, item in enumerate(result["findings"], 1):
            item["gap_id"] = f"GAP-{idx:03d}"
            metric = calculate_gap(item["importance"], item["coverage"])
            item["gap_score"], item["severity"] = metric["score"], metric["severity"]
        self.checkpoint("GAPS_ANALYZED", {"state": {**state, "gaps": result}, "evidence": self.tools.evidence})
        return {"gaps": result}

    async def recommendations(self, state):
        gaps = {g["gap_id"]: g for g in state["gaps"]["findings"]}
        def validate(result):
            seen = set()
            for rec in result["recommendations"]:
                if rec["gap_id"] not in gaps:
                    raise ValueError("Recommendation must link to an existing gap_id.")
                if not set(rec["evidence_ids"]).intersection(gaps[rec["gap_id"]]["evidence_ids"]):
                    raise ValueError("Recommendation must cite evidence supporting its linked gap.")
                seen.add(rec["gap_id"])
            if set(gaps)-seen:
                raise ValueError("Each identified gap needs at least one tailored recommendation.")
        result = await self.agent("recommendations", "Generate specific feasible curriculum improvements for EACH gap. Tailor modules, labs, outcomes and sequencing to this curriculum; do not use generic templates. Address reviewer feedback when supplied. No gaps means no recommendations.",
                    {"curriculum": self.tools.curriculum, "gaps": state["gaps"], "review_feedback": state.get("quality")},
                    Proposals, validator=validate)
        return {"recommendations": result, "revision": state.get("revision", 0)+1}

    async def quality(self, state):
        result = await self.agent("quality", "Independently review proposals against curriculum, gaps and evidence. Reject unsupported factual claims, invented citations, irrelevant proposals or infeasible changes. Give concrete actionable feedback. Passing does not approve official changes.",
                    {"curriculum": self.tools.curriculum, "gaps": state["gaps"], "recommendations": state["recommendations"],
                     "evidence": self.tools.evidence}, Review)
        self.checkpoint("QUALITY_REVIEW", {"state": {**state, "quality": result}, "evidence": self.tools.evidence})
        return {"quality": result}

    def route_review(self, state):
        if state["quality"]["passed"]:
            return "persist"
        return "recommendations" if state["revision"] <= settings.AGENT_MAX_REVISIONS else "rejected"

    async def rejected(self, state):
        raise ValueError("Quality review did not pass within the revision budget. Findings and feedback are retained in checkpoints.")

    async def persist(self, state):
        # Replace only unreviewed drafts atomically. Never erase faculty decisions.
        existing = self.db.scalars(select(Recommendation).where(Recommendation.curriculum_version_id == self.curriculum_id)).all()
        if any(r.status != "DRAFT" or r.approval_records or r.faculty_notes for r in existing):
            raise ValueError("This curriculum has reviewed recommendations. Create a new version before reanalysis.")
        for r in existing:
            self.db.delete(r)
        self.db.flush()
        for g in self.db.scalars(select(GapResult).where(GapResult.curriculum_version_id == self.curriculum_id)).all():
            self.db.delete(g)
        self.db.flush()
        gaps = {}
        for idx, item in enumerate(state["gaps"]["findings"], 1):
            course = self.db.get(Course, item["course_id"]) if item["course_id"] else None
            gap = GapResult(curriculum_version_id=self.curriculum_id, gap_id=item["gap_id"],
                            title=item["title"], description=item["description"], category=item["category"],
                            affected_course_id=item["course_id"], affected_semester=course.semester if course else None,
                            importance_score=item["importance"], coverage_score=item["coverage"],
                            gap_score=item["gap_score"], severity=item["severity"], priority_rank=idx,
                            supporting_evidence=json.dumps([self.tools.evidence[e] for e in item["evidence_ids"]]),
                            recommended_action=item["recommended_action"])
            self.db.add(gap)
            self.db.flush()
            gaps[item["gap_id"]] = gap
        for idx, item in enumerate(state["recommendations"]["recommendations"], 1):
            gap = gaps[item["gap_id"]]
            self.db.add(Recommendation(curriculum_version_id=self.curriculum_id, gap_id=gap.id,
                recommendation_id=f"REC-{idx:03d}", category=item["category"], title=item["title"],
                description=item["description"], affected_course_id=gap.affected_course_id,
                affected_semester=gap.affected_semester, proposed_content={"outline": item["proposed_content"], "evidence_ids": item["evidence_ids"]},
                rationale=item["rationale"], industry_evidence=gap.supporting_evidence,
                estimated_effort=item["estimated_effort"], expected_benefit=item["expected_benefit"],
                priority="HIGH" if gap.severity in {"CRITICAL", "HIGH"} else gap.severity, status="DRAFT"))
        self.persist_benchmarks(state["benchmarking"])
        self.db.get(CurriculumVersion, self.curriculum_id).status = "AWAITING_FACULTY_REVIEW"
        self.db.add(WorkflowCheckpoint(execution_id=self.execution_id, stage_name="AWAITING_FACULTY_REVIEW",
            checkpoint_data={"curriculum_version_id": self.curriculum_id, "state": state,
                             "evidence": self.tools.evidence, "is_completed": True}))
        self.db.commit()
        await self.emit("Coordinator Agent", "WORKFLOW_COMPLETE", "Analysis and quality review completed. Drafts are ready for faculty review.")
        return {}

    def persist_benchmarks(self, result):
        for b in self.db.scalars(select(BenchmarkResult).where(BenchmarkResult.curriculum_version_id == self.curriculum_id)).all():
            self.db.delete(b)
        groups = {}
        for f in result["findings"]:
            for eid in f["evidence_ids"]:
                e = self.tools.evidence[eid]
                if e["source_type"] == "stored_academic_requirement":
                    groups.setdefault(e["standard_id"], {})[eid] = (f, e)
        for standard_id, entries in groups.items():
            details = {"covered": [], "partial": [], "missing": []}
            for f, e in entries.values():
                bucket = "covered" if f["coverage"] >= .7 else "partial" if f["coverage"] >= .35 else "missing"
                details[bucket].append({**e["content"], "section": e.get("section"), "page": e.get("page"),
                                        "alignment_score": f["coverage"], "status": bucket.upper()})
            self.db.add(BenchmarkResult(curriculum_version_id=self.curriculum_id, standard_id=standard_id,
                coverage_score=sum(f["coverage"] for f, _ in entries.values())/len(entries),
                total_benchmark_topics=len(entries), covered_topics_count=len(details["covered"]),
                partial_topics_count=len(details["partial"]), missing_topics_count=len(details["missing"]), details=details))

    def build_graph(self, entry="plan"):
        graph = StateGraph(State)
        for key in (*AGENTS, "persist", "rejected"):
            graph.add_node(key, getattr(self, key))
        graph.add_edge(START, entry)
        graph.add_edge("plan", "mapping")
        for branch in ("industry", "benchmarking", "prerequisites"):
            graph.add_edge("mapping", branch)
        graph.add_edge(["industry", "benchmarking", "prerequisites"], "gaps")
        graph.add_edge("gaps", "recommendations")
        graph.add_edge("recommendations", "quality")
        graph.add_conditional_edges("quality", self.route_review, {k: k for k in ("persist", "recommendations", "rejected")})
        graph.add_edge("persist", END)
        graph.add_edge("rejected", END)
        return graph.compile()

    async def run_analysis(self, curriculum_version_id, execution_id, resume=None):
        self.curriculum_id, self.execution_id = curriculum_version_id, execution_id
        try:
            self.model.validate_config()
            self.tools = EvidenceTools(self.db, curriculum_version_id, execution_id, self.emit)
            self.runtime = AgentRuntime(self.model, self.tools, self.emit)
            initial = {"revision": 0}
            entry = "plan"
            if resume and resume.get("state", {}).get("gaps"):
                initial = resume["state"]
                self.tools.evidence.update(resume.get("evidence", {}))
                entry = "quality" if initial.get("recommendations") else "recommendations"
            await self.emit("Coordinator Agent", "INFO", "Starting autonomous parallel analysis.")
            result = await asyncio.wait_for(self.build_graph(entry).ainvoke(initial, {"recursion_limit": 40}),
                                            timeout=settings.ANALYSIS_TIMEOUT_SECONDS)
            return {**result, "is_completed": True, "current_stage": "AWAITING_FACULTY_REVIEW"}
        except (Exception, asyncio.CancelledError) as error:
            self.db.rollback()
            message = str(error) if isinstance(error, (ModelError, ValueError)) else "Analysis interrupted, timed out, or encountered an internal error."
            curr = self.db.get(CurriculumVersion, curriculum_version_id)
            if curr:
                curr.status = "ANALYSIS_FAILED"
            for record in self.db.scalars(select(AgentExecution).where(AgentExecution.execution_id == execution_id, AgentExecution.status == "RUNNING")).all():
                record.status, record.error_message = "FAILED", message
            self.checkpoint("FAILED", {"error": message, "is_completed": False})
            await self.emit("Coordinator Agent", "WORKFLOW_FAILED", message)
            if isinstance(error, asyncio.CancelledError):
                raise
            return {"is_completed": False, "current_stage": "FAILED", "error": message}

    def run_analysis_sync(self, curriculum_version_id, execution_id):
        return asyncio.run(self.run_analysis(curriculum_version_id, execution_id))
