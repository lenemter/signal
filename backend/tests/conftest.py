import contextlib
import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

# Isolate SQLite DB per pytest-xdist worker (and per process)
_WORKER_ID = os.environ.get("PYTEST_XDIST_WORKER", "master")
TEST_DB_FILE = (Path(tempfile.gettempdir()) / f"signal_test_{_WORKER_ID}_{os.getpid()}.db").as_posix()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_FILE}"

from app.config import settings
from app.database import get_db
from app.main import app

test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{TEST_DB_FILE}",
    connect_args={"check_same_thread": False},
    poolclass=NullPool,
)

TestAsyncSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def override_get_db():
    async with TestAsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def isolated_upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Загрузки из тестов не должны попадать в настоящую папку uploads."""
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))


@pytest.fixture
def setup_and_teardown_db():
    import asyncio

    async def _init_tables():
        async with test_engine.begin() as conn:
            await conn.run_sync(SQLModel.metadata.drop_all)
            await conn.run_sync(SQLModel.metadata.create_all)

    asyncio.run(_init_tables())
    yield
    asyncio.run(test_engine.dispose())
    if os.path.exists(TEST_DB_FILE):
        with contextlib.suppress(OSError):
            os.remove(TEST_DB_FILE)


@pytest.fixture
def client(setup_and_teardown_db: None) -> Generator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
