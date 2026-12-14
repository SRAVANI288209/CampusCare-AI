# Design Decisions

This note describes the current implementation choices. It does not certify
generated SOP content or provide a clinical safety certification.

## Application shape

- The project provides a local FastAPI web application and a Typer command-line
  interface.
- Both interfaces use the shared service layer in `campuscare/service.py`, so
  generation and validation logic is not duplicated between them.
- The frontend uses plain HTML, CSS, and JavaScript. The backend serves it
  locally at `127.0.0.1`.
- The student workflow and SOP workspace are served independently: the student
  page is at `/`, and the SOP workspace is at `/sop`.
- College/platform account-management routes are not mounted. Existing legacy
  modules and database tables are retained; they are not exposed or dropped.
- SOP run artifacts continue to use JSON files, separately from encrypted
  student report storage in SQLite.

Both frontends remain plain HTML, CSS, and JavaScript with no build step.

## Generation and checking

- LangGraph coordinates the seven agents and the chapter-by-chapter writer.
- Pydantic models validate agent and application data.
- Deterministic Python checks enforce source, phone, chapter, and safety
  constraints; Python also sums the rubric marks and applies the blocking
  gates.
- Weak chapters may be revised up to the configured maximum of three cycles,
  after which an unsuccessful run stops for human attention.

The deterministic Mock Provider supports offline, repeatable SOP demonstrations.
It is a fixture-driven provider, not a real LLM. The optional OpenAI provider
is used only by the SOP authoring workflow. Student wellness concerns stay
local and are handled by deterministic rules in all modes.

Student passwords use PBKDF2-HMAC-SHA256, while bearer sessions store only a
token digest and expire. Student report access is restricted to the report
owner. Student concerns use deterministic local rules and are not sent to an
external LLM.

## CLI workflow

The CLI exposes `generate`, `validate`, `evaluate`, `revise`, and `export`.
These commands call the same service layer as the web application. Keeping
them separate lets an operator generate a run, inspect or re-check its
`sop.json`, revise weak chapters, and export a selected format.

## Human review boundary

Generated documents remain drafts. The application does not verify source
claims, grant legal or clinical certification, or approve its own output.
Source verification remains a manual project-owner task, and approval stays
blocked until the applicable sources are verified and the other checks pass.
