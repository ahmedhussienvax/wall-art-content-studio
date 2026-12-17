# V2 foundation verification — 2026-09-29

Status: first V2 foundation implemented and verified; broader V2 incomplete. This record covers the authorized first code milestone in the tested staging copy.

Target installation is recorded separately by the root installer. The installer creates `docs/v2/INSTALLATION-2026-09-29.json` in the target only after the reviewed manifest, installation and post-install checks succeed. That receipt, when present, is the authority for installation status; this page reports staging verification only.

## Final checks

| Check | Result and attribution |
| --- | --- |
| Complete unittest suite | Root: 70 passed in 62.578 seconds; zero failures, errors or skips. Includes all 42 original cases. |
| Independent QA | Nine focused regressions passed in 10.152 seconds with zero failures, errors or skips. These are included in the 70-test suite. QA's test-guard review found no blockers. |
| Original test integrity | QA confirmed all eight original test files remain byte-identical in the baseline and implementation. |
| Protected file integrity | Root's pre-integration check matched all 933 target files and all 933 baseline files. The final real-batch run left all 913 protected implementation files unchanged. |
| Documented examples | Both literal JSON examples in [USAGE.md](USAGE.md) passed public `v2 validate`: one-slot layout and proposal, each with `production_ready: false`. |
| Documentation review | Source review completed against the parser, implementation and saved evidence. |
| Strict quality hook | 11 Python files passed; zero failed. Eight Markdown files were skipped because `markdownlint` was unavailable; Markdown lint did not run. |
| Root code review | All reported concerns were resolved; no remaining confirmed blocker for this bounded milestone. |

The full suite ran from the implementation workspace:

```powershell
python -X utf8 -B -m unittest discover -s tests -v
```

Confirmed fixes cover preservation when returning to an earlier proposal version, conflicting master suggestions for duplicate photo identities, checked nested paths, malformed stored records, invalid numeric/source metadata, stale source reviews after batch changes, and narrow-screen review layout.

## Actual Batch_001 evidence

The settled code prepared 219 image files with 217 content identities, retaining 12 legacy sets and 24 historical language decisions. It reported zero new approvals, 219 unverified product records and `production_ready: false`. Repeated preparation and source review preserved output bytes and modification times.

Reviewing the existing photograph folder as candidate masters classified all 219 identical photo/master pairs as unsuitable. This checked rejection behavior; it did not supply artwork-only source evidence. The final source-review hash was:

```text
e44ddb8354e985675a9d69bccb4a3677a36aab7eff098de460117a032b561095
```

At viewport widths 1440, 390 and 320 pixels, the source-review page loaded all 438 preview images, displayed 219 sections, and had zero page errors or overflowing figures. Keyboard access to snapshot links was checked, and `noindex,nofollow` remained present. Root visually inspected the desktop and 320-pixel screenshots and confirmed the mobile layout fix. This was report-layout verification, not artwork curation.

Detailed logs and screenshots remain in the agency's isolated review reports. Source records include `final-unittest.log`, `qa-resume.md`, `qa-resume-focused-final.log`, `qa-resume-baseline-tests.json`, `quality-gate.log`, `docs-cli-verification.json`, `resume-baseline-integrity.json`, `real-batch-verification.json` and `source-page-verification.json`.

## Completion limits

This foundation does not supply an approval-recording path, new room templates, an execution queue, a review application, automatic curation, renderer/editorial migration or publishing. Declared source hashes in validated proposals are not proof of actual source files or product identity.

The previously supplied alternative folder contained the same 219 product photographs. Actual artwork-only masters and exact mapping review remain requirements for later production work. Their absence does not block code completion. Historical language decisions remain preserved history and are not recertified owner consent.

Agency task registration could not persist because `POSTGRES_PASSWORD` was unavailable. Local file/test evidence is retained; no agency database persistence is claimed.
