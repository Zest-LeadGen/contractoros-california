# Authorization Closure Records — Documentation Scope

Expiry-sweep closure records for phase-authorization (PA) records that are past
expiry and will not be re-issued. Consumed by `scripts/control/check_pa_expiry.py`.

Why closures are NEW FILES here instead of `supersession.revoked` flips inside
`docs/project-control/authorizations/`:

- The path wall (`scripts/control/check_phase_authorization.py`, enforced from
  BOTH the PR tree and main's copy) permits a supersession flip only inside a
  same-issue bootstrap PR, and denies every other add or modify under the
  authorizations directory. A sweep that retires records across several closed
  phase issues (#111, #113, #118, #137) structurally cannot ride that mechanism.
- Historical PA records are never edited outside the wall's own closure
  mechanics; closure records are additive files that preserve history.

Authority note: a closure record here has NO effect on the wall's authority
resolution — the wall never consults this directory. An expired PA already
grants nothing (the wall fails `AUTHORIZATION_EXPIRED` on any use). A closure
record documents the owner's retirement decision (no re-issue) and satisfies
the `check_pa_expiry.py` hygiene gate, which fails CI whenever a live
(non-revoked) PA is past expiry with no closure record.

Record shape mirrors the `supersession` block existing supersession records
use (`supersedes` / `revoked` / `revocation_evidence`), expressed about the
target record, plus identification and evidence fields. Filenames must equal
`<closure_id>.json`. A closure may target only a record that is expired or
already revoked — retiring an in-force PA must ride the wall's supersession
flip, never this directory.
