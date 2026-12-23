"""Admin console: auth, CSRF, logs, settings persistence, system info."""
import json

import pytest

from kaltblut.web.app import create_app


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
    monkeypatch.delenv("KALTBLUT_ADMIN_USER", raising=False)
    monkeypatch.delenv("KALTBLUT_ADMIN_PASSWORD", raising=False)
    app = create_app(tmp_path / "a.db", tmp_path / "media", tmp_path / "raw")
    return app, app.test_client(), tmp_path


def login(client, user="admin", pw="admin"):
    client.get("/admin/login")
    with client.session_transaction() as s:
        token = s["csrf"]
    res = client.post("/admin/login", data={"username": user, "password": pw, "csrf_token": token})
    with client.session_transaction() as s:
        token = s["csrf"]  # rotated on successful login
    return res, token


def test_admin_requires_login(ctx):
    _, client, _ = ctx
    r = client.get("/admin/")
    assert r.status_code == 302 and "/admin/login" in r.headers["Location"]
    assert client.get("/admin/api/logs").status_code == 401
    assert client.get("/admin/api/settings").status_code == 401
    assert client.get("/admin/logs/download").status_code == 302


def test_login_failure_and_success_and_logout(ctx):
    _, client, _ = ctx
    res, _ = login(client, pw="wrong")
    assert res.status_code == 401
    assert client.get("/admin/api/logs").status_code == 401

    res, token = login(client)
    assert res.status_code == 302
    page = client.get("/admin/")
    assert page.status_code == 200 and b"Admin Console" in page.data and b"default" in page.data.lower()
    assert client.get("/admin/api/logs").status_code == 200

    client.post("/admin/logout", data={"csrf_token": token})
    assert client.get("/admin/api/logs").status_code == 401


def test_login_rejects_missing_csrf_and_throttles(ctx):
    _, client, _ = ctx
    assert client.post("/admin/login", data={"username": "admin", "password": "admin"}).status_code == 400
    for _i in range(5):
        assert login(client, pw="bad")[0].status_code == 401
    res, _ = login(client)  # correct creds but locked out
    assert res.status_code == 429


def test_env_credentials_override(tmp_path, monkeypatch):
    monkeypatch.setenv("KALTBLUT_ADMIN_USER", "root")
    monkeypatch.setenv("KALTBLUT_ADMIN_PASSWORD", "s3cret")
    client = create_app(tmp_path / "e.db", tmp_path / "m", tmp_path / "r").test_client()
    assert login(client)[0].status_code == 401
    assert login(client, "root", "s3cret")[0].status_code == 302


def test_logs_capture_requests_and_filters(ctx):
    app, client, tmp = ctx
    client.get("/api/papers")
    client.get("/definitely-missing")  # 404 -> WARNING
    login(client)
    data = client.get("/admin/api/logs").get_json()
    msgs = [e["message"] for e in data["entries"]]
    assert any("GET /api/papers -> 200" in m for m in msgs)
    assert any("/definitely-missing -> 404" in m for m in msgs)
    assert any("admin login ok" in m for m in msgs)

    warn = client.get("/admin/api/logs?level=WARNING").get_json()["entries"]
    assert warn and all(e["levelno"] >= 30 for e in warn)
    assert [e["message"] for e in client.get("/admin/api/logs?q=api/papers").get_json()["entries"]]

    latest = data["latest_id"]
    assert client.get(f"/admin/api/logs?since={latest}").get_json()["entries"] == []

    dl = client.get("/admin/logs/download")
    assert dl.status_code == 200 and b"GET /api/papers" in dl.data
    assert (tmp / "logs" / "kaltblut.log").exists()


def test_clear_requires_csrf_and_clears(ctx):
    _, client, _ = ctx
    _, token = login(client)
    assert client.post("/admin/api/logs/clear").status_code == 403
    assert client.post("/admin/api/logs/clear", headers={"X-CSRF-Token": token}).status_code == 200
    entries = client.get("/admin/api/logs").get_json()["entries"]
    assert all("login ok" not in e["message"] for e in entries)


def test_settings_validate_persist_and_apply(ctx):
    app, client, tmp = ctx
    _, token = login(client)
    h = {"X-CSRF-Token": token}
    assert client.post("/admin/api/settings", json={"log_level": "INFO"}).status_code == 403
    assert client.post("/admin/api/settings", json={"log_level": "LOUD"}, headers=h).status_code == 400
    assert client.post("/admin/api/settings", json={"max_upload_mb": 0}, headers=h).status_code == 400
    assert client.post("/admin/api/settings", json={"bogus": 1}, headers=h).status_code == 400

    ok = client.post("/admin/api/settings", headers=h,
                     json={"log_level": "debug", "max_upload_mb": 10, "request_logging": False, "log_buffer_size": 500})
    assert ok.status_code == 200
    assert app.config["MAX_CONTENT_LENGTH"] == 10 * 1024 * 1024
    assert app.extensions["kaltblut_logs"].capacity == 500
    saved = json.loads((tmp / "settings.json").read_text())
    assert saved["log_level"] == "DEBUG" and saved["request_logging"] is False

    # request logging disabled -> no new request lines
    before = client.get("/admin/api/logs").get_json()["latest_id"]
    client.get("/api/papers")
    after = client.get("/admin/api/logs?since=%d" % before).get_json()["entries"]
    assert not any("/api/papers" in e["message"] for e in after)

    # settings survive an app restart
    app2 = create_app(tmp / "a.db", tmp / "media", tmp / "raw")
    assert app2.config["APP_SETTINGS"]["log_level"] == "DEBUG"
    assert app2.config["MAX_CONTENT_LENGTH"] == 10 * 1024 * 1024


def test_system_info(ctx):
    _, client, _ = ctx
    login(client)
    d = client.get("/admin/api/system").get_json()
    assert d["data"]["papers"] == 0 and d["runtime"]["flask"]
    assert d["security"]["default_credentials"] is True
    assert d["paths"]["logs"].endswith("logs")


def test_dashboard_links_to_admin(ctx):
    _, client, _ = ctx
    assert b'href="/admin/"' in client.get("/").data
