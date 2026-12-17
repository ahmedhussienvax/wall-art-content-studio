# Stage 5 verification: V2 bilingual editorial integration

Verified on 2026-10-01 in the isolated Stage 5 implementation. The owner authorized Stage 5 of the V2 plan on 2026-09-30 and requested continued work. This record establishes the code verification result. Target installation is established separately by `docs/v2/STAGE5_INSTALLATION-2026-10-01.json`, created only after successful installation checks.

Stage 5 connects a selected submitted V2 candidate, template and exact rendered mockup to bilingual briefs, editable drafts, immutable language submissions, SEO audits, protected reviews, separate decisions and local bilingual exports. See [the operating guide](STAGE5_USAGE.md), [ADR 005](ADR-005-editorial-integration.md) and [milestone](STAGE5_MILESTONE.md).

## Completed checks

| Check | Result |
| --- | --- |
| Full regression suite | 116 tests passed: 103 preserved baseline tests and 13 new Stage 5 integration scenarios. Zero failures, errors or skips. All 64 Python source/test file hashes remained unchanged during execution. |
| End-to-end editorial path | Synthetic 6- and 12-piece selections completed brief, draft, audit, submission, exact-language review/decision and local bilingual export. Exports retained all selected product references and exact reviewed full/detail originals. |
| Dependency and approval behavior | Arabic/English independence, shared canonical destinations, selected upstream changes, unrelated edits, same-byte aliases, draft drift, stale review, reversals and returning to older content covered. A changed proposal cannot borrow editorial readiness merely by retaining its ID. |
| Input and persistence boundaries | Malformed/unsafe drafts, canonical collisions, path escapes, linked inputs, missing/altered snapshots and histories, rolled-back heads, interrupted submissions/decisions/exports and altered packages covered. |
| Browser verification | 24 checks passed across 6/12 pieces, Arabic/English, protected/public HTML and widths of 1440, 390 and 320 pixels. Checks covered direction, image loading/orientation, overflow, headings, product/original-image links, keyboard focus, scale notices, canonical/hreflang/schema and indexing protection. |
| Visual inspection | Root inspected desktop English, mobile Arabic and an original detail image. Synthetic asymmetric markers retained left/right orientation and complete framed content; the layouts and scale notices were readable. These are renderer/editorial checks, not judgments about real artwork. |
| Strict quality hook | All 12 changed Python files passed the immutable agency hook with zero failures or skips. Ruff 0.13.3 was installed only in the temporary verification tools directory; no application dependency was added. |
| Independent review | The separate QA agent reviewed production code, new tests and authority/security behavior and recorded PASS with no unresolved findings. The installer received separate isolated filesystem and concurrency checks. |

The full suite ran with Python's unittest discovery and took approximately 1,324 seconds. Its recorded command and full log are retained with the source fingerprints; counts are not inferred from the number of test files.

## Preservation and evidence

The baseline contains 1,287 captured files. Every Stage 4 release file matched its installation receipt before capture. The 103 prior tests remain unchanged. Real-batch read-only checks verified 1,048 protected input/history/export files, all 12 legacy package manifests, all 24 exported language HTML audits and all 24 current historical language decisions. The checks created no real inspection, source/product, creative, template, mockup or editorial decisions.

Real Batch_001 still contains 219 files with 217 distinct image identities. Its V2 editorial selection count remains zero. Existing records and production blockers remain visible. Operational installer locks are excluded from the verifier only by their exact names; this does not exclude review or decision records from preservation checks.

Evidence is retained under:

```text
C:/Users/ahmed/Desktop/open.Agents/.tmp/framzia-v2-stage5-20260930T123526Z/
```

The `reports/` directory includes `unittest-full-20261001.json` and its log, `code-review-stage5.json`, `browser-stage5.final.json`, the final synthetic fixture manifest, `stage5-quality-gate.json` and its log, `real-batch-preservation.final.json`, documentation checks and the separate installer review. The release plan binds the exact code, tests, documentation, reports and installer bytes before installation. Only reviewed application code, tests and documentation are installed; synthetic work records and approvals are not part of the release.

Agency database state tracking remains unavailable because its required password is not configured. No database state or telemetry persistence is claimed. The local handoff, immutable Framzia records and verification evidence preserve the available work.

## Completion boundary

The Stage 5 **code milestone** is verified. Real editorial production still requires suitable artwork-only originals, verified selected product facts, actual artwork inspection and candidate/template/mockup decisions, original Arabic and English writing, intended website destinations and separate owner decisions for the exact editions shown.

Protected previews retain `noindex,nofollow`. An approved public export is a local package; it does not publish content or establish that its declared URLs are live. An illustrative room layout remains illustrative in both editions. Stage 6 automatic execution/review application and Stage 7 migration/pilot remain later milestones. Full `production_ready` stays false.
