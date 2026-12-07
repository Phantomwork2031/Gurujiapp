"""The /admin/status checklist page."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _fresh_settings(monkeypatch):
    # never call the real map services from tests
    from app.admin import status_page
    monkeypatch.setattr(status_page, "check_places", lambda: (True, "जगह खोज", "test"))
    yield
    from app.config import get_settings
    get_settings.cache_clear()


def _client(monkeypatch, **env):
    monkeypatch.setenv("ADMIN_PASSWORD", "correct-horse-battery")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from app.config import get_settings
    get_settings.cache_clear()
    from app.main import app
    return TestClient(app), ("admin", "correct-horse-battery")


def test_status_needs_password(monkeypatch):
    client, _ = _client(monkeypatch)
    assert client.get("/admin/status").status_code == 401


def test_status_shows_missing_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    client, auth = _client(monkeypatch)
    page = client.get("/admin/status", auth=auth).text
    assert "DATABASE_URL" in page and "❌" in page


def test_status_detects_missing_password(monkeypatch):
    client, auth = _client(monkeypatch, DATABASE_URL="postgresql://postgres.x:[YOUR-PASSWORD]@aws-0.pooler.supabase.com:5432/postgres")
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    assert "DATABASE_PASSWORD" in client.get("/admin/status", auth=auth).text


def test_status_connected(monkeypatch):
    client, auth = _client(monkeypatch, DATABASE_URL="postgresql://postgres.x:[YOUR-PASSWORD]@aws-0.pooler.supabase.com:5432/postgres",
                           DATABASE_PASSWORD="pw")

    class FakeConn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, q):
            class R:
                def fetchone(self): return ("17.4",)
            return R()

    import psycopg
    monkeypatch.setattr(psycopg, "connect", lambda dsn, connect_timeout=10: FakeConn())
    page = client.get("/admin/status", auth=auth).text
    assert "Connected" in page and "17.4" in page
    assert "[YOUR-PASSWORD]" not in page and ":pw@" not in page   # address/password never shown


def test_status_explains_bad_password(monkeypatch):
    client, auth = _client(monkeypatch, DATABASE_URL="postgresql://postgres.x:[YOUR-PASSWORD]@aws-0.pooler.supabase.com:5432/postgres",
                           DATABASE_PASSWORD="wrong")
    import psycopg

    def boom(dsn, connect_timeout=10):
        raise psycopg.OperationalError('FATAL: password authentication failed for user "postgres"')
    monkeypatch.setattr(psycopg, "connect", boom)
    assert "Wrong password" in client.get("/admin/status", auth=auth).text


def test_status_hints_missing_project_ref(monkeypatch):
    client, auth = _client(monkeypatch, DATABASE_URL="postgresql://postgres:[YOUR-PASSWORD]@aws-0-us-west-2.pooler.supabase.com:5432/postgres",
                           DATABASE_PASSWORD="pw")
    monkeypatch.delenv("SUPABASE_PROJECT_REF", raising=False)
    from app.config import get_settings
    get_settings.cache_clear()
    import psycopg

    def boom(dsn, connect_timeout=10):
        raise psycopg.OperationalError('FATAL: password authentication failed for user "postgres"')
    monkeypatch.setattr(psycopg, "connect", boom)
    page = client.get("/admin/status", auth=auth).text
    assert "SUPABASE_PROJECT_REF" in page and "user: postgres ·" in page


def test_status_never_crashes_on_odd_line(monkeypatch):
    client, auth = _client(monkeypatch, DATABASE_URL="postgresql://postgres:[weird stuff]@host:5432/db")
    r = client.get("/admin/status", auth=auth)
    assert r.status_code == 200 and "❌" in r.text
