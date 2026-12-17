# Framzia verification

## V2 Stage 7 — migration, restore and handoff

The [Stage 7 verification record](docs/v2/STAGE7_VERIFICATION-2026-10-02.md) binds the full regression suite, independent review, strict quality checks, preserved real history and actual migration/snapshot/restore/handoff CLI evidence. The [guide](docs/v2/STAGE7_USAGE.md) defines the commands and refusal behavior. Its separate `docs/v2/STAGE7_INSTALLATION-2026-10-02.json` receipt establishes installation only after all current evidence passes.

Stage 7 retains the Stage 6 browser assets and review handlers byte-for-byte. Its release binds that inherited browser evidence through the Stage 6 receipt and does not claim a new 70-case browser run. Synthetic two-batch/6–12-piece drills, same-disk recovery and local hash checks do not establish a real provider, real artwork review, an external backup or owner acceptance. The [milestone](docs/v2/STAGE7_MILESTONE.md) lists the remaining real pilot requirements.

## V2 Stage 6 — automatic execution and local review

The [Stage 6 verification record](docs/v2/STAGE6_VERIFICATION-2026-10-01.md) records 150 passing tests, 70 passing Chromium cases, independent review without unresolved findings and preservation evidence. The strict quality hook passes all 17 changed Python files without skips. The [milestone](docs/v2/STAGE6_MILESTONE.md) and [operating guide](docs/v2/STAGE6_USAGE.md) distinguish the bounded code, successful target installation and real model configuration. Its final installation receipt is `docs/v2/STAGE6_INSTALLATION-2026-10-01.json`; earlier stage receipts retain their historical meaning.

Stage 6 tests use synthetic subprocesses and synthetic review decisions. They do not prove provider authentication, real image capability, actual artwork inspection or owner consent. All 116 earlier baseline tests and the real batch's original input/history/export bytes are preserved. Runtime admission remains disabled until explicitly configured; Stage 7 recovery code is described above and the real pilot remains separately required.

## V2 Stage 4 — templates and rendered mockups

Stage 4 covers every count from 6 through 12, with mixed sizes, multi-row layouts, front-facing/perspective rendering and separate template/mockup reviews. The [verification record](docs/v2/STAGE4_VERIFICATION-2026-09-30.md) records 103 passing tests, 18 browser checks, strict Python checks and real-batch preservation. See the [milestone](docs/v2/STAGE4_MILESTONE.md) and [operating guide](docs/v2/STAGE4_USAGE.md) for scope and commands. Installation requires its separate successful `STAGE4_INSTALLATION-2026-09-30.json` receipt. Prior stage evidence below remains historical.

Verification uses synthetic templates, images and decisions. Real Batch_001 must retain its original inputs, exports and zero new real V2 decisions. Example templates do not establish measured installation suitability or owner-approved room designs.

## V2 Stage 3 — artistic curation and review

Stage 3 implementation and verification are complete in staging. The [Stage 3 evidence record](docs/v2/STAGE3_VERIFICATION-2026-09-30.md) records the 93-test full suite, 11 final Stage 3 tests after minor changes, and 12 browser checks at widths 1440, 390 and 320. The [milestone record](docs/v2/STAGE3_MILESTONE.md) tracks the bounded code scope; the [operating guide](docs/v2/STAGE3_USAGE.md) describes the observation, candidate and creative-review flow. Root records final test, real-batch, browser and installation evidence separately from the historical Stage 1/2 records below.

Verification uses explicitly synthetic observations and decisions. Real batch preparation/context must retain zero new real inspection claims, creative candidates or decisions. Provisional artistic review is separate from verified source/product facts and full production readiness. No Stage 3 target installation is claimed before its successful installation receipt exists.

## V2 Stage 2 — source/product review and readiness

Stage 2 source/product review and readiness are implemented and verified. The [Stage 2 evidence record](docs/v2/STAGE2_VERIFICATION-2026-09-29.md) confirms 82 passing tests, preserved baseline files, real-batch checks with zero new real decisions, and 15 browser checks across five pages. The [milestone record](docs/v2/STAGE2_MILESTONE.md) describes the completion boundary; the [operating guide](docs/v2/STAGE2_USAGE.md) documents the command and field contract. Documentation examples use a separate synthetic fixture.

Target installation is recorded only in `docs/v2/STAGE2_INSTALLATION-2026-09-29.json`, written after installation and target checks succeed. The first-foundation receipt remains Stage 1 evidence. Actual artwork-only originals, independently verified selected product facts and exact owner decisions remain unresolved even though the code checks pass. No new real decision is inferred from the instruction to implement this stage.

## V2 first foundation — 2026-09-29

Status: first V2 foundation implemented and verified; broader V2 incomplete. These results cover the tested staging copy. The final full suite passed all 70 tests, including the unchanged 42 original cases. Independent QA completed nine focused regressions and test-guard review without blockers.

The candidate adds `v2 prepare`, `v2 status`, `v2 sources` and `v2 validate`, plus the selected-observation proposal fix. Current command usage and limits are in [docs/v2/USAGE.md](docs/v2/USAGE.md); ownership and release checks are in [the milestone record](docs/v2/MILESTONE.md).

The [portable V2 evidence record](docs/v2/VERIFICATION-2026-09-29.md) records the test results, preserved baseline hashes, real `Batch_001` preparation/rerun counts, browser checks and review outcomes. The strict quality hook passed 11 Python files; eight Markdown files were skipped because `markdownlint` was unavailable. Source-based documentation review is complete. Target installation is recorded separately by the root installer in `docs/v2/INSTALLATION-2026-09-29.json` after post-install checks succeed. Validation does not establish production templates or verified sources.

The root's earlier source comparison found 219 alternative-folder images byte-identical to the product photographs. Actual artwork-only sources remain a later production-review requirement. No new owner approvals, creative artifacts or publication are part of this code verification.

## SEO extension verification — 2026-09-27

Implementation target: `C:\Users\ahmed\Desktop\Framzia`. Verification used an isolated copy of that project and synthetic fixtures. CharmAdvisor was read only as a technical SEO reference.

- `python -X utf8 -B -m unittest discover -s tests -v`: **42 tests passed**, 26.985 seconds in the final verification run.
- Ruff `check --select F,E9 workflow.py framzia tests`: passed. Existing formatting style was retained.
- `python -X utf8 -B tests/browser_smoke.py --output .tmp/browser-evidence`: **12 browser page checks passed**, covering AR/EN, protected preview/public export, and 375/768/1440 pixel widths.
- Mobile Arabic, tablet Arabic and desktop English screenshots were visually inspected. No horizontal overflow; correct text direction, readable headings/links, loaded images and preserved artwork order.
- CLI help, Arabic slug suggestion and a complete synthetic audit/review/approval/preview/export journey passed.

New coverage includes exact-version approvals, separate language invalidation, missing translation/export blocking, stale brief refresh, duplicate canonical rejection, HTML metadata/heading/schema/alt checks, protected versus public robots markup, export/media fingerprints, source-preserving responsive images, decoded/encoded image limits, private-address/redirect rejection, incomplete HTTP bodies and unknown versus broken link states. Browser verification exposed excessive Windows preview-path length; previews and exports now use shorter top-level output paths.

The test fixtures contain synthetic colors, placeholder destinations and clearly labeled test decisions. They are not real artwork curation, product verification or owner approvals. The real inbox was empty when implementation began. No real content has been published.

### Optional browser verification

```powershell
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -X utf8 -B tests/browser_smoke.py --output .tmp/browser-evidence
```

Browser evidence is retained under `.tmp/seo-evidence-20260927/browser/` after installation. The script itself uses a separate temporary fixture workspace and does not approve real batches.

### Public-site observations

A read-only audit on 2026-09-27 confirmed a 301 HTTP-to-HTTPS redirect. The homepage still served the CMP coming-soon page with noindex, and robots.txt returned maintenance HTML. A valid sitemap index was observed at `https://framzia.com/sitemap_index.xml`, containing six sitemap references; this does not prove every listed content URL is indexable or verified. The saved audit is under `.tmp/seo-evidence-20260927/site/`.

Maintenance-page noindex was preserved intentionally. Search Console ownership, deployed page metadata, public article/media destinations and field Core Web Vitals still require real site/account validation. The backlink plan is documented; no outreach was sent. See SEO_STRATEGY.md for launch steps.

## Historical setup verification — 2026-09-15

Environment: Windows, Python 3.12, Pillow 12.3.0.

Nine integration tests passed using synthetic images and temporary workspaces. Eight pipeline tests passed in one run; the added watcher test passed separately.

Covered:
- Required approvals between sets, mockups and articles.
- Invalidation after article, source-image, proposal-order or mockup changes.
- Idempotent intake that preserves draft work.
- Rendering 3-, 4- and 5-piece layouts with source colors retained.
- Missing metadata allowed for proposals but blocked at set approval.
- Invalid selections and absent visual notes rejected.
- Corrupt files reported while usable images remain available.
- Folder watcher detects a new batch and generates review inputs without launching an agent.

The five-piece synthetic mockup was also visually inspected: frames fit within the canvas, order and spacing are consistent, and corner markers remain visible. The installed style is a simple front-facing wall visualization.

CLI help, compilation and empty-workspace status were checked. Real product curation, catalog links, article quality and final room styling remain to be reviewed using the first actual batch. No real product images or site content were changed.
