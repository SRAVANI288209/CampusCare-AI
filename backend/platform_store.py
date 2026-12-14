"""SQLite persistence, authentication, and tenant-scoped platform operations."""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from backend.field_crypto import FieldCipher

PASSWORD_ITERATIONS = 310_000
SESSION_HOURS = 12
ROLES = {
    "platform_admin",
    "college_admin",
    "student",
    "security",
    "warden",
    "medical_officer",
    "counsellor",
    "student_welfare",
    "emergency_coordinator",
    "backup_responder",
}
LOCAL_DATA_ROOT = Path(
    os.getenv("LOCALAPPDATA", str(Path.home() / ".local" / "share"))
)
DEFAULT_PLATFORM_DB_PATH = (
    Path(os.getenv("CAMPUSCARE_DB_PATH", str(LOCAL_DATA_ROOT / "CampusCare" / "campuscare.sqlite3")))
)


def utc_now() -> str:
    """Return a timezone-aware ISO-8601 timestamp."""
    return datetime.now(timezone.utc).isoformat()


def _bounded_int_setting(name: str, default: int, minimum: int, maximum: int) -> int:
    """Read an integer setting while refusing unsafe retry/schedule limits."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if value < minimum or value > maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _password_hash(password: str) -> str:
    """Hash a password with a random salt using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${derived.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    """Compare a candidate password against a stored PBKDF2 hash."""
    try:
        algorithm, rounds, salt_hex, digest_hex = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds)
        )
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


class PlatformStore:
    """Owns the platform database and enforces domain-level access controls."""

    def __init__(self, path: Path | str, *, cipher: FieldCipher | None = None) -> None:
        """Initialize a platform store at a local SQLite database path."""
        self.path = Path(path)
        self.cipher = cipher or FieldCipher()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    def connect(self) -> sqlite3.Connection:
        """Open a row-mapped SQLite connection with foreign keys enabled."""
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def migrate(self) -> None:
        """Apply idempotent versioned platform schema migrations."""
        with self.connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL
                )"""
            )
            applied = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version = 1"
            ).fetchone()
            if not applied:
                db.executescript(
                """
                CREATE TABLE colleges (
                    college_id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    official_domain TEXT NOT NULL, state TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
                    created_at TEXT NOT NULL, reviewed_at TEXT, reviewed_by TEXT
                );
                CREATE TABLE campuses (
                    campus_id TEXT PRIMARY KEY, college_id TEXT NOT NULL REFERENCES colleges(college_id),
                    name TEXT NOT NULL, city TEXT NOT NULL, address TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
                    UNIQUE(college_id, name)
                );
                CREATE TABLE users (
                    user_id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN (
                        'platform_admin','college_admin','student','security','warden',
                        'medical_officer','counsellor','student_welfare',
                        'emergency_coordinator','backup_responder'
                    )),
                    college_id TEXT REFERENCES colleges(college_id),
                    campus_id TEXT REFERENCES campuses(campus_id),
                    student_id TEXT, department TEXT, study_year INTEGER,
                    status TEXT NOT NULL CHECK(status IN ('pending','active','disabled')),
                    created_at TEXT NOT NULL, UNIQUE(college_id, student_id)
                );
                CREATE TABLE responders (
                    responder_id TEXT PRIMARY KEY, user_id TEXT NOT NULL UNIQUE REFERENCES users(user_id),
                    college_id TEXT NOT NULL REFERENCES colleges(college_id),
                    campus_id TEXT NOT NULL REFERENCES campuses(campus_id),
                    role TEXT NOT NULL, phone TEXT NOT NULL, availability TEXT NOT NULL,
                    verified INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
                    available INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL, verified_at TEXT, verified_by TEXT
                );
                CREATE TABLE sessions (
                    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(user_id),
                    expires_at TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE incidents (
                    incident_id TEXT PRIMARY KEY, college_id TEXT NOT NULL REFERENCES colleges(college_id),
                    campus_id TEXT NOT NULL REFERENCES campuses(campus_id),
                    reporter_id TEXT NOT NULL REFERENCES users(user_id),
                    subject TEXT NOT NULL CHECK(subject IN ('self','other','unsure')),
                    category TEXT NOT NULL, severity TEXT NOT NULL CHECK(severity IN ('low','moderate','high','immediate')),
                    location TEXT NOT NULL, notification_status TEXT NOT NULL DEFAULT 'not_required',
                    human_acknowledged_at TEXT, assigned_responder_id TEXT REFERENCES responders(responder_id),
                    responder_reached_at TEXT, medical_handover_at TEXT,
                    follow_up TEXT NOT NULL DEFAULT '', closed_at TEXT, closure_details TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE incident_updates (
                    update_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
                    actor_id TEXT NOT NULL REFERENCES users(user_id), update_type TEXT NOT NULL,
                    note TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE notifications (
                    notification_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
                    responder_id TEXT NOT NULL REFERENCES responders(responder_id),
                    status TEXT NOT NULL CHECK(status IN ('queued','smtp_accepted','human_acknowledged','failed')),
                    queued_at TEXT NOT NULL, smtp_accepted_at TEXT, error_code TEXT,
                    UNIQUE(incident_id, responder_id)
                );
                CREATE TABLE audit_log (
                    audit_id TEXT PRIMARY KEY, actor_id TEXT, college_id TEXT,
                    action TEXT NOT NULL, entity_type TEXT NOT NULL, entity_id TEXT,
                    created_at TEXT NOT NULL, metadata_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX incidents_tenant_campus_time
                    ON incidents(college_id, campus_id, created_at);
                CREATE INDEX responders_routing
                    ON responders(college_id, campus_id, verified, active);
                """
                )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(1, ?)",
                    (utc_now(),),
                )
            applied_v2 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=2"
            ).fetchone()
            if not applied_v2:
                responder_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(responders)")
                }
                if "available" not in responder_columns:
                    db.execute(
                        "ALTER TABLE responders ADD COLUMN available INTEGER NOT NULL DEFAULT 0"
                    )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(2, ?)",
                    (utc_now(),),
                )
            applied_v3 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=3"
            ).fetchone()
            if not applied_v3:
                db.execute("ALTER TABLE users ADD COLUMN email_lookup TEXT")
                db.execute("CREATE UNIQUE INDEX users_email_lookup ON users(email_lookup)")
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(3, ?)",
                    (utc_now(),),
                )
            self._encrypt_existing_fields(db)
            applied_v4 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=4"
            ).fetchone()
            if not applied_v4:
                db.executescript(
                    """
                    CREATE TABLE sop_runs (
                        run_id TEXT PRIMARY KEY, college_id TEXT NOT NULL REFERENCES colleges(college_id),
                        created_by TEXT NOT NULL REFERENCES users(user_id), created_at TEXT NOT NULL
                    );
                    CREATE INDEX sop_runs_tenant_time ON sop_runs(college_id, created_at);
                    """
                )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(4, ?)",
                    (utc_now(),),
                )
            applied_v5 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=5"
            ).fetchone()
            if not applied_v5:
                notification_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(notifications)")
                }
                for column, definition in (
                    ("attempt_count", "INTEGER NOT NULL DEFAULT 0"),
                    ("next_attempt_at", "TEXT"),
                    ("last_attempt_at", "TEXT"),
                ):
                    if column not in notification_columns:
                        db.execute(
                            f"ALTER TABLE notifications ADD COLUMN {column} {definition}"
                        )
                incident_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(incidents)")
                }
                for column in ("backup_escalation_at", "backup_escalated_at"):
                    if column not in incident_columns:
                        db.execute(f"ALTER TABLE incidents ADD COLUMN {column} TEXT")
                db.execute(
                    """CREATE INDEX IF NOT EXISTS notifications_retry_due
                       ON notifications(status,next_attempt_at)"""
                )
                db.execute(
                    """CREATE INDEX IF NOT EXISTS incidents_escalation_due
                       ON incidents(backup_escalation_at,backup_escalated_at)"""
                )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(5, ?)",
                    (utc_now(),),
                )
            applied_v6 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=6"
            ).fetchone()
            if not applied_v6:
                user_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(users)")
                }
                for column, definition in (
                    ("email_verified", "INTEGER NOT NULL DEFAULT 0"),
                    ("email_otp_hash", "TEXT"),
                    ("email_otp_expires_at", "TEXT"),
                    ("email_otp_attempts", "INTEGER NOT NULL DEFAULT 0"),
                    ("email_otp_status", "TEXT NOT NULL DEFAULT 'not_configured'"),
                    ("email_verified_at", "TEXT"),
                ):
                    if column not in user_columns:
                        db.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
                db.execute(
                    """UPDATE users SET email_verified=1
                       WHERE role='student' AND status='active'"""
                )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(6, ?)",
                    (utc_now(),),
                )
            applied_v7 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=7"
            ).fetchone()
            if not applied_v7:
                user_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(users)")
                }
                for column, definition in (
                    ("email_otp_resend_count", "INTEGER NOT NULL DEFAULT 0"),
                    ("email_otp_window_started_at", "TEXT"),
                    ("email_otp_last_sent_at", "TEXT"),
                ):
                    if column not in user_columns:
                        db.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(7, ?)",
                    (utc_now(),),
                )
            applied_v8 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=8"
            ).fetchone()
            if not applied_v8:
                notification_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(notifications)")
                }
                for column, definition in (
                    ("ambiguous_attempts", "INTEGER NOT NULL DEFAULT 0"),
                    ("last_outcome", "TEXT NOT NULL DEFAULT 'pending'"),
                ):
                    if column not in notification_columns:
                        db.execute(
                            f"ALTER TABLE notifications ADD COLUMN {column} {definition}"
                        )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(8, ?)",
                    (utc_now(),),
                )
            applied_v9 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=9"
            ).fetchone()
            if not applied_v9:
                user_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(users)")
                }
                if "must_change_password" not in user_columns:
                    db.execute(
                        "ALTER TABLE users ADD COLUMN must_change_password "
                        "INTEGER NOT NULL DEFAULT 0"
                    )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(9, ?)",
                    (utc_now(),),
                )
            applied_v10 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=10"
            ).fetchone()
            if not applied_v10:
                user_columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(users)")
                }
                if "name" not in user_columns:
                    db.execute("ALTER TABLE users ADD COLUMN name TEXT")
                db.executescript(
                    """
                    CREATE TABLE student_reports (
                        report_id TEXT PRIMARY KEY,
                        student_user_id TEXT NOT NULL REFERENCES users(user_id),
                        description TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        guidance_json TEXT NOT NULL,
                        follow_up_due_at TEXT NOT NULL,
                        follow_up_status TEXT NOT NULL
                            CHECK(follow_up_status IN ('pending','completed')),
                        follow_up_response TEXT,
                        follow_up_completed_at TEXT,
                        created_at TEXT NOT NULL
                    );
                    CREATE INDEX student_reports_owner_time
                        ON student_reports(student_user_id, created_at);
                    CREATE INDEX student_reports_due
                        ON student_reports(follow_up_status, follow_up_due_at);
                    """
                )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(10, ?)",
                    (utc_now(),),
                )
            applied_v11 = db.execute(
                "SELECT 1 FROM schema_migrations WHERE version=11"
            ).fetchone()
            if not applied_v11:
                db.execute(
                    """CREATE TABLE IF NOT EXISTS student_follow_ups (
                        follow_up_id TEXT PRIMARY KEY,
                        report_id TEXT NOT NULL UNIQUE
                            REFERENCES student_reports(report_id),
                        response TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )"""
                )
                legacy_rows = db.execute(
                    """SELECT report_id,follow_up_response,
                              follow_up_completed_at,created_at
                       FROM student_reports
                       WHERE follow_up_response IS NOT NULL"""
                ).fetchall()
                for row in legacy_rows:
                    legacy_response = self.cipher.decrypt(
                        row["follow_up_response"],
                        context="student_reports.follow_up_response",
                    )
                    if legacy_response is None:
                        continue
                    encrypted_response = self.cipher.encrypt(
                        legacy_response,
                        context="student_follow_ups.response",
                    )
                    db.execute(
                        """INSERT INTO student_follow_ups(
                               follow_up_id,report_id,response,created_at
                           ) VALUES(?,?,?,?)
                           ON CONFLICT(report_id) DO NOTHING""",
                        (
                            uuid4().hex,
                            row["report_id"],
                            encrypted_response,
                            row["follow_up_completed_at"] or row["created_at"],
                        ),
                    )
                    migrated = db.execute(
                        """SELECT response FROM student_follow_ups
                           WHERE report_id=?""",
                        (row["report_id"],),
                    ).fetchone()
                    if not migrated or self.cipher.decrypt(
                        migrated["response"],
                        context="student_follow_ups.response",
                    ) != legacy_response:
                        raise RuntimeError(
                            "Could not verify an existing student follow-up during migration."
                        )
                    db.execute(
                        """UPDATE student_reports SET follow_up_response=NULL
                           WHERE report_id=?""",
                        (row["report_id"],),
                    )
                db.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES(11, ?)",
                    (utc_now(),),
                )

    def _encrypt_existing_fields(self, db: sqlite3.Connection) -> None:
        """Encrypt legacy plaintext personal values and refresh keyed email indexes."""
        for row in db.execute("SELECT user_id,email FROM users").fetchall():
            stored_email = row["email"]
            encrypted_email = stored_email.startswith("enc1:")
            email = self.cipher.decrypt(
                stored_email, context="users.email"
            ) if encrypted_email else stored_email
            retain_email = encrypted_email and self.cipher.uses_active_key(
                stored_email, context="users.email"
            )
            db.execute(
                "UPDATE users SET email=?,email_lookup=? WHERE user_id=?",
                (
                    stored_email if retain_email else
                    self.cipher.encrypt(email, context="users.email"),
                    self.cipher.lookup_digest(email, context="users.email"),
                    row["user_id"],
                ),
            )
        field_specs = (
            ("users", "student_id", "users.student_id", "user_id"),
            ("users", "department", "users.department", "user_id"),
            ("responders", "phone", "responders.phone", "responder_id"),
            ("incidents", "location", "incidents.location", "incident_id"),
            ("incidents", "follow_up", "incidents.follow_up", "incident_id"),
            ("incidents", "closure_details", "incidents.closure_details", "incident_id"),
            ("incident_updates", "note", "incident_updates.note", "update_id"),
        )
        for table, column, context, primary_key in field_specs:
            rows = db.execute(
                f"SELECT {primary_key},{column} FROM {table}"
            ).fetchall()
            for row in rows:
                stored_value = row[column]
                if stored_value is not None and self.cipher.uses_active_key(
                    stored_value, context=context
                ):
                    continue
                plaintext = (
                    self.cipher.decrypt(stored_value, context=context)
                    if stored_value is not None and stored_value.startswith("enc1:")
                    else stored_value
                )
                db.execute(
                    f"UPDATE {table} SET {column}=? WHERE {primary_key}=?",
                    (
                        self.cipher.encrypt(
                            plaintext,
                            context=context,
                        ),
                        row[primary_key],
                    ),
                )

    def _audit_action(
        self, actor_id: str | None, college_id: str | None,
        action: str, entity_type: str, entity_id: str | None,
    ) -> None:
        """Write an audit record for an authorized API-level action."""
        with self.connect() as db:
            self._audit(db, actor_id, college_id, action, entity_type, entity_id)

    def _decrypt_row_field(self, row: dict[str, Any], key: str, context: str) -> None:
        """Decrypt one field in an output record before it crosses the API boundary."""
        if key in row and row[key] is not None:
            row[key] = self.cipher.decrypt(row[key], context=context)

    @staticmethod
    def _audit(
        db: sqlite3.Connection, actor_id: str | None, college_id: str | None,
        action: str, entity_type: str, entity_id: str | None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Append a minimized audit event without message text or credentials."""
        db.execute(
            """INSERT INTO audit_log
               (audit_id,actor_id,college_id,action,entity_type,entity_id,created_at,metadata_json)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                uuid4().hex, actor_id, college_id, action, entity_type, entity_id,
                utc_now(), json.dumps(metadata or {}, sort_keys=True),
            ),
        )

    def _user_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        """Return the safe public profile fields for a user."""
        return {
            "user_id": row["user_id"],
            "email": self.cipher.decrypt(row["email"], context="users.email"),
            "role": row["role"],
            "college_id": row["college_id"], "campus_id": row["campus_id"],
            "status": row["status"],
            "must_change_password": bool(row["must_change_password"]),
            "name": self.cipher.decrypt(row["name"], context="users.name"),
            "student_id": self.cipher.decrypt(row["student_id"], context="users.student_id"),
            "department": self.cipher.decrypt(row["department"], context="users.department"),
            "study_year": row["study_year"],
        }

    def bootstrap_admin(self, email: str, password: str, key: str) -> dict[str, Any]:
        """Create the first platform administrator using a configured one-time key."""
        expected = os.getenv("PLATFORM_ADMIN_BOOTSTRAP_KEY", "")
        if not expected or not hmac.compare_digest(key, expected):
            raise HTTPException(403, "Platform administrator bootstrap is not authorized.")
        with self.connect() as db:
            existing = db.execute(
                "SELECT 1 FROM users WHERE role='platform_admin' LIMIT 1"
            ).fetchone()
            if existing:
                raise HTTPException(409, "A platform administrator is already configured.")
            user_id = uuid4().hex
            db.execute(
                """INSERT INTO users(user_id,email,password_hash,role,status,created_at)
                   VALUES(?,?,?,'platform_admin','active',?)""",
            (
                user_id,
                self.cipher.encrypt(email.lower(), context="users.email"),
                _password_hash(password),
                utc_now(),
            ),
            )
            db.execute(
            "UPDATE users SET email_lookup=? WHERE user_id=?",
            (self.cipher.lookup_digest(email, context="users.email"), user_id),
            )
            self._audit(db, user_id, None, "platform_admin_bootstrapped", "user", user_id)
            return {"user_id": user_id, "email": email.lower(), "role": "platform_admin"}

    def register_college(
        self, *, name: str, official_domain: str, state: str,
        admin_email: str, admin_password: str,
    ) -> dict[str, str]:
        """Register a pending college and its inactive college-admin account."""
        college_id = f"col_{uuid4().hex[:16]}"
        user_id = uuid4().hex
        domain = official_domain.lower().lstrip("@")
        email = admin_email.lower()
        if not email.endswith("@" + domain):
            raise HTTPException(422, "Admin email must use the college's official domain.")
        with self.connect() as db:
            try:
                db.execute(
                    """INSERT INTO colleges(college_id,name,official_domain,state,status,created_at)
                       VALUES(?,?,?,?,'pending',?)""",
                    (college_id, name.strip(), domain, state.strip(), utc_now()),
                )
                db.execute(
                    """INSERT INTO users(user_id,email,email_lookup,password_hash,role,college_id,status,created_at)
                       VALUES(?,?,?,?,'college_admin',?,'pending',?)""",
                    (
                        user_id,
                        self.cipher.encrypt(email, context="users.email"),
                        self.cipher.lookup_digest(email, context="users.email"),
                        _password_hash(admin_password),
                        college_id,
                        utc_now(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "College domain or administrator email is already registered.") from exc
            self._audit(db, None, college_id, "college_registered", "college", college_id)
        return {"college_id": college_id, "status": "pending", "admin_user_id": user_id}

    def review_college(self, college_id: str, admin: dict[str, Any], approve: bool) -> dict[str, str]:
        """Approve or reject a college and activate its initial administrator."""
        status = "approved" if approve else "rejected"
        with self.connect() as db:
            college = db.execute("SELECT * FROM colleges WHERE college_id=?", (college_id,)).fetchone()
            if not college:
                raise HTTPException(404, "College not found.")
            if college["status"] != "pending":
                raise HTTPException(409, "College registration has already been reviewed.")
            db.execute(
                "UPDATE colleges SET status=?,reviewed_at=?,reviewed_by=? WHERE college_id=?",
                (status, utc_now(), admin["user_id"], college_id),
            )
            db.execute(
                "UPDATE users SET status=? WHERE college_id=? AND role='college_admin'",
                ("active" if approve else "disabled", college_id),
            )
            self._audit(db, admin["user_id"], college_id, "college_" + status, "college", college_id)
        return {"college_id": college_id, "status": status}

    def reset_college_admin_password(
        self, college_id: str, admin_email: str, temporary_password: str,
        platform_admin: dict[str, Any],
    ) -> dict[str, str]:
        """Set a temporary password for one active admin in an approved college."""
        email_lookup = self.cipher.lookup_digest(
            admin_email.strip().lower(), context="users.email"
        )
        with self.connect() as db:
            college = db.execute(
                "SELECT status FROM colleges WHERE college_id=?", (college_id,)
            ).fetchone()
            if not college:
                raise HTTPException(404, "College not found.")
            if college["status"] != "approved":
                raise HTTPException(409, "College must be approved before an admin password can be reset.")
            account = db.execute(
                """SELECT user_id,status FROM users
                   WHERE college_id=? AND email_lookup=? AND role='college_admin'""",
                (college_id, email_lookup),
            ).fetchone()
            if not account:
                raise HTTPException(404, "College administrator account not found.")
            if account["status"] != "active":
                raise HTTPException(409, "College administrator account is not active.")
            db.execute(
                """UPDATE users SET password_hash=?,must_change_password=1
                   WHERE user_id=? AND college_id=? AND role='college_admin' AND status='active'""",
                (_password_hash(temporary_password), account["user_id"], college_id),
            )
            db.execute("DELETE FROM sessions WHERE user_id=?", (account["user_id"],))
            self._audit(
                db, platform_admin["user_id"], college_id,
                "college_admin_password_reset", "user", account["user_id"],
                {"temporary_password_set": True},
            )
        return {"status": "temporary_password_set"}

    def add_campus(self, admin: dict[str, Any], name: str, city: str, address: str) -> dict[str, str]:
        """Add a campus under an approved college administrator's tenant."""
        campus_id = f"camp_{uuid4().hex[:16]}"
        with self.connect() as db:
            college = db.execute(
                "SELECT status FROM colleges WHERE college_id=?", (admin["college_id"],)
            ).fetchone()
            if not college or college["status"] != "approved":
                raise HTTPException(403, "Only approved colleges can add campuses.")
            try:
                db.execute(
                    """INSERT INTO campuses(campus_id,college_id,name,city,address,created_at)
                       VALUES(?,?,?,?,?,?)""",
                    (campus_id, admin["college_id"], name.strip(), city.strip(), address.strip(), utc_now()),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "Campus name already exists for this college.") from exc
            self._audit(db, admin["user_id"], admin["college_id"], "campus_created", "campus", campus_id)
        return {"campus_id": campus_id, "college_id": admin["college_id"], "name": name.strip()}

    def register_student(
        self, *, email: str, password: str, college_id: str, campus_id: str,
        student_id: str, department: str, study_year: int,
    ) -> dict[str, str]:
        """Create a student account only within an approved matching tenant."""
        with self.connect() as db:
            college = db.execute(
                "SELECT official_domain,status FROM colleges WHERE college_id=?", (college_id,)
            ).fetchone()
            campus = db.execute(
                "SELECT 1 FROM campuses WHERE campus_id=? AND college_id=? AND active=1",
                (campus_id, college_id),
            ).fetchone()
            if not college or college["status"] != "approved" or not campus:
                raise HTTPException(403, "Registration requires an approved college and its active campus.")
            normalized = email.lower()
            if not normalized.endswith("@" + college["official_domain"]):
                raise HTTPException(422, "Student email must use the college's official domain.")
            user_id = uuid4().hex
            try:
                db.execute(
                    """INSERT INTO users(user_id,email,email_lookup,password_hash,role,college_id,campus_id,
                       student_id,department,study_year,status,created_at)
                       VALUES(?,?,?,?,'student',?,?,?,?,?,'pending',?)""",
                    (
                        user_id,
                        self.cipher.encrypt(normalized, context="users.email"),
                        self.cipher.lookup_digest(normalized, context="users.email"),
                        _password_hash(password),
                        college_id,
                        campus_id,
                        self.cipher.encrypt(student_id.strip(), context="users.student_id"),
                        self.cipher.encrypt(department.strip(), context="users.department"),
                        study_year,
                        utc_now(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "Email or student ID is already registered.") from exc
            self._audit(db, user_id, college_id, "student_registered", "user", user_id)
        return {"user_id": user_id, "status": "pending"}

    def register_standalone_student(
        self, *, name: str, email: str, password: str,
    ) -> dict[str, str]:
        """Create an active student account without changing college enrollment."""
        normalized_email = email.strip().casefold()
        user_id = uuid4().hex
        with self.connect() as db:
            try:
                db.execute(
                    """INSERT INTO users(
                           user_id,email,email_lookup,password_hash,role,name,status,created_at
                       ) VALUES(?,?,?,?, 'student', ?, 'active', ?)""",
                    (
                        user_id,
                        self.cipher.encrypt(normalized_email, context="users.email"),
                        self.cipher.lookup_digest(normalized_email, context="users.email"),
                        _password_hash(password),
                        self.cipher.encrypt(name.strip(), context="users.name"),
                        utc_now(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "An account with this email is already registered.") from exc
            self._audit(db, user_id, None, "student_account_registered", "user", user_id)
        return {"user_id": user_id, "status": "active"}

    def create_student_report(
        self, student_user_id: str, description: str, summary: str,
        guidance: dict[str, Any],
    ) -> dict[str, Any]:
        """Persist a student's report and schedule its review ten days later."""
        created_at = datetime.now(timezone.utc)
        due_at = created_at + timedelta(days=10)
        report_id = uuid4().hex
        with self.connect() as db:
            db.execute(
                """INSERT INTO student_reports(
                       report_id,student_user_id,description,summary,guidance_json,
                       follow_up_due_at,follow_up_status,created_at
                   ) VALUES(?,?,?,?,?,?, 'pending', ?)""",
                (
                    report_id,
                    student_user_id,
                    self.cipher.encrypt(description, context="student_reports.description"),
                    self.cipher.encrypt(summary, context="student_reports.summary"),
                    self.cipher.encrypt(
                        json.dumps(guidance, ensure_ascii=True),
                        context="student_reports.guidance",
                    ),
                    due_at.isoformat(),
                    created_at.isoformat(),
                ),
            )
            self._audit(
                db, student_user_id, None, "student_behaviour_report_created",
                "student_report", report_id,
            )
        return self.student_report_for_user(report_id, student_user_id)

    def student_reports_for_user(self, student_user_id: str) -> list[dict[str, Any]]:
        """Return only the authenticated student's reports and review status."""
        with self.connect() as db:
            rows = db.execute(
                """SELECT reports.*,
                          reviews.response AS review_response,
                          reviews.created_at AS review_created_at
                   FROM student_reports AS reports
                   LEFT JOIN student_follow_ups AS reviews
                       ON reviews.report_id=reports.report_id
                   WHERE reports.student_user_id=?
                   ORDER BY reports.created_at DESC""",
                (student_user_id,),
            ).fetchall()
        now = datetime.now(timezone.utc)
        return [
            self._student_report_dict(row, now)
            for row in rows
        ]

    def student_report_for_user(
        self, report_id: str, student_user_id: str,
    ) -> dict[str, Any]:
        """Return one report only when it belongs to the requesting student."""
        with self.connect() as db:
            row = db.execute(
                """SELECT reports.*,
                          reviews.response AS review_response,
                          reviews.created_at AS review_created_at
                   FROM student_reports AS reports
                   LEFT JOIN student_follow_ups AS reviews
                       ON reviews.report_id=reports.report_id
                   WHERE reports.report_id=? AND reports.student_user_id=?""",
                (report_id, student_user_id),
            ).fetchone()
        if not row:
            raise HTTPException(404, "Student report not found.")
        return self._student_report_dict(row, datetime.now(timezone.utc))

    def complete_student_follow_up(
        self, report_id: str, student_user_id: str, response: str,
    ) -> dict[str, Any]:
        """Save a follow-up response without inferring recovery or resolution."""
        completed_at = datetime.now(timezone.utc)
        with self.connect() as db:
            row = db.execute(
                """SELECT follow_up_status,follow_up_due_at FROM student_reports
                   WHERE report_id=? AND student_user_id=?""",
                (report_id, student_user_id),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Student report not found.")
            if row["follow_up_status"] != "pending":
                raise HTTPException(409, "This report's follow-up is already completed.")
            due_at = datetime.fromisoformat(row["follow_up_due_at"])
            if due_at.tzinfo is None:
                due_at = due_at.replace(tzinfo=timezone.utc)
            if due_at > completed_at:
                raise HTTPException(409, "This report's follow-up is not due yet.")
            follow_up_id = uuid4().hex
            updated = db.execute(
                """UPDATE student_reports
                   SET follow_up_completed_at=?,follow_up_status='completed'
                   WHERE report_id=? AND student_user_id=? AND follow_up_status='pending'""",
                (
                    completed_at.isoformat(),
                    report_id,
                    student_user_id,
                ),
            )
            if updated.rowcount != 1:
                raise HTTPException(409, "This report's follow-up is already completed.")
            try:
                db.execute(
                    """INSERT INTO student_follow_ups(
                           follow_up_id,report_id,response,created_at
                       ) VALUES(?,?,?,?)""",
                    (
                        follow_up_id,
                        report_id,
                        self.cipher.encrypt(
                            response.strip(), context="student_follow_ups.response",
                        ),
                        completed_at.isoformat(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(
                    409, "This report's follow-up is already completed."
                ) from exc
            self._audit(
                db, student_user_id, None, "student_follow_up_completed",
                "student_follow_up", follow_up_id,
            )
        return self.student_report_for_user(report_id, student_user_id)

    def _student_report_dict(
        self, row: sqlite3.Row, now: datetime,
    ) -> dict[str, Any]:
        """Decrypt a report for its owner and calculate its reminder state."""
        due_at = datetime.fromisoformat(row["follow_up_due_at"])
        review_response = row["review_response"]
        follow_up_review = None
        if review_response is not None:
            follow_up_review = {
                "response": self.cipher.decrypt(
                    review_response, context="student_follow_ups.response",
                ),
                "created_at": row["review_created_at"],
            }
        return {
            "report_id": row["report_id"],
            "description": self.cipher.decrypt(
                row["description"], context="student_reports.description",
            ),
            "summary": self.cipher.decrypt(
                row["summary"], context="student_reports.summary",
            ),
            "guidance": json.loads(self.cipher.decrypt(
                row["guidance_json"], context="student_reports.guidance",
            )),
            "created_at": row["created_at"],
            "follow_up_due_at": row["follow_up_due_at"],
            "follow_up_status": row["follow_up_status"],
            "follow_up_review": follow_up_review,
            "follow_up_completed_at": row["follow_up_completed_at"],
            "review_due": (
                row["follow_up_status"] == "pending"
                and due_at <= now
            ),
        }

    def issue_student_email_otp(self, student_user_id: str) -> dict[str, str]:
        """Create a short-lived one-time code for a pending student account."""
        code = f"{secrets.randbelow(1_000_000):06d}"
        issued_at = datetime.now(timezone.utc)
        issued_at_text = issued_at.isoformat()
        expires_at = (issued_at + timedelta(minutes=10)).isoformat()
        with self.connect() as db:
            student = db.execute(
                "SELECT email,college_id,status,role FROM users WHERE user_id=?",
                (student_user_id,),
            ).fetchone()
            if not student or student["role"] != "student" or student["status"] != "pending":
                raise HTTPException(404, "Pending student registration not found.")
            db.execute(
                """UPDATE users SET email_otp_hash=?,email_otp_expires_at=?,
                   email_otp_attempts=0,email_otp_status='queued',
                   email_otp_resend_count=0,email_otp_window_started_at=?,
                   email_otp_last_sent_at=?
                   WHERE user_id=?""",
                (
                    _password_hash(code), expires_at, issued_at_text,
                    issued_at_text, student_user_id,
                ),
            )
            self._audit(
                db, student_user_id, student["college_id"], "student_email_otp_queued",
                "user", student_user_id,
            )
            email = self.cipher.decrypt(student["email"], context="users.email")
            return {
                "user_id": student_user_id, "email": email or "", "code": code,
                "issued_at": issued_at_text,
            }

    def resend_student_email_otp(self, email: str) -> dict[str, str] | None:
        """Resend an OTP under per-account cooldown and hourly limits."""
        now = datetime.now(timezone.utc)
        now_text = now.isoformat()
        cooldown = _bounded_int_setting(
            "CAMPUSCARE_OTP_RESEND_COOLDOWN_SECONDS", 60, 10, 3600
        )
        max_resends = _bounded_int_setting(
            "CAMPUSCARE_OTP_MAX_RESENDS_PER_HOUR", 3, 1, 10
        )
        email_lookup = self.cipher.lookup_digest(email, context="users.email")
        with self.connect() as db:
            student = db.execute(
                """SELECT user_id,email,college_id,status,email_verified,
                   email_otp_resend_count,email_otp_window_started_at,
                   email_otp_last_sent_at FROM users
                   WHERE email_lookup=? AND role='student'""",
                (email_lookup,),
            ).fetchone()
            if not student or student["status"] != "pending" or student["email_verified"]:
                return None

            window_started = student["email_otp_window_started_at"]
            resend_count = student["email_otp_resend_count"]
            if not window_started or datetime.fromisoformat(window_started) <= now - timedelta(hours=1):
                window_started = now_text
                resend_count = 0
            last_sent = student["email_otp_last_sent_at"]
            throttle_reason = None
            if last_sent and datetime.fromisoformat(last_sent) > now - timedelta(seconds=cooldown):
                throttle_reason = "cooldown"
            elif resend_count >= max_resends:
                throttle_reason = "hourly_limit"
            if throttle_reason:
                self._audit(
                    db, student["user_id"], student["college_id"],
                    "student_email_otp_resend_throttled", "user", student["user_id"],
                    {"reason": throttle_reason},
                )
                return None

            code = f"{secrets.randbelow(1_000_000):06d}"
            expires_at = (now + timedelta(minutes=10)).isoformat()
            db.execute(
                """UPDATE users SET email_otp_hash=?,email_otp_expires_at=?,
                   email_otp_attempts=0,email_otp_status='queued',
                   email_otp_resend_count=?,email_otp_window_started_at=?,
                   email_otp_last_sent_at=? WHERE user_id=?""",
                (
                    _password_hash(code), expires_at, resend_count + 1,
                    window_started, now_text, student["user_id"],
                ),
            )
            self._audit(
                db, student["user_id"], student["college_id"],
                "student_email_otp_resent", "user", student["user_id"],
                {"resend_count": resend_count + 1},
            )
            return {
                "user_id": student["user_id"],
                "email": self.cipher.decrypt(student["email"], context="users.email") or "",
                "code": code,
                "issued_at": now_text,
            }

    def mark_student_email_otp_delivery(
        self, student_user_id: str, *, accepted: bool, issued_at: str,
        error_code: str | None = None,
    ) -> None:
        """Track SMTP acceptance or invalidate an OTP after delivery failure."""
        with self.connect() as db:
            student = db.execute(
                "SELECT college_id FROM users WHERE user_id=? AND role='student'",
                (student_user_id,),
            ).fetchone()
            if not student:
                raise RuntimeError("Student record disappeared during OTP delivery.")
            if accepted:
                db.execute(
                    """UPDATE users SET email_otp_status='smtp_accepted'
                       WHERE user_id=? AND email_otp_last_sent_at=?""",
                    (student_user_id, issued_at),
                )
                action = "student_email_otp_smtp_accepted"
            else:
                db.execute(
                    """UPDATE users SET email_otp_status='failed',email_otp_hash=NULL,
                       email_otp_expires_at=NULL WHERE user_id=? AND email_otp_last_sent_at=?""",
                    (student_user_id, issued_at),
                )
                action = "student_email_otp_smtp_failed"
            if db.execute(
                "SELECT changes() AS changed"
            ).fetchone()["changed"] == 0:
                return
            self._audit(
                db, None, student["college_id"], action, "user", student_user_id,
                {"error_code": (error_code or "")[:80]} if error_code else None,
            )

    def student_email_otp_is_current(self, student_user_id: str, issued_at: str) -> bool:
        """Check that a queued delivery still matches the active pending-account OTP."""
        with self.connect() as db:
            row = db.execute(
                """SELECT 1 FROM users WHERE user_id=? AND role='student'
                   AND status='pending' AND email_verified=0
                   AND email_otp_hash IS NOT NULL
                   AND email_otp_last_sent_at=? AND email_otp_expires_at>?""",
                (student_user_id, issued_at, utc_now()),
            ).fetchone()
            return row is not None

    def verify_student_email_otp(self, email: str, code: str) -> dict[str, Any]:
        """Verify a pending student's one-time email code with bounded guesses."""
        email_lookup = self.cipher.lookup_digest(email, context="users.email")
        error_message = None
        student_user_id = ""
        with self.connect() as db:
            student = db.execute(
                """SELECT user_id,college_id,email_otp_hash,email_otp_expires_at,
                   email_otp_attempts,status FROM users
                   WHERE email_lookup=? AND role='student'""",
                (email_lookup,),
            ).fetchone()
            if not student or student["status"] != "pending":
                raise HTTPException(400, "Invalid or expired email verification code.")
            student_user_id = student["user_id"]
            if not student["email_otp_hash"] or not student["email_otp_expires_at"]:
                error_message = "Invalid or expired email verification code."
            elif student["email_otp_expires_at"] <= utc_now():
                db.execute(
                    """UPDATE users SET email_otp_hash=NULL,email_otp_expires_at=NULL,
                       email_otp_status='expired' WHERE user_id=?""",
                    (student_user_id,),
                )
                error_message = "Invalid or expired email verification code."
            elif student["email_otp_attempts"] >= 5:
                error_message = "Invalid or expired email verification code."
            elif not _verify_password(code, student["email_otp_hash"]):
                attempts = student["email_otp_attempts"] + 1
                db.execute(
                    """UPDATE users SET email_otp_attempts=?,
                       email_otp_hash=CASE WHEN ?>=5 THEN NULL ELSE email_otp_hash END,
                       email_otp_status=CASE WHEN ?>=5 THEN 'blocked' ELSE email_otp_status END
                       WHERE user_id=?""",
                    (attempts, attempts, attempts, student_user_id),
                )
                error_message = "Invalid or expired email verification code."
            else:
                verified_at = utc_now()
                db.execute(
                    """UPDATE users SET email_verified=1,email_verified_at=?,
                       email_otp_hash=NULL,email_otp_expires_at=NULL,
                       email_otp_status='verified' WHERE user_id=?""",
                    (verified_at, student_user_id),
                )
                self._audit(
                    db, student_user_id, student["college_id"],
                    "student_email_verified", "user", student_user_id,
                )
        if error_message:
            raise HTTPException(400, error_message)
        return {"user_id": student_user_id, "email_verified": True}

    def pending_students(self, admin: dict[str, Any]) -> list[dict[str, Any]]:
        """List unverified student registrations belonging to the caller's college."""
        with self.connect() as db:
            students = [
                dict(row) for row in db.execute(
                    """SELECT user_id,email,campus_id,student_id,department,study_year,created_at,
                       email_verified,email_otp_status
                       FROM users WHERE college_id=? AND role='student' AND status='pending'
                       ORDER BY created_at""",
                    (admin["college_id"],),
                ).fetchall()
            ]
            for student in students:
                self._decrypt_row_field(student, "email", "users.email")
                self._decrypt_row_field(student, "student_id", "users.student_id")
                self._decrypt_row_field(student, "department", "users.department")
            return students

    @staticmethod
    def _require_verified_responder(db: sqlite3.Connection, user: dict[str, Any]) -> None:
        """Require a verified, active responder profile before staff incident access."""
        row = db.execute(
            """SELECT 1 FROM responders WHERE user_id=? AND college_id=? AND campus_id=?
               AND verified=1 AND active=1""",
            (user["user_id"], user["college_id"], user["campus_id"]),
        ).fetchone()
        if not row:
            raise HTTPException(403, "Verified responder authorization is required.")

    def verify_student(
        self,
        admin: dict[str, Any],
        student_user_id: str,
        verified: bool,
        *,
        manual_verification_reason: str | None = None,
    ) -> dict[str, Any]:
        """Activate or disable a student only after college-admin verification."""
        with self.connect() as db:
            student = db.execute(
                """SELECT college_id,status,email_verified,email_otp_status FROM users
                   WHERE user_id=? AND role='student'""",
                (student_user_id,),
            ).fetchone()
            if not student or student["college_id"] != admin["college_id"]:
                raise HTTPException(404, "Student registration not found in your college.")
            if student["status"] != "pending":
                raise HTTPException(409, "Student registration has already been reviewed.")
            if (
                verified and not student["email_verified"]
                and student["email_otp_status"] in {"queued", "smtp_accepted"}
            ):
                raise HTTPException(409, "Student must verify the college email before approval.")
            fallback_required = (
                verified
                and not student["email_verified"]
                and student["email_otp_status"] in {"failed", "expired", "blocked"}
            )
            allowed_manual_reasons = {
                "official_records_checked",
                "in_person_identity_checked",
                "institutional_contact_confirmed",
            }
            if fallback_required and manual_verification_reason not in allowed_manual_reasons:
                raise HTTPException(
                    422,
                    "Select the official verification method used before approving this student.",
                )
            if manual_verification_reason and not fallback_required:
                raise HTTPException(
                    422,
                    "A manual verification method is only valid for an OTP fallback.",
                )
            status = "active" if verified else "disabled"
            db.execute(
                """UPDATE users SET status=?,email_verified=CASE WHEN ?=1 THEN 1 ELSE email_verified END,
                   email_verified_at=CASE WHEN ?=1 AND email_verified_at IS NULL THEN ? ELSE email_verified_at END
                   WHERE user_id=?""",
                (status, int(verified), int(verified), utc_now(), student_user_id),
            )
            self._audit(db, admin["user_id"], admin["college_id"], "student_" + status, "user", student_user_id)
            if verified and not student["email_verified"]:
                self._audit(
                    db, admin["user_id"], admin["college_id"],
                    "student_email_manually_verified", "user", student_user_id,
                    {
                        "fallback": student["email_otp_status"],
                        "verification_method": manual_verification_reason,
                    },
                )
        return {"user_id": student_user_id, "status": status}

    def add_responder(
        self, admin: dict[str, Any], *, email: str, password: str, campus_id: str,
        role: str, phone: str, availability: str, available: bool,
    ) -> dict[str, Any]:
        """Register an unverified responder under the college-admin tenant."""
        if role not in ROLES - {"platform_admin", "college_admin", "student"}:
            raise HTTPException(422, "Unsupported responder role.")
        with self.connect() as db:
            college = db.execute(
                "SELECT official_domain FROM colleges WHERE college_id=?",
                (admin["college_id"],),
            ).fetchone()
            if not college or not email.lower().endswith("@" + college["official_domain"]):
                raise HTTPException(422, "Responder email must use the college's official domain.")
            campus = db.execute(
                "SELECT 1 FROM campuses WHERE campus_id=? AND college_id=? AND active=1",
                (campus_id, admin["college_id"]),
            ).fetchone()
            if not campus:
                raise HTTPException(404, "Campus not found in your college.")
            responder_id, user_id = uuid4().hex, uuid4().hex
            try:
                db.execute(
                    """INSERT INTO users(user_id,email,email_lookup,password_hash,role,college_id,campus_id,status,created_at)
                       VALUES(?,?,?,?,?,?,?,'pending',?)""",
                    (
                        user_id,
                        self.cipher.encrypt(email.lower(), context="users.email"),
                        self.cipher.lookup_digest(email, context="users.email"),
                        _password_hash(password),
                        role,
                        admin["college_id"],
                        campus_id,
                        utc_now(),
                    ),
                )
                db.execute(
                    """INSERT INTO responders(responder_id,user_id,college_id,campus_id,role,phone,
                       availability,available,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        responder_id,
                        user_id,
                        admin["college_id"],
                        campus_id,
                        role,
                        self.cipher.encrypt(phone.strip(), context="responders.phone"),
                        availability.strip(),
                        int(available),
                        utc_now(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "Responder email is already registered.") from exc
            self._audit(db, admin["user_id"], admin["college_id"], "responder_registered", "responder", responder_id)
        return {"responder_id": responder_id, "status": "unverified"}

    def verify_responder(self, admin: dict[str, Any], responder_id: str, verified: bool) -> dict[str, Any]:
        """Set a responder's verification status with a college audit record."""
        with self.connect() as db:
            row = db.execute(
                "SELECT college_id FROM responders WHERE responder_id=?", (responder_id,)
            ).fetchone()
            if not row or row["college_id"] != admin["college_id"]:
                raise HTTPException(404, "Responder not found in your college.")
            db.execute(
                "UPDATE responders SET verified=?,verified_at=?,verified_by=? WHERE responder_id=?",
                (int(verified), utc_now() if verified else None, admin["user_id"] if verified else None, responder_id),
            )
            db.execute(
                """UPDATE users SET status=? WHERE user_id=(
                   SELECT user_id FROM responders WHERE responder_id=?)""",
                ("active" if verified else "disabled", responder_id),
            )
            self._audit(db, admin["user_id"], admin["college_id"], "responder_verification_changed", "responder", responder_id, {"verified": verified})
        return {"responder_id": responder_id, "verified": verified}

    def login(
        self, email: str, password: str, *, allowed_roles: set[str] | None = None,
    ) -> dict[str, Any]:
        """Verify credentials and create an opaque, expiring bearer session."""
        with self.connect() as db:
            email_lookup = self.cipher.lookup_digest(email, context="users.email")
            user = db.execute(            "SELECT * FROM users WHERE email_lookup=?", (email_lookup,)).fetchone()
            if (
                not user
                or user["status"] != "active"
                or (allowed_roles is not None and user["role"] not in allowed_roles)
                or not _verify_password(password, user["password_hash"])
            ):
                raise HTTPException(401, "Invalid email or password.")
            if user["role"] == "student" and user["college_id"]:
                college = db.execute(
                    "SELECT status FROM colleges WHERE college_id=?", (user["college_id"],)
                ).fetchone()
                if not college or college["status"] != "approved":
                    raise HTTPException(403, "College is not currently approved.")
            token = secrets.token_urlsafe(32)
            expires = datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)
            digest = hashlib.sha256(token.encode("ascii")).hexdigest()
            db.execute(
                "INSERT INTO sessions(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                (digest, user["user_id"], expires.isoformat(), utc_now()),
            )
            self._audit(db, user["user_id"], user["college_id"], "login", "session", None)
            return {"access_token": token, "token_type": "bearer", "expires_at": expires.isoformat(), "user": self._user_dict(user)}

    def authenticate(self, token: str) -> dict[str, Any]:
        """Resolve a bearer token against an unexpired session and active account."""
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        with self.connect() as db:
            row = db.execute(
                """SELECT u.* FROM sessions s JOIN users u ON u.user_id=s.user_id
                   WHERE s.token_hash=? AND s.expires_at>? AND u.status='active'""",
                (digest, utc_now()),
            ).fetchone()
            if not row:
                raise HTTPException(401, "A valid bearer token is required.")
            return self._user_dict(row)

    def change_forced_password(
        self, user_id: str, new_password: str,
    ) -> dict[str, str]:
        """Replace a temporary password and invalidate all sessions."""
        with self.connect() as db:
            user = db.execute(
                """SELECT college_id,status,must_change_password
                   FROM users WHERE user_id=?""",
                (user_id,),
            ).fetchone()
            if not user or user["status"] != "active":
                raise HTTPException(401, "A valid active account is required.")
            if not user["must_change_password"]:
                raise HTTPException(409, "This account does not require a temporary password change.")
            db.execute(
                """UPDATE users SET password_hash=?,must_change_password=0
                   WHERE user_id=? AND status='active' AND must_change_password=1""",
                (_password_hash(new_password), user_id),
            )
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            self._audit(
                db, user_id, user["college_id"],
                "temporary_password_changed", "user", user_id,
            )
        return {"status": "password_changed"}

    def create_incident(
        self, reporter: dict[str, Any], *, campus_id: str, subject: str,
        category: str, severity: str, location: str,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Persist a concern and select only verified active campus responders."""
        if reporter["role"] != "student":
            raise HTTPException(403, "Only students can submit wellness concerns.")
        with self.connect() as db:
            campus = db.execute(
                "SELECT college_id FROM campuses WHERE campus_id=? AND active=1",
                (campus_id,),
            ).fetchone()
            if not campus or campus["college_id"] != reporter["college_id"]:
                raise HTTPException(422, "Incident campus must belong to your college.")
            incident_id = f"inc_{uuid4().hex[:16]}"
            urgent = severity in {"high", "immediate"}
            escalation_seconds = _bounded_int_setting(
                "SMTP_BACKUP_ESCALATION_SECONDS", 900, 60, 86400
            )
            escalation_at = (
                (datetime.now(timezone.utc) + timedelta(seconds=escalation_seconds)).isoformat()
                if urgent else None
            )
            db.execute(
                """INSERT INTO incidents(incident_id,college_id,campus_id,reporter_id,subject,
                   category,severity,location,notification_status,created_at,backup_escalation_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    incident_id, reporter["college_id"], campus_id, reporter["user_id"],
                    subject, category, severity,
                    self.cipher.encrypt(location.strip(), context="incidents.location"),
                    "queued" if urgent else "not_required", utc_now(), escalation_at,
                ),
            )
            self._audit(db, reporter["user_id"], reporter["college_id"], "incident_created", "incident", incident_id, {"severity": severity, "campus_id": campus_id})
            responders: list[dict[str, Any]] = []
            if urgent:
                responders = [
                    dict(row) for row in db.execute(
                        """SELECT r.responder_id,r.role,r.phone,r.availability,u.email
                           FROM responders r JOIN users u ON u.user_id=r.user_id
                           WHERE r.college_id=? AND r.campus_id=? AND r.verified=1
                             AND r.active=1 AND r.available=1 AND u.status='active'
                             AND r.role!='backup_responder'
                           ORDER BY CASE r.role WHEN 'medical_officer' THEN 0
                             WHEN 'security' THEN 1 WHEN 'warden' THEN 2 ELSE 3 END""",
                        (reporter["college_id"], campus_id),
                    ).fetchall()
                ]
                for responder in responders:
                    self._decrypt_row_field(responder, "phone", "responders.phone")
                    self._decrypt_row_field(responder, "email", "users.email")
                for responder in responders:
                    notification_id = uuid4().hex
                    db.execute(
                        """INSERT INTO notifications(notification_id,incident_id,responder_id,status,queued_at)
                           VALUES(?,?,?,'queued',?)""",
                        (notification_id, incident_id, responder["responder_id"], utc_now()),
                    )
                if not responders:
                    db.execute(
                        "UPDATE incidents SET notification_status='no_verified_responders' WHERE incident_id=?",
                        (incident_id,),
                    )
            incident = dict(db.execute(
                "SELECT * FROM incidents WHERE incident_id=?", (incident_id,)
            ).fetchone())
            self._decrypt_row_field(incident, "location", "incidents.location")
            return incident, responders

    def incident_for_user(self, incident_id: str, user: dict[str, Any]) -> dict[str, Any]:
        """Return a tenant-scoped incident summary with role-based confidentiality."""
        with self.connect() as db:
            incident = db.execute(
                "SELECT * FROM incidents WHERE incident_id=?", (incident_id,)
            ).fetchone()
            if not incident:
                raise HTTPException(404, "Incident not found.")
            if user["role"] == "platform_admin":
                raise HTTPException(403, "Platform administration does not grant access to confidential incident records.")
            if user["role"] == "student":
                if incident["reporter_id"] != user["user_id"]:
                    raise HTTPException(404, "Incident not found.")
            else:
                if incident["college_id"] != user["college_id"]:
                    raise HTTPException(404, "Incident not found.")
                if user["role"] != "college_admin" and incident["campus_id"] != user["campus_id"]:
                    raise HTTPException(404, "Incident not found.")
                if user["role"] != "college_admin":
                    self._require_verified_responder(db, user)
            result = dict(incident)
            self._decrypt_row_field(result, "location", "incidents.location")
            self._decrypt_row_field(result, "follow_up", "incidents.follow_up")
            self._decrypt_row_field(result, "closure_details", "incidents.closure_details")
            return result

    def update_incident(
        self, incident_id: str, user: dict[str, Any], update_type: str, note: str,
        responder_id: str | None = None,
    ) -> dict[str, Any]:
        """Record a human response action from a scoped staff/responder account."""
        if user["role"] in {"student", "platform_admin"}:
            raise HTTPException(403, "This account cannot update campus incident response.")
        with self.connect() as db:
            row = db.execute("SELECT * FROM incidents WHERE incident_id=?", (incident_id,)).fetchone()
            if not row or row["college_id"] != user["college_id"]:
                raise HTTPException(404, "Incident not found.")
            if row["closed_at"]:
                raise HTTPException(409, "Closed incidents cannot be updated.")
            if user["role"] != "college_admin" and row["campus_id"] != user["campus_id"]:
                raise HTTPException(404, "Incident not found.")
            if user["role"] != "college_admin":
                self._require_verified_responder(db, user)
            stamp = utc_now()
            fields = {
                "acknowledged": ("human_acknowledged_at", stamp),
                "assigned": ("assigned_responder_id", responder_id or self._responder_id_for_user(db, user["user_id"])),
                "reached_location": ("responder_reached_at", stamp),
                "medical_handover": ("medical_handover_at", stamp),
                "follow_up": ("follow_up", note.strip()),
                "closed": ("closed_at", stamp),
            }
            if update_type not in fields:
                raise HTTPException(422, "Unsupported incident update type.")
            if update_type == "closed" and not note.strip():
                raise HTTPException(422, "Closure details are required.")
            permitted_roles = {
                "assigned": {"college_admin", "emergency_coordinator"},
                "medical_handover": {"medical_officer"},
                "closed": {"college_admin", "emergency_coordinator", "medical_officer"},
            }
            if update_type in permitted_roles and user["role"] not in permitted_roles[update_type]:
                raise HTTPException(403, "This role cannot record that response milestone.")
            column, value = fields[update_type]
            if update_type == "follow_up":
                value = self.cipher.encrypt(note.strip(), context="incidents.follow_up")
            if update_type == "assigned":
                valid = db.execute(
                    """SELECT 1 FROM responders WHERE responder_id=? AND college_id=?
                       AND campus_id=? AND verified=1 AND active=1""",
                    (value, row["college_id"], row["campus_id"]),
                ).fetchone()
                if not valid:
                    raise HTTPException(422, "Assignment must target a verified active responder at the incident campus.")
            db.execute(f"UPDATE incidents SET {column}=? WHERE incident_id=?", (value, incident_id))
            if update_type == "closed":
                db.execute(
                    "UPDATE incidents SET closure_details=? WHERE incident_id=?",
                    (
                        self.cipher.encrypt(note.strip(), context="incidents.closure_details"),
                        incident_id,
                    ),
                )
            db.execute(
                """INSERT INTO incident_updates(update_id,incident_id,actor_id,update_type,note,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (
                    uuid4().hex,
                    incident_id,
                    user["user_id"],
                    update_type,
                    self.cipher.encrypt(note.strip(), context="incident_updates.note"),
                    stamp,
                ),
            )
            if update_type == "acknowledged":
                db.execute(
                    """UPDATE notifications SET status='human_acknowledged'
                       WHERE incident_id=? AND responder_id=? AND status='smtp_accepted'""",
                    (incident_id, self._responder_id_for_user(db, user["user_id"])),
                )
            self._audit(db, user["user_id"], row["college_id"], "incident_" + update_type, "incident", incident_id)
            updated = dict(db.execute("SELECT * FROM incidents WHERE incident_id=?", (incident_id,)).fetchone())
            self._decrypt_row_field(updated, "location", "incidents.location")
            self._decrypt_row_field(updated, "follow_up", "incidents.follow_up")
            self._decrypt_row_field(updated, "closure_details", "incidents.closure_details")
            return updated

    @staticmethod
    def _responder_id_for_user(db: sqlite3.Connection, user_id: str) -> str | None:
        """Find the responder profile belonging to a user, if any."""
        row = db.execute("SELECT responder_id FROM responders WHERE user_id=?", (user_id,)).fetchone()
        return row["responder_id"] if row else None

    def dashboard(self, user: dict[str, Any]) -> dict[str, Any]:
        """Return role-scoped counts and incident summaries."""
        with self.connect() as db:
            if user["role"] == "platform_admin":
                colleges = db.execute("SELECT status,COUNT(*) AS total FROM colleges GROUP BY status").fetchall()
                return {"role": user["role"], "colleges": {r["status"]: r["total"] for r in colleges}}
            if user["role"] == "student":
                incidents = db.execute(
                    """SELECT incident_id,category,severity,campus_id,notification_status,created_at
                       FROM incidents WHERE reporter_id=? ORDER BY created_at DESC LIMIT 20""",
                    (user["user_id"],),
                ).fetchall()
                return {
                    "role": "student", "college_id": user["college_id"],
                    "campus_id": user["campus_id"], "student_id": user["student_id"],
                    "department": user["department"], "study_year": user["study_year"],
                    "incidents": [dict(row) for row in incidents],
                }
            if user["role"] != "college_admin":
                self._require_verified_responder(db, user)
            if user["role"] == "college_admin":
                filter_sql, params = "college_id=?", (user["college_id"],)
            else:
                filter_sql, params = "college_id=? AND campus_id=?", (user["college_id"], user["campus_id"])
            rows = db.execute(
                f"""SELECT severity,notification_status,COUNT(*) AS total FROM incidents
                    WHERE {filter_sql} GROUP BY severity,notification_status""",
                params,
            ).fetchall()
            recent = db.execute(
                f"""SELECT incident_id,campus_id,category,severity,notification_status,created_at
                    FROM incidents WHERE {filter_sql} ORDER BY created_at DESC LIMIT 50""",
                params,
            ).fetchall()
            recent_incidents = [dict(row) for row in recent]
            return {
                "role": user["role"],
                "counts": [
                    {"severity": r["severity"], "notification_status": r["notification_status"], "total": r["total"]}
                    for r in rows
                ],
                "incidents": recent_incidents,
            }

    def notification_accepted(self, incident_id: str, responder_id: str) -> None:
        """Record SMTP acceptance explicitly; do not imply human acknowledgement."""
        with self.connect() as db:
            db.execute(
                """UPDATE notifications SET status='smtp_accepted',smtp_accepted_at=?,
                   next_attempt_at=NULL,last_outcome='smtp_accepted'
                   WHERE incident_id=? AND responder_id=?""",
                (utc_now(), incident_id, responder_id),
            )
            self._refresh_incident_notification_status(db, incident_id)
            incident = db.execute(
                "SELECT college_id FROM incidents WHERE incident_id=?", (incident_id,)
            ).fetchone()
            self._audit(db, None, incident["college_id"], "smtp_accepted", "notification", incident_id, {"responder_id": responder_id})

    def notification_failed(
        self, incident_id: str, responder_id: str, error_code: str,
        *, ambiguous: bool = False,
    ) -> None:
        """Record known or ambiguous SMTP outcomes and schedule bounded retries."""
        with self.connect() as db:
            row = db.execute(
                """SELECT attempt_count FROM notifications
                   WHERE incident_id=? AND responder_id=?""",
                (incident_id, responder_id),
            ).fetchone()
            if not row:
                return
            attempt_count = row["attempt_count"]
            max_attempts = _bounded_int_setting("SMTP_MAX_ATTEMPTS", 3, 1, 5)
            retrying = attempt_count < max_attempts
            next_attempt = None
            if retrying:
                base_delay = _bounded_int_setting("SMTP_RETRY_BASE_SECONDS", 30, 1, 3600)
                delay = min(base_delay * (2 ** max(0, attempt_count - 1)), 3600)
                next_attempt = (
                    datetime.now(timezone.utc) + timedelta(seconds=delay)
                ).isoformat()
            db.execute(
                """UPDATE notifications SET status=?,error_code=?,next_attempt_at=?,
                   ambiguous_attempts=ambiguous_attempts+?,last_outcome=?
                   WHERE incident_id=? AND responder_id=?""",
                (
                    "queued" if retrying else "failed", error_code[:80], next_attempt,
                    int(ambiguous), "ambiguous" if ambiguous else "known_failure",
                    incident_id, responder_id,
                ),
            )
            self._refresh_incident_notification_status(db, incident_id)
            incident = db.execute(
                "SELECT college_id FROM incidents WHERE incident_id=?",
                (incident_id,),
            ).fetchone()
            self._audit(
                db, None, incident["college_id"],
                "smtp_ambiguous_delivery" if ambiguous else "smtp_failed",
                "notification", incident_id,
                {"responder_id": responder_id, "error_code": error_code[:80]},
            )

    @staticmethod
    def _refresh_incident_notification_status(
        db: sqlite3.Connection, incident_id: str,
    ) -> None:
        """Summarize delivery state without conflating it with human response."""
        counts = db.execute(
            """SELECT
                 SUM(CASE WHEN status='queued' THEN 1 ELSE 0 END) AS queued,
                 SUM(CASE WHEN status IN ('smtp_accepted','human_acknowledged') THEN 1 ELSE 0 END) AS accepted,
                 COUNT(*) AS total
               FROM notifications WHERE incident_id=?""",
            (incident_id,),
        ).fetchone()
        if not counts["total"]:
            return
        if counts["queued"]:
            status = "queued"
        elif counts["accepted"]:
            status = "smtp_accepted"
        else:
            status = "smtp_failed"
        db.execute(
            "UPDATE incidents SET notification_status=? WHERE incident_id=?",
            (status, incident_id),
        )

    def claim_notification_attempt(self, incident_id: str, responder_id: str) -> bool:
        """Claim one queued notification so concurrent workers cannot duplicate sends."""
        now = datetime.now(timezone.utc)
        max_attempts = _bounded_int_setting("SMTP_MAX_ATTEMPTS", 3, 1, 5)
        lease_seconds = _bounded_int_setting("SMTP_ATTEMPT_LEASE_SECONDS", 60, 10, 300)
        lease_until = (now + timedelta(seconds=lease_seconds)).isoformat()
        with self.connect() as db:
            cursor = db.execute(
                """UPDATE notifications SET attempt_count=attempt_count+1,
                   last_attempt_at=?,next_attempt_at=?
                   WHERE incident_id=? AND responder_id=? AND status='queued'
                     AND attempt_count<? AND
                     (next_attempt_at IS NULL OR next_attempt_at<=?)
                     AND EXISTS (
                       SELECT 1 FROM responders r JOIN users u ON u.user_id=r.user_id
                       WHERE r.responder_id=notifications.responder_id
                         AND r.verified=1 AND r.active=1 AND r.available=1
                         AND u.status='active'
                     )""",
                (
                    now.isoformat(), lease_until, incident_id, responder_id,
                    max_attempts, now.isoformat(),
                ),
            )
            return cursor.rowcount == 1

    def due_notifications(self, limit: int = 50) -> list[dict[str, Any]]:
        """Load bounded due SMTP work for the local notification worker."""
        max_attempts = _bounded_int_setting("SMTP_MAX_ATTEMPTS", 3, 1, 5)
        with self.connect() as db:
            rows = db.execute(
                """SELECT n.incident_id,n.responder_id,i.college_id,i.campus_id,
                   i.severity,i.location,r.role,r.phone,u.email
                   FROM notifications n
                   JOIN incidents i ON i.incident_id=n.incident_id
                   JOIN responders r ON r.responder_id=n.responder_id
                   JOIN users u ON u.user_id=r.user_id
                   WHERE n.status='queued' AND n.attempt_count<?
                     AND (n.next_attempt_at IS NULL OR n.next_attempt_at<=?)
                     AND r.verified=1 AND r.active=1 AND r.available=1 AND u.status='active'
                   ORDER BY n.queued_at LIMIT ?""",
                (max_attempts, utc_now(), min(max(limit, 1), 100)),
            ).fetchall()
            work = [dict(row) for row in rows]
            for item in work:
                self._decrypt_row_field(item, "location", "incidents.location")
                self._decrypt_row_field(item, "phone", "responders.phone")
                self._decrypt_row_field(item, "email", "users.email")
            return work

    def auto_escalate_due_backups(self) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
        """Queue each due, unacknowledged incident to verified campus backups once."""
        now = utc_now()
        escalations: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        with self.connect() as db:
            incidents = db.execute(
                """SELECT * FROM incidents
                   WHERE severity IN ('high','immediate') AND closed_at IS NULL
                     AND human_acknowledged_at IS NULL
                     AND backup_escalation_at<=? AND backup_escalated_at IS NULL
                   ORDER BY backup_escalation_at LIMIT 50""",
                (now,),
            ).fetchall()
            for row in incidents:
                incident = dict(row)
                responders = [
                    dict(responder) for responder in db.execute(
                        """SELECT r.responder_id,r.role,r.phone,r.availability,u.email
                           FROM responders r JOIN users u ON u.user_id=r.user_id
                           WHERE r.college_id=? AND r.campus_id=?
                             AND r.role='backup_responder' AND r.verified=1 AND r.active=1
                             AND r.available=1 AND u.status='active'
                             AND NOT EXISTS (
                               SELECT 1 FROM notifications n
                               WHERE n.incident_id=? AND n.responder_id=r.responder_id
                             ) ORDER BY r.created_at""",
                        (row["college_id"], row["campus_id"], row["incident_id"]),
                    ).fetchall()
                ]
                for responder in responders:
                    db.execute(
                        """INSERT INTO notifications(notification_id,incident_id,responder_id,
                           status,queued_at) VALUES(?,?,?,'queued',?)""",
                        (uuid4().hex, row["incident_id"], responder["responder_id"], now),
                    )
                    self._decrypt_row_field(responder, "phone", "responders.phone")
                    self._decrypt_row_field(responder, "email", "users.email")
                db.execute(
                    "UPDATE incidents SET backup_escalated_at=? WHERE incident_id=?",
                    (now, row["incident_id"]),
                )
                if responders:
                    db.execute(
                        "UPDATE incidents SET notification_status='queued' WHERE incident_id=?",
                        (row["incident_id"],),
                    )
                self._audit(
                    db, None, row["college_id"], "backup_escalation_queued",
                    "incident", row["incident_id"], {"backup_count": len(responders)},
                )
                self._decrypt_row_field(incident, "location", "incidents.location")
                escalations.append((incident, responders))
        return escalations

    def notification_monitoring(self, admin: dict[str, Any]) -> dict[str, Any]:
        """Expose delivery attempt state and failures only to the tenant admin."""
        if admin["role"] != "college_admin":
            raise HTTPException(403, "College administrator access is required.")
        with self.connect() as db:
            counts = db.execute(
                """SELECT n.status,COUNT(*) AS total FROM notifications n
                   JOIN incidents i ON i.incident_id=n.incident_id
                   WHERE i.college_id=? GROUP BY n.status""",
                (admin["college_id"],),
            ).fetchall()
            failures = [
                dict(row) for row in db.execute(
                    """SELECT n.incident_id,n.responder_id,n.status,n.attempt_count,
                       n.last_attempt_at,n.next_attempt_at,n.error_code,
                       n.last_outcome,n.ambiguous_attempts
                       FROM notifications n JOIN incidents i ON i.incident_id=n.incident_id
                       WHERE i.college_id=? AND n.error_code IS NOT NULL
                       ORDER BY n.last_attempt_at DESC LIMIT 50""",
                    (admin["college_id"],),
                ).fetchall()
            ]
            return {
                "counts": {row["status"]: row["total"] for row in counts},
                "failures": failures,
                "max_attempts": _bounded_int_setting("SMTP_MAX_ATTEMPTS", 3, 1, 5),
            }

    def set_responder_availability(self, user: dict[str, Any], available: bool) -> dict[str, bool]:
        """Allow verified responders to publish their current availability."""
        with self.connect() as db:
            row = db.execute(
                "SELECT responder_id,verified FROM responders WHERE user_id=?",
                (user["user_id"],),
            ).fetchone()
            if not row or not row["verified"]:
                raise HTTPException(403, "Only verified responders can update availability.")
            db.execute(
                "UPDATE responders SET available=? WHERE responder_id=?",
                (int(available), row["responder_id"]),
            )
            self._audit(db, user["user_id"], user["college_id"], "responder_availability_changed", "responder", row["responder_id"], {"available": available})
        return {"available": available}

    def college_responders(self, admin: dict[str, Any]) -> list[dict[str, Any]]:
        """List responder profiles for a college admin's tenant."""
        with self.connect() as db:
            responders = [
                dict(row) for row in db.execute(
                    """SELECT r.responder_id,r.campus_id,r.role,u.email,r.phone,
                       r.availability,r.verified,r.available,r.active
                       FROM responders r JOIN users u ON u.user_id=r.user_id
                       WHERE r.college_id=? ORDER BY r.created_at DESC""",
                    (admin["college_id"],),
                ).fetchall()
            ]
            for responder in responders:
                self._decrypt_row_field(responder, "email", "users.email")
                self._decrypt_row_field(responder, "phone", "responders.phone")
            return responders

    def queue_backup_escalation(
        self, incident_id: str, user: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Queue available verified backup responders for an authorized incident."""
        if user["role"] in {"student", "platform_admin"}:
            raise HTTPException(403, "This account cannot initiate campus escalation.")
        with self.connect() as db:
            incident = db.execute(
                "SELECT * FROM incidents WHERE incident_id=?", (incident_id,)
            ).fetchone()
            if not incident or incident["college_id"] != user["college_id"]:
                raise HTTPException(404, "Incident not found.")
            if incident["closed_at"]:
                raise HTTPException(409, "Closed incidents cannot be escalated.")
            if user["role"] != "college_admin" and incident["campus_id"] != user["campus_id"]:
                raise HTTPException(404, "Incident not found.")
            if user["role"] != "college_admin":
                self._require_verified_responder(db, user)
            responders = [
                dict(row) for row in db.execute(
                    """SELECT r.responder_id,r.role,r.phone,r.availability,u.email
                       FROM responders r JOIN users u ON u.user_id=r.user_id
                       WHERE r.college_id=? AND r.campus_id=? AND r.role='backup_responder'
                         AND r.verified=1 AND r.active=1 AND r.available=1 AND u.status='active'
                         AND NOT EXISTS (
                           SELECT 1 FROM notifications n
                           WHERE n.incident_id=? AND n.responder_id=r.responder_id
                         )
                       ORDER BY r.created_at""",
                    (incident["college_id"], incident["campus_id"], incident_id),
                ).fetchall()
            ]
            for responder in responders:
                self._decrypt_row_field(responder, "phone", "responders.phone")
                self._decrypt_row_field(responder, "email", "users.email")
            for responder in responders:
                db.execute(
                    """INSERT OR IGNORE INTO notifications(notification_id,incident_id,responder_id,status,queued_at)
                       VALUES(?,?,?,'queued',?)""",
                    (uuid4().hex, incident_id, responder["responder_id"], utc_now()),
                )
            if responders:
                db.execute(
                    "UPDATE incidents SET notification_status='queued' WHERE incident_id=?",
                    (incident_id,),
                )
            self._audit(db, user["user_id"], incident["college_id"], "backup_escalation_queued", "incident", incident_id, {"backup_count": len(responders)})
            return dict(incident), responders

    def public_colleges(self) -> list[dict[str, Any]]:
        """List approved colleges and public IDs for student registration."""
        with self.connect() as db:
            colleges = [
                dict(row) for row in db.execute(
                    """SELECT college_id,name,state FROM colleges
                       WHERE status='approved' ORDER BY name"""
                ).fetchall()
            ]
            return colleges

    def college_profile(self, college_id: str) -> dict[str, Any]:
        """Return operational profile data for a college administrator."""
        with self.connect() as db:
            row = db.execute(
                "SELECT college_id,name,official_domain,state,status FROM colleges WHERE college_id=?",
                (college_id,),
            ).fetchone()
            if not row or row["status"] != "approved":
                raise HTTPException(404, "Approved college not found.")
            return dict(row)

    def record_sop_run(self, run_id: str, user: dict[str, Any]) -> None:
        """Bind a newly-created SOP run to its authenticated tenant and actor."""
        if user["role"] != "college_admin":
            raise HTTPException(403, "College administrator access is required.")
        with self.connect() as db:
            db.execute(
                """INSERT INTO sop_runs(run_id,college_id,created_by,created_at)
                   VALUES(?,?,?,?)""",
                (run_id, user["college_id"], user["user_id"], utc_now()),
            )
            self._audit(db, user["user_id"], user["college_id"], "sop_run_created", "sop_run", run_id)

    def authorize_sop_run(self, run_id: str, user: dict[str, Any]) -> None:
        """Require a staff role and tenant ownership before exposing a run."""
        if user["role"] == "platform_admin":
            return
        if user["role"] != "college_admin":
            raise HTTPException(403, "Only college administrators can access SOP runs.")
        with self.connect() as db:
            row = db.execute(
                "SELECT college_id FROM sop_runs WHERE run_id=?", (run_id,)
            ).fetchone()
            if not row or row["college_id"] != user["college_id"]:
                raise HTTPException(404, "SOP run not found.")

    def sop_run_ids_for_college(self, college_id: str) -> set[str]:
        """List only SOP run IDs owned by one college."""
        with self.connect() as db:
            return {
                row["run_id"] for row in db.execute(
                    "SELECT run_id FROM sop_runs WHERE college_id=?",
                    (college_id,),
                ).fetchall()
            }

    def audit_sop_review(
        self, user: dict[str, Any], run_id: str, decision: str,
    ) -> None:
        """Record an authorized human SOP review without duplicating review notes."""
        self._audit_action(
            user["user_id"], user["college_id"], "sop_review_" + decision,
            "sop_run", run_id,
        )

    def public_campuses(self, college_id: str) -> list[dict[str, Any]]:
        """List active campuses belonging to one approved college."""
        with self.connect() as db:
            college = db.execute(
                "SELECT status FROM colleges WHERE college_id=?", (college_id,)
            ).fetchone()
            if not college or college["status"] != "approved":
                raise HTTPException(404, "Approved college not found.")
            campuses = [
                dict(row) for row in db.execute(
                    """SELECT campus_id,name,city FROM campuses
                       WHERE college_id=? AND active=1 ORDER BY name""",
                    (college_id,),
                ).fetchall()
            ]
            return campuses

    def verified_contacts(self, user: dict[str, Any], campus_id: str) -> list[dict[str, Any]]:
        """Expose only college-scoped, active and verified responder contacts to students."""
        if user["role"] != "student":
            raise HTTPException(403, "Student authentication is required.")
        with self.connect() as db:
            campus = db.execute(
                "SELECT 1 FROM campuses WHERE campus_id=? AND college_id=? AND active=1",
                (campus_id, user["college_id"]),
            ).fetchone()
            if not campus:
                raise HTTPException(404, "Campus not found in your college.")
            contacts = [
                dict(row) for row in db.execute(
                    """SELECT r.role,u.email,r.phone,r.availability,r.available
                       FROM responders r JOIN users u ON u.user_id=r.user_id
                       WHERE r.college_id=? AND r.campus_id=? AND r.verified=1
                         AND r.active=1 AND u.status='active'
                       ORDER BY r.role""",
                    (user["college_id"], campus_id),
                ).fetchall()
            ]
            for contact in contacts:
                self._decrypt_row_field(contact, "email", "users.email")
                self._decrypt_row_field(contact, "phone", "responders.phone")
            return contacts

    def responder_notifications(self, responder: dict[str, Any]) -> list[dict[str, Any]]:
        """List only assigned/campus-authorized incidents for responder acknowledgement."""
        if responder["role"] not in ROLES - {"platform_admin", "college_admin", "student"}:
            raise HTTPException(403, "Responder role required.")
        with self.connect() as db:
            self._require_verified_responder(db, responder)
            rows = db.execute(
                """SELECT i.incident_id,i.college_id,i.campus_id,i.category,i.severity,
                   i.location,i.created_at,n.status AS notification_status
                   FROM incidents i JOIN notifications n ON n.incident_id=i.incident_id
                   JOIN responders r ON r.responder_id=n.responder_id
                   WHERE r.user_id=? AND r.verified=1 AND r.active=1
                   ORDER BY i.created_at DESC""",
                (responder["user_id"],),
            ).fetchall()
            incidents = [dict(row) for row in rows]
            for incident in incidents:
                self._decrypt_row_field(incident, "location", "incidents.location")
            return incidents

    def incident_report(self, incident_id: str, user: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        """Load a confidential incident report after role and tenant authorization."""
        incident = self.incident_for_user(incident_id, user)
        if user["role"] == "student":
            raise HTTPException(403, "Students cannot download incident reports.")
        with self.connect() as db:
            notifications = [
                dict(row) for row in db.execute(
                    """SELECT n.status,n.queued_at,n.smtp_accepted_at,n.last_attempt_at,
                       n.attempt_count,n.next_attempt_at,n.error_code,n.last_outcome,
                       n.ambiguous_attempts,r.role
                       FROM notifications n JOIN responders r ON r.responder_id=n.responder_id
                       WHERE n.incident_id=?""",
                    (incident_id,),
                ).fetchall()
            ]
            updates = [
                dict(row) for row in db.execute(
                    """SELECT actor_id,update_type,note,created_at FROM incident_updates
                       WHERE incident_id=? ORDER BY created_at""",
                    (incident_id,),
                ).fetchall()
            ]
            for update in updates:
                self._decrypt_row_field(update, "note", "incident_updates.note")
        return incident, notifications, updates
