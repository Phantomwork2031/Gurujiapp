"""
Stage 0 tests. Run with:  pytest -q

These need no internet and no keys. They prove:
  1. the app starts and /health answers
  2. the home page loads and links to the source code (AGPL)
  3. config treats blank values as "not set" and keeps secrets masked
"""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app

client = TestClient(app)


def test_health_ok():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_home_page_is_plain_and_links_source():
    r = client.get("/")
    assert r.status_code == 200 and "गुरुजी" in r.text
    assert "github.com/Phantomwork2031/Gurujiapp" in client.get("/about").text
    assert "entertainment" not in r.text and "मनोरंजन" not in r.text


def test_blank_env_values_become_none(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    s = Settings(_env_file=None)
    assert s.gemini_api_key is None


def test_secrets_are_masked(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_super_secret_value")
    s = Settings(_env_file=None)
    assert "gsk_super_secret_value" not in repr(s)
    assert s.groq_api_key.get_secret_value() == "gsk_super_secret_value"


def test_paid_mode_defaults_off():
    assert Settings(_env_file=None).llm_paid_mode is False


def test_upi_id_format_check():
    from scripts.check_setup import UPI_ID_PATTERN

    assert UPI_ID_PATTERN.match("guruji.astro@okaxis")
    assert not UPI_ID_PATTERN.match("not a upi id")
    assert not UPI_ID_PATTERN.match("9876543210")


def test_database_password_is_filled_in(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres.abc:[YOUR-PASSWORD]@aws-0-us-west-1.pooler.supabase.com:5432/postgres")
    monkeypatch.setenv("DATABASE_PASSWORD", "p@ss/w#rd")
    s = Settings(_env_file=None)
    assert s.database_dsn() == "postgresql://postgres.abc:p%40ss%2Fw%23rd@aws-0-us-west-1.pooler.supabase.com:5432/postgres"


def test_database_password_overrides_embedded_one(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres.abc:oldpass@aws-0-us-west-2.pooler.supabase.com:5432/postgres")
    monkeypatch.setenv("DATABASE_PASSWORD", " newpass ")
    s = Settings(_env_file=None)
    assert s.database_dsn() == "postgresql://postgres.abc:newpass@aws-0-us-west-2.pooler.supabase.com:5432/postgres"


def test_project_ref_added_to_plain_postgres_user(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:[YOUR-PASSWORD]@aws-0-us-west-2.pooler.supabase.com:5432/postgres")
    monkeypatch.setenv("DATABASE_PASSWORD", "pw")
    monkeypatch.setenv("SUPABASE_PROJECT_REF", "ntlxdxqnttcndcnuxxsh")
    s = Settings(_env_file=None)
    assert s.database_dsn().startswith("postgresql://postgres.ntlxdxqnttcndcnuxxsh:pw@aws-0-us-west-2")
    assert s.database_summary()["user"] == "postgres.ntlxdxqnttcndcnuxxsh"


def test_missing_password_is_visible(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres.abc:[YOUR-PASSWORD]@h.pooler.supabase.com:5432/postgres")
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    s = Settings(_env_file=None)
    assert s.database_summary()["password_set"] is False


@pytest.mark.parametrize("placeholder", ["[YOUR-PASSWORD]", "[YOUR-DATABASE-PASSWORD]", "[YOUR_PASSWORD]", "[your-password]"])
def test_any_supabase_password_placeholder(monkeypatch, placeholder):
    monkeypatch.setenv("DATABASE_URL", f"postgresql://postgres.ref1:{placeholder}@aws-0-us-west-2.pooler.supabase.com:5432/postgres")
    monkeypatch.setenv("DATABASE_PASSWORD", "secret")
    s = Settings(_env_file=None)
    assert s.database_dsn() == "postgresql://postgres.ref1:secret@aws-0-us-west-2.pooler.supabase.com:5432/postgres"


def test_placeholder_without_password_reports_missing(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:[YOUR-DATABASE-PASSWORD]@aws-0-us-west-2.pooler.supabase.com:5432/postgres")
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    assert Settings(_env_file=None).database_summary()["password_set"] is False


def test_ref_not_added_when_host_has_it(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:[YOUR-DATABASE-PASSWORD]@ntlx.pooler.supabase.com:5432/postgres")
    monkeypatch.setenv("DATABASE_PASSWORD", "pw")
    monkeypatch.setenv("SUPABASE_PROJECT_REF", "ntlx")
    assert Settings(_env_file=None).database_summary()["user"] == "postgres"
