"""Read-only evidence tools shared by agents; no model-controlled URLs or SQL."""
import json
import time
import uuid
import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from app.core.config import settings
from app.integrations.adzuna import AdzunaClient
from app.models.curriculum import Course, CurriculumVersion
from app.models.intelligence import IndustrySnapshot, BenchmarkDocument
from app.models.agent_history import ToolInvocation


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(default="", max_length=200)
    location: str = Field(default="India", max_length=100)


class EvidenceTools:
    CATALOG = {
        "get_curriculum": "Read all courses, topics, outcomes, credits and semesters for this run. No arguments.",
        "get_industry_snapshot": "Read stored industry skills with snapshot dates and provenance. No arguments.",
        "search_industry_jobs": "Search live Adzuna jobs. Arguments: query, location. Requires configured credentials.",
        "search_academic_standards": "Search locally stored academic requirements. Argument: query (empty means all). Stored citations are not independently verified.",
        "search_web": "Search external evidence via Tavily. Argument: query. Requires configured Tavily credentials.",
    }

    def __init__(self, db, curriculum_id, execution_id, emit):
        self.db, self.curriculum_id, self.execution_id, self.emit = db, curriculum_id, execution_id, emit
        self.evidence = {}
        curriculum = db.get(CurriculumVersion, curriculum_id)
        courses = db.scalars(select(Course).where(Course.curriculum_version_id == curriculum_id).order_by(Course.semester)).all()
        if not curriculum or not courses:
            raise ValueError("Curriculum must contain extracted courses before analysis.")
        self.curriculum = {"curriculum_version_id": curriculum_id, "programme": curriculum.programme.name,
                           "total_semesters": curriculum.programme.total_semesters, "courses": []}
        for c in courses:
            record = self.add(f"course:{c.id}", "uploaded_curriculum", c.course_title, {
                "course_id": c.id, "course_code": c.course_code, "course_title": c.course_title,
                "semester": c.semester, "credits": c.credits, "lecture_hours": c.lecture_hours,
                "practical_hours": c.practical_hours,
                "topics": [{"name": t.topic_name, "description": t.topic_description} for t in c.topics],
                "outcomes": [o.description for o in c.outcomes]})
            self.curriculum["courses"].append(record)
        self.course_ids = {c.id for c in courses}

    def add(self, evidence_id, source_type, title, content, **metadata):
        record = {"evidence_id": evidence_id, "source_type": source_type, "title": title,
                  "content": content, **metadata}
        self.evidence[evidence_id] = record
        return record

    async def invoke(self, agent, name, arguments):
        if name not in self.CATALOG:
            raise ValueError("Unknown or forbidden tool")
        args = ToolArgs.model_validate(arguments)
        await self.emit(agent, "TOOL_CALL", f"Calling {name}", {"tool": name, "arguments": args.model_dump()})
        t0 = time.monotonic()
        result = await self._execute(name, args)
        # All DB operations finish before yielding. No shared session is used by worker threads.
        self.db.add(ToolInvocation(execution_id=self.execution_id, caller_agent=agent, tool_name=name,
                                  input_args=args.model_dump(), output_result=result,
                                  duration_ms=(time.monotonic()-t0)*1000,
                                  status="ERROR" if result.get("error") else "SUCCESS"))
        self.db.commit()
        await self.emit(agent, "TOOL_RESULT", f"{name}: {len(result.get('evidence', []))} evidence records",
                        {"tool": name, "error": result.get("error")})
        return result

    async def _execute(self, name, args):
        if name == "get_curriculum":
            return {"evidence": self.curriculum["courses"]}
        if name == "get_industry_snapshot":
            snap = self.db.scalars(select(IndustrySnapshot).order_by(IndustrySnapshot.snapshot_date.desc())).first()
            if not snap:
                return {"evidence": [], "error": "No stored industry snapshot; do not invent demand statistics."}
            evidence = [self.add(f"skill:{s.id}", "stored_industry_snapshot", s.skill_name,
                                {"skill_name": s.skill_name, "importance_score": s.importance_score,
                                 "frequency": s.frequency, "category": s.category},
                                provider=snap.provider, retrieved_at=snap.snapshot_date.isoformat(),
                                provenance="Stored dataset; not independently verified or live.") for s in snap.skills]
            return {"evidence": evidence}
        if name == "search_academic_standards":
            docs = self.db.scalars(select(BenchmarkDocument)).all()
            words = args.query.lower().split()
            matches = [d for d in docs if not words or any(w in f"{d.topic_name} {d.knowledge_area} {d.content_text}".lower() for w in words)]
            evidence = [self.add(f"benchmark:{d.id}", "stored_academic_requirement", d.topic_name,
                                {"knowledge_area": d.knowledge_area, "knowledge_unit": d.knowledge_unit,
                                 "topic_name": d.topic_name, "tier": d.tier, "text": d.content_text},
                                standard_id=d.standard_id, standard_code=d.standard.code,
                                url=d.standard.source_url, section=d.section_reference, page=d.page_number,
                                provenance="Stored reference; section/page not independently verified.") for d in matches[:80]]
            return {"evidence": evidence, "total_matches": len(matches), "truncated": len(matches) > 80}
        if name == "search_industry_jobs":
            result = await AdzunaClient().fetch_jobs(args.query, args.location, limit=30)
            evidence = [self.add(f"job:{j['job_id']}", "live_job_listing", j["title"], j,
                                url=j.get("url"), retrieved_at=result.get("retrieved_at")) for j in result.get("jobs", [])]
            return {"evidence": evidence, "error": None if result.get("is_live") else "Live Adzuna lookup unavailable; use dated stored evidence and disclose the limitation."}
        if settings.WEB_SEARCH_PROVIDER != "tavily" or not settings.WEB_SEARCH_API_KEY:
            return {"evidence": [], "error": "Configure WEB_SEARCH_PROVIDER=tavily and WEB_SEARCH_API_KEY for external research."}
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.post("https://api.tavily.com/search", headers={"Authorization": f"Bearer {settings.WEB_SEARCH_API_KEY}"},
                                             json={"query": args.query, "max_results": 5})
                response.raise_for_status()
                data = response.json()
            evidence = [self.add(f"web:{uuid.uuid4().hex[:12]}", "web_search_excerpt", r.get("title", "Web source"),
                                r.get("content", "")[:6000], url=r.get("url")) for r in data.get("results", [])]
            return {"evidence": evidence}
        except (httpx.HTTPError, ValueError):
            return {"evidence": [], "error": "External search failed; do not fabricate sources."}

    def validate_references(self, result):
        """Reject invented identifiers and references to another curriculum."""
        for item in result.get("findings", []) + result.get("recommendations", []):
            unknown = set(item.get("evidence_ids", [])) - self.evidence.keys()
            if unknown:
                raise ValueError("Output cites evidence IDs that no tool returned.")
            if item.get("course_id") and item["course_id"] not in self.course_ids:
                raise ValueError("Output references an unknown course ID.")
