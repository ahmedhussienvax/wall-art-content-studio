# Stage 6: local automation and review

Stage 6 adds a durable local job queue, native OpenCode and Antigravity CLI adapters and a browser application for the existing V2 review stages. It uses Python 3.12 and Pillow 12.3.0. The [milestone](STAGE6_MILESTONE.md) and [verification record](STAGE6_VERIFICATION-2026-10-01.md) distinguish code checks, installation and real runtime configuration. The [Antigravity runtime guide](ANTIGRAVITY_RUNTIME_USAGE.md) describes the added native image-input interface; historical verification receipts retain their original scope.

Run commands from the Framzia project directory. `BATCH`, `JOB_ID`, selected IDs and example file paths below must be replaced with the actual saved identifiers and files. Commands do not approve artwork or publish content.

## Open the review application

```powershell
python workflow.py v2 automation status
python workflow.py v2 automation serve --port 8765
```

Open `http://127.0.0.1:8765` in the same computer's browser. Keep the foreground command running while using the app; Ctrl+C stops it. The server binds to loopback. This command does not install an operating-system service or start a model call.

The overview shows batches, intake completeness, next actions and runtime blockers. The queue shows saved jobs and available controls. The review inbox exposes source, product, creative, template, mockup and article reviews that already exist. Review can be useful while model execution is disabled.

Open the exact review, inspect the whole composition and its required detail images, and read the selected language edition before deciding. The app requires loaded review material, a reviewer name and actual feedback. Approve, reject and request-changes are separate decisions. A successful image load is a technical prerequisite; it does not establish that a person has inspected or approved the content.

Arabic and English have separate review entries and decisions. Arabic text uses RTL without mirroring artwork. A changed version invalidates the open review: refresh it, inspect again and make a new explicit decision. Polling does not transfer consent to a replacement version. Browser decisions use the same stage-specific authority checks as the CLI and confer no publication consent.

## Mark completed intake and plan work

Finish copying the batch before recording completion:

```powershell
python workflow.py v2 automation complete BATCH
python workflow.py v2 automation plan BATCH
python workflow.py v2 automation status BATCH
```

The completion marker binds the exact batch inventory and bytes. New or changed input invalidates it; mark completion again only when copying is finished. The legacy `python workflow.py watch` command still prepares intake after quiet snapshots. Its quiet interval does not satisfy the Stage 6 completion marker.

Planning prepares unmet deterministic steps and queues draft-generation work using exact input, selection and runtime identities. Repeating planning with the same current inputs reuses jobs. It does not start a model runtime. Missing clean masters, product facts, layouts, template choices, destinations or owner decisions remain visible next actions.

The available generation tasks are direct-image observations, artistic candidate drafts, visual checks of rendered compositions and language article drafts. Observation groups organize inspection; artistic selection can span inspected groups. Generated output is validated draft data. Source/product, creative, template, mockup and language approvals remain separate owner actions.

## Select an artistic layout and shortlist

Supply a standalone V2 layout document accepted by `v2 validate`. Automation currently accepts layouts containing 6–12 slots and one through three distinct candidate IDs. Save a selection JSON file with these four fields:

```json
{
  "layout_path": "layouts/room-layout.json",
  "candidate_ids": ["room-story-a", "room-story-b"],
  "template_id": null,
  "identities": null
}
```

`layout_path` is a project-relative path to the layout you supplied. `candidate_ids` name the alternatives to author or continue. `template_id` is a submitted matching template ID when available; null leaves template selection pending. `identities` is null to consider all inspected sources, or an explicit nonempty shortlist of actual source identities. The sample names do not create a layout or establish an approval.

```powershell
python workflow.py v2 validate layouts/room-layout.json
python workflow.py v2 automation select BATCH automation-selection.json
python workflow.py v2 automation plan BATCH
```

Candidate generation needs enough inspected, non-excluded sources for the chosen layout. Real artistic explanations and exact source-linked inspection evidence remain required. Existing candidate feedback is included when a request for changes requires a new draft.

## Configure the single runtime

Real model execution starts disabled. Selecting OpenCode for this code milestone did not select a provider/model, authorize spending or establish image capability. Before running a real model, the operator must choose an allowed model and finite usage policy for their account.

```powershell
python workflow.py v2 automation config-template
```

Save the returned complete JSON as a project-local configuration file, such as `automation-config.json`, and review every field. The required top-level fields are `schema_version` (2), `kind` (`automation-config`), `enabled`, `model`, `executable`, `usage_policy`, `max_reported_cost_usd` and `limits`. The optional `backend` selects `opencode` (also the omitted default) or `antigravity`.

For OpenCode, set `model` to its exact `provider/model` identifier and use native `opencode.exe` or `opencode`. For Antigravity, use its exact native model ID and native `agy.exe` or `agy`. `executable` can be its absolute path or null for native executable discovery. Shell launchers such as `.cmd`, `.bat` and `.ps1` are rejected. Authentication is managed by the installed runtime; do not put account credentials in this configuration.

Choose `calls-only` or `reported-cost` explicitly for `usage_policy`. The latter also requires a positive `max_reported_cost_usd`. Call limits count retained attempts, including probe attempts. Reported costs are provider evidence, and missing cost remains unavailable. A reported-cost policy stops admission when prior calls have unavailable cost and require reconciliation. These local controls do not guarantee a provider-side billing cap.

The optional `backend` field selects `opencode` or `antigravity`; omitting it retains the existing OpenCode format and identity. Antigravity uses an exact native model ID such as `gemini-3.8-flash-medium`, rather than a `provider/model` value. Use `config-template --backend antigravity` for an inactive native template. Its transport source identity is included in new Antigravity probe/job fingerprints.

The generated limits are:

| Field | Default | Accepted range |
| --- | ---: | ---: |
| `max_queued_jobs` | 100 | 1–1,000 |
| `max_attempts` | 2 | 1–5 |
| `max_calls_per_run` | 1 | 1–20 |
| `max_total_calls` | 20 | 1–10,000 |
| `concurrency` | 1 | 1 |
| `timeout_seconds` | 180 | 1–1,800 |
| `max_input_bytes` | 33,554,432 | 1,024–134,217,728 |
| `max_output_bytes` | 1,048,576 | 1,024–8,388,608 |
| `max_log_bytes` | 262,144 | 1,024–2,097,152 |
| `max_storage_bytes` | 536,870,912 | 4,096–8,589,934,592 |
| `observation_group_size` | 12 | 1–30 |
| `retry_backoff_seconds` | 15 | 0–3,600 |

All limit fields must be supplied as integers within their ranges. Review the allowances before setting `enabled` to true.

```powershell
python workflow.py v2 automation configure automation-config.json
python workflow.py v2 automation status
```

Configuration alone does not establish readiness. After the operator has authorized the selected runtime and its allowance, run its bounded image-capability probe:

```powershell
python workflow.py v2 automation probe
python workflow.py v2 automation status
```

The probe makes a real runtime call using a generated image-only challenge. It retains the actual outcome and usage when available. A failed, missing or stale probe leaves capability unverified. Configuration or native executable changes require a new probe; queued jobs also bind their runtime evidence. After configuration or capability changes, plan again to create work for the current identities.

Synthetic test executables prove application boundary behavior only. No real provider/model capability or account access is established by the Stage 6 test suite.

## Execute bounded work

Once intake, runtime readiness and required inputs are current:

```powershell
python workflow.py v2 automation plan BATCH
python workflow.py v2 automation run-once
python workflow.py v2 automation status BATCH
```

`run-once` operates on the shared queue and processes at most the configured calls per run. One worker holds the exclusive worker lock. The runtime receives exact image attachments and bounded context in an isolated job workspace, with unnecessary tools and plugins disabled. It cannot record canonical approvals. Validated outputs are imported only while captured inputs and editable destinations remain current.

For a finite foreground loop:

```powershell
python workflow.py v2 automation watch --batch BATCH --ticks 100 --interval 5
```

`--batch` plans that batch before each run; without it, watch services the already queued work. `--ticks` accepts 1–10,000 and `--interval` accepts 1–60 seconds. Ctrl+C stops foreground work with child cleanup. No unattended startup task is installed.

Approved creative work can advance to matching rendering. Article drafting requires the current approved upstream selection and real canonical/social-image destinations in each language's metadata. Follow the [Stage 5 guide](STAGE5_USAGE.md) to supply those destinations, resolve SEO findings or explicitly refresh changed shared inputs. Valid edited drafts may be submitted by planning and then wait for exact-version review. No planner action approves a stage or exports/publishes an article on the owner's behalf.

## Pause, retry and recover

Pause or resume the queue:

```powershell
python workflow.py v2 automation pause
python workflow.py v2 automation resume
```

Control one saved job:

```powershell
python workflow.py v2 automation job JOB_ID pause
python workflow.py v2 automation job JOB_ID resume
python workflow.py v2 automation job JOB_ID retry
python workflow.py v2 automation job JOB_ID cancel
python workflow.py v2 automation job JOB_ID recover
```

Use only an action available for the current state:

| State | Meaning and next step |
| --- | --- |
| `queued` | Waiting for the exclusive worker. Pause or cancel when needed. |
| `running` | A recorded worker/child owns the job. Pause/cancel requests wait for cleanup. |
| `needs-input` | Resolve the reported missing input or conflict. Resume an unchanged viable job, or plan again for revised inputs. |
| `needs-review` | Inspect the exact result and record the real stage decision. Planning reconciles finished reviews. |
| `paused` | Resume explicitly when ready. |
| `retryable-failure` | Retry explicitly after the recorded backoff, within the attempt and usage limits. |
| `failed` | Terminal failure; correct the cause and plan new work with changed inputs/configuration. |
| `cancelled` | Terminal cancellation; retained history remains readable. |
| `completed` | Applied work or a settled review; repeated planning does not rerun it. |

After a crash, recovery applies only to a saved running job whose recorded worker and child have both stopped. It never steals a live lease. Recover first, then retry to reuse an intact retained result or make a bounded new attempt. Do not delete locks, job histories or approval files to force progress.

If status reports that the runtime is disabled or the image probe is unverified, configure the permitted runtime and perform its probe before replanning. If retry reports `Retry backoff has not elapsed`, leave the visible job and retry later. A concurrent editor conflict preserves the editor's files; review the changes and replan rather than overwriting them with the old result.

Automation records live under `work/v2/automation/`: configuration, completion/selection records, immutable job specifications, event journals, attempts, results and probe evidence. Retain these records during handoff. Status is read-only and does not repair missing authority. Stage 7 still owns the full migration/restore rehearsal and real repeated-batch pilot.

## Completion boundary

Stage 6 supplies code for the workflow. Real operation still needs an allowed authenticated model, its successful image probe, finite operator-selected allowances, suitable sources, verified product facts and actual owner decisions. Protected previews retain noindex. Public export uses the existing separate Stage 5 command and approvals; publishing, account purchases and remote collaboration remain outside this stage. `production_ready` remains false pending the later operating scope and pilot.
