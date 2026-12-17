# V2 Stage 4 milestone: 6–12-piece template production

Date: 2026-09-30. Authorization: the owner requested Stage 4 and clarified "6 to 12 pieces".

Status: the Stage 4 code milestone is implemented and verified in the isolated copy: 103 passing tests and 18 browser checks, with real-batch preservation. See the [verification record](STAGE4_VERIFICATION-2026-09-30.md). Installation is established only by `docs/v2/STAGE4_INSTALLATION-2026-09-30.json` after successful target checks. This milestone does not record any real template or mockup approval.

## Scope

- Editable illustrative examples for every count from 6 through 12.
- Versioned templates with mixed sizes, multi-row geometry, local backgrounds, finishes and bounded front-facing/perspective projection.
- Deterministic full compositions, frontal details and local HTML reviews.
- Separate exact-version template/mockup decisions and selected readiness dependencies.
- Preservation of prior source/product/creative contracts and all legacy exports.

The [operating guide](STAGE4_USAGE.md) gives the public commands. [ADR 004](ADR-004-template-production.md) explains the implementation and authority boundaries. Historical Stage 1–3 ADRs, milestone/verification files and installation receipts remain unchanged.

## Ownership and evidence

Backend owns new V2 production modules and minimal integration. Independent QA owns the new tests, synthetic fixtures and its review reports. Root owns documentation, integration review, real-batch preservation, browser/image verification and the reviewed installer. Agents use disjoint edit ownership.

The staging root is `C:/Users/ahmed/Desktop/open.Agents/.tmp/framzia-v2-stage4-20260930T115142Z`. Its baseline contains 1,272 hash-verified files and all installed Stage 3 release files matched their receipt before capture. All 93 baseline tests remain protected. Evidence, exact hashes and logs are retained under `reports/`.

Agency state tracking remains unavailable because its required database password is not configured. No agency database state or telemetry persistence is claimed. The local handoff and evidence files are the available record.

## Real production inputs

No owner-supplied Stage 4 template references/backgrounds or measurements were available when implementation started. Example layouts and test imagery are synthetic/illustrative. Real Batch_001 still requires actual artwork inspection, candidate review, suitable artwork-only masters, selected product evidence and the corresponding exact-version owner decisions.

Template/mockup approval remains distinct from article and publication approval. Stage 5 bilingual editorial integration, Stage 6 automatic execution/review application and Stage 7 migration/pilot remain later milestones. Full `production_ready` remains false.
