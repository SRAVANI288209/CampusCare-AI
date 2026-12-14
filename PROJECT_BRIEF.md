# CampusCare AI — Revised Project Brief Summary

The controlling specification is the revised CampusCare Project Brief PDF
provided by the project owner. This summary records its amendments alongside
the preserved original assessment requirements. The older PDFs under `docs/`
remain historical source references; they are not replaced or edited.

## Two independent workflows

### Student application

The student-facing workflow is limited to:

1. Student registration and login.
2. A simple free-text description of observed behaviour.
3. Non-diagnostic safety guidance using the existing deterministic guidance
   logic.
4. Private, encrypted behaviour reports.
5. A follow-up review due exactly 10 days after the report, linked to it and
   shown as Pending or Completed.

The application must not diagnose, imply that behaviour proves an illness,
invent contacts or emergency numbers, or assume recovery/resolution. Immediate
danger requires immediate human or emergency assistance, not waiting for AI.

### SOP generation workspace

The SOP generation pipeline remains independently available through the
separate `/sop` workspace and the CLI. Preserve Python, FastAPI/Uvicorn,
LangGraph, all seven agents, all 12 chapters, OpenAI and deterministic Mock
providers, source/evidence checks, Pydantic validation, the 100-point rubric,
safety gates, revision loop, human review, audit records, and PDF/Markdown/JSON
exports.

Chapter 11 is **College Student Awareness and Preparedness**. College students
are the intended audience; counsellors, medical officers, hostel wardens, and
other responsible personnel remain operational roles in procedures and are
not application login accounts.

## Scope boundaries

- Remove or keep unmounted Platform Admin, College Admin/Staff account,
  college registration/approval, campus management, and admin dashboard flows.
- Keep the student workflow and the SOP workflow separate.
- Do not reset or delete the existing database, replace encryption keys, or
  modify the original SOP pipeline, CLI, technology stack, or tests outside
  the requested changes.
- Preserve the existing database schema and legacy account modules unless a
  reviewed migration/removal is separately requested; the unwanted routes are
  not mounted by the application.
- Keep the web server on loopback. The standalone SOP workspace has no
  authenticated reviewer account; human review is recorded by role and note
  and is not public-network deployment ready.

## Evidence and source integrity

Use synthetic scenarios only. Do not invent source identity, publication date,
provision, page, paragraph, URL, contact, transcript, or shareable AI link.
Keep unverified sources marked as unverified. Draft/unverified sources may not
establish mandatory legal duties, and human approval remains blocked until
source checks and safety gates pass. Values marked CHECK remain null until a
person verifies the original authoritative source.

The project contains genuine local AI interaction records listed in
`ai_interaction_log/README.md`. No shareable link is claimed where none is
available. This summary does not create or substitute for a transcript.

## Technology and verification

Keep the existing Python/FastAPI/Uvicorn, plain HTML/CSS/JavaScript, LangGraph,
Pydantic, Typer, YAML, ReportLab, OpenAI/Mock, and pytest stack. Verify the
student registration/login and report/follow-up workflow; SOP API and all seven
agents; Mock end-to-end generation; CLI; PDF/Markdown/JSON exports; backend
startup; full Python suite; and JavaScript syntax. Report only checks actually
run.
