# Framzia owner setup handbook

Use this handbook to supply the remaining account settings, artwork, product facts, room references and storage choices needed to run Framzia V2 with your real products.

**Start with the [sanitized worksheet](examples/owner_setup_worksheet.md). Save a new local copy as `OWNER_SETUP_INPUTS.md` if you do not already have one; never replace existing answers. Fill that local copy, which is excluded from source releases.** It is a worksheet for you and your agent. You can enter plain text and existing file or folder paths; the agent prepares the technical configuration and review records. The application does not automatically read this worksheet.

## Start here

1. Open the worksheet in a text editor, replace the bracketed prompts with your answers and save it. You can also send numbered answers to your agent to enter for you. Fill the sections you can answer now; write **unavailable** or **ask the agent to help** where needed. Keep passwords and API keys in the provider's sign-in flow.
2. Start with a manageable selection of real artworks. The pilot eventually needs at least two distinct real batches; you can supply the first batch before the second.
3. Tell your agent: “Read AGENTS.md, USER_HANDBOOK.md and my completed OWNER_SETUP_INPUTS.md. Apply the supplied setup choices to the listed batches, preserve the originals, validate the inputs and show me each required review. Use only the model and allowance I explicitly supplied. Report any remaining item that needs information from me.”
4. Review the resulting artwork and language editions as they become available. Completing the worksheet supplies setup information; content approval happens when you inspect a particular result.

You do not need to calculate hashes, write layout JSON or assemble pilot evidence yourself.

## What is already available

The workflow code, local review application, and backup/restore commands are installed. The [Stage 6](docs/v2/STAGE6_MILESTONE.md) and [Stage 7](docs/v2/STAGE7_MILESTONE.md) records describe those releases.

Checks on **2026-10-03** found:

| Component | Current position | Your next contribution |
| --- | --- | --- |
| Python and OpenCode | Python 3.12.10 runs the workflow. Native OpenCode 1.18.34 is installed, but Framzia currently discovers its unsupported shell launcher. | Choose the account/model and allowance below. The agent can configure the native executable path. |
| Model execution | Disabled; no model or usage policy selected, no image probe, zero recorded runtime calls. | Worksheet section 1. |
| Existing artwork | `Batch_001` has 219 files and 217 distinct contents; no current V2 source or product approvals. | Clean artwork originals, product evidence and the pilot selection in sections 2–3. |
| Room and article inputs | Real setup still needs room/layout references and intended article/image destinations. | Sections 4–5. |
| Recovery and pilot | Recovery code is installed; no accepted real pilot scope is recorded. | Storage choices in section 6 and actual reviews in section 7. |

These are dated observations. Use the status checks at the end of this handbook after setup changes.

Use the [local review guide](docs/LOCAL_REVIEW_USAGE.md) for browser draft editing, template previews, separate language decisions and conflict recovery.

## 1. Choose your AI account, model and allowance

Fill [worksheet section 1](examples/owner_setup_worksheet.md#1-model-account-and-allowance).

Choose OpenCode CLI or Antigravity CLI in Setup & Diagnostics, provide the exact model identifier and confirm native sign-in. OpenCode uses `provider/model`; Antigravity uses a native identifier such as `gemini-3.8-flash-medium`. Choose a model that can inspect images. A model list does not prove account access or image capability; Framzia checks the configured runtime with its own image probe.

For Antigravity, `agy models` lists installed native model identifiers. Use the native runtime's own sign-in controls. For OpenCode, use the installed native executable's `auth login` and `models` commands. If discovery fails, ask the agent to locate the actual `agy.exe` or `opencode.exe`. Put only the backend, model identifier and sign-in status in the worksheet; keep credentials in the native runtime. See the [Antigravity guide](docs/v2/ANTIGRAVITY_RUNTIME_USAGE.md) for its separate configuration and probe requirements.

Choose an explicit usage policy:

| Policy | What you supply | What it controls |
| --- | --- | --- |
| `calls-only` | A maximum total call count and maximum calls per run. | Bounds attempted runtime calls. |
| `reported-cost` | Both call limits plus a positive USD allowance. | Also checks retained provider-reported cost before admitting another call. Missing cost reports block further admission until resolved. |

The total allowance covers retained attempts across this workspace, including image probes, retries and later runs. It is not a fresh daily allowance. The total call count must be 1–10,000 and calls per run 1–20. A reported-cost allowance must be greater than zero and at most USD 10,000. Pick values you actually permit; the generated defaults are not your permission.

Local usage controls are not a hard provider billing cap. Use your provider's account controls if you need a billing limit. Allow room for the initial probe and a fresh probe after a restore before authorizing further runtime work there.

**The agent prepares:** a complete configuration from `v2 automation config-template`, the native executable path, your chosen model and limits, then the bounded probe within your explicit allowance. Other technical limits can use the documented defaults unless you specify constraints.

Runtime runs service the shared queue, so the agent must check queued work against the permitted batch names in your worksheet before execution.

**Complete when:** `v2 automation status` reports `runtime.ready: true` with your chosen model and a current successful probe. Configuration alone is insufficient. Technical instructions: [runtime setup](docs/v2/STAGE6_USAGE.md#configure-the-single-runtime).

## 2. Supply the artwork for two real batches

Fill [worksheet section 2](examples/owner_setup_worksheet.md#2-pilot-batches-and-original-artwork).

For each intended artwork, provide its product/listing photograph and the separate clean artwork original showing the same design. The clean original should contain the artwork itself, without a photographed room, surrounding frame or cast shadow. Preserve the files you received from the artist or supplier.

Give the agent the existing folder paths and a file-to-product mapping. Identify each file by its path relative to the supplied folder, including any subfolders and its extension. You may reuse `Batch_001` as one pilot batch after its missing inputs are resolved. Choose another distinct real batch for the repeated-batch pilot. A small batch needs enough different usable artworks for its intended 6–12-piece layout.

The agent stages copies using this structure; the example batch names are placeholders:

```text
Framzia/
  inbox/<batch-name>/                     product photos, directly in this folder
  source-inputs/<batch-name>/masters/     separate artwork-only originals
```

Supported intake formats are JPG, JPEG, PNG, WebP, TIF and TIFF. Batch photos must be directly in the batch folder; the master folder can contain subfolders. Batch names use 1–80 English letters, digits, underscores or hyphens, beginning with a letter or digit.

Confirm that the source folders you supply are complete and will remain unchanged while the agent copies them. After its staging copies into Framzia are finished, the agent prepares the batch, records the completion marker and builds the photo/master comparison. Where filenames differ, your mapping helps the agent prepare explicit pairs.

**Complete when:** the agent shows the actual photo/original pairs, resolves mismatches, and records your decision for each selected source. Different filenames do not establish a correct match. The selected proposal must subsequently pass its source/product readiness check.

If clean originals are unavailable, say so. Product photos can support explicitly provisional artistic comparisons; approved clean-master production still needs the separate originals. Recopying the same photograph does not supply them. Details: [source staging](docs/v2/USAGE.md#stage-candidate-artwork-only-masters).

## 3. Supply product facts and measurements

Fill [worksheet section 3](examples/owner_setup_worksheet.md#3-product-facts-and-measurements), repeating the product record for the artworks in your intended selection.

Provide the product ID, name, actual HTTPS product page on `framzia.com` or `www.framzia.com`, and supported print sizes in centimeters. Identify the listing photograph and matching clean original. For every size you intend to use, supply:

| Measurement | What to measure |
| --- | --- |
| Print width and height | The artwork's print dimensions, keeping its orientation. |
| Mat borders | Left, right, top and bottom widths around the print. |
| Frame borders | Left, right, top and bottom frame widths beyond the mat. |
| Outer width and height | The overall framed dimensions. |

For example, a 30 × 40 cm print with 2 cm mat and 1 cm frame borders on every side has outer dimensions of 36 × 46 cm. This is arithmetic only, not a claim about any Framzia product. Use zero for a genuinely absent border and **unknown** for an unmeasured one.

Attach a dated source or observation for four groups: product identity, the product destination, supported print sizes, and physical measurements. A supplier specification, product page or measured record should identify what it establishes. Use the actual observation date. Any optional claim, such as material or finish, needs its own evidence.

You can give these facts as worksheet records or point to an existing supplier document. The agent transfers them into the editable product-facts draft and reports inconsistencies. You do not need to verify the entire catalogue before choosing a small pilot scope.

**Complete when:** you have reviewed the selected fact records and the selected proposal reports `source_product_ready: true`. Entering catalogue values alone does not establish verification. Details: [product facts](docs/v2/STAGE2_USAGE.md#prepare-and-submit-product-facts).

## 4. Choose two room styles and layout references

Fill [worksheet section 4](examples/owner_setup_worksheet.md#4-room-styles-and-layouts). The V2 plan calls for two initial room styles.

For each style, provide a room description, a local background image or reference path, the source and permission to use it, and a preferred arrangement of **6–12 pieces**. A sketch or reference image is sufficient for the agent to begin preparing the layout; you do not need to specify JSON coordinates.

Add preferred rows, spacing, frame/mat colors and any furniture or wall constraints. Use actual product sizes from section 3. Choose either:

- **Measured:** provide the wall dimensions and actual measurement evidence.
- **Illustrative:** allow a styling visualization with assumed room dimensions, clearly labeled as illustrative.

Product measurements remain required for the selected products even when the room is illustrative. Tell the agent whether you want a straight-on or angled room view; it prepares the projection.

**The agent prepares:** the layout, room template, artistic alternatives and rendered full/detail views from your inputs.

**Complete when:** you have separately reviewed the template, creative selection and final mockup; the selected report shows `template_mockup_ready: true`. Illustrative examples remain illustrative after approval. Details: [templates and mockups](docs/v2/STAGE4_USAGE.md).

## 5. Provide Arabic and English destinations

Fill [worksheet section 5](examples/owner_setup_worksheet.md#5-article-and-image-destinations) for each selected arrangement before automated article drafting.

The existing setup uses Arabic and English for Egypt, with links to individual products. Provide:

- The intended full Arabic article URL.
- A different intended full English article URL.
- The intended full HTTPS social-image URL for each edition.
- Any real author credit and relevant existing internal links you want used.

A canonical URL is the preferred public address of the article. The social-image URL is the address intended for the generated preview image used when the article is shared. These can be planned destinations before hosting, but they must match your site's intended routes. If the title is not chosen yet, provide your confirmed routing conventions and finalize the exact addresses with the agent before drafting.

**The agent prepares:** both articles, titles, descriptions, image descriptions and metadata, using the selected artwork and verified product facts. It places your destinations in each language's `metadata.json` and runs the audits.

**Complete when:** you have inspected and separately approved both language editions, their status reports `editorial_ready: true`, and the local bilingual export is generated successfully. Website upload and launch remain separate work. Details: [bilingual articles](docs/v2/STAGE5_USAGE.md).

## 6. Choose backup and restore locations

Fill [worksheet section 6](examples/owner_setup_worksheet.md#6-backup-and-restore-locations).

Choose a filesystem location outside the Framzia project for backups, preferably on an external disk or mounted network storage. Provide the actual absolute parent-folder path and identify the storage medium. A cloud dashboard URL cannot be passed to the snapshot command.

Also identify a parent folder for a restore test outside the original project. The agent creates a new, unused snapshot directory and a separate new restore directory. An existing restore destination, including an empty directory, is refused.

**The agent prepares:** a verified snapshot, restore test and handoff records after workers and editors are idle. It preserves originals and saved history, checks the copied files and verifies the handoff from the restored workspace. A restored runtime needs a fresh permitted image probe before it runs.

**Complete when:** the snapshot and restored files verify, the handoff matches, and the chosen external storage has actually been exercised. A same-disk test establishes local recovery only. The program keeps `external_backup_verified: false`; retain the actual destination and recovery evidence rather than expecting a path choice to change that flag.

If external storage is unavailable, record that explicitly so a local rehearsal and the outstanding external backup can be reported accurately. Details: [snapshot and restore](docs/v2/STAGE7_USAGE.md#create-and-verify-a-snapshot).

## 7. Review the results and accept the real pilot

Fill the reviewer details in [worksheet section 7](examples/owner_setup_worksheet.md#7-reviewer-and-pilot-scope). Actual decisions happen later, against the results you see.

On Windows, you can also double-click `start.cmd` in the project folder. It opens the webpage after checking the app and workspace. Keep its window open while reviewing; Ctrl+C stops the server it starts. If the port is occupied by another app or workspace, use `.\start.cmd --port 8870` from PowerShell.

To start the application directly from a PowerShell terminal in the Framzia project:

```powershell
python workflow.py v2 automation serve --port 8765
```

Open `http://127.0.0.1:8765` on the same computer. Leave the terminal running while reviewing; Ctrl+C stops it. Opening the review application does not start model work.

Use the review inbox to inspect the available source, product, creative, template, mockup and article records. Enter your reviewer name and actual feedback, then choose approve, reject or request changes. Inspect the complete composition and required detail images. Arabic and English need separate decisions.

If a view becomes stale, refresh and inspect the new version before deciding. Your agent retains the exact version identifiers; you do not need to type or calculate hashes.

For final pilot acceptance, the agent must show the completed work for at least two distinct real batches, the selected arrangements and both language editions, actual runtime usage, backup/restore results, handoff checks and any remaining limitations. You then decide whether to accept that exact tested scope. The agent assembles the technical evidence and records your actual acceptance.

**Complete when:** the exact evidence evaluates with `accepted_scope_ready: true`. The current implementation intentionally keeps global `production_ready: false`, even after a supplied scope passes. Filling the worksheet, passing code tests or approving one batch does not establish completion of the repeated-batch pilot.

Details: [local review](docs/v2/STAGE6_USAGE.md#open-the-review-application) and [pilot evidence](docs/v2/STAGE7_USAGE.md#real-pilot-evidence).

## Check progress

From the Framzia project, these read-only commands show the current position for the existing batch:

```powershell
python workflow.py v2 automation status Batch_001
python workflow.py v2 status Batch_001
python workflow.py v2 pilot Batch_001
```

Use your actual saved batch name for another batch. Ask the agent to turn the reported issues into the next worksheet item or review you need to complete.

| Result | How to use it |
| --- | --- |
| Runtime disabled or image capability unverified | Finish section 1, then have the agent configure and probe within your allowance. |
| Missing/stale completed-intake marker | Have the agent finish staging copies, mark the exact batch complete and replan. |
| Source/product unreviewed | Supply sections 2–3 and inspect the resulting selected reviews. |
| Missing layout, template or article destinations | Complete sections 4–5 for the selected arrangement. |
| `needs-review` | Open that exact result and make the relevant decision. |
| Call allowance exhausted | Decide whether to authorize a revised allowance; retain the existing usage history. |
| Pilot evidence missing | Finish the real batches and recovery work, then review the complete tested scope. |

The detailed guides are for your agent's command-level work. This handbook and the worksheet are the places to start when the next action belongs to you.
