# ADR 004: versioned wall templates and exact rendered reviews

Date: 2026-09-30. Status: implemented; final verification is recorded separately.

The owner authorized Stage 4 after Stage 3 installation and specified **6 through 12 pieces**. The installed V2 engine already validates layouts and stores source/product and artistic decisions. The legacy renderer only creates a front-facing row. This stage adds a separate V2 rendering path while preserving the legacy outputs and prior stage contracts.

## Decision

Use the existing Python, Pillow, local JSON and HTML architecture. A submitted template binds a declared V2 layout, immutable local background, origin/rights/evidence, frame/mat finishes, shadow settings, output preset and wall projection. Templates support every count from 6 through 12, mixed print sizes and multiple rows. Existing validators and smaller legacy arrangements retain their prior scope.

Represent the wall in its declared coordinate dimensions and map it to four ordered output-canvas corners. Front-facing placement preserves wall proportions; perspective uses a bounded planar homography. Validate geometry and resource bounds before expensive rendering. Fit complete source images proportionally without cropping, mirroring or guessing a clean master. Fit the room background proportionally as well, making its canvas offset explicit.

A render supplies a whole-composition image, per-slot frontal details and recorded projection geometry. Image files and local review HTML are hash-verified. The full view communicates placement; the frontal details permit inspection of complete content. Neither pixel coordinates nor a plausible room image proves physical scale.

## Separate authority and evidence

Template and mockup decisions have separate histories. A template decision covers its exact background, geometry, projection and finishes. A mockup decision additionally depends on its exact candidate, observed sources, current creative approval and compatible source/product authority. The actual selected artwork must be the approved clean master; approval of a mapping does not authorize rendering a framed product photograph as that master.

Provisional previews are allowed with visible blockers. Unknown provenance remains unresolved. An illustrative template can be approved as illustrative; only measured declarations with actual measurement evidence can support measured claims. No template/mockup decision grants article or publication approval, and full V2 production readiness remains false.

Reuse the committed journal implementation introduced in Stage 3 for immutable versions and append-only decisions. Decisions bind the exact stored review and predecessor history, checked against current inputs under the mutation lock. Missing/tampered artifacts or inconsistent heads block current authority. Exact pending requests can resume; ordinary reads never repair authoritative records.

Unchanged current submissions retain their version. A return to earlier content after an intervening version creates a new subject version and cannot revive an old decision. Relevant selected changes invalidate the affected review; unrelated source notes and language-only changes do not become artificial rendering dependencies. Existing source/product readiness remains readable without selecting a template; an optional template identifier adds the corresponding mockup result.

## Consequences and boundaries

The renderer works without a vendor SDK, network service or image-generation dependency. The seven example counts are editable illustrative drafts with a locally generated synthetic background. They are not supplied owner references or approved production templates.

Actual references, measurements, clean originals, selected product evidence and owner review remain required for real production use. This milestone does not add V2 bilingual editorial integration, an automatic job runtime, a web review application or publishing. See [Stage 4 usage](STAGE4_USAGE.md) for commands and [the milestone](STAGE4_MILESTONE.md) for verification status.
