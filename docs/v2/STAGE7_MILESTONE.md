# Stage 7: migration, recovery and operating-scope evidence

The owner requested continuation through the complete V2 plan on 2026-10-02. This stage extends the installed local workflow with read-only migration mapping, verified portable snapshots, restore to a new destination, cross-agent handoff verification and an assessment of an explicitly declared pilot scope.

The [operating guide](STAGE7_USAGE.md) documents the commands and evidence format. [ADR 007](ADR-007-migration-recovery.md) records the preservation and runtime boundaries. Existing stage decisions remain exact-version decisions; a snapshot, migration map or handoff cannot create consent.

## Code and installation evidence

The [verification record](STAGE7_VERIFICATION-2026-10-02.md) describes the release checks. The separate `docs/v2/STAGE7_INSTALLATION-2026-10-02.json` receipt establishes target installation only after the reviewed release, full regression suite, independent review, strict quality checks and migration/restore/handoff verification pass. Stage 1–6 receipts and historical documents remain intact.

Installation copies the explicit code, tests and documentation release. It preserves original images, canonical work, decisions and public exports; generated test fixtures and recovery rehearsals remain outside the installed workspace. The installer retains original replaced files in a separate Stage 7 backup.

## Real pilot boundary

The current operating inputs remain unresolved: an allowed authenticated OpenCode model with finite allowances, a fresh image-capability probe, actual artwork-only masters, verified product facts/destinations, room/layout references, current stage decisions, a selected external backup destination and repeated real batches. The owner's acknowledgement to the request for these inputs supplied no model, allowance or paths.

Synthetic tests and a same-disk restore rehearsal establish code behavior only. `v2 pilot BATCH --evidence FILE` evaluates saved references for a declared scope and identifies owner acceptance as operator-supplied evidence; it does not authenticate a person's identity or attest a remote provider. `accepted_scope_ready` can describe only that exact supplied scope. Global `production_ready` remains false, and publication is a separate instruction.

The real repeated-batch pilot and actual owner acceptance cannot be marked complete from the code installation alone. Current blockers are available through `v2 pilot BATCH` and the existing selected readiness/review commands.
