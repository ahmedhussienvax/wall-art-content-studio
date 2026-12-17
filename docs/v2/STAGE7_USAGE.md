# Stage 7: migration, recovery and handoff

Stage 7 extends the local Python/Pillow workflow with migration assessment and verified workspace transfer. It keeps original inputs, saved versions, historical decisions and exports as separate records. An imported decision remains historical evidence; migration does not grant fresh approval.

The Stage 7 code and verification scope is separate from the real operating pilot. Real model configuration, an external backup destination, suitable sources, verified product facts, room references and exact-version owner decisions must come from the operator. Synthetic tests and a restore on the same disk do not supply those inputs. Full `production_ready` remains false while the operating scope and real pilot are pending.

Run commands from the Framzia project directory with the Python environment described in [START_HERE.md](../../START_HERE.md). Replace `BATCH` with an actual saved batch. Replace `SNAPSHOT_PATH`, `RESTORE_PATH` and `HANDOFF_PATH` with absolute paths chosen by the operator outside the current workspace. Use new, unoccupied destinations, quote paths containing spaces and avoid links or overlapping directory trees.

## Read the migration assessment

```powershell
python workflow.py v2 migration BATCH
```

The assessment maps input aliases and content hashes to the existing V2 source registry, compares current legacy sets with the saved historical import, verifies retained export packages and checks imported byte snapshots. It reports the saved preparation revision and current V2 production prerequisites.

`migration_ready` means the mapping has no reported migration blockers. It does not mean that source/product, creative, template, mockup or language review has passed. `passed` means the assessment completed; read `blockers` and `production_prerequisites` as well.

An `already_imported` historical reference matches the saved import. A `stale_or_missing_original` reference or `missing_or_stale_import` set needs investigation before preparing a fresh revision. Changed current input bytes are a blocker; corrupt saved records fail verification. The assessment itself does not prepare a revision, rewrite a draft or record a decision.

Run migration checks while editors and workers are idle. The command checks the inventory before and after its reads and fails if the workspace changes during the assessment. Resolve the reported concurrent change and repeat the read; do not edit historical files to force a match.

## Create and verify a snapshot

Stop foreground workers, finish editing and resolve any saved `running` job before copying. Snapshot creation takes the existing workflow/V2 locks and checks worker/queue locks. It refuses unresolved running jobs rather than assume a copied PID is dead. The [Stage 6 recovery procedure](STAGE6_USAGE.md#pause-retry-and-recover) explains the explicit recovery action; never delete locks to force copying.

```powershell
python workflow.py v2 snapshot create SNAPSHOT_PATH
python workflow.py v2 snapshot verify SNAPSHOT_PATH
```

The snapshot directory contains `workspace/`, `manifest.json` and `complete.json`. The version 2 manifest records file sizes, SHA-256 values, directories, exclusions, limits and the workspace fingerprint. Completion metadata binds the manifest only after copied bytes and the unchanged source inventory have been checked. Verification rejects missing or changed payload bytes, extra files and invalid metadata.

The defaults are 100,000 included entries and 53,687,091,200 bytes (50 GiB). `--max-files` counts files and directories and accepts 1–1,000,000. `--max-bytes` accepts 1–1,099,511,627,776 bytes (1 TiB). Choose finite values for the actual workspace; exceeding either limit fails the operation.

```powershell
python workflow.py v2 snapshot create SNAPSHOT_PATH --max-files 100000 --max-bytes 53687091200
```

Included ordinary files cover project code/configuration, original inputs, canonical work, histories and exports. The manifest lists excluded paths with reasons:

| Exclusion | Contents |
| --- | --- |
| Transient/dependency directories | `.git`, `.tmp`, `.ruff_cache`, `.pytest_cache`, `__pycache__`, `.venv`, `node_modules` |
| Bytecode | Files ending in `.pyc` or `.pyo` |
| Operational locks | `.workflow.lock`, `work/v2/.lock`, `work/v2/automation/worker.lock`, `work/v2/automation/queue.lock` |
| Account configuration | `.aws`, `.ssh`, `.npmrc`, `.pypirc`, `.netrc`, `credentials.json`, `auth.json` |
| Environment files | Names beginning with `.env`, except `.env.example` |

These are explicit filename rules, not a scan for credentials inside arbitrary files. Keep account secrets out of project files that will be copied. Local dependency environments are excluded, so provision the documented Python dependencies on the destination machine.

Symlinks, junctions and hard-linked files are rejected, including at excluded paths. Unreadable entries fail the inventory. If copying fails, preserve its incomplete output and choose a different new destination after resolving the cause. The command does not resume or overwrite partial copies.

`external_backup_verified` stays false. A same-disk snapshot and restore can establish local recovery evidence; they do not establish recovery from loss of that disk. An external backup location and its recovery exercise require the operator's actual destination.

## Restore into a new workspace

```powershell
python workflow.py v2 snapshot restore SNAPSHOT_PATH RESTORE_PATH
```

The command verifies the snapshot before copying and again after copying, then checks the restored inventory against the manifest. An existing destination, even an empty directory, is refused. The destination must not overlap the snapshot or current workspace.

The restored workspace receives a new `.tmp/framzia-restore.json` boundary before copying. Successful verification writes `.tmp/framzia-restore-complete.json` with the same `restore_id` nonce and snapshot manifest hash. Canonical payload bytes and historical authority are preserved; these local restore markers describe the new environment. If restoration fails, leave the incomplete destination for inspection and repeat into another new path. Incomplete, malformed or mismatched restore metadata blocks runtime work, capability probes and application of retained runtime results. Do not edit marker fields to force admission.

Change to the restored project directory before checking it:

```powershell
python workflow.py v2 status BATCH
python workflow.py v2 migration BATCH
python workflow.py v2 automation status BATCH
```

Inspect the reported runtime issues. A successful old probe is retained as history but cannot enable a restored runtime. After the operator authorizes the actual destination model and finite allowance, follow Stage 6 configuration and run a fresh image-capability probe. The new probe is bound to this restore boundary. Restoring files does not authenticate an account or start a worker.

## Give another agent a verifiable handoff

Create the handoff while the source workspace is stable, using a new output file outside it:

```powershell
python workflow.py v2 handoff create BATCH HANDOFF_PATH
python workflow.py v2 handoff verify HANDOFF_PATH
```

Creation reads the workspace and writes only the requested external handoff file. It records the workspace and executing-code fingerprints, saved preparation and legacy references, batch queue state, review summaries, blockers and next commands. It includes no approval or provider call.

For a recovery drill, create the handoff and snapshot without changing canonical workspace files between them. Ask the receiving agent to run `handoff verify` from the restored workspace, inspect the saved blockers and perform the reported read-only next commands. Restore markers and other documented transient files are outside the workspace fingerprint.

Verification compares the complete saved handoff with freshly read current records. `Handoff is stale or has untrusted changed content; create a fresh handoff.` means that the records or executable code no longer match. Inspect the current state and create a new external artifact; do not patch the old hash or execute its stale instructions. Queue transitions, review changes and project edits can all make a handoff stale.

Keep drill evidence with the snapshot manifest hash, handoff hash, receiving agent identity, actual commands/outcomes and preservation checks. A second agent's successful read-only drill demonstrates that transfer; it does not establish owner approval or real pilot completion.

## Preserve runtime and review boundaries

Follow the [Stage 6 guide](STAGE6_USAGE.md) for queue control, runtime configuration and explicit recovery. A copied process ID or image probe is historical evidence, not proof that the destination machine can run that model. Check the actual local runtime and its current configuration before making a provider call.

Read the exact saved review and its content hash before requesting an owner decision. A stale handoff or changed dependency requires fresh inspection. Arabic and English decisions remain separate. Neither recovery nor handoff grants approval or publication consent.

## Real pilot evidence

```powershell
python workflow.py v2 pilot BATCH
```

The assessment reads migration state, runtime readiness, queue/review state and blockers. `passed` means the assessment completed. Read `accepted_scope_ready`, `production_ready` and the blockers before interpreting the result.

When actual pilot evidence exists, save an operator-authored evidence document outside the workspace and evaluate it without recording new decisions:

```powershell
python workflow.py v2 pilot BATCH --evidence PILOT_EVIDENCE_PATH
```

Replace `PILOT_EVIDENCE_PATH` with that existing absolute file path. Keep the workspace stable while collecting the referenced readiness reports, handoffs, snapshot and restore. Evidence written inside the source workspace would change its fingerprint.

The accepted evidence envelope has exactly these fields:

| Field | Required value or shape |
| --- | --- |
| `schema_version`, `kind` | `2`, `pilot-evidence` |
| `synthetic_only` | `false`; explicitly synthetic records are rejected |
| `workspace_fingerprint`, `code_fingerprint` | The current handoff/pilot report values |
| `operating_scope` | Object with `description`, sorted `batch_ids`, actual `model`, `usage_policy` |
| `owner_acceptance` | Object with actual `reviewer`, `evidence`, `reference`, and `scope_hash` |
| `batches` | 2–20 distinct batch-reference objects described below |
| `snapshot` | Object with existing `path` and verified `manifest_hash` |
| `restore` | Object with existing `destination` and the same `manifest_hash` |
| `handoffs` | One object per batch with `batch`, existing `path`, `content_hash` |
| `content_hash` | Canonical digest of the envelope without this field |

Every batch reference has exactly `batch`, `preparation_revision`, `candidate_id`, `template_id`, `proposal_path`, `readiness_fingerprint`, `job_ids` and `probe_hash`. Use the exact saved preparation revision, selected IDs and a workspace-relative proposal path. The readiness fingerprint is the canonical digest of the current selected report:

```powershell
python workflow.py v2 readiness BATCH PROPOSAL_PATH --template-id TEMPLATE_ID
```

Replace `PROPOSAL_PATH` and `TEMPLATE_ID` with the selected saved proposal and template. Source/product, creative, template/mockup and bilingual editorial readiness must all be current. `job_ids` references 1–10,000 distinct completed jobs for that batch; retained validated results and applied receipts must cover its selected observation versions, exact candidate, template/render and both approved language editions. Unrelated historical jobs cannot supply the selected pilot evidence. The completed-batch marker and configuration/probe fingerprints must match the current records and actual ready runtime. `probe_hash` is the canonical digest of its retained probe report.

Canonical digests use `framzia.storage.digest_json`: SHA-256 of UTF-8 JSON serialized with sorted keys and `ensure_ascii=False`, using Python's default separators. They are not file-byte hashes. `owner_acceptance.scope_hash` is the canonical digest of all validated top-level evidence fields except `owner_acceptance` and `content_hash`. It therefore includes `schema_version`, `kind`, `synthetic_only`, `workspace_fingerprint`, `code_fingerprint`, `operating_scope`, `batches`, `snapshot`, `restore` and `handoffs`, with their complete current values. The outer `content_hash` covers the complete envelope except itself.

Read these fields from actual records and calculate the digest from the corresponding complete JSON object. A changed selection, runtime job, snapshot, restore or handoff needs owner acceptance of the new tested scope; recomputing a hash does not transfer consent. Never invent a hash, reviewer identity or approval reference to make evaluation pass. Successful evaluation returns `tested_scope_hash` so the exact accepted evidence can be identified.

The evaluator re-verifies the snapshot, the restored workspace and each handoff in both workspaces. Stale records, changed readiness, missing completed runtime work, mismatched evidence or an unready runtime fail the evaluation. On success, `accepted_scope_ready` applies only to the supplied scope. Owner acceptance is explicitly labeled operator-supplied; local hashes do not authenticate a person or provide remote provider attestations. The evaluator writes no approvals, starts no provider call, confers no publication consent and keeps global `production_ready` false. Its transfer result keeps `external_backup_verified` false.

The real pilot needs repeated distinct batches with actual image inspection, owner decisions, measured or explicitly illustrative layouts, current bilingual article review and verified outputs. Keep synthetic fixture evidence labeled as synthetic. Record the accepted operating scope and unresolved limitations explicitly; passing code tests alone does not complete the V2 production plan.

The owner has not yet supplied the allowed real model and finite usage policy, external backup destination or missing production references for this continuation. Do not infer those values from authorization to implement V2.

Design boundaries are recorded in [ADR 007](ADR-007-migration-recovery.md).
