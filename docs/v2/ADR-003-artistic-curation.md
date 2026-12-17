# ADR 003: Source-linked observations and artistic candidate review

Date: 2026-09-29.
Decision: implement the explicitly authorized third V2 code stage in the existing local Python workflow.
Implementation status and acceptance: [Stage 3 milestone](STAGE3_MILESTONE.md).
Operator workflow: [Stage 3 guide](STAGE3_USAGE.md).

## Context

The installed foundation and source/product review stages preserve exact image bytes, physical declarations and operator decisions. They do not yet provide reusable current inspection records or a review flow for artistically distinct alternatives. The owner's earlier feedback was that the trial combinations relied too heavily on color and geometry. That feedback calls for better visual interpretation and comparison; it does not identify the batch as the cause or approve a replacement set.

Actual artwork-only masters and verified product facts remain unavailable. Stage 3 must support provisional artistic review of the exact product photographs, including their photographed frames and shadows, without treating those files as clean masters. A creative decision must remain separate from source, product, template, mockup, article and publication authority.

## Decision

Keep the local Python/JSON/HTML architecture. Deterministic code prepares bounded context, validates submitted records, preserves versions and presents actual images. An image-capable agent inspects and interprets the artwork, authors alternatives and explains its choices. The owner reviews exact candidate versions. No color/category grouping algorithm or numeric taste score makes the artistic decision.

### Reuse explicit inspection evidence

Observations belong to a source content identity, not a filename or category. Each submitted observation records the exact source, inspector, inspection method/date, evidence, visible description, interpretation, suitability and uncertainty or exclusion reasons. A completed record documents an operator's stated inspection; a flag or populated prose cannot prove that inspection occurred.

Editable drafts remain separate from immutable observation versions. Historical imported notes retain their unverified provenance and cannot stand in for a new inspection. Reuse adequate observations when the source bytes and relevant interpretation are unchanged. Filename aliases and unrelated notes must not create unnecessary selected-observation changes; missing or changed selected bytes require attention.

Context is paginated and bounded. It returns selected image/snapshot references, aliases, available observations and relevant provenance rather than embedding every image or printing the entire batch. Groups organize inspection, not artistic eligibility. Agents may curate across inspected groups and must keep the whole composition in view when making a shortlist.

### Require agent-authored artistic alternatives

Candidates reuse the existing V2 proposal/layout contract. Counts follow declared slots, including supported 6/12-slot geometry, rather than a universal 3–5-piece rule. Geometry validates the declaration; it does not establish measured wall fit or actual product availability.

Every candidate needs an artistic idea, room relationship, hierarchy and eye movement, coherence and tension, distinctiveness, and a role and replacement challenge for each selected artwork. These are supplied interpretations, not generated labels. The replacement challenge explains what would be lost if a different piece with similar colors occupied that role.

Authoritative observations and selected source bytes participate in candidate versions. Inline proposal notes or approval labels cannot impersonate completed inspections. Incomplete reasoning and unavailable inspections remain visible issues. Comparisons use a small declared shortlist of distinct alternatives, with the actual complete images and a whole-candidate view before technical details.

Product photographs may be used provisionally when labeled accurately. Stage 3 does not crop out photographed frames, mirror an artwork, invent a clean-master mapping or produce a measured room mockup. Source/product readiness remains a separate result.

### Preserve exact creative decisions

Approve, reject and request-changes refer to the exact individual candidate view shown to the owner. They require reviewer identity and nonempty real evidence or feedback. The command must recalculate relevant inputs under the V2 mutation lock before publishing the decision.

Observation/candidate content versions and the exact review token serve different purposes. The token also binds the displayed current decision and provenance. Selected inspection, membership, arrangement, presentation or curatorial reasoning changes require the corresponding candidate version and review. Returning to earlier substantive content after an intervening version must not reactivate an old approval.

Versions and feedback preserve history. Identical submissions/requests reuse existing records; replay after a later reversal cannot restore the earlier outcome. Committed history must agree with saved records. Incomplete publication or damaged history blocks authority; read commands do not repair it. Recovery is limited to the exact pending request/version with unchanged original inputs.

### Keep readiness scopes separate

The existing source/product readiness result remains available. Stage 3 adds creative progress and resolves artistic authority from saved candidate/observation/decision records rather than inline declarations. Source/product evidence cannot approve artistic quality, and artistic approval cannot verify product facts or masters.

An editorial-only wording change does not create a new artistic candidate. Arabic and English retain their own editorial fingerprints. Full production remains false until later template/rendering stages exist and their required reviews are complete. The legacy renderer and article approval/export path are not migrated by this stage.

## Consequences

The workflow can preserve inspected knowledge and compare a few purposeful alternatives without pretending that deterministic grouping is artistic judgment. Actual images, roles and uncertainty remain visible to the owner, while hashes and provenance stay available for audit.

Implementation can be completed and tested with explicitly synthetic records. The subsequent real inspection and owner-comparison round still needs actual image viewing and real review evidence. Missing production masters/facts do not prevent provisional artistic discussion, but they continue to block production use. Agency state registration remains unavailable because `POSTGRES_PASSWORD` is not configured; local handoff and verification artifacts are the available evidence.
