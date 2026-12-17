# Native Antigravity worker

The worker supports OpenCode CLI and native Antigravity CLI. Existing configurations without `backend` keep their OpenCode behavior and configuration fingerprint. Choose `backend: "antigravity"` for `agy.exe` on Windows or `agy` on supported POSIX systems. Shell shims and executables belonging to the other backend are refused.

Generate an inactive configuration template:

```powershell
python workflow.py v2 automation config-template --backend antigravity
```

The template selects `gemini-4-hydrogen-high`, keeps `enabled: false`, and suggests a finite 480-second timeout. It does not authorize model use. Review the native executable path, choose a calls-only or reported-cost policy, and supply all finite limits before enabling an operator-authorized run. Authentication is managed by the installed native CLI; never put credentials in project configuration.

In the frontend, use Setup & Diagnostics → Runtime Interface → Antigravity CLI. Enter the exact native model ID without an OpenCode provider prefix. Save, inspect the changes and apply the exact saved setup preview. Setup application keeps execution disabled. The [Stage 6 guide](STAGE6_USAGE.md) describes the separate authorized configuration/probe/run commands and queue controls.

## Input and execution boundaries

The adapter uses ACP v1. Exact staged image bytes are sent as image content blocks alongside their original SHA-256 identities. It requires advertised image support, the exact available model and confirmed plan-mode/model settings. It does not fall back to a different model or filesystem-based image access.

Each attempt uses a temporary Gemini data directory, no default customizations and an empty MCP server list. The client refuses filesystem writes, terminal requests and permission escalation. The generated request document is the only host-readable file; tool-call notifications stop the attempt. Native-created files never become canonical outputs. Only the known bounded inputs and diagnostic logs are retained.

Input transmission, model execution and output collection are subject to deadlines, byte/storage limits and pause/cancel controls. The owned process tree is stopped before its final outcome is recorded. Malformed replies, changed inputs and incomplete turns cannot be imported as successful drafts.

## Probe and usage authority

An Antigravity configuration requires its own current successful `v2 automation probe`. A standalone CLI inspection, browser image load or synthetic fixture is not that authority. New Antigravity probe/job fingerprints also bind the transport source bytes. Changes require a new probe and newly planned work. Restart the local server after installing code changes.

Retained attempts, including probes and failed attempts, count toward the shared call allowance. When ACP reports a cumulative USD cost, the latest report is retained rather than summed repeatedly. Unavailable cost/token data remains unavailable; reported-cost admission refuses further calls that require reconciliation. These controls are not a provider-side billing cap.

Retained validated results can be reconciled without another model invocation when queued input/runtime identities and editable targets remain current. A changed backend, model, executable, probe or queued input needs fresh planning. Source/product, creative, template/mockup and Arabic/English article decisions remain separate exact-version owner actions.
