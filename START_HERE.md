# Start or resume Framzia production

**For owners completing setup:** follow the [user handbook](USER_HANDBOOK.md). Copy the [sanitized worksheet](examples/owner_setup_worksheet.md) to a new local `OWNER_SETUP_INPUTS.md` if you do not already have one, then fill your local copy. Preserve any existing answers. The filled file is private and excluded from source releases. These documents explain the account settings, artwork, measurements, room references and storage choices to supply. This page contains the agent's operating procedure.

The workflow supports Arabic and English articles for Egypt, separate exact-version approvals, protected previews and approved bilingual HTML exports. The [Stage 5 guide](docs/v2/STAGE5_USAGE.md) connects that editorial path to selected V2 artwork, templates and mockups. [Stage 6](docs/v2/STAGE6_USAGE.md) adds a bounded native OpenCode/Antigravity worker and local browser review; real runtime admission starts disabled. [Stage 7](docs/v2/STAGE7_USAGE.md) adds migration mapping, verified snapshots, restore and handoff checks. The real repeated-batch pilot still needs actual inputs and owner acceptance. Read [SEO_STRATEGY.md](SEO_STRATEGY.md) for metadata and live-site responsibilities.

## Repeatable process

The [local review guide](docs/LOCAL_REVIEW_USAGE.md) covers the current browser editors, exact review decisions, queue controls and recovery. Historical Stage 6 and Stage 7 receipts retain their dated scope.

1. Put images directly in `inbox/batch-001/`; use another folder for each new batch.
2. Optionally include `products.csv` using the columns in `examples/products.csv`. Missing metadata does not stop visual proposals; product IDs, names, links and listed sizes are required before set approval.
3. Open this workspace with any coding agent that can view local images. Give it this prompt:

> Read AGENTS.md and START_HERE.md. Run the Framzia workflow for new batches and continue existing work until my next approval is needed. Inspect the actual images, mix categories freely when visually cohesive, and show me the proposed sets.

4. Review sets, then mockups, then articles. The agent records each actual approval and resumes.

The local Python workflow does not require its own API key or vendor-specific SDK. Stage 6 model execution uses your separately authenticated native runtime, chosen model and explicit allowance. Markdown instructions and JSON state carry the workflow between agents. Agents that do not automatically load AGENTS.md must be told to read it.

## Runtime

On Windows, double-click `start.cmd` to start the local review app and open its webpage. The launcher chooses `.venv\Scripts\python.exe` when present, otherwise the installed `python`, and can be run from another working directory. Use `.\start.cmd --port 8870` for another port or add `--no-browser` to suppress opening a tab. It reuses only a responding Framzia server for this exact workspace. Keep the launcher's window open; Ctrl+C stops the server it started. Opening the app does not launch AI work.

Python 3.12 and Pillow 12.3.0 are installed on this workstation. For a fresh environment:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe workflow.py scan
```

On macOS/Linux, use `.venv/bin/python`. Subsequent examples use `python`; substitute the virtual environment executable as needed.

## V2 preparation and source/product review

The first V2 foundation is installed and verified; the broader V2 workflow remains incomplete. Its [milestone record](docs/v2/MILESTONE.md) and `docs/v2/INSTALLATION-2026-09-29.json` preserve the Stage 1 evidence. Stage 2 source/product review and selected-proposal readiness are implemented and [verified](docs/v2/STAGE2_VERIFICATION-2026-09-29.md). Its [milestone record](docs/v2/STAGE2_MILESTONE.md) distinguishes that result from actual owner review. Missing artwork-only originals did not prevent code completion, but still block actual production-source verification.

Stage 2 installation is recorded only by `docs/v2/STAGE2_INSTALLATION-2026-09-29.json`, created after successful installation and target checks. The Stage 1 receipt does not establish Stage 2 installation.

Run these commands from a workspace containing the V2 code and `inbox/Batch_001/`:

```powershell
python workflow.py v2 prepare Batch_001
python workflow.py v2 status Batch_001
```

Preparation snapshots original bytes and imports catalog fields, visual observations and decisions as unverified or historical evidence under `work/v2/`. Repeating preparation retains prior snapshots and review records. `preparation_complete: true` means intake is complete; `production_ready` remains false and no new approvals are recorded.

The [foundation guide](docs/v2/USAGE.md) gives source staging, exact-hash pair manifests and layout/proposal examples. `v2 sources` produces a batch comparison report. `v2 validate` checks declared geometry and dependencies; it does not render, inspect artwork or verify product availability.

Use the [Stage 2 operating guide](docs/v2/STAGE2_USAGE.md) to review an individual photo/master mapping, prepare and submit product facts, record actual approve/reject/request-changes decisions, and check a selected proposal. Start product-fact preparation with:

```powershell
python workflow.py v2 facts prepare Batch_001
```

The generated draft preserves imported catalog values as unverified candidates. Supply actual destinations, supported print sizes and physical measurements with dated evidence; keep unknown fields empty. Source and product decisions each require the exact individual `v2 review` hash, actual reviewer and actual decision evidence. The batch comparison hash from `sources` cannot be used for `decide`.

`v2 readiness` resolves the selected sources, approved fact versions and physical dimensions from saved records. Read `source_product_ready` and its blockers; `passed: true` alone is not readiness. With `--template-id`, it also reports the selected template/mockup and editorial requirements. Full `production_ready` stays false pending the later runtime and pilot stages. Source/product decisions do not approve the creative selection, mockup or language editions.

The alternative folder checked on 2026-09-28 contained 219 files byte-identical to the existing product photographs. It did not supply artwork-only masters. Keep historical decisions as history; importing them does not establish fresh owner consent.

## V2 artistic curation and review

Stage 3 implements reusable inspected observations, bounded context, agent-authored alternatives, visual comparison and exact-version creative feedback. Its [verification record](docs/v2/STAGE3_VERIFICATION-2026-09-30.md) covers synthetic decisions and real-batch context with zero new real inspections, candidates or creative decisions. See the [Stage 3 guide](docs/v2/STAGE3_USAGE.md) and [milestone status](docs/v2/STAGE3_MILESTONE.md). The installed Stage 2 receipt preserves the previous completed milestone; it does not establish Stage 3 installation.

The artistic workflow starts with an image-capable agent viewing the exact full images. It records concrete interpretation, uncertainty and exclusion reasons, then authors a small shortlist with different artistic ideas, artwork roles, hierarchy, room relationships and replacement challenges. Categories and palette similarity cannot replace that interpretation. The owner compares whole candidates and decides on the exact individual version shown.

The current product photographs can support provisional artistic comparison when identified as photographs with existing frames/shadows. Missing artwork-only masters and verified product facts do not prevent that provisional review. Creative approval remains separate from source/product readiness, measured templates, mockups, language editions and publication. Full production remains incomplete.

The legacy procedure below remains available. For existing submitted sets, changing an unrelated artwork note no longer changes that set's proposal version. Selected notes, membership, dimensions and arrangement determine the version that needs review. Returning to an intact saved version reuses its files; a decision applies only to its exact recorded hash.

## Automatic intake

```powershell
python workflow.py watch
```

Keep this running while dropping batches. It checks every five seconds and scans after two identical content snapshots. It generates contact sheets, inventory, draft files, and `work/NEXT_ACTIONS.md`. Ctrl+C stops it.

For large batches, finish copying before starting the watcher, or run `scan` after copying finishes. A pause during copying can produce an intermediate revision; subsequent changes invalidate it.

**The legacy watcher prepares files. It does not launch an AI agent or make visual selections.** An image-capable agent must inspect images and write proposals/articles. The separate Stage 6 worker uses an explicitly configured native runtime, finite allowances and a current image-capability probe. Its intake marker requires completed copying; a quiet interval is insufficient. No background process is installed or left running by setup.

## Batch requirements

- Supported files: JPG, JPEG, PNG, WebP, TIF, TIFF, directly in the batch folder. Nested image folders are not scanned.
- Batch names: 1–80 letters, numbers, underscores or hyphens, beginning with a letter or number.
- Image filenames can contain spaces or non-English characters; keep them stable.
- Optional products.csv columns: `filename,product_id,name,url,sizes_cm`.
- sizes_cm is width x height in centimeters, separated by semicolons: `30x40;45x60`. Orientation matters.
- URLs must be actual HTTPS product links on framzia.com. The CLI checks the hostname; the agent verifies real destinations and facts.
- The example CSV row is a placeholder, not real product metadata.
- The original categories-only CSV is retained as reference. The code does not use categories to select sets.

## Legacy agent procedure

### 1. Intake and inspect

```powershell
python workflow.py scan
python workflow.py status
```

Read work/NEXT_ACTIONS.md. The current review folder is `work/<batch>/<revision>/`. Inspect inventory.json for invalid files, duplicate images, resolution warnings and unmatched metadata. Corrupt images are excluded and reported; disclose or resolve these before claiming full batch review.

Open contact sheets AND every usable original with an image tool. Inspect details at a useful resolution. Record specific visual observations in proposals.draft.json for every usable image, including unused ones. There is no category-based grouping algorithm.

### 2. Write and submit proposals

The generated draft has visual_notes and an empty sets array. The following is a structural example; replace all IDs and observations with real ones:

```json
{
  "visual_notes": {
    "art-ID-A": "Concrete observations from viewing A",
    "art-ID-B": "Concrete observations from viewing B",
    "art-ID-C": "Concrete observations from viewing C"
  },
  "sets": [
    {
      "set_id": "set-001",
      "name": "Descriptive working title",
      "visual_rationale": "Visible relationships between these exact pieces",
      "room": "Living room",
      "spacing_cm": 5,
      "pieces": [
        {"artwork_id": "art-ID-A", "width_cm": 30, "height_cm": 40},
        {"artwork_id": "art-ID-B", "width_cm": 30, "height_cm": 40},
        {"artwork_id": "art-ID-C", "width_cm": 30, "height_cm": 40}
      ]
    }
  ]
}
```

Each set needs 3–5 distinct images. Exact duplicate source files cannot appear twice within a set. Repeated combinations and duplicate set IDs are rejected. Reuse across different sets is allowed by default; workflow_config.json controls this preference.

Use known sizes. If proposing provisional sizes, clearly tell the user. Approval is blocked until metadata lists the chosen sizes. Adding metadata creates a new batch revision: copy the draft into that new revision, check it against the new inventory, then submit again. Stable filenames retain artwork IDs.

```powershell
python workflow.py submit batch-001 work/batch-001/REVISION/proposals.draft.json
```

Replace REVISION with the folder reported by status. Submit creates a versioned proposal.json and review-board.png for each set. Open every board, refine if needed, and show the user the boards and rationales.

Submission replaces the active set list for that batch revision: include every set intended to remain active. Old versions are preserved. Remove rejected sets or revise them in the next submission; additional review_feedback fields may retain the user's comments. There is no separate rejection command.

### 3. Record real approval and render

Run the review command, inspect the files it identifies, and retain its content_hash while showing this exact version to the user. Only after explicit user approval:

```powershell
python workflow.py review batch-001 set-001 set
python workflow.py approve batch-001 set-001 set --expected-hash HASH_FROM_REVIEW --reviewer "User" --evidence "Paste the actual approval here"
python workflow.py render batch-001 set-001
```

Rendering refuses unapproved sets. Outputs in the current set folder:

- mockup.png: 2400 x 1400 master.
- mockup.webp: web export.
- arrangement.png: front-facing artwork-area crop.
- render.json: output fingerprints and renderer version.

The built-in template uses a horizontal row, neutral wall, dark frames, light matting and a simple shadow. Selected dimensions and spacing use a consistent pixel-per-centimeter scale; the wall is illustrative, not a measured room. Images are proportionally fitted with padding as needed, never stretched or cropped. EXIF orientation is respected and transparency is composited on white. Color-critical print proofing is outside scope.

Open all outputs and inspect identities, order, proportions, spacing, clarity, and cohesion. For declared V2 layouts and local room backgrounds, use the separate [Stage 4 workflow](docs/v2/STAGE4_USAGE.md); actual templates and selected mockups require their own review.

### 4. Article brief and drafting

After user mockup approval:

```powershell
python workflow.py review batch-001 set-001 mockup
python workflow.py approve batch-001 set-001 mockup --expected-hash HASH_FROM_REVIEW --reviewer "User" --evidence "Paste the actual approval here"
```

The configuration requires `article_languages: ["ar", "en"]` and `target_market: "Egypt"`. The default sales_mode is individual_products; do not invent bundle purchasing. The old article_language field is retained only for legacy compatibility.

```powershell
python workflow.py brief batch-001 set-001
```

Read each `articles/ar/article-brief.json` and `articles/en/article-brief.json`, inspect the approved mockup, verify product facts/links, and develop a distinct artwork/room-styling concept. Record the concept, language and paths in work/TOPICS.md before drafting. No question-keyword workflow is required.

Write article.md beside each brief and complete its metadata.json. Required metadata includes title, seo_title, meta_description, slug, canonical_url, og_image_url, image_alt, language and intent. Use actual intended website destinations; the templates leave unknown URLs blank. Include one H1, logical section headings, specific visual analysis, styling advice and clickable links to all included products. Record research sources. Do not invent materials, prices, stock or dimensions. A generated brief is not an article.

Audit and preview both editions, inspect the generated HTML, then show the appropriate edition to the user:

```powershell
python workflow.py seo set batch-001 set-001
python workflow.py preview batch-001 set-001 --language ar
python workflow.py preview batch-001 set-001 --language en
python workflow.py review batch-001 set-001 article --language ar
python workflow.py approve batch-001 set-001 article --language ar --expected-hash HASH_FROM_REVIEW --reviewer "User" --evidence "Paste the actual Arabic approval here"
```

Repeat review/approval with `--language en` using that edition's actual approval. After both are currently approved, `python workflow.py export batch-001 set-001` creates a versioned package of public HTML, metadata and compressed responsive images. Preview HTML retains noindex. No command publishes anything. The CLI checks content fingerprints and SEO structure; the agent and reviewer remain responsible for meaning, visual quality, factual verification and genuine consent.

## Changes and recovery

- Source image or product metadata changed: scan and review a new batch revision.
- Set composition, order, dimensions or visual notes changed: edit the draft and submit; changed content creates a new proposal version.
- Mockup changed outside the renderer: status reports a mismatch; render and review again.
- One edition's text or metadata changed: its old article approval no longer applies. Shared imagery/facts and language-link changes can affect both editions.
- Approval hash changed: show the new version and obtain a new explicit decision; do not substitute the new hash into an old approval.
- Missing or invalid SEO metadata: edit the language draft, rerun the audit and rebuild its preview.
- Article configuration changed: recreate the brief, revise the article as needed, and obtain approval again.
- "Current set approval is required": obtain and record real approval; never edit state to bypass it.
- "Batch changed": run scan and inspect the new revision.
- A crashed process can leave .workflow.lock. Confirm no workflow command is active before manually removing that single lock file. Do not delete work/ to recover.
- Only one agent should edit a draft at a time; CLI locking does not lock text editors.

## V2 Stage 4 templates and mockups

Stage 4 supports every count from **6 through 12 pieces**, including mixed sizes and multiple rows. The [Stage 4 guide](docs/v2/STAGE4_USAGE.md) describes local background/projection settings, deterministic full/detail images and separate template/mockup reviews. See its [milestone](docs/v2/STAGE4_MILESTONE.md) for verification and installation status.

Start an editable illustrative example with:

```powershell
python workflow.py v2 templates prepare Batch_001 --count 6
```

Use any count from 6 to 12. Edit the returned draft with actual references and evidence. The background's wall corners use output-canvas pixels; measured scale requires actual measurements. Sample templates remain illustrative until reviewed, and an approved illustrative template remains illustrative.

Submit the matching artistic candidate through Stage 3 before rendering. Its layout must equal the selected template's layout. `v2 mockups render` can produce a provisional preview; approval additionally requires current template, creative and compatible source/product decisions and actual selected clean masters. Existing product photographs are retained intact and explicitly labeled. Only record the owner's actual decision for the exact displayed review hash.

Use `v2 readiness BATCH PROPOSAL.json --template-id TEMPLATE_ID` for the selected pair. Template/mockup readiness remains separate from article/publication approval; full V2 production readiness stays false. The older legacy workflow and its exports are preserved.

## V2 Stage 5 bilingual editorial workflow

After submitting a V2 candidate and rendering it with its exact template, prepare selected bilingual briefs:

```powershell
python workflow.py v2 articles brief BATCH CANDIDATE TEMPLATE
python workflow.py v2 articles status BATCH CANDIDATE TEMPLATE
```

Use saved identifiers in place of the uppercase placeholders. Briefs contain the actual selected full/detail images, product facts, dimensions, room rationale, provenance and scale limitations. They report unresolved approvals without recording them. Write `article.md` and complete `metadata.json` in each returned language draft folder. A brief is not an article or image inspection.

The [Stage 5 operating guide](docs/v2/STAGE5_USAGE.md) covers draft SEO audits, immutable language submission, protected review, approve/reject/request-changes decisions and local bilingual export. Each decision uses the exact displayed review hash, the selected language and actual owner evidence. Both editions need intended canonical and social-image destinations before approval. Link all selected individual products and preserve illustrative scale labels.

Repeated brief preparation preserves article and metadata drafts. Changed shared facts, imagery or authority require `brief --refresh`, inspection and new submissions of both affected editions. Arabic-only wording affects Arabic; English behaves symmetrically. Canonical destinations affect both HTML editions because they share language links.

`v2 articles export BATCH CANDIDATE TEMPLATE` requires two current language approvals and intact reviewed artifacts. It creates a local indexable bilingual package; protected reviews retain `noindex,nofollow`. See the [Stage 5 milestone](docs/v2/STAGE5_MILESTONE.md) for verification and installation status. Export alone does not establish runtime configuration or real pilot acceptance, approve other articles or publish a site.

## V2 Stage 6 automation and browser review

Open existing V2 work in the loopback review application:

```powershell
python workflow.py v2 automation status
python workflow.py v2 automation serve --port 8765
```

Open `http://127.0.0.1:8765` locally; Ctrl+C stops the foreground server. The overview, queue and review inbox show saved work and actionable blockers. Inspect the exact full composition, required images and selected language edition before entering actual reviewer feedback. A stale or incomplete preview cannot confer consent. Arabic and English remain separate decisions.

For agent work, finish copying and then mark the batch explicitly:

```powershell
python workflow.py v2 automation complete BATCH
python workflow.py v2 automation plan BATCH
```

Replace `BATCH` with the saved batch identifier. Planning can expose work and missing inputs while execution is disabled. Before real model calls, the operator must supply an allowed model, finite usage policy, native executable and successful current image-capability probe. The [Stage 6 guide](docs/v2/STAGE6_USAGE.md) documents configuration, layout selection, bounded run/watch commands, pause/retry/recovery and exact-version review. See its [milestone](docs/v2/STAGE6_MILESTONE.md) and [verification record](docs/v2/STAGE6_VERIFICATION-2026-10-01.md) for code and installation evidence.

No real decisions, provider allowance or publication consent are inferred from installing this code. Preserve existing histories. Stage 7 migration/restore code and its retained rehearsals are installed; the operator still needs to supply real setup inputs, an external backup destination and exact-scope acceptance of a repeated-batch pilot. The [owner handbook](USER_HANDBOOK.md) explains those contributions.

## V2 Stage 7 migration, restore and handoff

Assess the current batch without importing or approving anything:

```powershell
python workflow.py v2 migration Batch_001
python workflow.py v2 pilot Batch_001
```

For a backup, use the [Stage 7 guide](docs/v2/STAGE7_USAGE.md) to create and verify a snapshot in a separate new destination. Restore preserves history and requires a fresh image-capability probe before runtime work. It never overwrites an occupied workspace. Preserve failed partial output and choose a new destination; do not delete canonical history or locks to force progress.

A cross-agent handoff is a fingerprint-bound description of saved work and next commands. Verify it against the current workspace before acting. It cannot approve content or replace actual image inspection. Pilot evidence must reference at least two real batches and owner acceptance of the entire exact tested scope. Same-disk and synthetic drills remain clearly labeled.

## Verification

```powershell
python -m unittest discover -s tests -v
```

Tests use synthetic images in temporary workspaces and do not alter real batches.

The optional browser smoke check in `tests/browser_smoke.py` creates a separate synthetic workspace and checks both languages at mobile, tablet and desktop sizes. It requires Playwright and Chromium; see VERIFICATION.md. It does not record decisions against real batches.
