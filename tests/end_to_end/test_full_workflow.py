"""Exercises the real graph, tools and persistence with a controlled model boundary."""
import asyncio
import json
import pytest
from sqlalchemy import select
from app.orchestration.graph import CurriculumOrchestrator
from app.models.curriculum import Course
from app.models.intelligence import Recommendation, GapResult
from app.models.agent_history import ExecutionEvent, WorkflowCheckpoint, ToolInvocation
from app.core.config import settings


class TestModel:
    __test__ = False

    def __init__(self, course_id, reject=0, broken=False):
        self.course_id, self.reject, self.broken = course_id, reject, broken
        self.concurrent = self.peak = self.reviews = self.rec_calls = 0

    def validate_config(self):
        pass

    async def complete(self, system, messages):
        name = system.split(' in a university')[0].replace('You are the ', '')
        context = json.loads(messages[0]['content'])
        if name in {'Industry Skills Agent', 'Academic Benchmarking Agent', 'Prerequisite Analysis Agent'}:
            self.concurrent += 1
            self.peak = max(self.peak, self.concurrent)
            try:
                await asyncio.sleep(.03)
            finally:
                self.concurrent -= 1
        finding = dict(title='Add practical deployment', description='Course topics lack a deployment exercise.',
                       category='PRACTICAL_GAP', importance=.9, coverage=.2, course_id=self.course_id,
                       evidence_ids=[f'course:{self.course_id}'], recommended_action='Add a deployment lab.')
        if name == 'Coordinator Agent':
            output = dict(objective='Review curriculum', focus_areas=['deployment'], industry_query='software', location='India', benchmark_query='')
        elif name == 'Recommendation Agent':
            self.rec_calls += 1
            gap = context['gaps']['findings'][0]
            output = dict(summary='A tailored deployment lab', recommendations=[dict(gap_id=gap['gap_id'],
                category='PRACTICAL_LAB', title='Deploy the course project', description='Deploy and test the existing course project.',
                rationale='Addresses the identified practical gap.', expected_benefit='Practice deployment.',
                estimated_effort='LOW', proposed_content=['Build and deploy the course project'], evidence_ids=gap['evidence_ids'])])
        elif name == 'Quality Evaluator':
            self.reviews += 1
            output = dict(passed=self.reviews > self.reject, feedback=['Add an assessment rubric'] if self.reviews <= self.reject else [], summary='Reviewed evidence')
        else:
            if name == 'Industry Skills Agent':
                finding['evidence_ids'].append(context['snapshot']['evidence'][0]['evidence_id'])
            if name == 'Academic Benchmarking Agent':
                finding['evidence_ids'].append(context['corpus']['evidence'][0]['evidence_id'])
            if self.broken and name == 'Gap Analysis Agent':
                finding['evidence_ids'] = ['fabricated-source']
            output = dict(summary='Evidence-based findings', findings=[finding], limitations=['Stored sources are unverified.'])
        return {'action': 'finish', 'output': output}


def model_for(db, curr, **kwargs):
    course = db.scalars(select(Course).where(Course.curriculum_version_id == curr.id)).first()
    return TestModel(course.id, **kwargs)


@pytest.fixture(autouse=True)
def no_external_calls(monkeypatch):
    monkeypatch.setattr(settings, 'ADZUNA_APP_ID', None)
    monkeypatch.setattr(settings, 'ADZUNA_APP_KEY', None)


def test_parallel_pipeline_and_revision(db_session, sample_curriculum):
    model = model_for(db_session, sample_curriculum, reject=1)
    result = CurriculumOrchestrator(db_session, model).run_analysis_sync(sample_curriculum.id, 'TEST-PARALLEL')
    assert result['is_completed'], result
    assert model.peak == 3, 'Specialist model calls must overlap'
    assert model.rec_calls == 2
    assert model.reviews == 2
    gaps = db_session.scalars(select(GapResult).where(GapResult.curriculum_version_id == sample_curriculum.id)).all()
    recs = db_session.scalars(select(Recommendation).where(Recommendation.curriculum_version_id == sample_curriculum.id)).all()
    assert len(recs) == 1 and recs[0].title == 'Deploy the course project'
    assert recs[0].status == 'DRAFT' and recs[0].gap_id == gaps[0].id
    assert gaps[0].gap_score == .72 and gaps[0].severity == 'CRITICAL'
    assert db_session.scalars(select(ToolInvocation)).first()
    assert db_session.scalars(select(ExecutionEvent).where(ExecutionEvent.event_type == 'WORKFLOW_COMPLETE')).first()


def test_invalid_evidence_fails_without_replacing_existing_drafts(db_session, sample_curriculum):
    before = [r.id for r in db_session.scalars(select(Recommendation)).all()]
    result = CurriculumOrchestrator(db_session, model_for(db_session, sample_curriculum, broken=True)).run_analysis_sync(sample_curriculum.id, 'TEST-INVALID')
    assert not result['is_completed']
    assert [r.id for r in db_session.scalars(select(Recommendation)).all()] == before
    checkpoint = db_session.scalars(select(WorkflowCheckpoint).where(WorkflowCheckpoint.stage_name == 'FAILED')).first()
    assert checkpoint is not None


def test_quality_rejection_is_bounded(db_session, sample_curriculum):
    model = model_for(db_session, sample_curriculum, reject=99)
    result = CurriculumOrchestrator(db_session, model).run_analysis_sync(sample_curriculum.id, 'TEST-REJECT')
    assert not result['is_completed']
    assert model.rec_calls == settings.AGENT_MAX_REVISIONS + 1


def test_reviewed_recommendations_are_preserved(db_session, sample_curriculum):
    rec = Recommendation(curriculum_version_id=sample_curriculum.id, recommendation_id='PROTECTED', category='NEW_TOPIC',
                         title='Faculty decision', description='Keep this', rationale='Reviewed', expected_benefit='Learning', status='APPROVED')
    db_session.add(rec)
    db_session.commit()
    result = CurriculumOrchestrator(db_session, model_for(db_session, sample_curriculum)).run_analysis_sync(sample_curriculum.id, 'TEST-PRESERVE')
    assert not result['is_completed']
    assert db_session.get(Recommendation, rec.id).status == 'APPROVED'


def test_failure_after_gap_checkpoint_can_resume(db_session, sample_curriculum):
    model = model_for(db_session, sample_curriculum)
    orchestrator = CurriculumOrchestrator(db_session, model)
    async def crash(state):
        raise RuntimeError('Simulated server interruption')
    orchestrator.recommendations = crash
    result = orchestrator.run_analysis_sync(sample_curriculum.id, 'TEST-RESUME')
    assert not result['is_completed']
    checkpoint = db_session.scalars(select(WorkflowCheckpoint).where(
        WorkflowCheckpoint.execution_id == 'TEST-RESUME', WorkflowCheckpoint.stage_name == 'GAPS_ANALYZED')).one()
    resumed_model = model_for(db_session, sample_curriculum)
    result = asyncio.run(CurriculumOrchestrator(db_session, resumed_model).run_analysis(
        sample_curriculum.id, 'TEST-RESUME', checkpoint.checkpoint_data))
    assert result['is_completed'], result
    assert resumed_model.peak == 0, 'Completed specialist branches should not rerun after the gap checkpoint'
    assert resumed_model.rec_calls == 1


def test_timeout_marks_failed(db_session, sample_curriculum, monkeypatch):
    monkeypatch.setattr(settings, 'ANALYSIS_TIMEOUT_SECONDS', .01)
    result = CurriculumOrchestrator(db_session, model_for(db_session, sample_curriculum)).run_analysis_sync(sample_curriculum.id, 'TEST-TIMEOUT')
    assert not result['is_completed']
    assert sample_curriculum.status == 'ANALYSIS_FAILED'
