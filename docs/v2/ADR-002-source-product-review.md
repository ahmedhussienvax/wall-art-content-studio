# ADR 002: Source and product decisions with selected-proposal readiness

Date: 2026-09-29.
Decision: implement the explicitly authorized second V2 code stage in the existing local Python workflow.
Scope and verification status: [Stage 2 milestone](STAGE2_MILESTONE.md).
Commands and field contracts: [Stage 2 operating guide](STAGE2_USAGE.md).
Implementation and integration verification: [completed evidence record](STAGE2_VERIFICATION-2026-09-29.md). Target installation requires the separate successful `docs/v2/STAGE2_INSTALLATION-2026-09-29.json` receipt.

## Context

The [foundation](ADR-001-foundation.md) preserves input bytes and proposes photo/master mappings. Its declaration validator cannot establish that a proposed artwork has a usable master or verified product dimensions. Imported catalog rows remain unverified, and historical creative decisions do not approve new source mappings or facts. The supplied alternative folder contained copies of the product photographs, so actual artwork-only originals remain unavailable.

The owner authorized implementing Stage 2. That instruction authorizes the code, not any real mapping, product fact or creative decision. The code milestone can be completed while the owner's production inputs remain unresolved.

## Decision

Keep portable JSON and local HTML under `work/v2/`. Add product-fact drafts and immutable versions, individual source/product review views, append-only decisions, and a proposal readiness command. Retain the foundation registry, comparison reports and legacy pipeline. Do not promote imported status fields into decision authority.

### Review one source-photo identity

Both review stages use the prepared product-photo SHA-256 as their identity. A source review selects its proposed master from the saved comparison report. A product review selects facts associated with that photo, including the observed product ID. Review the images, candidate, provenance, unresolved issues and decision history together.

`v2 sources` still creates mapping proposals. Its batch comparison hash is not the token for an individual decision. `v2 review BATCH source PHOTO_SHA256` creates the individual view and returns the `review_hash` accepted by `v2 decide`.

A review view has three distinct identifiers:

| Identifier | Purpose |
| --- | --- |
| `content_fingerprint` | Stable selected mapping or fact content dependency. Source mapping content omits filename aliases and unrelated batch entries. |
| `candidate_version` | Exact candidate version. For facts, this identifies an immutable version with its predecessor and provenance. |
| `review_hash` | Exact displayed view, including current inputs, provenance and preceding decision history. This is the decision token. |

The decision command validates the saved report and recalculates the displayed view under the V2 mutation lock. A new request with an obsolete view fails. Changing a selected candidate or the current decision requires another review; changes to aliases can require a fresh view even when the selected content dependency remains unchanged.

Approve, reject and request-changes all require a reviewer and evidence or feedback. Approval also requires the candidate's blocking `issues` to be empty. A syntactically complete candidate is only eligible for a human decision. The command cannot establish that an operator actually inspected an image or that a statement is true.

### Keep decision history separate from candidate data

Decisions are immutable, sequential records linked to the preceding decision and the exact saved view. A committed head records the current decision ID and sequence and must agree with the saved history. Repeating the same request returns the existing record. Replaying an earlier request after a later decision returns history with `active: false`; it does not reactivate the earlier outcome. A changed decision needs a new view and a new request.

Current readiness requires an approved outcome whose selected content and candidate version still match. Missing or changed selected photo/master bytes block its use. Snapshot, version, review-report and decision-history integrity failures stop the operation instead of treating damaged records as approval.

An interrupted publication can leave one complete record that has not become the committed head. Read commands never repair it or grant readiness. Only an exact retry of the interrupted decision, with its original view still current, can publish that pending decision. Fact submission similarly allows an exact retry of the original draft path and bytes when one matching pending version exists. Different recovery inputs or inconsistent history require investigation; the commands do not discard records to resume an earlier approval.

Original catalog rows keep `verification: "unverified"`. Source-mapping proposals remain proposals. Source records declared in a proposal keep `review_status: "unreviewed"`, and declared products keep `verification: "unverified"`, including after an authoritative decision exists elsewhere. The readiness command reads those separate decision records.

### Submit facts incrementally

`v2 facts prepare` seeds one draft entry per prepared photo content identity, retaining imported provenance. Existing draft entries are preserved. `v2 facts submit` may submit only the entries being worked on; omitted entries and earlier versions remain available.

A candidate contains product identity, name, destination, supported print sizes, physical variants, optional facts and dated evidence. Unknown fields stay null or empty. Numeric zero for a mat or frame border means an observed absence of that border; it is not a default for missing measurements. Physical variants record print, outer-frame, mat and frame dimensions in centimeters.

Required evidence groups cover identity, destination, print sizes and physical dimensions. Each optional fact requires its own evidence. An optional reachability observation is distinct from product identity and destination evidence. The URL validator checks syntax and an allowed Framzia host; no Stage 2 command automatically fetches a page or verifies a commercial claim.

The immutable fact version binds the exact submitted values and the selected photo's catalog fields, with snapshots of the submitted draft and imported catalog provenance. A selected fact or catalog change creates a new version requiring review. Resubmitting unchanged selected facts and catalog binding reuses the existing version, even when another product changed.

### Resolve readiness from saved evidence

`v2 validate` remains a declaration and geometry check. `v2 readiness` first applies that contract, then resolves selected assignments against the prepared batch, actual source bytes, source mappings, fact versions and current decisions.

A proposal can identify the prepared photo or a master with a unique photo/product association. Every slot needs the matching observed product identity and compatible supported print, outer-frame, mat and frame dimensions. Two photo identities mapped to one master cannot fill distinct artwork slots.

Readiness returns each selected source/fact version and decision dependency. These dependencies exclude unrelated observations and products. The shared fingerprint includes the declared layout and selected presentation, selected observations, resolved source/product evidence and current decisions. Each present language adds only its own editorial payload to that shared dependency. This preserves Arabic/English wording independence without granting either language approval.

`passed: true` means the declared proposal was valid and the readiness calculation completed. `source_product_ready` reports the source/fact result. `production_ready` remains false because creative review, production templates and full V2 production approval require later work. Neither readiness nor the new decisions connect V2 layouts to legacy rendering or article export.

## Consequences

The workflow can collect and review exact evidence without changing original photographs, historical creative decisions or existing exports. Fact work can proceed in small groups, while status exposes source and product outcomes separately.

Local records document the operator's stated review; they do not supply missing originals, verify commercial truth or establish owner consent by themselves. Real use still needs the actual artwork-only masters, selected product destinations and measurements, and explicit evidence for each displayed decision. Agency database state remains unavailable because `POSTGRES_PASSWORD` is not configured; local artifacts are the available work evidence.
