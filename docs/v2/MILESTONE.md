# V2 first milestone handoff

Date: 2026-09-29; continues the authorized 2026-09-28 handoff.
Status: first V2 foundation implemented and verified; broader V2 incomplete.
Authorization: owner said “proceed” after the staged upgrade assessment; later clarified that code fixes and upgrades are the immediate priority.

## Scope and ownership

| Owner | Task | Files | Acceptance |
| --- | --- | --- | --- |
| Backend implementation worker | Repair selected-observation invalidation; implement the additive V2 commands | `framzia/pipeline.py`, V2 modules, minimal `workflow.py` registration/dispatch | Meaningful changes version only affected sets; unchanged history stays byte-identical; callable intake/review/validation |
| QA automation engineer | Behavioral regressions and CLI checks using synthetic temporary workspaces | New `tests/test_proposal_dependencies.py` and V2 test files | Existing 42 tests pass; focused tests catch history mutation, hash/geometry/mapping errors and wrong dependency invalidation |
| Project manager | Contract, plan, operating docs and evidence coordination | This directory and the relevant root Markdown guides | Claims match actual code and CLI; limitations and next owner action are explicit |
| Root architect/reviewer | Inspect source evidence, independent final review and target installation | Root-owned source evidence; final target integration | Original/source/legacy hashes preserved; exact review artifacts checked; reviewed installation manifest and backups |

Implementation and verification took place at `.tmp/framzia-v2-20260928T112239Z/implementation` in the agency workspace. Implementers treated the real Framzia target, clean-originals folder, baseline evidence, original inbox files and all historical work/exports as read only. Agents worked on disjoint files without reverting each other's edits. Target installation is recorded separately by the root installer; `docs/v2/INSTALLATION-2026-09-29.json` is created in the target only after installation and post-install checks succeed.

Agency task registration was attempted by the root and failed because `POSTGRES_PASSWORD` was unavailable. No agency-state persistence is claimed and no secret file is read to work around it. This file records local handoff status; test and CLI artifacts provide independent evidence.

## Verification outcome

The [final evidence record](VERIFICATION-2026-09-29.md) confirms 70 passing tests, including the unchanged 42 baseline cases, plus independent QA and root review. Real `Batch_001` preparation retained 219 files, 217 content identities, 12 legacy sets and 24 historical language decisions, with zero new approvals. Repeated preparation/review preserved bytes and modification times; all 913 protected implementation files remained unchanged. Desktop/mobile source-review checks passed. The quality hook passed 11 Python files and skipped eight Markdown files because `markdownlint` was unavailable; documentation was separately checked against source.

The review covered:

1. Original and focused behavior tests, with baseline test bytes preserved.
2. Legacy inputs, proposals, decisions, pointers, mockups and exports. The `framzia/` modules `imaging.py`, `editorial.py`, `seo.py`, `seo_inventory.py`, `media.py`, `intake.py` and `storage.py` remain unchanged.
3. Real batch preparation, repeated writes and honest historical counts.
4. Explicit/ambiguous master mappings, identical-content rejection, changed sources and safe root-relative paths.
5. Version/shape, geometry, assignment, mixed-size and selected/shared dependency checks through the public V2 command.
6. Independent code/test/docs review, the available quality-hook checks, and browser inspection.

The command and validation decisions are in [ADR 001](ADR-001-foundation.md). Executable command examples and field contracts are in [USAGE.md](USAGE.md). Current and historical checks are separated in [VERIFICATION.md](../../VERIFICATION.md). The full staged scope and pending owner-supplied layouts are in [the upgrade plan](../../FRAMZIA_V2_UPGRADE_PLAN.md).

## Next production review

Source availability did not block completing and verifying this code milestone. Before new production work, supply actual artwork-only originals. The root's comparison found all 219 files in the suggested alternative folder byte-identical to the current product photos; that folder cannot resolve source readiness. After import, inspect the exact photo/master pairs and hashes in the source-review report and supply corrections or an explicit decision on those displayed mappings. A general instruction to proceed is not source approval. This milestone has no V2 command to record that decision. Verify the selected product sizes/frame facts and real product URLs before new production work.

No new set, mockup, template, article or publication approval is recorded by this milestone. The legacy creative path remains installed; V2 foundation validation does not migrate it.
