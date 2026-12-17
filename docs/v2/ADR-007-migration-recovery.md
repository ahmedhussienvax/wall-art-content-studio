# ADR 007: verified workspace recovery and agent handoff

Date: 2026-10-02. The owner requested continuation through the V2 plan. This decision authorizes local implementation, verification and reviewed installation; it does not establish a real provider allowance, external backup location or owner content decisions.

## Decision

Retain the Python/Pillow application and portable local files. Add read-only migration mapping, manifest-backed snapshots, restoration into an unoccupied destination and verifiable handoff evidence. These operations preserve the saved workflow rather than reinterpret historical approvals.

Migration assessment uses the existing registry, preparation, review and export readers. It maps aliases and content identities, identifies missing or stale imports and reports unresolved production prerequisites. Its inventory checks detect concurrent changes; it does not call preparation or approval commands.

Workspace transfer uses an explicit versioned manifest of relative paths, sizes and SHA-256 values. Reject paths that escape the declared root, links, case collisions, overlapping source/destination trees, missing files and unexpected output. A bounded streamed copy preserves canonical code, input, history and export bytes while excluding documented transient and secret paths. Unreadable entries must fail the operation rather than disappear from the inventory.

Snapshot creation uses the existing workflow and V2 locks and refuses active or unresolved running work. Recheck the source inventory and contents before committing completion metadata. Restoration requires a new unoccupied destination. A failed partial output remains incomplete and cannot be presented as a verified restore; recovery must preserve the originals.

## Authority and portability

The handoff binds saved code and workflow references to a fingerprint. Its next commands and blockers guide another agent, but the agent must verify that the evidence still matches the current workspace. Changed or tampered evidence cannot authorize a mutation or decision.

Retain job attempts, runtime evidence and old decisions as history. Local process identifiers, executable locations and image probes cannot establish fresh runtime authority on another machine. Re-evaluate actual runtime readiness after transfer. No transfer operation launches the provider or records an approval.

A restore rehearsal on the same disk proves the tested transfer path only. Disaster recovery additionally needs an operator-selected external destination and a verified recovery exercise using that destination. The application does not select or purchase storage on the owner's behalf.

The snapshot excludes explicit cache/dependency/lock paths and named account/environment files; it does not attempt to discover credentials in arbitrary content. A new restore boundary invalidates copied probe authority without changing the historical probe. Completion metadata must bind the same restore nonce and manifest as that boundary. Incomplete, malformed or mismatched metadata blocks provider admission and retained-result application. Fresh successful capability evidence must bind to the valid completed boundary before runtime admission.

## Acceptance boundary

Code verification covers unchanged source/history/export bytes, synthetic repeated batches, isolated restore, stale handoff detection and an independent agent drill. Preserve the exact evidence hashes and state the environment used.

A real repeated-batch pilot additionally needs the configured image-capable runtime, finite usage policy, production references, actual inspection and separate exact-version owner decisions. Synthetic decisions cannot satisfy real pilot acceptance. Full production readiness remains false until the actual operating scope and required real evidence are established.

The optional pilot-evidence evaluator reads an exact operator-supplied scope, selected batch readiness, completed runtime work, snapshot/restore/handoff references and owner evidence. The acceptance hash binds every validated top-level evidence field except `owner_acceptance` and `content_hash`. This includes the schema, kind and synthetic marker alongside workspace/code fingerprints, operating scope, complete batch references and snapshot/restore/handoff references. Changing a selection or run cannot reuse acceptance merely because the scope description is unchanged. It checks current local records without recording an approval. A successful `accepted_scope_ready` result applies to that submitted scope only and exposes its `tested_scope_hash`; global `production_ready` remains false. Reviewer identity is operator-supplied and is not independently authenticated by local hashes.

The operating procedure is documented in the [Stage 7 guide](STAGE7_USAGE.md). Existing [Stage 6 runtime and review boundaries](ADR-006-local-automation.md) remain in force.
