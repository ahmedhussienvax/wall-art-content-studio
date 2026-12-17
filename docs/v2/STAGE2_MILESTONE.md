# V2 Stage 2 milestone: source and product review

Date: 2026-09-29.
Authorization: the owner requested Stage 2 after the installed foundation, then resumed the interrupted implementation work.
Status: source/product review and readiness code is implemented and verified in the staging copy. The [Stage 2 evidence record](STAGE2_VERIFICATION-2026-09-29.md) records the completed checks. Target installation is established only by `docs/v2/STAGE2_INSTALLATION-2026-09-29.json`, written after successful installation and target checks. Full V2 production remains incomplete.

## Delivered code scope

- Exact source-photo/master views with approve, reject and request-changes decisions.
- Incremental product-fact drafts, immutable submitted versions, dated evidence and unresolved-field reporting.
- Exact-view decision tokens, preserved history and idempotent request replay.
- Selected-proposal readiness using current source/fact records and compatible physical dimensions.
- Separate source/product status counts, with declaration validation and the legacy pipeline retained.

See [ADR 002](ADR-002-source-product-review.md) for the design and [the Stage 2 guide](STAGE2_USAGE.md) for commands, input fields and recovery. The [foundation milestone](MILESTONE.md), [foundation verification](VERIFICATION-2026-09-29.md) and `INSTALLATION-2026-09-29.json` are historical Stage 1 records. Their installation receipt does not establish Stage 2 installation.

## Ownership and acceptance

| Owner | Work and paths | Acceptance |
| --- | --- | --- |
| Backend implementer | `framzia/v2/` and necessary `workflow.py` dispatch | Commands enforce exact-view decisions, preserve immutable history and resolve selected dependencies. |
| QA engineer | New Stage 2 tests under `tests/` | Exercise successful and failed reviews through the public CLI; retain all 70 existing tests and their file bytes. |
| Documentation reviewer | Current root guides and new Stage 2 documents | Commands and facts schema match source/help; examples run only with synthetic evidence; real approvals remain unresolved. |
| Root reviewer/installer | Integration, real-batch evidence, browser checks and installation manifest | Independently review changes, run required checks, preserve baseline inputs/history and record target installation only after post-install verification. |

Agents work in the isolated implementation copy at `.tmp/framzia-v2-stage2-20260929T031953Z/implementation` in the agency workspace. The baseline, original inbox, saved creative work, exports and first-foundation evidence remain protected. Documentation verification uses its own temporary synthetic workspace; it does not record decisions against `Batch_001`.

## Verification boundary

The [completed integration checks](STAGE2_VERIFICATION-2026-09-29.md) include 82 passing tests, unchanged existing tests and protected baseline records, real-batch preservation, independent review, and 15 browser checks across five pages. Real `Batch_001` retains 219 images, 217 content identities, 12 historical sets, 24 historical language decisions and 12 verified exports, with zero real Stage 2 decisions. The quality-hook outcome belongs to that separate evidence record.

Documentation examples and source references are tracked in the Stage 2 handoff's `reports/` directory. Code verification does not substitute for the installation receipt or actual owner source/product review.

Agency registration through `execution/state_manager.py` remains unavailable because `POSTGRES_PASSWORD` is missing. No agency database or telemetry persistence is claimed, and no embedded fallback credential is used.

## Next owner input

For actual production verification, provide artwork-only originals for the selected pieces. The previously checked alternative folder contained the same 219 product photographs. Inspect each proposed photo/master pair, its hashes and provenance before supplying an exact-version decision.

For each selected photo/product association, provide the actual product identity and Framzia destination, supported print dimensions, and frame, mat and outer dimensions with dated evidence. Leave unknown commercial and material facts empty. Resolve conflicting catalog aliases explicitly. Then review each submitted fact version and provide the real decision evidence.

Code-stage completion does not mean those real source/product reviews are complete. `source_product_ready` can become true only for compatible selected records with current approvals; `production_ready` stays false in Stage 2. Creative curation, owner-supplied 6/12-piece template references, later rendering/editorial integration and publishing remain separate stages.
