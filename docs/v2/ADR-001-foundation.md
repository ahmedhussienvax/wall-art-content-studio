# ADR 001: Additive V2 foundation and targeted proposal updates

Date: 2026-09-28.
Decision: implement the authorized first code milestone in the existing Python workflow.
Verification status is recorded in [MILESTONE.md](MILESTONE.md). Exact input fields and command examples are in [USAGE.md](USAGE.md).

## Context

The installed bilingual workflow and its 12 current sets must remain usable. Its proposal hashes include every batch observation, so changing an unused note unnecessarily invalidates all sets. The product photographs also contain frames and shadows; they cannot automatically be treated as clean artwork. Catalog rows lack independent fact verification. Future 6- and 12-piece layouts need physical geometry and source identity that the legacy horizontal renderer does not represent.

## Decision

Keep the legacy engine and introduce a bounded V2 command namespace. Fix the observed submission issue directly. Store V2 preparation and source-review outputs under `work/v2/`; never rewrite legacy records to look like new approvals. No runtime service, queue, new approval command, publishing path or renderer migration is part of this milestone.

### Existing submission comparison

A candidate proposal contains only the observations for its selected artwork IDs. For an existing current proposal, verify its saved full digest and compare its meaningful selected payload with the candidate, retaining the batch/source revision in that comparison.

If they are equal, retain the literal existing proposal hash and all set files. The historical document may continue to contain global observations: do not rewrite it. A meaningful selected change creates a new version containing only selected observations. It never inherits an approval from a different hash. An unchanged active-set list is retained without rewriting it.

If the candidate's exact version already exists, reuse its saved proposal and review board after checking that they exist and the proposal digest is intact. Do not regenerate a historical board or overwrite the proposal when returning to that version. Missing or altered records fail with a recovery error.

### Additive command surface

Run commands from the Framzia root; `workflow.py --root` can select an isolated workspace.

| Command | Effect |
| --- | --- |
| `python workflow.py v2 prepare BATCH` | Snapshot current batch inputs and create/update a V2 registry with retained history. |
| `python workflow.py v2 status BATCH` | Report snapshot integrity, imported historical evidence and unresolved production requirements. |
| `python workflow.py v2 sources BATCH --masters PATH --pairs PAIRS` | Create exact-hash source-mapping proposals from a root-relative master folder and optional pair manifest. |
| `python workflow.py v2 validate ARTIFACT` | Check a versioned layout or proposal document and return geometry findings and applicable dependency fingerprints. |

`--pairs` is optional. Without explicit pairs, the source command may suggest only unambiguous exact filename/stem matches. Competing proposed master identities for aliases of identical photo bytes make every alias ambiguous. It must report ambiguity rather than choosing arbitrarily. Similar names or exact stems do not prove a product mapping.

V2 `--masters`, `--pairs`, artifact and pair-entry paths must be relative to the selected workspace, without `..`, drive prefixes, symlinks or junctions. Windows-anchored paths are rejected across platforms. Master traversal checks nested entries before descent, including empty linked directories. The global `--root` option selects that workspace and must precede `v2`. Source/output locations cannot overwrite inputs. V2 dispatch returns before legacy status generation so V2 preparation cannot rewrite `work/NEXT_ACTIONS.md` or legacy pointers.

### Source identity and provenance

- A source identity is bound to SHA-256 of the original bytes, independent of filename. Exact duplicates share identity and retain distinct aliases.
- Snapshot objects are create-only and checked against their recorded hashes. A mismatch is an integrity error; never repair it by silently accepting changed bytes.
- Input/preparation revisions retain prior aliases and review history. A moved unchanged file keeps its source identity; changed bytes become a new source identity.
- Imported catalog fields are unverified and keep origin/hash provenance. A listed size is not evidence of actual availability.
- Imported visual notes are legacy observations with their originating paths/hashes. Import is not a fresh visual inspection.
- Existing language decisions are historical records. Evidence describing an automatic review policy is not independently established owner consent.
- Photo/master matches remain source-mapping proposals. Identical photo/master hashes are unsuitable and excluded from proposals. This milestone provides no command that records source approval.

The actual alternative source folder supplied by the owner was checked by the root on 2026-09-28: all 219 images have the same bytes as `Batch_001`. It does not supply artwork-only masters. No master mapping is considered resolved by that folder. That source-review requirement does not block completing this code milestone.

The pair manifest is a versioned document with `schema_version: 2`, `kind: "source-pairs"` and a `pairs` array. Each pair names root-relative `photo` and `master` paths plus exact `photo_sha256` and `master_sha256` values. Changed bytes must be disclosed and cannot reuse the prior review digest. Reviews show both source images and hashes without cropping or changing the originals.

### Executable artifact validation

Artifacts have `schema_version: 2` and a `kind` discriminator. Python validates the actual shape, types and relationships when invoked through the CLI. A separate unused schema file is not a deliverable.

Layouts declare `layout_id`, a positive integer `version`, `units: "cm"`, `coordinate_origin: "top-left"`, wall geometry, scale semantics and individual slots. Count is derived from the slots rather than a hardcoded 3–5 limit. Each slot has `slot_id`, `x_cm`, `y_cm`, `print`, `outer_frame`, `mat_cm` and `frame_cm`. Print and outer-frame objects carry `width_cm` and `height_cm`; mat/frame borders carry `left`, `right`, `top` and `bottom` centimeter values.

Outer frame dimensions must equal the print plus its mat and frame borders. Gap checks use the shortest Euclidean distance between outer frame rectangles. Numeric dimensions must be finite and positive; coordinates, matting, frame borders and gaps are nonnegative.

Measured wall scale requires measurement evidence. An illustrative wall cannot claim exact installation fit. Geometric validity does not establish that a product's dimensions or an inferred room scale are verified.

Proposals include their layout, selected source records, one assignment per slot, source presentation/crop intent and artistic rationale. Product mapping may be absent/provisional at visual review; missing mappings and sizes remain production blockers. Declared incompatible print sizes are rejected. Editorial content is optional at this stage, because set review precedes mockup and article work.

Validation checks distinct declared source content identities, declared supported print sizes, complete and unique assignments, bounds, gaps and overlaps. It does not read source bytes, resolve registry membership or establish that two declared identities depict different artworks. Source hashes in a proposal are declarations; preparation and source review separately verify file bytes. A crop, when declared, uses normalized source fractions and is fingerprinted as intent; this command does not execute cropping. Synthetic tests cover 3, 4, 5, 6 and 12 slots; no production room template is implied by those fixtures.

### Dependency fingerprints

The shared dependency includes the proposal identity, name, rationale and room; selected source hashes, kinds and review status; selected observations; crop/presentation; selected product and physical facts; and the full layout with its ID, version, geometry and slot-to-artwork placement. Assignment records are sorted by slot ID before hashing, so reordering that JSON list alone does not change the dependency. Source aliases and optional source metadata do not enter the shared fingerprint. Unselected product records and unrelated observations do not participate.

For each present edition, its fingerprint includes the shared dependency and that edition's editorial payload. Missing editions are reported as pending and do not receive invented fingerprints. An Arabic-only wording change therefore leaves English unchanged; a shared fact change affects both present editions. The command computes these fingerprints for V2 documents and does not replace the installed bilingual engine's dependency implementation.

Passing validation is not an approval and does not make a production set ready. Required source mapping, product verification, artistic review and explicit version-bound owner decisions remain visible requirements.

## Consequences

This fixes a real legacy invalidation problem while preserving historical bytes. It provides callable preparation, review and validation for later integration. JSON remains portable and no paid provider or service is needed.

The existing renderer still uses its documented horizontal neutral-wall presentation. Source masters, V2 layouts and V2 fingerprints do not feed legacy rendering automatically. Production 6/12 templates and future acceptance transitions require their own implementation and exact-version owner review.
