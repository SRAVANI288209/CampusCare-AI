# CampusCare AI Sample Outputs

These directories contain synthetic demonstration artifacts regenerated
locally with the deterministic Mock Provider for the revised project scope.
Chapter 11 is titled "College Student Awareness and Preparedness"; responsible
personnel remain operational roles. These samples are not verified real-world
guidance, legal or clinical certification, or approved
SOPs. The citations remain unverified and every SOP is a draft for human
review. Source-backed steps are recommendations until their citations are
human-verified; they do not establish mandatory legal or official duties.
SRC-005 and SRC-006 are also unverified, so their phone numbers are not
resolved or displayed. Their contact rows remain pending human verification;
synthetic college contacts continue to come from the college configuration.

## pass_first_time

Path: `sample_output/pass_first_time/run_20261211_phone_policy_pass/`

- Status: `ready_for_review`
- Revision cycles: `0`
- Score: `92/100`
- Decision: `Ready for human review`
- Approval: blocked because cited sources are unverified

## needs_one_fix

Path: `sample_output/needs_one_fix/run_20261211_phone_policy_fix/`

- Status: `ready_for_review`
- Revision cycles: `1`
- Score: `92/100`
- Decision: `Ready for human review`
- Approval: blocked because cited sources are unverified

## never_safe

Path: `sample_output/never_safe/run_20261211_phone_policy_never/`

- Status: `stopped_needs_person`
- Revision cycles: `3`
- Score: `72/100`
- Decision: `Stopped: a person must check`
- Failure report: `failure_report.json`
- Approval: blocked

This negative demonstration intentionally contains an unsourced duty in
Chapter 5, Step 5.1. The source validator reports
`MISSING_SOURCE_FOR_DUTY` and Safety Gate 2 remains failed after all three
revision cycles. The generated sample contains no `SRC-999` citation; the
step is labelled `Human source verification required`. Do not treat this
stopped SOP as usable guidance.

Each passing sample contains PDF, Markdown, JSON, evaluation, validation,
citation, audit, and status files. The stopped sample additionally contains
`failure_report.json`.
