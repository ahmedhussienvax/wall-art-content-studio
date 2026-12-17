# Local review and draft editing

On Windows, double-click `start.cmd` in the project folder. It uses the project virtual environment when available, starts the app and opens the browser after checking readiness. Keep its window open; Ctrl+C stops the server it started. A matching server for this exact workspace is reused. A different app or workspace on that port is left running; choose another port with `.\start.cmd --port 8870`. Add `--no-browser` for headless use.

Run the current application from the Framzia project directory:

```powershell
python workflow.py v2 automation serve --port 8765
```

Open `http://127.0.0.1:8765`. Keep the command running while using the application; Ctrl+C stops it. Review and editing are available while model execution is disabled. The [owner handbook](../USER_HANDBOOK.md) and [sanitized worksheet](../examples/owner_setup_worksheet.md) explain the real inputs to supply.

Before stopping the server during running model work, use the job's pause or cancel control and wait for its recorded outcome. Server close closes owned client connections and waits for request handlers to exit. A browser request in progress may be interrupted.

## Setup and saved work

Choose the intended batch before editing setup. Save the draft, inspect its configuration changes, then preview and apply that exact saved version. Hidden configuration limits are preserved. A changed configuration or draft requires a new preview before applying. Saving setup does not authorize a model or establish image capability; follow the [runtime guide](v2/STAGE6_USAGE.md#configure-the-single-runtime) for the operator's chosen model and allowance.

Batch switching and routine polling retain unsaved setup and article buffers. Reloading the page can recover a retained article buffer. When the server has a newer revision, compare it with the recovered text before saving; the old revision cannot overwrite the newer one.

## Sources, products and candidates

The review inbox supports stage, status and filename/product searches together. Open a source review to compare the exact photograph and clean master. The mapping editor loads the complete canonical pair list; editing one pair preserves the others. Save, validate and submit the mapping before recording its separate source decision.

The product editor retains supported print sizes, physical variants, optional facts and structured evidence. Supply actual measurements and dated evidence. Save, validate and submit product facts before reviewing their immutable version. A name edit does not replace the other canonical fields.

The candidate shortlist displays saved compositions, selected artwork roles, hierarchy, inspection coverage, exclusions and uncertainty. Open the whole composition and its original/detail views. A loaded image establishes availability for review; the reviewer still needs to inspect the artwork and decide on that exact version.

## Template authoring

Open a template review and choose an existing candidate from the selected batch. The editor preserves the saved slot geometry, frame/mat spacing, physical variants, background and projection. Save valid changes before submitting the template. Invalid geometry is refused without replacing its saved draft.

Generate a provisional preview to inspect the selected artwork in its full composition and detail images. The preview retains its exact input identity and the layout's declared illustrative or measured scale. Approval does not change that scale declaration. A provisional render does not approve a template or mockup. The [template guide](v2/STAGE4_USAGE.md) describes layout and scale requirements.

## Arabic and English articles

Open the required language entry. Arabic uses RTL; English uses LTR, and artwork is not mirrored. The editor includes the body, title, SEO title, description, slug, canonical destination, social-image destination, alt text, editorial intent, author, robots and internal links.

Enter internal links one per line using this form:

```text
HTTPS destination | localized anchor text
```

Use actual intended website destinations and meaningful localized anchors. Existing optional metadata is retained when other fields are edited.

Save the draft, compare it with the submitted edition, run its audit, then submit the language for review. A failed or conflicting save preserves the saved version and retains the attempted edit for reconciliation. Ordinary wording edits affect their own language authority. Changed shared inputs require explicit refresh and affected language resubmission before another review.

Inspect the exact protected preview and all required media before deciding. Enter the real reviewer and feedback, confirm that you reviewed the displayed version, then choose approve, reject or request changes. Each language requires its own exact-version decision. A server restart requires reconnecting and reopening the review; previous consent is not replayed.

The bilingual export control requires both current approved editions and their current shared inputs. Protected previews retain `noindex`; only the approved local public package is indexable. Export does not publish it. See the [editorial guide](v2/STAGE5_USAGE.md) for the CLI counterpart and SEO contract.

## Worker conflicts and queue controls

Use only the controls available for the job's current state. A running pause or cancel action requests a stop. Wait for the job's recorded outcome; it may finish before the request takes effect. Recovery refuses to take a live process lease. Terminal failed, cancelled or completed jobs cannot be retried as unfinished work.

A refused human editor save preserves the saved bytes and attempted editor payload or recoverable buffer. A worker apply conflict also retains its runtime result. Open the worker conflict comparison to inspect the current targets and incoming result with their hashes. The comparison is read-only.

Ask your agent to preserve both copies before restoring the exact queued target version, or keep your current edits and plan new work. Resume queues an intact retained job; Run once applies its retained result when the queued targets and dependencies remain current, without invoking the model again. A target may already contain the exact retained output. Other target edits or changed batch, runtime, probe, shared inputs or dependencies require new planning.

Worker article text and metadata publish as one recoverable revision. Interrupted writes recover the coherent previous or committed new pair, including an initial draft containing metadata before any article body exists. Keep the recovery records and queued result; do not delete the workspace to force progress.

## Local verification

Run these checks from the project directory. Use a new output directory for each browser attempt:

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m playwright install chromium
python -m unittest discover -s tests -v
python tests/browser_smoke.py --output .tmp/unique-run/legacy
python tests/v2_browser_smoke.py --output .tmp/unique-run/v2
python tests/v2_browser_smoke.py --sensitivity --output .tmp/unique-negative-run/v2
```

The V2 matrix tests B01–B20 against the actual local application and retains response, record, screenshot and trace evidence. Its synthetic fixtures and deliberate fault checks do not establish real owner approval, provider image capability or a completed real pilot. The [remaining-delivery ledger](REMAINING_DELIVERY_2026-11-04.md) records the fixed acceptance scope; historical stage receipts retain their original dated scope.

The pinned development requirements include Playwright and Ruff. These additional checks validate Python syntax, undefined names and duplicate definitions, plus JavaScript syntax; the JavaScript command requires Node.js:

```powershell
python -m compileall -q framzia tests tools workflow.py
python -m ruff check --select F821,F822,F823,F811 framzia tests tools workflow.py
node --check framzia/v2/app/app.js
```
