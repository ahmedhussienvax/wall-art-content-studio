# V2 Stage 3: inspected observations and artistic alternatives

Stage 3 adds a local inspection and artistic-review workflow to the existing [source/product review](STAGE2_USAGE.md). Implementation and command verification are complete; see the [milestone record](STAGE3_MILESTONE.md) and [verification evidence](STAGE3_VERIFICATION-2026-09-30.md). Run commands from the directory containing `workflow.py`, or put `--root DATA_ROOT` before `v2` to select an isolated data workspace. Input paths remain relative to that root.

An image-capable agent performs the interpretation and authors the alternatives. The CLI stores evidence, checks declarations and presents the exact images. It does not curate by color/category, inspect on an agent's behalf or turn a populated record into proof of inspection.

## Prepare a manageable inspection group

Prepare current batch snapshots before requesting context:

```powershell
python workflow.py v2 prepare Batch_001
python workflow.py v2 observations context Batch_001 --limit 25 --offset 0
```

Context uses a default limit of 25, accepts 1–50 items, and returns `items`, `total`, `offset`, `limit` and `next_offset`. Continue with the returned next offset only when it is not null. The response provides image/snapshot references, aliases, observation status and provenance without embedding image bytes. Open the referenced full images; receiving their paths does not constitute inspection.

By default, context lists prepared photo identities in sorted order. Use `--identities` followed by the exact source hashes when revisiting selected current prepared photos or explicitly linked masters. A group is a convenient inspection size, not a category boundary or a proposed set. Inspect across groups and preserve the context of the whole composition when selecting alternatives.

The same bounded selection options apply to draft preparation:

```powershell
python workflow.py v2 observations prepare Batch_001 --limit 25 --offset 0
```

Work only on the returned editable draft. Imported legacy notes are unverified history, not completed inspection records. Reuse an adequate current observation when its exact image and interpretation remain unchanged; reopen the original when detail, uncertainty or a new curatorial question requires it.

## Record actual inspection

An observation draft has `schema_version: 2`, `kind: "observations-draft"`, the batch name and an `observations` list. Each observation contains:

| Field | Meaning |
| --- | --- |
| `source_sha256` | Exact source identity from the bounded context. |
| `inspector` | Actual agent or person who viewed the image. |
| `method` | `direct_image_view` for a completed direct inspection. |
| `inspected_at` | Actual inspection date in `YYYY-MM-DD` form; future dates are rejected. |
| `evidence` | Actual inspection reference or evidence; never a copied test approval. |
| `visual_description` | Specific visible content, composition and details. |
| `interpretation` | The image's character, atmosphere or possible compositional role, grounded in what was viewed. |
| `disposition` | `include`, `exclude` or `uncertain`; it is not a product/source approval. |
| `uncertainties` | A list of unresolved questions stated as text. |
| `exclusion_reason` | Actual reason to exclude an image where applicable. |

Unknown text, date, method and disposition values can remain null in a draft. Do not invent an inspection date, inspector or observation to satisfy a form. Include uncertainty and exclusion reasons rather than forcing every source into a set. Submit the completed editable draft through `v2 observations submit BATCH DRAFT.json`; the file path must be relative to the selected data root.

A saved inspection is the operator's stated evidence. Original snapshots and observation versions remain immutable. Neither a filename nor a catalog category establishes that the depicted artwork has been inspected.

## Author a few purposeful candidates

Candidates use the [existing V2 proposal and layout contract](USAGE.md#proposal-fields-and-dependencies). Their geometry declares intended positions and dimensions; it does not establish product availability or measured installation fit. A candidate can use current product photographs provisionally, with source/product verification still pending. Preserve the complete source images, including photographed frames or shadows. Stage 3 requires `crop: null` and does not mirror, extract or substitute an inferred clean master.

A candidate draft has `schema_version: 2`, `kind: "creative-candidates-draft"`, `batch` and a `candidates` list. Each entry contains:

| Field | Contract |
| --- | --- |
| `candidate_id` | Stable working identifier for this alternative. |
| `proposal` | A complete V2 proposal whose `proposal_id` matches the candidate ID. |
| `curation` | The supplied artistic explanation described below. |

Each `curation` object includes `idea`, `room_relationship`, `hierarchy`, `coherence`, `tension`, `distinctiveness` and `roles`. Explain the whole composition: its purpose, lead and supporting pieces, eye movement, rhythm, relationships and meaningful contrast. A matching palette alone is not the explanation.

`roles` is keyed by each selected source SHA-256. Each entry contains `role` and `replacement_challenge`. The latter answers what this exact piece contributes that a different image in similar colors would not. These are agent-authored interpretations, not text generated by the CLI. Null reasoning or missing authoritative observations leave the candidate incomplete; inline proposal notes cannot supply inspection authority.

Counts come from declared slots and valid geometry, including supported 6/12-slot declarations. A 12-slot fixture is not an approved production template. Do not repeat one source to fill a slot, or force all inspected images into the shortlist.

Submit the saved draft through `v2 candidates submit BATCH DRAFT.json`. Preserve prior versions and feedback. A meaningfully unchanged current submission reuses its version; changing selected observations, membership, layout, presentation or curatorial reasoning requires the affected candidate's new version and review.

## Compare before deciding

A shortlist has `schema_version: 2`, `kind: "creative-shortlist"`, `batch`, nonempty `title` and `reason`, and a `candidates` list of 2–6 distinct candidate IDs with distinct ideas. It names already submitted alternatives. Use `v2 candidates compare BATCH SHORTLIST.json` to create the local comparison.

View each candidate as a whole and inspect the individual images. Compare the artistic ideas, roles and room relationships, including uncertainty and feedback. The board is an arrangement/comparison aid; it is not a measured room mockup, approved template or proof of source/product readiness.

For the candidate being shown to the owner:

```powershell
python workflow.py v2 creative review Batch_001 CANDIDATE_ID
```

Keep the exact `review_hash` from that individual view. Only after an actual decision for that version, record it with the real reviewer and evidence:

```powershell
python workflow.py v2 creative decide Batch_001 CANDIDATE_ID approve --expected-hash REVIEW_HASH --reviewer REVIEWER --evidence "ACTUAL_DECISION_TEXT_OR_REFERENCE"
```

These uppercase arguments are placeholders for the observed candidate, displayed hash and actual owner evidence. Use `reject` or `request-changes` for the corresponding real feedback. Do not replace a stale review hash with a newer one while reusing consent for the earlier view.

If a decision fails with `Stale creative review: show the current candidate, inspections and decision before deciding.`, run the individual review again, show that current view to the owner and obtain a decision for it. A context limit outside 1–50 also fails explicitly; choose a valid limit and continue with the returned offset.

Creative approval applies to the displayed artistic candidate only. It does not grant source/product, template, mockup, article or publication approval. A general instruction to implement Stage 3 is not a creative decision.

## Revisions and separate readiness

Keep content versions separate from the exact review token. The review token also binds current displayed decision/provenance. Editing selected source-linked observations or candidate content requires renewed review of the affected candidate. Unselected changes and filename moves retaining identical bytes should preserve unchanged selected candidate content. Returning to older content after an intervening candidate version cannot silently revive its historical approval.

Use the existing `v2 readiness BATCH PROPOSAL.json` with the candidate's standalone `proposal` object, not the outer candidates draft. The matching `proposal_id` identifies its saved creative candidate. The source/product results remain separate from `creative_ready`, `creative_blockers`, `creative_dependencies` and `creative_fingerprints`.

An editorial-only change does not revoke artistic approval. Creative readiness returns shared and present Arabic/English fingerprints without treating a language declaration as an approved article. Full `production_ready` remains false; measured templates and later rendering/editorial production still require their own implementation and review.

## Preserve records and recover carefully

Observation histories are stored under `work/v2/BATCH/observations/SHA`. Creative candidate and decision histories are under `work/v2/BATCH/creative/candidates/ID` and `work/v2/BATCH/creative/decisions/ID`. They use committed `current.json` records and immutable numbered versions. Editable drafts are separate from those records.

Read commands must not repair authoritative history. Missing records/heads, rolled-back pointers, altered snapshots or interrupted publication block current authority. Retry only the exact pending submission or decision while its original inputs remain current. If history is inconsistent or the original inputs changed, preserve the evidence and investigate instead of deleting records or rewriting pointers.

Identical repeated decisions return their existing result. Replaying an older request after a later reversal cannot reactivate it. Avoid concurrent text-editor changes to the same draft; CLI locking does not lock editors. Preserve original images and all historical decisions.

## Continue to Stage 4

The [Stage 4 guide](STAGE4_USAGE.md) adds template and mockup rendering/review for 6–12 pieces. It uses the submitted artistic candidate and separate source/product authority. Template geometry must match the candidate; template or mockup approval cannot replace the creative decision described here.
