"""Student and SOP routes, frontend delivery, and safe key startup."""

import sqlite3
import socket
from pathlib import Path

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from backend.field_crypto import FieldCipher, ensure_field_encryption_key
from backend.main import create_app
from backend.platform_store import PlatformStore
from backend.run_manager import RunManager
from campuscare.models import RunStatus


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep API tests offline."""

    def deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", deny_network)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Start an isolated app with no preconfigured encryption key."""
    monkeypatch.delenv("CAMPUSCARE_FIELD_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("CAMPUSCARE_FIELD_DECRYPTION_KEYS", raising=False)
    env_path = tmp_path / ".env"
    env_path.write_text("OPENAI_API_KEY=\n", encoding="utf-8")
    app = create_app(
        env_path=env_path,
        platform_db_path=tmp_path / "campuscare.sqlite3",
        run_manager=RunManager(
            env_path=env_path,
            outputs_dir=tmp_path / "outputs",
        ),
        run_async=False,
    )
    with TestClient(app) as test_client:
        yield test_client


def test_startup_recovers_only_interrupted_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CAMPUSCARE_FIELD_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("CAMPUSCARE_FIELD_DECRYPTION_KEYS", raising=False)
    env_path = tmp_path / ".env"
    env_path.write_text("OPENAI_API_KEY=\n", encoding="utf-8")
    outputs_dir = tmp_path / "outputs"
    run_manager = RunManager(env_path=env_path, outputs_dir=outputs_dir)

    for run_id, status in (
        ("run_interrupted", "running"),
        ("run_queued", "queued"),
        ("run_finished", "ready_for_review"),
    ):
        run_manager.write_status(
            run_manager.validate_run_id(run_id),
            RunStatus(run_id=run_id, status=status),
        )
    artifact = run_manager.validate_run_id("run_interrupted") / "sop.md"
    artifact.write_text("preserved artifact", encoding="utf-8")

    app = create_app(
        env_path=env_path,
        platform_db_path=tmp_path / "campuscare.sqlite3",
        run_manager=run_manager,
        run_async=False,
    )
    with TestClient(app) as test_client:
        assert test_client.get("/api/health").status_code == 200

    assert run_manager.read_status("run_interrupted").status == "failed"
    assert run_manager.read_status("run_interrupted").error["code"] == "SERVER_RESTARTED"
    assert run_manager.read_status("run_queued").status == "failed"
    assert run_manager.read_status("run_finished").status == "ready_for_review"
    assert artifact.read_text(encoding="utf-8") == "preserved artifact"


def test_student_and_sop_workspaces_are_separate(client: TestClient) -> None:
    """Keep student entry pages separate while exposing the independent SOP workspace."""
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "openai_key_set": False}

    page = client.get("/")
    assert page.status_code == 200
    assert "Student Registration" in page.text
    assert "Student Login" in page.text
    assert "Describe Your Friend's Observed Behaviour" in page.text
    assert "Staff" not in page.text
    assert client.get("/student").status_code == 200
    assert client.get("/static/student.js").status_code == 200
    assert client.get("/static/student.css").status_code == 200
    sop_page = client.get("/sop")
    assert sop_page.status_code == 200
    assert "Mental Wellness Crisis Response SOP" in sop_page.text
    assert client.get("/sop-static/app.js").status_code == 200
    assert client.get("/sop-static/style.css").status_code == 200

    for path in (
        "/platform",
        "/api/dashboard",
        "/static/platform.js",
        "/static/app.js",
        "/sop-static/platform.html",
        "/sop-static/platform.js",
        "/sop-static/platform.css",
    ):
        response = client.get(path)
        assert response.status_code == 404, (path, response.text)
    assert client.post("/api/platform/bootstrap", json={}).status_code == 404
    assert client.post("/api/platform/colleges/register", json={}).status_code == 404

    assert client.get("/api/runs").status_code == 200
    assert client.get("/api/config/default").status_code == 200
    sources = client.get("/api/sources")
    assert sources.status_code == 200
    assert all(
        source["verified_by_human"] is False
        for source in sources.json()["sources"]
    )

    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/students/register" in paths
    assert "/api/students/reports" in paths
    assert "/api/platform/bootstrap" not in paths
    assert "/api/runs" in paths
    assert "/api/runs/{run_id}/review" in paths


def test_mock_sop_api_exports_and_human_review(client: TestClient) -> None:
    """Run the SOP API without an account and preserve source-gated human review."""
    config = client.get("/api/config/default").json()
    response = client.post(
        "/api/runs",
        json={
            "college": config["college"],
            "contacts": config["contacts"],
            "national_contacts": config["national_contacts"],
            "settings": config["settings"],
            "provider": "mock",
            "mock_scenario": "pass_first_time",
        },
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]

    status = client.get(f"/api/runs/{run_id}")
    assert status.status_code == 200
    assert status.json()["status"] == "ready_for_review"
    assert set(status.json()["agent_states"]) == {
        "research", "planning", "writer", "safety",
        "compliance", "evaluator", "revision",
    }

    result = client.get(f"/api/runs/{run_id}/result")
    assert result.status_code == 200
    result_body = result.json()
    assert len(result_body["sop"]["chapters"]) == 12
    assert len(result_body["evaluation"]["rubric_scores"]) == 7
    assert result_body["evaluation"]["max_marks"] == 100
    assert result_body["validation"]["passed"] is True
    assert (
        result_body["sop"]["chapters"][10]["title"]
        == "College Student Awareness and Preparedness"
    )
    assert result_body["can_approve"] is False
    assert "SRC-" in result_body["approval_block_reason"]
    assert "crisis_response_sop.pdf" in result_body["available_files"]
    invalid_run = client.get("/api/runs/not-a-valid-run-id")
    assert invalid_run.status_code == 400
    assert set(invalid_run.json()["error"]) == {"code", "message", "fix"}
    invalid_file = client.get(f"/api/runs/{run_id}/files/.env")
    assert invalid_file.status_code == 400
    assert set(invalid_file.json()["error"]) == {"code", "message", "fix"}
    assert (
        client.get(
            f"/api/runs/{run_id}/files/crisis_response_sop.pdf"
        ).content.startswith(b"%PDF-")
    )

    blocked = client.post(
        f"/api/runs/{run_id}/review",
        json={
            "decision": "approved",
            "reviewer_role": "College Counsellor",
            "note": "Attempt approval before source verification.",
        },
    )
    assert blocked.status_code == 400
    assert blocked.json()["error"]["code"] == "APPROVAL_BLOCKED"

    reviewed = client.post(
        f"/api/runs/{run_id}/review",
        json={
            "decision": "rejected",
            "reviewer_role": "College Counsellor",
            "note": "Return for source review.",
        },
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "rejected"
    audit = client.get(
        f"/api/runs/{run_id}/files/audit_log.json"
    ).json()
    assert audit[-1]["step"] == "human_review"
    assert audit[-1]["result"] == "rejected"
    assert "Return for source review" not in str(audit)


def test_missing_key_is_not_replaced_when_database_contains_ciphertext(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing key blocks startup when existing encrypted data needs it."""
    key = FieldCipher.generate_key()
    store = PlatformStore(
        tmp_path / "encrypted.sqlite3",
        cipher=FieldCipher(active_key=key),
    )
    store.register_standalone_student(
        name="Existing student",
        email="existing@student.test",
        password="Existing-Student-Password-1",
    )
    env_path = tmp_path / "encrypted.env"
    env_path.write_text("CAMPUSCARE_FIELD_ENCRYPTION_KEY=\n", encoding="utf-8")
    monkeypatch.delenv("CAMPUSCARE_FIELD_ENCRYPTION_KEY", raising=False)

    app = create_app(
        env_path=env_path,
        platform_db_path=store.path,
    )
    with pytest.raises(RuntimeError, match="database contains encrypted data"):
        with TestClient(app):
            pass

    assert dotenv_values(env_path)["CAMPUSCARE_FIELD_ENCRYPTION_KEY"] == ""
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_missing_key_is_not_replaced_when_follow_up_ciphertext_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = FieldCipher.generate_key()
    cipher = FieldCipher(active_key=key)
    database_path = tmp_path / "follow-ups.sqlite3"
    with sqlite3.connect(database_path) as db:
        db.execute(
            "CREATE TABLE student_follow_ups(response TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO student_follow_ups(response) VALUES(?)",
            (
                cipher.encrypt(
                    "A private review",
                    context="student_follow_ups.response",
                ),
            ),
        )

    env_path = tmp_path / "missing-key.env"
    env_path.write_text("CAMPUSCARE_FIELD_ENCRYPTION_KEY=\n", encoding="utf-8")
    monkeypatch.delenv("CAMPUSCARE_FIELD_ENCRYPTION_KEY", raising=False)

    with pytest.raises(RuntimeError, match="database contains encrypted data"):
        ensure_field_encryption_key(database_path, env_path)

    assert dotenv_values(env_path)["CAMPUSCARE_FIELD_ENCRYPTION_KEY"] == ""


def test_missing_key_is_persisted_after_empty_database_check(
    client: TestClient, tmp_path: Path,
) -> None:
    """Safe first startup stores a key for the same temporary database."""
    key = FieldCipher()
    assert key is not None
    env_path = tmp_path / ".env"
    value = dotenv_values(env_path)["CAMPUSCARE_FIELD_ENCRYPTION_KEY"]
    assert isinstance(value, str) and value
    assert client.app.state.platform_store.path.is_file()
    assert client.app.state.platform_store.cipher.decrypt(
        client.app.state.platform_store.cipher.encrypt(
            "round trip", context="startup.test",
        ),
        context="startup.test",
    ) == "round trip"


def test_student_login_rejects_invalid_credentials(
    client: TestClient,
) -> None:
    response = client.post(
        "/api/auth/login",
        json={
            "email": "unknown@student.test",
            "password": "Invalid-Password-123",
        },
    )
    assert response.status_code == 401
