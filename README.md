# Wall Art Content Studio

A local, review-gated production workflow built for the Framzia wall-art store: it takes a batch of artwork,
helps an AI agent curate it into sets, renders those sets onto wall mockups, and prepares
Arabic and English product articles with SEO markup. Nothing is exported until the owner has
approved the exact version.

**Engineering highlights**

- **Every decision is bound to content.** Approvals record a content hash and are rejected if
  the reviewed item changed (`--expected-hash`), separately for source facts, creative
  choices, templates/mockups and each language.
- **Wall mockup rendering** in pure Python/Pillow: templates for 3 to 12 pieces, mixed sizes,
  multi-row layouts and planar perspective (`framzia/v2/wall_*.py`).
- **Bilingual SEO output** with canonical, Open Graph and JSON-LD markup, one-H1 and
  product-link checks, and approval-gated HTML export.
- **A bounded agent worker** with a durable queue, draft leases, conflict detection and a
  loopback review app; real model runs start disabled and need an explicit call budget.
- **Recovery built in:** verified snapshots, restore to a new destination and a release
  manifest that refuses credentials, runtime data and caches.
- **Architecture decision records** for each stage in [docs/v2](docs/v2/ADR-001-foundation.md).

Built with AI coding assistants. I defined the requirements, review gates and acceptance
criteria. Artwork, production batches and owner inputs are not part of this repository.
Licensed under [MIT](LICENSE).

---

Owners supplying the remaining setup inputs should start with the [user handbook](USER_HANDBOOK.md) and [sanitized fill-in worksheet](examples/owner_setup_worksheet.md). Save a new local copy as `OWNER_SETUP_INPUTS.md` without replacing existing answers; the filled copy stays outside source releases. For command-level operating instructions, use [START_HERE.md](START_HERE.md).

For current browser setup, source/product editing, template authoring, bilingual drafts and worker-conflict recovery, use the [local review guide](docs/LOCAL_REVIEW_USAGE.md).

On Windows, double-click [start.cmd](start.cmd) to open the local app. Keep its window open while using Framzia; Ctrl+C stops the server it starts. To choose another port, run `.\start.cmd --port 8870`. Opening the app does not start model work.

Put each batch in `inbox/<batch-name>/`, then ask an image-capable coding agent:

> Read AGENTS.md and START_HERE.md. Run the Framzia workflow and continue until my next approval is required.

## Included

- Batch intake, image validation, contact sheets and draft manifests.
- Optional folder watcher: `python workflow.py watch`.
- Visual curation instructions that explicitly permit matching across categories.
- Versioned sets, review boards, content-bound approval records and resumable next actions.
- A Python renderer for 3–5 pieces on a simple neutral wall.
- Arabic/English article briefs, per-language SEO metadata, exact-version approvals and a topic register.
- Generated canonical/title/description/OG/JSON-LD markup, one-H1 and product-link checks.
- Protected responsive previews, compressed web/social images and approval-gated bilingual HTML export.
- Read-only link/site audits and interpretation of saved PageSpeed Insights results.
- V2 preparation, source-mapping reports, and declared layout/proposal validation. See the [foundation guide](docs/v2/USAGE.md).
- Stage 2 source/product review, immutable fact versions, exact-view decisions and selected-proposal readiness, with [integration verification complete](docs/v2/STAGE2_VERIFICATION-2026-09-29.md). See the [Stage 2 guide](docs/v2/STAGE2_USAGE.md) and [milestone status](docs/v2/STAGE2_MILESTONE.md).
- Stage 3 artistic curation and review is implemented and [verified](docs/v2/STAGE3_VERIFICATION-2026-09-30.md): bounded inspection context, source-linked observations and agent-authored candidate alternatives. See the [Stage 3 guide](docs/v2/STAGE3_USAGE.md) and [milestone status](docs/v2/STAGE3_MILESTONE.md).
- Stage 4 adds templates for every count from 6 through 12, mixed sizes, planar perspective rendering, full/detail images and separate template/mockup decisions. See the [Stage 4 guide](docs/v2/STAGE4_USAGE.md) and [milestone status](docs/v2/STAGE4_MILESTONE.md). Example templates are illustrative and require actual review.
- Stage 5 connects selected V2 candidates, templates and mockups to bilingual briefs, immutable language submissions, exact-language decisions and local public exports. The code is [verified](docs/v2/STAGE5_VERIFICATION-2026-10-01.md); see the [Stage 5 guide](docs/v2/STAGE5_USAGE.md) and [milestone status](docs/v2/STAGE5_MILESTONE.md) for the separate installation and real-review boundary.
- Stage 6 adds explicit completed intake, a durable queue, bounded native OpenCode/Antigravity draft execution and a loopback browser review application. See the [Stage 6 guide](docs/v2/STAGE6_USAGE.md), [milestone](docs/v2/STAGE6_MILESTONE.md) and [verification record](docs/v2/STAGE6_VERIFICATION-2026-10-01.md). Real runtime admission starts disabled.
- Stage 7 adds read-only legacy/V2 migration mapping, verified snapshots, restore to a new destination, handoff verification and an exact-scope pilot assessment. See the [Stage 7 guide](docs/v2/STAGE7_USAGE.md), [milestone](docs/v2/STAGE7_MILESTONE.md) and [verification record](docs/v2/STAGE7_VERIFICATION-2026-10-02.md). Code installation and synthetic drills do not complete the real repeated-batch pilot.

Visual selection and article writing require an image-capable agent. The legacy intake watcher does not start one; Stage 6 supplies a separate, explicitly configured foreground worker. Publishing is outside the installed commands.

## Confirmed editorial requirement

Every approved set needs Arabic and English articles for Egypt. The installed SEO extension tracks both independently and exports only currently approved editions. Topics derive from the artwork set, room styling and verified products. CharmAdvisor's question-keyword strategy is not imported. See [SEO_STRATEGY.md](SEO_STRATEGY.md) for all 18 requested rules, metadata/commands and live-site launch tasks.

## Files

- [Agent instructions](AGENTS.md)
- [Owner setup handbook](USER_HANDBOOK.md)
- [Sanitized owner input worksheet](examples/owner_setup_worksheet.md)
- [Operating guide](START_HERE.md)
- Architecture decision records: [ADR 001](docs/v2/ADR-001-foundation.md) to [ADR 007](docs/v2/ADR-007-migration-recovery.md)
- [V2 commands and artifact contract](docs/v2/USAGE.md)
- [Stage 2 source/product decisions and readiness](docs/v2/STAGE2_USAGE.md)
- [Stage 3 observations, candidate comparison and creative decisions](docs/v2/STAGE3_USAGE.md)
- [Stage 4 templates and mockups](docs/v2/STAGE4_USAGE.md)
- [Stage 5 bilingual editorial workflow](docs/v2/STAGE5_USAGE.md)
- [Stage 6 local automation and review](docs/v2/STAGE6_USAGE.md)
- [Stage 7 migration, recovery and pilot evidence](docs/v2/STAGE7_USAGE.md)
- [Preferences](workflow_config.json)
- [Product mapping example](examples/products.csv)
- [Verification record](VERIFICATION.md)
- [SEO contract, Search Console setup and backlink strategy](SEO_STRATEGY.md)

Requires Python 3.12 and Pillow 12.3.0; installation instructions are in START_HERE.md.

V2 records separate source/product, creative, template/mockup and language decisions. Preparation and declaration validation do not verify facts; selected readiness resolves the separate records. Stage 5 adds local bilingual editorial export, Stage 6 adds the bounded worker and local review surface, and Stage 7 adds migration, verified recovery and pilot evidence evaluation. Real runtime configuration, production inputs, an external backup exercise and exact-scope pilot acceptance remain operating requirements. The current evaluator keeps global `production_ready` false; `accepted_scope_ready` describes only a supplied and verified pilot scope.

Stage 2 target installation is established by `docs/v2/STAGE2_INSTALLATION-2026-09-29.json`, written only after successful installation and target checks. The foundation receipt remains Stage 1 evidence.

Stage 3 target installation is established separately by `docs/v2/STAGE3_INSTALLATION-2026-09-30.json`, written after the reviewed release and target status/context/legacy checks succeed. Its code verification does not establish real artwork inspection or creative approval.
