# V2 Stage 2: review sources, facts and selected readiness

Stage 2 adds review and decision commands to the [foundation](USAGE.md), with [implementation and integration verification complete](STAGE2_VERIFICATION-2026-09-29.md). Run them from the directory containing `workflow.py`; Python 3.12 and the project's requirements are the supported local setup. Use `python workflow.py --root DATA_ROOT v2 ...` for an isolated data workspace. All other file arguments and paths inside manifests must remain relative to that data root. See [milestone status](STAGE2_MILESTONE.md) for the scope; target installation is established only by `docs/v2/STAGE2_INSTALLATION-2026-09-29.json` after successful installation and target checks.

These commands record local operator evidence. They cannot establish that a source is a clean original, that a product claim is true, or that the owner consented. A general instruction to implement the stage is not a source/product decision. Do not copy the synthetic evidence used by tests into a real batch.

The [Stage 3 guide](STAGE3_USAGE.md) describes the implemented artistic observation/candidate workflow. Its creative decisions do not grant source/product approval, and this guide's source/product commands retain their own authority and histories.

## Prepare sources and choose the review identity

Finish copying the batch, then prepare it. Stage candidate artwork-only originals in a separate folder inside the data root. Preserve all original files. The foundation guide describes exact-hash pair manifests and ambiguous or identical-content candidates.

```powershell
python workflow.py v2 prepare Batch_001
python workflow.py v2 status Batch_001
python workflow.py v2 sources Batch_001 --masters source-inputs/Batch_001/masters --pairs source-inputs/Batch_001/pairs.json
```

The `sources` example requires the candidate folder and explicit pair manifest to exist. Omit `--pairs` only when you intend the foundation's filename/stem proposal matching. A different filename or hash does not prove a correct mapping; view both images and the original snapshots.

Both `source` and `product` review use the prepared product-photo SHA-256, not a product ID, legacy artwork ID or master hash. With the default data root, replace the photo path below with the actual prepared file:

```powershell
$photoPath = 'inbox/Batch_001/product-photo.jpg'
$photoSha = (Get-FileHash -LiteralPath $photoPath -Algorithm SHA256).Hash.ToLowerInvariant()
$sourceView = python workflow.py v2 review Batch_001 source $photoSha | ConvertFrom-Json
$sourceView | Select-Object review_hash, content_fingerprint, candidate_version, decision_status, can_approve, issues, review_path
```

When using `--root`, calculate `$photoSha` from the corresponding file in that data workspace and pass the same `--root` to every command. Open the returned `review_path`. The page shows the product photo and candidate master, full-snapshot links, exact hashes, provenance, issues and the decision history at that view. The HTML is saved locally and carries `noindex,nofollow`; it does not contain decision buttons or publish content.

`v2 sources` returns a batch comparison `review_hash`. **Only the individual `v2 review` hash is accepted by `v2 decide`.** `content_fingerprint` is a selected-content dependency; it is not the review token.

## Record the actual source decision

After showing that exact view and receiving a real decision, set `$reviewer` and `$evidence` to the actual reviewer and approval text or review reference. Keep `$sourceView` from the view that was shown; do not silently replace its hash if the command reports it is stale.

```powershell
python workflow.py v2 decide Batch_001 source $photoSha approve --expected-hash $sourceView.review_hash --reviewer $reviewer --evidence $evidence
```

Use `reject` or `request-changes` in place of `approve` when that is the actual decision, and record the feedback in `--evidence`. Both still require the exact displayed hash. Approval is blocked while `issues` is nonempty, including missing, ambiguous, identical-content or changed selected sources. Resolve ambiguous mappings through a new explicit pair manifest and rerun `sources`.

The result includes `decision_id`, `reviewed_at`, `record_path`, `history`, `idempotent` and `active`. Repeating the identical request returns the existing record with `idempotent: true`. Replaying an earlier request after a later decision returns `active: false`; it does not restore the older outcome. To change an outcome, obtain a new view and record the new explicit decision.

## Prepare and submit product facts

```powershell
python workflow.py v2 facts prepare Batch_001
```

The result supplies `draft_path`, normally `work/v2/Batch_001/product-facts.draft.json`, and per-identity `issues` and `catalog_issues`. The draft is editable. It contains `schema_version: 2`, `kind: "product-facts-draft"`, `batch` and a `products` list. Each record belongs to one prepared photo content identity; exact photo duplicates share one entry.

Preparation seeds catalog values as unverified candidates and preserves existing draft entries. It does not refresh or overwrite an entry you already edited. After changing the catalog or resolving a conflicting value, update the affected draft entry deliberately. You may submit a separate JSON draft containing only the affected products. At least one entry is required for submission; omitted products and their histories are retained.

If a preserved draft still contains a photo that is no longer in the prepared batch, submit a draft containing only current selected identities. Retain the old records as history; do not replace their identities to reuse an approval.

Each product entry requires all of these fields:

| Field | Contract |
| --- | --- |
| `source_sha256` | Exact prepared product-photo SHA-256. Do not change the photo/product association to reuse a decision. |
| `product_id`, `name`, `url` | Observed text, or `null` while unknown. Blank text remains incomplete. |
| `supported_print_sizes_cm` | A list of `{"width_cm": 30, "height_cm": 40}`-shaped objects; those numbers illustrate the shape only. Use actual supported dimensions or `[]` while unknown. Orientation matters. |
| `physical_variants` | A list of variants described below; use `[]` while unknown. |
| `optional_facts` | An object of named nonempty text facts, such as a material description, only when actually evidenced. Otherwise use `{}`. Reserved contract and decision names are not allowed. |
| `evidence` | An object keyed by the evidence groups below. Use `{}` while no observations are available. |

A physical variant contains `print`, `outer_frame`, `mat_cm` and `frame_cm`. `print` and a known `outer_frame` each contain positive finite `width_cm` and `height_cm`. A known mat or frame contains nonnegative finite `left`, `right`, `top` and `bottom` values. All measurements are centimeters. `outer_frame`, `mat_cm` and `frame_cm` may each be `null` while unknown. Unknown is not numeric zero.

The outer dimensions must equal the print plus the mat and frame borders on the corresponding sides. The variant's print must appear in `supported_print_sizes_cm`. Duplicate or conflicting variants for one print size are unresolved issues. A submitted candidate can remain incomplete, but it cannot be approved until its blocking issues are resolved.

Each evidence entry has exactly `text` and `observed_at`. Text must be nonempty and identify the actual observation or review reference. `observed_at` uses a valid `YYYY-MM-DD` date that is not in the future. The command records the later decision time separately as `reviewed_at`.

| Evidence key | Meaning |
| --- | --- |
| `identity` | Evidence connecting this exact photo to the observed product ID and name. |
| `destination` | Evidence that the actual URL represents that product. |
| `print_sizes` | Evidence for the supported print dimensions. |
| `physical` | Evidence for the entered frame, mat and outer dimensions. |
| `reachability` | Optional dated link-check observation; a reachable page alone does not establish product identity. |
| Each key in `optional_facts` | Its own evidence for the corresponding optional claim. |

The first four groups and evidence for every optional fact are required before approval. Imported alias conflicts appear in `catalog_issues` for review; select the actual values with evidence instead of treating imported alternatives as verified. These advisories are distinct from blocking `issues`.

For a nonempty URL, submission requires HTTPS, `framzia.com` or `www.framzia.com`, and a nonempty path. Credentials, unsupported ports, fragments, whitespace, backslashes and parent-path traversal are rejected. This is a syntax check: the command does not follow redirects, fetch a page or verify its product content. Preserve `url: null` until the actual destination is known. Existing explicit link-check commands are described in [the SEO contract](../../SEO_STRATEGY.md); Stage 2 never runs them automatically.

After editing the draft with observed values and evidence:

```powershell
python workflow.py v2 facts submit Batch_001 work/v2/Batch_001/product-facts.draft.json
$productView = python workflow.py v2 review Batch_001 product $photoSha | ConvertFrom-Json
$productView | Select-Object review_hash, candidate_version, decision_status, can_approve, issues, catalog_issues, review_path
```

Open the returned report, inspect the exact fact version and provenance, and obtain the owner's decision. Set `$reviewer` and `$evidence` to that product review's real evidence before recording it:

```powershell
python workflow.py v2 decide Batch_001 product $photoSha approve --expected-hash $productView.review_hash --reviewer $reviewer --evidence $evidence
```

The source and product decisions are separate. Approving one never approves the other. Resubmitting unchanged selected facts and catalog binding reuses the existing version. Changed facts, evidence or the selected catalog binding require a new version and review. Existing versions and decisions stay historical.

## Check a selected proposal

Create a V2 proposal with the layout, source, product, observation and assignment contract in [the foundation guide](USAGE.md#proposal-fields-and-dependencies). Replace its synthetic example identity with actual selected content before requesting readiness. A source assignment can identify a prepared photo or a master with a unique current photo/product mapping. An unresolved or ambiguous association blocks readiness.

Declared source records retain `review_status: "unreviewed"` and declared product records retain `verification: "unverified"`, even after a separate decision was recorded. The declaration validator rejects forged approval labels; readiness reads authoritative records from `work/v2/`.

For your saved proposal, replace `source-inputs/my-proposal.json` with its path relative to the data root:

```powershell
python workflow.py v2 validate source-inputs/my-proposal.json
python workflow.py v2 readiness Batch_001 source-inputs/my-proposal.json
```

| Result | Meaning |
| --- | --- |
| `passed: true` | The proposal declaration is valid and the command completed. This alone does not mean readiness. |
| `source_product_ready` | All selected mappings/facts have current approvals and compatible dimensions. |
| `source_product_blockers` | Missing, stale, ambiguous, incompatible or unapproved selected requirements. |
| `dependencies` | Each selected slot's resolved photo/master identity, product facts, candidate versions and decision IDs/status. |
| `fingerprints` | `shared` plus an entry for each present language, derived from the selected resolved evidence and proposal content. |
| `pending_languages` | Absent Arabic/English declarations. Presence is not article approval. |
| `production_ready: false` | Full V2 creative/template production remains a later stage, including when source/product readiness succeeds. |

Unsupported print dimensions and unknown or incompatible selected frame/mat/outer dimensions block readiness. Two different photo identities mapped to the same master cannot fill distinct slots. Declared facts cannot override the approved facts used by readiness.

Unselected products and unrelated observations do not change selected readiness fingerprints. Selected fact/source changes or changed current decisions do. A filename move retaining the same bytes can require a fresh displayed view without changing the stable selected mapping dependency. Arabic-only wording changes affect Arabic; shared changes affect both present editions. This V2 dependency calculation does not migrate the legacy renderer or article approval/export path.

## Read status and preserve history

`v2 status` retains foundation fields and adds `source_reviews` and `product_reviews`. Each has `total`, `decisions`, `approved`, `rejected`, `changes_requested`, `unreviewed` and `stale` counts for current prepared photo identities. `approved` counts currently usable approvals. `decisions` counts all saved decisions for those identities.

`new_approvals` counts Stage 2 approval records across both stages, including records subsequently reversed or stale. It is not the number approved by the status command or the number currently usable. `unverified_product_records` remains the imported catalog row count; those rows are not rewritten as verified. Use `product_reviews.approved` for current fact decisions. `unresolved_artwork_sources` counts prepared identities without current source approval.

The foundation's `source_review.current` describes freshness of the whole batch comparison report. Selected readiness uses the exact selected content and facts, so an unrelated batch change need not invalidate an unchanged selected approval. Run `prepare` after changed batch inputs as instructed by status, and create new source proposals where selected mappings changed.

Generated Stage 2 paths, relative to the data root:

| Path | Role |
| --- | --- |
| `work/v2/BATCH/product-facts.draft.json` | Editable fact draft. |
| `work/v2/BATCH/product-facts/PHOTO_SHA256/versions/VERSION.json` | Immutable submitted fact version. |
| `work/v2/BATCH/product-facts/PHOTO_SHA256/current.json` | Current fact-version pointer. |
| `work/v2/BATCH/reviews/STAGE/PHOTO_SHA256/REVIEW_HASH/review.json` | Immutable exact-view manifest. |
| `work/v2/BATCH/reviews/STAGE/PHOTO_SHA256/REVIEW_HASH/review.html` | Saved review report for `source` or `product`. |
| `work/v2/BATCH/decisions/STAGE/PHOTO_SHA256/00000001-DECISION_HASH.json` | First decision; later records increment the sequence. |
| `work/v2/BATCH/decisions/STAGE/PHOTO_SHA256/current.json` | Committed decision ID and sequence; must agree with the saved history. |

Only drafts are editable. Do not edit immutable versions, decisions, snapshots or current pointers. `review` creates saved artifacts and uses the mutation lock; it is not a read-only command. `status`, `validate` and `readiness` return results without writing workflow records. V2 mutations use `work/v2/.lock`.

## Failures and recovery

A well-formed readiness request can exit successfully with `source_product_ready: false`; read the blockers. Invalid input, a blocked approval, a stale decision view or damaged evidence exits nonzero with `Workflow error: ...`.

| Failure | Next action |
| --- | --- |
| `Stale review hash: selected inputs, candidate or current decision changed. Show a fresh v2 review.` | Generate and show the new view; obtain a decision for that view. Never attach old consent to the new hash. |
| `Approval blocked: ...` | Resolve the listed issues in the source proposals or editable fact draft, then submit/review again. Rejection or change feedback remains available. |
| `Product destination must be a safe HTTPS Framzia product URL.` | Correct the actual destination, or keep it null while unresolved; submission must not substitute an invented link. |
| `Source-photo identity is not in this prepared batch; run v2 prepare after changing inputs.` | Prepare the changed batch and select its actual photo identity. |
| `Product-fact version integrity failure; immutable facts were modified.` | Stop using that record and investigate from preserved evidence/backups. Do not change its hash to accept altered bytes. |
| Decision or product-fact history reports a missing, stale or incomplete committed head | Readiness is blocked. For a known interrupted publication, use only the exact retry described below. Otherwise preserve the files and investigate. |
| Missing snapshot/report or decision-history integrity error | Preserve the damaged state for investigation and recover only from verified evidence. Do not fabricate replacement approvals. |

For a known interrupted decision that saved one complete record before publishing its head, repeat the original `v2 decide` command with the same identity, outcome, review hash, reviewer and evidence. Recovery still checks that the original view is current. For a known interrupted fact submission, retry `v2 facts submit` with the original draft at the same relative path and with the same bytes. Recovery accepts only one matching pending version and its expected predecessor. Changed inputs or inconsistent versions stop recovery; do not edit a pointer, delete a later decision, or replace the original request with a new one to bypass the error. Status, review and readiness do not repair incomplete publication.

If a process crashed with a stale lock, verify that no V2 command is running before removing that single lock file. Keep all source files and historical records. Text-editor writes are not locked; coordinate one editor per fact draft and avoid changing inputs while a command runs.
