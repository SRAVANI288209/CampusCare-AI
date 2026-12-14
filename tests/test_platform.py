"""Student registration, safety guidance, report storage, and follow-up tests."""

import socket
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.field_crypto import FieldCipher
from backend.main import create_app
from backend.platform_store import PlatformStore


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep student API tests offline."""

    def deny_network(*args: object, **kwargs: object) -> None:
        raise RuntimeError("Network calls are blocked during tests.")

    monkeypatch.setattr(socket, "create_connection", deny_network)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create an isolated student-only app and database."""
    monkeypatch.setenv("CAMPUSCARE_FIELD_ENCRYPTION_KEY", FieldCipher.generate_key())
    env_path = tmp_path / ".env"
    env_path.write_text("OPENAI_API_KEY=\n", encoding="utf-8")
    app = create_app(
        env_path=env_path,
        platform_db_path=tmp_path / "campuscare.sqlite3",
    )
    with TestClient(app) as test_client:
        yield test_client


def _register_and_login(client: TestClient, email: str, password: str) -> dict[str, str]:
    result = client.post(
        "/api/students/register",
        json={"name": "Student", "email": email, "password": password},
    )
    assert result.status_code == 201, result.text
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200, login.text
    return {
        "token": login.json()["access_token"],
        "user_id": result.json()["user_id"],
    }


def test_student_registration_login_and_session_security(client: TestClient) -> None:
    registration = client.post(
        "/api/students/register",
        json={
            "name": "  Riley Student ",
            "email": "Riley@Student.Test",
            "password": "Student-Account-Password-1",
        },
    )
    assert registration.status_code == 201
    duplicate = client.post(
        "/api/students/register",
        json={
            "name": "Riley Student",
            "email": "riley@student.test",
            "password": "Student-Account-Password-1",
        },
    )
    assert duplicate.status_code == 409
    assert client.post(
        "/api/students/register",
        json={
            "name": "Invalid",
            "email": "invalid@student.test",
            "password": "short",
        },
    ).status_code == 422

    store = client.app.state.platform_store
    with store.connect() as db:
        row = db.execute(
            "SELECT email,password_hash,name,role,status FROM users WHERE user_id=?",
            (registration.json()["user_id"],),
        ).fetchone()
    assert row["email"].startswith("enc1:")
    assert row["name"].startswith("enc1:")
    assert row["password_hash"].startswith("pbkdf2_sha256$")
    assert row["role"] == "student"
    assert row["status"] == "active"

    auth = client.post(
        "/api/auth/login",
        json={"email": "riley@student.test", "password": "wrong-password"},
    )
    assert auth.status_code == 401
    auth = client.post(
        "/api/auth/login",
        json={"email": "riley@student.test", "password": "Student-Account-Password-1"},
    )
    assert auth.status_code == 200
    token = auth.json()["access_token"]
    assert auth.json()["user"]["role"] == "student"
    assert auth.json()["user"]["name"] == "Riley Student"
    headers = {"Authorization": "Bearer " + token}
    assert client.get("/api/students/reports", headers=headers).status_code == 200
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/students/reports", headers=headers).status_code == 401


def test_behaviour_guidance_and_ten_day_follow_up(client: TestClient) -> None:
    account = _register_and_login(
        client, "jordan@student.test", "Student-Account-Password-2",
    )
    auth = {"Authorization": "Bearer " + account["token"]}

    immediate = client.post(
        "/api/students/reports",
        headers=auth,
        json={"description": "My friend is unconscious and not breathing."},
    )
    assert immediate.status_code == 201
    urgent_guidance = immediate.json()["guidance"]
    assert urgent_guidance["immediate_assistance_required"] is True
    assert "112" not in str(urgent_guidance)
    assert "diagnose" in urgent_guidance["diagnosis_notice"]
    assert "No approved student-facing SOP is available" in urgent_guidance["notice"]

    response = client.post(
        "/api/students/reports",
        headers=auth,
        json={"description": "My classmate is overwhelmed by exams and has not been sleeping."},
    )
    assert response.status_code == 201, response.text
    report = response.json()
    assert report["summary"].startswith("Your description notes:")
    assert report["guidance"]["safety_level"] == "moderate"
    assert report["follow_up_status"] == "pending"
    assert report["review_due"] is False
    original_created_at = report["created_at"]
    original_due_at = report["follow_up_due_at"]
    assert (
        datetime.fromisoformat(original_due_at)
        - datetime.fromisoformat(report["created_at"])
        == timedelta(days=10)
    )

    store = client.app.state.platform_store
    early_review = client.post(
        f"/api/students/reports/{report['report_id']}/follow-up",
        headers=auth,
        json={"response": "They are doing better."},
    )
    assert early_review.status_code == 409
    pending = client.get("/api/students/reports", headers=auth).json()["reports"]
    pending_report = next(row for row in pending if row["report_id"] == report["report_id"])
    assert pending_report["follow_up_status"] == "pending"
    assert pending_report["follow_up_review"] is None
    assert pending_report["follow_up_due_at"] == original_due_at

    with store.connect() as db:
        encrypted = db.execute(
            """SELECT description,summary,guidance_json,follow_up_response
               FROM student_reports WHERE report_id=?""",
            (report["report_id"],),
        ).fetchone()
        db.execute(
            "UPDATE student_reports SET follow_up_due_at=? WHERE report_id=?",
            ("2000-01-01T00:00:00+00:00", report["report_id"]),
        )
    assert encrypted["description"].startswith("enc1:")
    assert encrypted["summary"].startswith("enc1:")
    assert encrypted["guidance_json"].startswith("enc1:")
    assert encrypted["follow_up_response"] is None

    due_reports = client.get("/api/students/reports", headers=auth).json()["reports"]
    due_report = next(row for row in due_reports if row["report_id"] == report["report_id"])
    assert due_report["review_due"] is True
    assert due_report["follow_up_due_at"] != original_due_at
    follow_up = client.post(
        f"/api/students/reports/{report['report_id']}/follow-up",
        headers=auth,
        json={"response": "They are attending classes, but I do not know if the concern is resolved."},
    )
    assert follow_up.status_code == 200, follow_up.text
    assert follow_up.json()["follow_up_status"] == "completed"
    assert follow_up.json()["follow_up_review"]["response"].startswith("They are attending classes")
    assert follow_up.json()["review_due"] is False
    assert follow_up.json()["created_at"] == original_created_at
    assert follow_up.json()["follow_up_due_at"] == due_report["follow_up_due_at"]
    assert follow_up.json()["description"] == report["description"]
    reports_after_review = client.get("/api/students/reports", headers=auth).json()["reports"]
    assert len(reports_after_review) == 2
    with store.connect() as db:
        stored_review = db.execute(
            """SELECT response FROM student_follow_ups
               WHERE report_id=?""",
            (report["report_id"],),
        ).fetchone()
        assert stored_review["response"].startswith("enc1:")
        assert db.execute(
            "SELECT COUNT(*) FROM student_follow_ups WHERE report_id=?",
            (report["report_id"],),
        ).fetchone()[0] == 1
    assert client.post(
        f"/api/students/reports/{report['report_id']}/follow-up",
        headers=auth,
        json={"response": "Another update."},
    ).status_code == 409

    other = _register_and_login(
        client, "taylor@student.test", "Student-Account-Password-3",
    )
    assert client.post(
        f"/api/students/reports/{report['report_id']}/follow-up",
        headers={"Authorization": "Bearer " + other["token"]},
        json={"response": "This must not be saved."},
    ).status_code == 404


def test_follow_up_migration_moves_legacy_response_to_related_table(
    tmp_path: Path,
) -> None:
    key = FieldCipher.generate_key()
    cipher = FieldCipher(active_key=key)
    store = PlatformStore(tmp_path / "legacy.sqlite3", cipher=cipher)
    account = store.register_standalone_student(
        name="Migration Student",
        email="migration@student.test",
        password="Student-Account-Password-4",
    )
    report = store.create_student_report(
        account["user_id"],
        "My friend has become quiet.",
        "Your description notes: My friend has become quiet.",
        {"steps": ["Check whether the person is safe right now."]},
    )
    legacy_review = "They are attending class, but the concern may continue."
    with store.connect() as db:
        db.execute(
            """UPDATE student_reports
               SET follow_up_status='completed',follow_up_response=?,
                   follow_up_completed_at=?
               WHERE report_id=?""",
            (
                cipher.encrypt(
                    legacy_review,
                    context="student_reports.follow_up_response",
                ),
                datetime.now().isoformat(),
                report["report_id"],
            ),
        )
        db.execute("DELETE FROM schema_migrations WHERE version=11")
        db.execute("DROP TABLE student_follow_ups")

    store.migrate()

    migrated = store.student_report_for_user(
        report["report_id"], account["user_id"],
    )
    assert migrated["follow_up_review"]["response"] == legacy_review
    with store.connect() as db:
        legacy_value = db.execute(
            "SELECT follow_up_response FROM student_reports WHERE report_id=?",
            (report["report_id"],),
        ).fetchone()["follow_up_response"]
        new_value = db.execute(
            "SELECT response FROM student_follow_ups WHERE report_id=?",
            (report["report_id"],),
        ).fetchone()["response"]
    assert legacy_value is None
    assert new_value.startswith("enc1:")


def test_existing_safety_rules_remain_non_diagnostic() -> None:
    from backend.platform_safety import assess_concern

    assert assess_concern("I feel overwhelmed by exams", "other").level == "moderate"
    assert assess_concern("I have been thinking about suicide", "other").level == "high"
    assert assess_concern("I want to kill myself right now", "other").level == "immediate"
    assert assess_concern("I had a stressful day", "other").level == "low"
