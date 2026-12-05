"""安全加固回归测试。

覆盖：
1. SPA 兜底路由的路径穿越
2. 开发模式邮件链接必须显式开启
3. 生产环境关闭 API 文档
4. 用户自带 base_url 的 SSRF 防护
5. 服务端异常信息不回显给客户端
"""
import importlib
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

import models  # noqa: F401  确保模型注册到 metadata


VALID_USER = {
    "username": "secuser",
    "email": "sec@example.com",
    "password": "password123",
    "security_question_key": "favorite_game",
    "security_answer": "minecraft",
}

VALID_USER_NO_EMAIL = {
    "username": "secuser",
    "password": "password123",
    "security_question_key": "favorite_game",
    "security_answer": "minecraft",
}


@pytest.fixture(name="secure_engine")
def secure_engine_fixture():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return engine


@pytest.fixture(name="secure_client")
def secure_client_fixture(secure_engine):
    from main import app
    from database import get_session
    import rate_limit

    def override():
        with Session(secure_engine) as s:
            yield s

    app.dependency_overrides[get_session] = override
    rate_limit._store.clear()
    client = TestClient(app)
    yield client
    app.dependency_overrides.pop(get_session, None)


def _register(client, payload):
    return client.post("/api/auth/register", json=payload)


# ── 1. 路径穿越 ───────────────────────────────────────────────────────

def test_spa_fallback_blocks_path_traversal(tmp_path, monkeypatch):
    import main

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>spa-index</html>", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP-SECRET", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)

    client = TestClient(main.app)
    r = client.get("/%2e%2e/secret.txt")

    assert r.status_code == 404
    assert "TOP-SECRET" not in r.text


def test_spa_fallback_still_serves_client_routes(tmp_path, monkeypatch):
    import main

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>spa-index</html>", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", dist)

    client = TestClient(main.app)
    r = client.get("/dashboard")

    assert r.status_code == 200
    assert "spa-index" in r.text


# ── 2. 开发模式邮件链接 ───────────────────────────────────────────────

def test_should_expose_dev_email_links_requires_explicit_opt_in(monkeypatch):
    import email_service

    monkeypatch.setattr(email_service, "EMAIL_ENABLED", False)
    monkeypatch.setattr(email_service, "ENV", "development")
    monkeypatch.setattr(email_service, "EXPOSE_DEV_EMAIL_LINKS", False, raising=False)
    assert email_service.should_expose_dev_email_links() is False

    monkeypatch.setattr(email_service, "EXPOSE_DEV_EMAIL_LINKS", True, raising=False)
    assert email_service.should_expose_dev_email_links() is True

    monkeypatch.setattr(email_service, "ENV", "production")
    assert email_service.should_expose_dev_email_links() is False


def test_forgot_password_does_not_return_dev_reset_url_by_default(secure_client):
    captured = {}
    with patch(
        "routers.auth.send_verification_email",
        lambda to, t: captured.update(token=t),
    ):
        r = _register(secure_client, VALID_USER)
    assert r.status_code == 200

    secure_client.post("/api/auth/verify-email", json={"token": captured["token"]})

    with patch(
        "routers.auth.send_reset_password_email",
        lambda to, t: "https://app.example/reset?token=TOPSECRET",
    ):
        r = secure_client.post(
            "/api/auth/forgot-password", json={"email": "sec@example.com"}
        )

    assert r.status_code == 200
    assert "dev_reset_url" not in r.json()
    assert "TOPSECRET" not in r.text


# ── 3. 生产环境关闭文档 ───────────────────────────────────────────────

def test_api_docs_disabled_in_production(monkeypatch):
    import config
    import main

    monkeypatch.setattr(config, "IS_PROD", True)
    try:
        reloaded = importlib.reload(main)
        assert reloaded.app.docs_url is None
        assert reloaded.app.redoc_url is None
        assert reloaded.app.openapi_url is None
    finally:
        monkeypatch.setattr(config, "IS_PROD", False)
        importlib.reload(main)


# ── 4. base_url SSRF 防护 ─────────────────────────────────────────────

@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000",
        "https://10.0.0.5",
        "https://169.254.169.254",
        "http://localhost:11434",
        "https://service.internal",
        "https://[::1]",
        "file:///etc/passwd",
    ],
)
def test_ai_key_rejects_unsafe_base_url(client, url):
    r = client.post(
        "/api/settings/ai-keys",
        json={"provider": "deepseek", "api_key": "sk-test-12345678", "base_url": url},
    )
    assert r.status_code == 400


def test_ai_key_accepts_public_https_base_url(client):
    r = client.post(
        "/api/settings/ai-keys",
        json={
            "provider": "deepseek",
            "api_key": "sk-test-12345678",
            "base_url": "https://api.deepseek.com/v1",
        },
    )
    assert r.status_code == 200


# ── 5. 异常信息不回显 ─────────────────────────────────────────────────

def test_change_email_smtp_failure_is_not_echoed(secure_client):
    r = _register(secure_client, VALID_USER_NO_EMAIL)
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    with patch(
        "routers.auth.send_verification_email",
        side_effect=RuntimeError("SMTP secret.internal:587 refused"),
    ):
        r = secure_client.post(
            "/api/auth/change-email",
            json={"new_email": "new@example.com"},
            headers=headers,
        )

    assert r.status_code == 500
    assert "secret.internal" not in r.text


def test_resend_verification_failure_is_not_echoed(secure_client):
    captured = {}
    with patch(
        "routers.auth.send_verification_email",
        lambda to, t: captured.update(token=t),
    ):
        r = _register(secure_client, VALID_USER)
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    with patch(
        "routers.auth.send_verification_email",
        side_effect=RuntimeError("SMTP secret.internal:587 refused"),
    ):
        r = secure_client.post("/api/auth/resend-verification", headers=headers)

    assert r.status_code == 500
    assert "secret.internal" not in r.text


def test_research_run_internal_error_is_not_echoed(client, monkeypatch):
    import research_service

    def boom(**kwargs):
        raise RuntimeError("db=/data/data.db")

    monkeypatch.setattr(research_service, "create_run", boom)

    r = client.post(
        "/api/research/runs",
        json={"template_key": "investment-research", "target_name": "X"},
    )

    assert r.status_code == 500
    assert "/data/data.db" not in r.text


def test_csv_parse_error_is_not_echoed(client, monkeypatch):
    import routers.transactions as transactions_router

    def boom(contents):
        raise ValueError("path=/srv/secret")

    monkeypatch.setattr(transactions_router, "_parse_csv_bytes", boom)

    r = client.post(
        "/api/transactions/import/preview",
        files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")},
    )

    assert r.status_code == 400
    assert "/srv/secret" not in r.text
