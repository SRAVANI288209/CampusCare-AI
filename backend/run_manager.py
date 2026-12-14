"""Background run orchestration, status persistence, and file safety checks."""

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.schemas import RunCreateRequest, RunResultResponse, RunSummary
from campuscare.audit import short_text_hash
from campuscare.config import validate_college_config
from campuscare.errors import CampusCareError
from campuscare.evidence import DEFAULT_SOURCES_PATH, load_sources
from campuscare.models import (
    AuditEntry,
    CitationRegistryEntry,
    CollegeConfig,
    EvaluationReport,
    FailureReport,
    RunStatus,
    SOPDocument,
    ValidationReport,
)
from campuscare.providers.factory import has_openai_key
from campuscare.service import (
    DEFAULT_OUTPUTS_DIR,
    check_human_approval_allowed,
    generate_run_id,
    run_pipeline,
)
from campuscare.workflow import AGENT_NAMES

RUN_ID_PATTERN = re.compile(r"^run_[a-zA-Z0-9_-]+$")
ALLOWED_DOWNLOAD_FILES = frozenset(
    {
        "crisis_response_sop.pdf",
        "sop.md",
        "sop.json",
        "evaluation_report.json",
        "validation_report.json",
        "citation_registry.json",
        "audit_log.json",
        "status.json",
        "failure_report.json",
    }
)


class RunManager:
    """Manages background SOP pipeline runs and outputs/<run_id>/ persistence."""

    def __init__(
        self,
        *,
        outputs_dir: Path = DEFAULT_OUTPUTS_DIR,
        sources_path: Path = DEFAULT_SOURCES_PATH,
        env_path: Path = Path(".env"),
    ) -> None:
        """Initialize RunManager with configurable directories for tests."""
        self.outputs_dir = Path(outputs_dir)
        self.sources_path = Path(sources_path)
        self.env_path = Path(env_path)
        self._lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}

    def validate_run_id(self, run_id: str) -> Path:
        """Validate run_id syntax and return the resolved run directory."""
        if not RUN_ID_PATTERN.fullmatch(run_id):
            raise CampusCareError(
                code="INVALID_RUN_ID",
                message=f"Run ID '{run_id}' does not match the required run ID format.",
                fix="Use a valid run_id returned by POST /api/runs.",
            )
        base = self.outputs_dir.resolve()
        candidate = (base / run_id).resolve()
        if candidate.parent != base:
            raise CampusCareError(
                code="INVALID_RUN_ID",
                message=f"Run ID '{run_id}' resolves outside outputs directory.",
                fix="Provide a safe run_id with no path separators.",
            )
        return candidate

    def validate_file_name(self, file_name: str) -> str:
        """Validate download filename against the fixed allowlist."""
        if file_name not in ALLOWED_DOWNLOAD_FILES:
            raise CampusCareError(
                code="DISALLOWED_FILE_NAME",
                message=f"File '{file_name}' is not in the allowed downloads list.",
                fix=f"Request one of: {', '.join(sorted(ALLOWED_DOWNLOAD_FILES))}.",
            )
        return file_name

    def _status_path(self, run_dir: Path) -> Path:
        """Return path to status.json for a run directory."""
        return run_dir / "status.json"

    def write_status(self, run_dir: Path, status: RunStatus) -> None:
        """Persist RunStatus atomically to outputs/<run_id>/status.json."""
        with self._lock:
            run_dir.mkdir(parents=True, exist_ok=True)
            status_file = self._status_path(run_dir)
            temporary_file = status_file.with_suffix(".json.tmp")
            temporary_file.write_text(
                json.dumps(status.model_dump(), indent=2),
                encoding="utf-8",
            )
            temporary_file.replace(status_file)

    def _append_review_audit(self, run_dir: Path, status: RunStatus) -> None:
        """Append a human-review event without storing its note in the audit log."""
        audit_path = run_dir / "audit_log.json"
        with self._lock:
            if audit_path.exists():
                try:
                    entries = json.loads(audit_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    raise CampusCareError(
                        code="INVALID_AUDIT_LOG",
                        message=f"Audit log for run '{status.run_id}' is invalid JSON.",
                        fix="Preserve the file and inspect the run artifacts before retrying.",
                    ) from exc
                if not isinstance(entries, list):
                    raise CampusCareError(
                        code="INVALID_AUDIT_LOG",
                        message=f"Audit log for run '{status.run_id}' is not a list.",
                        fix="Preserve the file and inspect the run artifacts before retrying.",
                    )
            else:
                entries = []

            payload = "\n".join(
                (status.reviewer_role or "", status.status, status.review_note or "")
            )
            entry = AuditEntry(
                timestamp=status.reviewed_at or datetime.now(timezone.utc).isoformat(),
                step="human_review",
                agent="human_reviewer",
                provider="human",
                try_number=status.try_number,
                result=status.status,
                text_hash=short_text_hash(payload),
            )
            entries.append(entry.model_dump())
            temporary_file = audit_path.with_suffix(".json.tmp")
            temporary_file.write_text(json.dumps(entries, indent=2), encoding="utf-8")
            temporary_file.replace(audit_path)

    def read_status(self, run_id: str) -> RunStatus:
        """Load RunStatus for run_id or raise a 404 CampusCareError."""
        run_dir = self.validate_run_id(run_id)
        status_file = self._status_path(run_dir)
        with self._lock:
            if not status_file.exists():
                raise CampusCareError(
                    code="RUN_NOT_FOUND",
                    message=f"Run '{run_id}' was not found.",
                    fix="Check GET /api/runs for existing run IDs.",
                )
            raw = json.loads(status_file.read_text(encoding="utf-8"))
        return RunStatus.model_validate(raw)

    def recover_interrupted_runs(self) -> int:
        """Mark any leftover running or queued runs as failed after a server restart."""
        if not self.outputs_dir.exists():
            return 0
        recovered = 0
        for child in self.outputs_dir.iterdir():
            if not child.is_dir() or not RUN_ID_PATTERN.fullmatch(child.name):
                continue
            status_file = self._status_path(child)
            if not status_file.exists():
                continue
            try:
                status = RunStatus.model_validate(
                    json.loads(status_file.read_text(encoding="utf-8"))
                )
            except Exception:  # noqa: BLE001
                continue
            if status.status in {"running", "queued"}:
                updated = status.model_copy(
                    update={
                        "status": "failed",
                        "error": {
                            "code": "SERVER_RESTARTED",
                            "message": "The server restarted while this run was still running.",
                            "fix": "Start a new SOP run.",
                        },
                    }
                )
                self.write_status(child, updated)
                recovered += 1
        return recovered

    def start_run(
        self, request: RunCreateRequest, *, run_async: bool = True
    ) -> RunStatus:
        """Validate request payload, initialize status.json, and start background run."""
        raw_config: dict[str, Any] = {
            "college": request.college,
            "contacts": request.contacts,
            "national_contacts": request.national_contacts,
            "settings": request.settings,
            "mock": {"scenario": request.mock_scenario},
        }
        config: CollegeConfig = validate_college_config(raw_config)

        if request.provider == "openai" and not has_openai_key(self.env_path):
            raise CampusCareError(
                code="MISSING_OPENAI_KEY",
                message="No OpenAI key found. Add it to .env, or use mock mode.",
                fix="Add OPENAI_API_KEY to .env or switch the provider to mock.",
            )

        run_id = generate_run_id()
        run_dir = self.validate_run_id(run_id)
        initial_status = RunStatus(
            run_id=run_id,
            status="queued",
            current_step="queued",
            finished_steps=[],
            try_number=1,
            revision_count=0,
            max_tries=config.settings.max_revisions,
            agent_states={name: "waiting" for name in AGENT_NAMES},
        )
        self.write_status(run_dir, initial_status)

        def _worker() -> None:
            try:
                run_pipeline(
                    provider_name=request.provider,
                    config_override=config,
                    sources_path=self.sources_path,
                    outputs_root=self.outputs_dir,
                    run_id=run_id,
                    scenario_override=request.mock_scenario,
                    env_path=self.env_path,
                    on_progress=lambda st: self.write_status(run_dir, st),
                )
            except CampusCareError as exc:
                failed = RunStatus(
                    run_id=run_id,
                    status="failed",
                    current_step="failed",
                    error={"code": exc.code, "message": exc.message, "fix": exc.fix},
                )
                self.write_status(run_dir, failed)
            except Exception as exc:  # noqa: BLE001
                failed = RunStatus(
                    run_id=run_id,
                    status="failed",
                    current_step="failed",
                    error={
                        "code": "PIPELINE_FAILED",
                        "message": f"Run failed unexpectedly: {exc}",
                        "fix": "Try again in mock mode or check your configuration.",
                    },
                )
                self.write_status(run_dir, failed)

        if run_async:
            thread = threading.Thread(
                target=_worker, name=f"campuscare-{run_id}", daemon=True
            )
            self._threads[run_id] = thread
            thread.start()
        else:
            _worker()

        return initial_status

    def list_runs(self) -> list[RunSummary]:
        """List all runs stored under outputs/."""
        if not self.outputs_dir.exists():
            return []
        summaries: list[RunSummary] = []
        for child in sorted(self.outputs_dir.iterdir(), reverse=True):
            if not child.is_dir() or not RUN_ID_PATTERN.fullmatch(child.name):
                continue
            status_file = self._status_path(child)
            if not status_file.exists():
                continue
            try:
                status = RunStatus.model_validate(
                    json.loads(status_file.read_text(encoding="utf-8"))
                )
            except Exception:  # noqa: BLE001
                continue

            college_name: str | None = None
            total_marks: int | None = None
            decision: str | None = None
            sop_file = child / "sop.json"
            eval_file = child / "evaluation_report.json"
            if sop_file.exists():
                try:
                    college_name = json.loads(
                        sop_file.read_text(encoding="utf-8")
                    ).get("college_name")
                except Exception:  # noqa: BLE001
                    pass
            if eval_file.exists():
                try:
                    ev = json.loads(eval_file.read_text(encoding="utf-8"))
                    total_marks = ev.get("total_marks")
                    decision = ev.get("decision")
                except Exception:  # noqa: BLE001
                    pass

            summaries.append(
                RunSummary(
                    run_id=status.run_id,
                    status=status.status,
                    college_name=college_name,
                    total_marks=total_marks,
                    revision_count=status.revision_count,
                    decision=decision,
                )
            )
        return summaries

    def get_result(self, run_id: str) -> RunResultResponse:
        """Load full result artifacts and approval status for a completed run."""
        run_dir = self.validate_run_id(run_id)
        status = self.read_status(run_id)
        sop_file = run_dir / "sop.json"
        eval_file = run_dir / "evaluation_report.json"
        val_file = run_dir / "validation_report.json"
        cit_file = run_dir / "citation_registry.json"

        if not (sop_file.exists() and eval_file.exists() and val_file.exists()):
            raise CampusCareError(
                code="RESULT_NOT_READY",
                message=f"Result files for run '{run_id}' are not ready yet (status: {status.status}).",
                fix="Wait for the run to finish or check GET /api/runs/{run_id} for errors.",
            )

        sop = SOPDocument.model_validate(json.loads(sop_file.read_text(encoding="utf-8")))
        evaluation = EvaluationReport.model_validate(
            json.loads(eval_file.read_text(encoding="utf-8"))
        )
        validation = ValidationReport.model_validate(
            json.loads(val_file.read_text(encoding="utf-8"))
        )
        citations = (
            [
                CitationRegistryEntry.model_validate(item)
                for item in json.loads(cit_file.read_text(encoding="utf-8"))
            ]
            if cit_file.exists()
            else []
        )

        failure_file = run_dir / "failure_report.json"
        failure_report = (
            FailureReport.model_validate(
                json.loads(failure_file.read_text(encoding="utf-8"))
            )
            if failure_file.exists()
            else None
        )

        registry = load_sources(self.sources_path)
        can_approve, block_reason = check_human_approval_allowed(
            sop, evaluation, registry
        )
        available_files = sorted(
            name for name in ALLOWED_DOWNLOAD_FILES if (run_dir / name).exists()
        )
        return RunResultResponse(
            run_id=run_id,
            status=status.status,
            sop=sop,
            evaluation=evaluation,
            validation=validation,
            citations=citations,
            sources=registry.entries,
            failure_report=failure_report,
            can_approve=can_approve,
            approval_block_reason=block_reason,
            available_files=available_files,
        )

    def get_download_path(self, run_id: str, file_name: str) -> Path:
        """Validate run_id and filename and return the downloadable file path."""
        run_dir = self.validate_run_id(run_id)
        safe_name = self.validate_file_name(file_name)
        target = run_dir / safe_name
        if not target.exists():
            raise CampusCareError(
                code="FILE_NOT_FOUND",
                message=f"File '{safe_name}' does not exist for run '{run_id}'.",
                fix="Check available_files in GET /api/runs/{run_id}/result.",
            )
        return target

    def save_review(
        self,
        *,
        run_id: str,
        decision: str,
        reviewer_role: str,
        note: str,
    ) -> RunStatus:
        """Persist human review decision while enforcing safety and source checks."""
        run_dir = self.validate_run_id(run_id)
        status = self.read_status(run_id)

        if decision == "approved":
            if status.status != "ready_for_review":
                raise CampusCareError(
                    code="APPROVAL_NOT_READY",
                    message=f"Cannot approve run '{run_id}' from status '{status.status}'.",
                    fix="Only runs in 'ready_for_review' status with passing checks can be approved.",
                )
            result = self.get_result(run_id)
            if not result.can_approve:
                raise CampusCareError(
                    code="APPROVAL_BLOCKED",
                    message=result.approval_block_reason
                    or "Approval is blocked until all checks and source verifications pass.",
                    fix="Resolve any failed safety gates or verify all cited sources in data/sources.yaml.",
                )
        elif status.status not in {"ready_for_review", "stopped_needs_person"}:
            raise CampusCareError(
                code="REVIEW_NOT_READY",
                message=f"Cannot review run '{run_id}' while status is '{status.status}'.",
                fix="Wait until the run finishes before submitting a review.",
            )

        reviewed_at = datetime.now(timezone.utc).isoformat()
        updated = status.model_copy(
            update={
                "status": decision,  # type: ignore[arg-type]
                "reviewer_role": reviewer_role,
                "review_note": note,
                "reviewed_at": reviewed_at,
            }
        )
        self._append_review_audit(run_dir, updated)
        self.write_status(run_dir, updated)
        return updated
