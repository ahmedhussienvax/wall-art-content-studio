# Stage 4 verification — templates for 6–12 pieces

Verified on 2026-09-30 in the isolated Stage 4 implementation. This document records completed code verification. Installation is established separately by `docs/v2/STAGE4_INSTALLATION-2026-09-30.json` after successful target checks.

The owner authorized Stage 4 and clarified **6 through 12 pieces**. The implemented engine covers every count in that range, mixed sizes, multi-row layouts, supplied local backgrounds, front-facing and planar perspective rendering, full compositions, frontal details and separate exact-version template/mockup decisions. See [the operating guide](STAGE4_USAGE.md), [ADR 004](ADR-004-template-production.md) and [milestone](STAGE4_MILESTONE.md).

## Results

| Check | Result |
| --- | --- |
| Full regression suite | 103 tests passed: 93 unchanged baseline tests plus 10 integrated Stage 4 scenarios. Zero failures, errors or skips; final source/test hashes remained unchanged during execution. |
| Independent review | No open functional findings. A stale illustrative render inheriting a newer measured label was corrected and covered by the final suite. |
| Counts and rendering | All counts 6–12 exercised with mixed geometry, complete image markers, deterministic repeated renders and full/detail artifacts. |
| Perspective and source handling | Independent projection checks, portrait/landscape sources, EXIF orientation, transparency, aspect-preserving front-facing placement and resource bounds passed. |
| Authority and persistence | Provisional versus eligible mockups, current clean-master selection, separate stage decisions, stale/reversal handling, unrelated edits, language independence and interrupted/tampered records covered. |
| Browser checks | 18 cases passed: template/mockup pages for 6/9/12 pieces at 1440, 390 and 320px. |
| Visual inspection | Root inspected full 6/9/12 compositions, EXIF/alpha details and mobile review. Source-edge markers, proportions, frames/mats, declared perspective and visible review labels were preserved. |
| Strict Python quality hook | All 13 release Python files passed Ruff through the unchanged agency hook, with zero failed or skipped files. |
| Existing real batch | 219 input images, 217 content identities, 12 valid exports and 24 historical language decisions preserved. |
| Real new authority | Zero real observations, creative candidates/decisions, template decisions or mockup decisions added. Existing source/product reviews remain unapproved. |

The root's real-batch status/context checks preserved work-file bytes and timestamps. A 25-identity context group remains available without recording inspection claims. The untouched baseline contains 1,272 files; root checked 1,231 protected staged input/history/export/test/legacy/historical-evidence files, and QA separately verified baseline and prior tests. Stage 1–3 receipts and historical verification records remain unchanged.

The browser fixture's long staging path exceeded Chromium's local file-URL limit. Browser checks used a shorter local copy with all 144 fixture files byte-verified. The review and image bytes were unchanged. The live Framzia project uses a shorter path.

## Evidence and installation

The verification root is `C:/Users/ahmed/Desktop/open.Agents/.tmp/framzia-v2-stage4-20260930T115142Z`. Its `reports/` directory retains `qa-report.json`, `code-review.json`, the full test log/run record, baseline integrity, real-batch and legacy results, browser screenshots/evidence, CLI/document checks, the strict quality-hook result, and backend/root/installer reviews. The QA report binds all 55 Python source/test files to their final hashes.

The release consists of 22 reviewed files: 11 production files, two new test/support files and nine documents. Eight existing files are backed up before any replacement. No synthetic work data or approval records are installed. The exact installation plan binds code, tests, documents and evidence, preserves user changes and publishes its receipt only after installed status/context and legacy export checks succeed.

Agency state tracking remains unavailable because its required database password is not configured. Local handoff and verification files are the available evidence; no database or telemetry persistence is claimed.

## Completion boundary

The Stage 4 **code milestone** is verified. Generated templates and test imagery are explicitly synthetic/illustrative. Actual room/layout references, measurements, artwork-only originals, selected product evidence, real artistic inspection and owner decisions remain required for real production use. An approved illustrative mockup remains illustrative and cannot establish measured installation suitability.

Template/mockup approval does not grant article or publication approval. Full `production_ready` remains false. Stage 5 bilingual editorial integration, Stage 6 automatic execution/review application and Stage 7 migration/pilot remain later milestones. No real approval, publication, upload or paid service occurred during verification.
