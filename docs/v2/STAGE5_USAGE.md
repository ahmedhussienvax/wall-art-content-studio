# V2 Stage 5: selected bilingual articles and local exports

Stage 5 connects a submitted V2 artistic candidate, its exact template and rendered mockup to Arabic and English articles for Egypt. It reuses the [SEO contract](../../SEO_STRATEGY.md), with separate editable drafts, immutable submitted editions and exact-language decisions. See [ADR 005](ADR-005-editorial-integration.md) and the [milestone](STAGE5_MILESTONE.md).

Run commands from the directory containing `workflow.py`. Replace `BATCH`, `CANDIDATE` and `TEMPLATE` with real saved identifiers. To use isolated data, place `--root DATA_ROOT` before `v2`; returned paths are relative to that root. The selected [Stage 3 candidate](STAGE3_USAGE.md) and [Stage 4 template/render](STAGE4_USAGE.md) must exist. Preparing code or briefs does not approve any content.

## Prepare and inspect the selected inputs

```powershell
python workflow.py v2 articles brief BATCH CANDIDATE TEMPLATE
python workflow.py v2 articles status BATCH CANDIDATE TEMPLATE
```

Brief preparation returns `shared_version`, language draft paths, `issues` and `eligible_for_approval`. It writes `article-brief.json` and an incomplete `metadata.json` under each language folder:

```text
work/v2/BATCH/articles/CANDIDATE/TEMPLATE/drafts/ar/
work/v2/BATCH/articles/CANDIDATE/TEMPLATE/drafts/en/
```

The agent writes `article.md` beside these files. The brief contains the selected candidate and room rationale, resolved product facts and links, selected dimensions, exact full/detail image references, provenance and scale limitations. Open the actual images; a brief or returned path is not image inspection. An unapproved render can support preparatory work, but reported source/product/creative/template/mockup blockers must be resolved before article approval or export.

Repeating `brief` preserves existing article and metadata drafts. It refuses to adopt changed shared inputs implicitly. After inspecting the current render, facts and authority, explicitly adopt a shared change:

```powershell
python workflow.py v2 articles brief BATCH CANDIDATE TEMPLATE --refresh
```

This versions the shared inputs and updates the generated briefs while retaining the article and metadata drafts. Check both drafts against those inputs, correct their prose as needed, and submit both editions again. Do not edit a generated brief or any committed history to bypass this step.

## Write both editions and metadata

Record the shared concept, language and draft paths in `work/TOPICS.md`. Write useful original Arabic and English articles about the selected artwork, its visible relationships and room-styling value. Modern Standard Arabic with natural Egypt-focused wording is subject to actual review. Include references to every individual product in the full 6–12-piece arrangement; do not invent bundle sales, materials, stock, prices or dimensions.

Each metadata file requires:

| Field | Required content |
| --- | --- |
| `language` | `ar` or `en`, matching the selected draft. |
| `title` | The title used by the article's single H1. |
| `seo_title`, `meta_description` | Localized search title and description. |
| `slug`, `canonical_url` | Readable slug and its actual intended HTTPS Framzia destination. Arabic and English destinations must differ. |
| `og_image_url` | Actual intended public HTTPS destination for the generated social image. |
| `image_alt` | Localized description of the selected composition. |
| `intent` | The artwork/room-styling purpose of the article. |

Optional `internal_links` entries have `url` and `anchor`. Add `author` only for an actual identified author. Complete both editions' canonical and social-image destinations before requesting either approval. These declarations do not prove that the pages or media are hosted; check the real destinations separately. Never copy synthetic fixture URLs or evidence into real work.

The supported Markdown subset covers headings, paragraphs, lists and inline links. Use one `#` heading matching `title`, then logical `##` and `###` sections. The engine supplies the selected images; unregistered inline images are unsupported. Preserve the scale limitation: an illustrative layout cannot establish measured room dimensions or installation instructions. Product measurements and room measurements are different evidence.

## Audit, submit and show the exact version

After writing both article files and metadata:

```powershell
python workflow.py v2 articles audit BATCH CANDIDATE TEMPLATE --language ar
python workflow.py v2 articles audit BATCH CANDIDATE TEMPLATE --language en
python workflow.py v2 articles submit BATCH CANDIDATE TEMPLATE --language ar
python workflow.py v2 articles submit BATCH CANDIDATE TEMPLATE --language en
python workflow.py v2 articles review BATCH CANDIDATE TEMPLATE --language ar
```

`audit` checks the editable draft's SEO and destination inputs. Read its errors and warnings; a passing audit alone is not approval readiness. `submit` snapshots that language's article and metadata with the current shared version; submission itself does not approve it.

`review` returns `review_path`, `preview_path`, `review_hash` (also `content_hash`), `subject_version`, `can_approve` and `issues`. `review_path` displays the exact token, selected version, eligibility/blockers and a link to the article at `preview_path`. `preview` accepts the same arguments and performs the same protected review operation. Both require a submitted edition. They show submitted content, not unsaved editor changes; draft drift is reported as a blocker. Invalid SEO can produce a protected blocked-review page so the owner can reject or request corrections.

Open the returned review page, article HTML and metadata. Inspect the full arrangement and every frontal detail, product references, Arabic RTL/English LTR layout, headings, writing and scale labels. Show that exact edition to the owner while retaining its review hash.

Only after the owner's explicit decision on the displayed Arabic version:

```powershell
python workflow.py v2 articles decide BATCH CANDIDATE TEMPLATE approve --language ar --expected-hash REVIEW_HASH --reviewer REVIEWER --evidence "ACTUAL_DECISION_TEXT_OR_REFERENCE"
```

The uppercase values are placeholders. Use the actual displayed hash, actual reviewer and genuine decision evidence. `reject` or `request-changes` records those outcomes with the same required flags. Obtain a separate English review and decision using `--language en`; an Arabic decision never supplies English consent. A general instruction to implement Stage 5 is not article approval.

## Check readiness and export locally

```powershell
python workflow.py v2 articles status BATCH CANDIDATE TEMPLATE
python workflow.py v2 articles export BATCH CANDIDATE TEMPLATE
```

Status reports each language's `decision_status` and `issues`, plus `editorial_ready`, `bilingual_export_ready` and export integrity problems. `editorial_ready` describes current language approvals; `bilingual_export_ready` also requires intact export history with no pending export request. The broader `v2 status BATCH` includes editorial selections. `v2 readiness BATCH PROPOSAL.json --template-id TEMPLATE` includes the selected editorial result; the standalone proposal must match the exact selected candidate content, not just its ID. A different proposal cannot borrow that candidate's article decisions.

Export requires both current approvals, unchanged drafts and shared dependencies, and intact reviewed presentations. It returns `export_path`, `manifest_path` and `export_version`. Packages are stored under `work/v2/BATCH/articles/CANDIDATE/TEMPLATE/exports/packages/`, keyed by the approved request. Earlier packages are preserved; an unchanged intact request returns its existing package.

Each package contains `ar/` and `en/` editions with `article.html`, `article.md`, `metadata.json`, `brief.json`, `media.json`, the exact reviewed `full.png` and per-slot detail originals, and responsive derivatives. `media.json` maps the intended `og_image_url` to the generated social-image file. Public HTML carries canonical/hreflang, social tags, BlogPosting schema, image dimensions and scale notices. Protected previews retain `noindex,nofollow`; approved public HTML is indexable. The package remains local: no upload, URL fetch or publication occurs.

Full `production_ready` stays false. Stage 6 runtime/review application and Stage 7 migration/pilot are still separate milestones, even when one arrangement is ready for local bilingual export.

## Changes and recovery

| Change or failure | Required action |
| --- | --- |
| Arabic wording or ordinary Arabic metadata changes | Audit, submit and review Arabic again. English wording remains independent. Apply the same rule symmetrically for English. |
| Either canonical destination changes | Recheck and review both editions: each HTML page uses both locale destinations. Submit the edited language first. |
| Selected facts, source bytes, layout, template/background, render or relevant decisions change | Inspect the change, explicitly refresh the brief, revise and submit both affected editions, then request new decisions. |
| Missing product references, invalid headings or metadata | Correct editable files, audit and submit again. Do not alter immutable editions. |
| `Stale article review` | Show a new current review and obtain a new decision; never substitute a new hash into old consent. |
| Missing/altered records, source blobs, presentation files or exports | Preserve the evidence and investigate the reported integrity failure. Do not rewrite heads, approvals or manifests to clear it. |
| Interrupted submission, decision or export | Preserve the journal and retry the exact pending request with its unchanged original inputs. Status/readiness do not repair history. |

Unselected products/observations and filenames aliasing unchanged bytes do not change an unaffected selection. Editorial edits do not revoke upstream creative, template or mockup decisions. Replaying an earlier approval cannot supersede a later rejection; returning to earlier substantive content after another version does not reactivate its old consent. Only one agent should edit a draft at a time; CLI locks do not lock text editors.
