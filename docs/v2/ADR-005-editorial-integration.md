# ADR 005: bilingual articles bound to selected V2 artwork and mockups

Date: 2026-10-01. Authorization: the owner requested Stage 5 of the V2 plan on 2026-09-30. Verification and installation are recorded separately in the [Stage 5 milestone](STAGE5_MILESTONE.md).

## Decision

Add a V2 editorial adapter to the existing Python, Pillow, local JSON and HTML workflow. Reuse the installed metadata schema, Markdown validation, SEO audit, localized HTML renderer and responsive image preparation. Keep the legacy article commands, histories and exports available. No runtime service, new dependency or publishing integration is introduced.

An editorial selection identifies one batch, submitted artistic candidate and template. Its shared input version records the exact rendered composition and details, source/product dependencies, creative and template authority, current mockup decision, product facts, selected dimensions, room rationale, scale and configuration. A bilingual brief exposes these inputs without generating prose or claiming image inspection. Preparatory briefs can report unresolved authority; approval and export require the current approved selected dependencies.

Keep editable Arabic and English drafts separate from submitted editions. Each submission snapshots one language's article and metadata against a shared input version. Repeat brief preparation preserves article and metadata drafts. Changed shared inputs require explicit `brief --refresh`; the operator inspects the change, revises the drafts as needed and submits both affected editions. This prevents approved prose from silently acquiring different imagery, facts or layout.

## Review and authority

Reuse the committed version and decision journals. A review binds a submitted language version, current selected dependencies, current locale destinations, output implementation, protected presentation files and predecessor decision history. `preview` and `review` provide the same protected presentation and exact review hash. Decisions require that displayed hash, language, reviewer and actual evidence. Rejection and requests for changes remain separate recorded outcomes.

Arabic text or ordinary metadata changes affect Arabic; English changes behave symmetrically. The two canonical destinations are shared because each HTML edition emits both language links. Selected facts, source bytes, layout, template/background, render, relevant authority or output implementation changes affect both editions. Unrelated products/observations and aliases for unchanged bytes are excluded from the selected dependency contract. Editorial changes do not change upstream creative, template or mockup decisions.

Both editions need their actual intended HTTPS canonical and Open Graph image destinations. The existing SEO checks require one matching H1, valid headings, localized metadata and references to every selected product. Passing structural validation does not verify a claim's truth, a destination's availability, writing quality or owner consent. The image-capable agent and owner still inspect the actual selected artwork, complete composition and readable details.

Every illustration retains its scale notice in review and export. Arabic layout changes text direction without mirroring artwork. An approved illustrative scene remains illustrative; it is not measured installation guidance. Individual product links remain the sales mode, and both languages address Egypt.

## Local export and recovery

A bilingual export requires two current approvals and intact reviewed presentations. Copy the reviewed media bytes, article Markdown, metadata and brief into a versioned local package; regenerate the public HTML from the approved state using the same output contract. Protected previews carry `noindex,nofollow`; public HTML is indexable. The package records intended social-image URL/file mappings, canonical and alternate-language destinations, structured metadata and responsive imagery.

Preserve earlier packages and verify their manifests. An unchanged intact export can be reused. Missing or altered records, snapshots, presentation files, packages or committed heads block authority. A repeated historical approval cannot replace a later rejection, and returning to earlier substantive content after an intervening version cannot revive its old approval. Read commands report problems without repairing authoritative history. Interrupted writes retain their journal state and can resume only with the exact pending request and unchanged original inputs.

## Completion boundary

This stage connects V2 selection and mockup authority to the bilingual local editorial path. It does not create real Batch_001 article approvals, fetch URLs automatically, upload content or publish a site. Stage 6 automatic execution/review application and Stage 7 migration/pilot remain separate. Full `production_ready` remains false even when a selected arrangement is ready for bilingual export.

See [Stage 5 usage](STAGE5_USAGE.md) for commands and failure recovery, and [SEO_STRATEGY.md](../../SEO_STRATEGY.md) for the shared editorial and live-site responsibilities.
