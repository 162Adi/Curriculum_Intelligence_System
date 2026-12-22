"""Isolated database/report fixtures. Tests never mutate the user's curriculum."""
import sys
import shutil
from pathlib import Path
import pytest

root = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(root / 'backend'), str(root)]
import app.core.cython_compat  # noqa
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from app.models.curriculum import CurriculumVersion


@pytest.fixture(scope='session')
def seed_database(tmp_path_factory):
    from scripts import seed_db
    path = tmp_path_factory.mktemp('cis-seed') / 'seed.db'
    original_engine, original_factory = seed_db.engine, seed_db.SessionFactory
    engine = create_engine(f'sqlite:///{path.as_posix()}')
    try:
        seed_db.engine = engine
        seed_db.SessionFactory = sessionmaker(bind=engine)
        seed_db.seed()
    finally:
        seed_db.engine, seed_db.SessionFactory = original_engine, original_factory
        engine.dispose()
    return path


@pytest.fixture
def db_session(seed_database, tmp_path, monkeypatch):
    from app.reporting import report_generator
    monkeypatch.setattr(report_generator, 'REPORT_OUTPUT_DIR', str(tmp_path))
    path = tmp_path / 'test.db'
    shutil.copy2(seed_database, path)
    engine = create_engine(f'sqlite:///{path.as_posix()}', connect_args={'check_same_thread': False})
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def sample_curriculum(db_session):
    return db_session.scalars(select(CurriculumVersion)).first()
