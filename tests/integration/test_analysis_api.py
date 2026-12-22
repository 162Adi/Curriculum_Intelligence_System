import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.database.session import get_db
from app.auth.rbac import get_current_user
from app.core.config import settings
from app.models.users import User, RoleEnum
from app.models.agent_history import WorkflowCheckpoint, AgentExecution
from app.models.intelligence import Recommendation


@pytest.fixture
def client(db_session, monkeypatch):
    from app.api import analysis
    async def queued_only(*args):
        pass
    monkeypatch.setattr(analysis, '_run_analysis_background', queued_only)
    monkeypatch.setattr(settings, 'LLM_API_KEY', 'test-only')
    monkeypatch.setattr(settings, 'LLM_MODEL', 'test-model')
    faculty = db_session.scalars(select(User).where(User.role == RoleEnum.FACULTY)).first()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: faculty
    # No lifespan: these tests must not recover real application jobs.
    client = TestClient(app)
    yield client
    client.close()
    app.dependency_overrides.clear()


def test_missing_credentials_is_explicit(client, sample_curriculum, monkeypatch):
    monkeypatch.setattr(settings, 'LLM_API_KEY', None)
    monkeypatch.setattr(settings, 'LLM_PROVIDER', 'gemini')
    response = client.post('/api/analysis/start', json={'curriculum_id': sample_curriculum.id})
    assert response.status_code == 503
    assert 'LLM_API_KEY' in response.json()['detail']


def test_start_duplicate_and_completion_gate(client, db_session, sample_curriculum):
    response = client.post('/api/analysis/start', json={'curriculum_id': sample_curriculum.id})
    assert response.status_code == 200, response.text
    execution_id = response.json()['execution_id']
    assert response.json()['id'] == execution_id
    assert client.post('/api/analysis/start', json={'curriculum_id': sample_curriculum.id}).status_code == 409
    db_session.add(AgentExecution(execution_id=execution_id, agent_name='Recommendation Agent', status='COMPLETED'))
    db_session.commit()
    assert client.get(f'/api/analysis/{execution_id}/status').json()['status'] == 'RUNNING'
    db_session.add(WorkflowCheckpoint(execution_id=execution_id, stage_name='AWAITING_FACULTY_REVIEW',
                                     checkpoint_data={'curriculum_version_id': sample_curriculum.id}))
    db_session.commit()
    assert client.get(f'/api/analysis/{execution_id}/status').json()['status'] == 'COMPLETED'


def test_studio_routes_removed():
    assert not any('/studio' in getattr(route, 'path', '') for route in app.routes)


def test_zero_results_do_not_return_other_curricula(client, db_session, sample_curriculum):
    assert client.get('/api/gaps?curriculum_version_id=nonexistent').json() == []
    assert client.get('/api/recommendations?curriculum_version_id=nonexistent').json() == []
    assert client.get('/api/analysis/unknown/status').status_code == 404


def test_reviewed_version_cannot_be_replaced(client, db_session, sample_curriculum):
    db_session.add(Recommendation(curriculum_version_id=sample_curriculum.id, recommendation_id='LOCKED', category='NEW_TOPIC',
                                  title='Decision', description='Reviewed', rationale='Faculty', expected_benefit='Learning', status='APPROVED'))
    db_session.commit()
    assert client.post('/api/analysis/start', json={'curriculum_id': sample_curriculum.id}).status_code == 409
