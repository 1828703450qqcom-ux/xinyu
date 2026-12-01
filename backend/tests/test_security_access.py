import io
import os
import sys

import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


@pytest.fixture()
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-pass")

    import app as xinyu_app

    db_file = tmp_path / "test_emotion.db"
    apk_dir = tmp_path / "apk"
    apk_dir.mkdir()
    version_file = tmp_path / "version.json"

    monkeypatch.setattr(xinyu_app, "DB_PATH", str(db_file))
    monkeypatch.setattr(xinyu_app, "APK_DIR", str(apk_dir))
    monkeypatch.setattr(xinyu_app, "VERSION_FILE", str(version_file))
    xinyu_app.init_db()

    xinyu_app.app.config["TESTING"] = True
    xinyu_app.limiter.enabled = False
    with xinyu_app.app.test_client() as client:
        yield client, xinyu_app


def test_unauthenticated_sensitive_endpoints_are_blocked(app_client):
    client, _ = app_client

    endpoints = [
        ("GET", "/api/db/tables"),
        ("GET", "/api/db/table/students"),
        ("DELETE", "/api/db/table/students"),
        ("DELETE", "/api/db/table/students/1"),
        ("POST", "/api/db/query"),
        ("GET", "/api/db/stats"),
        ("GET", "/api/students"),
        ("POST", "/api/students"),
        ("GET", "/api/students/1"),
        ("PUT", "/api/students/1"),
        ("DELETE", "/api/students/1"),
        ("GET", "/api/students/stats"),
        ("POST", "/api/app/upload_apk"),
    ]
    for method, url in endpoints:
        resp = client.open(url, method=method, json={})
        assert resp.status_code == 401, f"{method} {url} returned {resp.status_code}"


def test_authenticated_admin_apk_validation_and_readonly_sql(app_client):
    client, _ = app_client
    with client.session_transaction() as sess:
        sess["admin_logged_in"] = True

    # Reject non-APK uploads and invalid version_code
    bad_ext = client.post(
        "/api/app/upload_apk",
        data={"file": (io.BytesIO(b"bad"), "payload.exe"), "version_code": "2"},
        content_type="multipart/form-data",
    )
    assert bad_ext.status_code == 400

    bad_ver = client.post(
        "/api/app/upload_apk",
        data={"file": (io.BytesIO(b"PK\x03\x04"), "xinyu.apk"), "version_code": "abc"},
        content_type="multipart/form-data",
    )
    assert bad_ver.status_code == 400

    ok_apk = client.post(
        "/api/app/upload_apk",
        data={"file": (io.BytesIO(b"PK\x03\x04"), "xinyu.apk"), "version_code": "2"},
        content_type="multipart/form-data",
    )
    assert ok_apk.status_code == 200

    # Admin can add/list students
    created = client.post(
        "/api/students",
        json={"student_id": "20260001", "name": "Alice"},
    )
    assert created.status_code == 201

    # Read-only query works for single SELECT, blocks stacked or PRAGMA queries
    sel = client.post("/api/db/query", json={"sql": "SELECT student_id, name FROM students;"})
    assert sel.status_code == 200
    assert sel.get_json()["count"] == 1

    stacked = client.post(
        "/api/db/query",
        json={"sql": "SELECT 1; SELECT 2"},
    )
    assert stacked.status_code == 400

    pragma = client.post(
        "/api/db/query",
        json={"sql": "SELECT * FROM pragma_table_info('students')"},
    )
    assert pragma.status_code == 400
