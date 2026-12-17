# V2 Stage 3 milestone: artistic curation and review

Date: 2026-09-30.
Authorization: the owner requested the third stage after Stage 2 was installed and verified.
Status: Stage 3 code and integration verification are complete in the isolated staging copy. The [verification record](STAGE3_VERIFICATION-2026-09-30.md) records 93 passing full-suite tests, 11 passing final Stage 3 tests after minor changes, and 12 browser checks. Target installation is established only by `docs/v2/STAGE3_INSTALLATION-2026-09-30.json` after successful target checks. No real creative approval is claimed here.

## Code scope

- Bounded image/context groups and editable observation drafts.
- Immutable source-linked inspection records with explicit authorship, dates, evidence and uncertainty.
- Agent-authored candidate alternatives with artwork roles and artistic explanations.
- Local whole-candidate comparison and exact-version creative review pages.
- Append-only feedback/decisions, replay handling and separate creative/source-product readiness.

The [design decision](ADR-003-artistic-curation.md) and [operator guide](STAGE3_USAGE.md) describe the bounded stage. The foundation and Stage 2 ADRs, milestone records, verification pages and installation receipts remain historical evidence. A successful earlier receipt does not establish Stage 3 installation.

## Ownership and acceptance

| Owner | Work and paths | Acceptance |
| --- | --- | --- |
| Backend implementer | New Stage 3 modules under `framzia/v2/` and necessary CLI/status/readiness integration | Source-linked observations, visual candidates and exact-view creative decisions preserve history and keep production authority separate. |
| QA engineer | New Stage 3 tests and synthetic fixtures | Exercise successful and failed public-CLI flows while retaining the 82 existing tests and their file bytes. |
| Documentation reviewer | New Stage 3 docs and current guide/plan navigation | Claims match source/help, examples use only synthetic evidence, and real inspection/approval limitations remain explicit. |
| Root reviewer/installer | Integration, real-batch context, browser checks, review and installation manifest | Preserve original/legacy records, verify the tested release, and record target installation only after successful target checks. |

The implementation workspace is `.tmp/framzia-v2-stage3-20260929T120504Z/implementation` in the agency workspace. Its 1,259-file baseline includes the installed Stage 2 release. Agents work on disjoint files. The original batch, legacy work/exports, baseline, historical approvals and Stage 1/2 evidence remain protected.

## Verification boundary

Root owns `docs/v2/STAGE3_VERIFICATION-2026-09-30.md` and the final suite, real-batch, browser, quality-hook and installation results. Documentation verification uses a persistent synthetic workspace and records source/help/schema checks in the Stage 3 handoff's `reports/` directory. Synthetic inspections and decisions are not real artwork inspection or owner consent.

Real-batch verification may prepare snapshots and inspect bounded context, while preserving zero new real observation claims, candidates and creative decisions. Existing source/product facts remain unverified. No test or populated field can replace the owner's actual review.

Agency registration through `execution/state_manager.py` still fails because `POSTGRES_PASSWORD` is not configured. No agency database or telemetry persistence is claimed and no embedded fallback credential is used.

## Next actual creative round

An image-capable agent can inspect the current product photographs and develop a small provisional shortlist. It must view the exact images, record specific interpretation and uncertainty, explain each artwork's role and replacement challenge, and compare whole compositions. The owner then reviews the displayed candidate versions and supplies real feedback or a decision.

Those creative decisions do not verify artwork-only masters, product identity, destination, supported dimensions or physical framing facts. Actual clean originals, dated product evidence and later template/production reviews remain necessary for production. Full `production_ready` remains false in this code stage.
