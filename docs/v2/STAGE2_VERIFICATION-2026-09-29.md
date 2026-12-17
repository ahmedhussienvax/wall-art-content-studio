# Framzia V2 Stage 2 verification

Date: 2026-09-29. Scope: local source/product review, exact-version decisions and selected-proposal readiness.

The Stage 2 implementation passes the integration checks below. Installation is recorded separately in `docs/v2/STAGE2_INSTALLATION-2026-09-29.json`, which is created only after the reviewed package is installed and its target checks succeed. The historical foundation receipt does not establish Stage 2 installation.

## Behavior delivered

- Prepare incomplete product-fact drafts and submit immutable versions with source-photo association, catalog provenance, dimensions and dated evidence.
- Review individual source mappings or product facts, then record approve, reject or request-changes decisions against the exact displayed `review_hash`.
- Preserve decision history and idempotent retries. Missing or rolled-back history heads and incomplete publication block readiness; recovery accepts only the matching original request with current inputs.
- Resolve selected proposals against current source/fact decisions and compatible physical dimensions. Unrelated changes preserve selected dependencies, and Arabic/English editorial fingerprints remain separate.

The [operating guide](STAGE2_USAGE.md) contains the command/schema contract and recovery procedure. [ADR 002](ADR-002-source-product-review.md) records the design.

## Executed checks

| Check | Result |
| --- | --- |
| Full Python suite | **82 passed**, zero failures, errors or skips; 169.197 seconds |
| Existing tests | All 70 foundation tests retained; their 11 files are byte-identical |
| New Stage 2 scenarios | 12 public-CLI/filesystem scenarios, including failure and recovery cases |
| Reviewed code | Independent QA/local security review and root integration review found no remaining blocker in this scope |
| Tested-file identity | SHA256 manifest covers 37 Python source/test files; no drift during verification |
| Documentation examples | 37 CLI invocations using explicitly synthetic evidence; command help, schemas and failure behavior checked |
| Review pages | Five source/product pages at 1440, 390 and 320 pixels: **15 checks passed** |
| Strict quality hook | **12 Python files passed** Ruff 0.13.0; zero failures. Nine Markdown files skipped because markdownlint was unavailable; docs were independently checked against code and links. |

QA reproduced and fixed a defect where deleting the latest rejection could expose an earlier approval. Decision records now have a committed head checked against the complete immutable chain. The related product-fact head checks reject hidden successors, missing versions and rollback. Tests cover first and later interrupted publications, exact retries, mismatched retries and replay after reversal.

Browser checks covered mapped-source review, complete and incomplete submitted product facts, and unresolved real source/product review. The browser received the exact saved HTML bytes; image loading, horizontal fit, keyboard access, noindex metadata and original-snapshot downloads passed. Representative desktop/mobile screenshots were visually inspected. A temporary loopback server handled the long Windows staging paths and was closed after verification.

## Real batch and preservation

The isolated `Batch_001` check retained **219 images / 217 content identities**, all **12 historical sets**, **24 historical language decisions** and **12 verified exports**. Existing set and mockup approval hashes remain recognized. The Stage 2 product draft contains 217 unverified entries; source and product review counts are each 217 unreviewed, with **zero real Stage 2 decisions**.

All 1,220 protected baseline files checked in staging remained byte-identical, including originals, historical work/exports, existing tests, legacy modules and the foundation evidence. Repeating preparation, fact preparation and reviews preserved bytes and modification times. Read-only status also preserved them. At recovery, all 1,244 live target files matched the saved baseline; the installer rechecks this baseline before changing release files.

## Evidence and installation boundary

The preserved agency handoff is `.tmp/framzia-v2-stage2-20260929T031953Z/`. Its `reports/` directory contains:

- `qa-stage2-final.json`, `qa-stage2.md`, `qa-stage2-code-review.md`, `logs/qa-full-suite-final.txt` and `logs/qa-tested-code.json`.
- `real-stage2-verification.json`, `legacy-staging-verification.json` and `review-pages-verification.json`, with the browser screenshots.
- `docs-stage2-cli-verification-final.json`, `docs-stage2-link-verification.json` and `docs-stage2-review.md`.
- `stage2-quality-gate.json` and `stage2-quality-gate.log`; the release plan and installation receipt are added by the verified installer.

The installer packages only reviewed code, tests and documentation. It backs up replaced files, verifies exact source hashes against QA, generates the real unverified fact draft through the installed CLI, and rechecks preserved records and exports. It does not copy staged work data or synthetic decisions into the target.

## Remaining boundaries

Code completion does not establish real artwork or commercial verification. Actual artwork-only masters, verified selected product details and exact owner source/product decisions are still required. `source_product_ready` reports those selected prerequisites; `production_ready` remains false until later creative/template/rendering stages exist. No publication or new creative approval is performed.

Agency state registration was attempted through `execution/state_manager.py` and remains unavailable because `POSTGRES_PASSWORD` is not configured. No database telemetry persistence or secret fallback is claimed. Portable local history checks do not make the workspace an externally signed, tamper-proof ledger.
