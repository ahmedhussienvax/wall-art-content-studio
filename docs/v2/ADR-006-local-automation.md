# ADR 006: bounded local automation and exact-version review

Date: 2026-10-01. The owner authorized Stage 6 of the V2 plan and selected OpenCode or Antigravity as possible runtimes. The first adapter uses OpenCode. Code verification, target installation and real model configuration are separate records.

## Decision

Extend the existing Python, Pillow, portable JSON and HTML workflow. A deterministic planner identifies unmet work from saved V2 state. A foreground worker executes bounded draft-generation jobs through one native OpenCode CLI adapter. A loopback browser application exposes current work, blockers and the existing stage-specific review/decision APIs. This stage adds no remote service, database, publishing integration or automatic account purchase.

An explicit batch-completion marker binds the exact input inventory and bytes. Planning requires a current marker. A quiet folder is not evidence that copying has finished. Repeated planning reuses the same job identity when task, inputs, selected dependencies and runtime configuration are unchanged.

The model receives selected source images as attachments plus bounded context. It returns structured draft data. Application code validates identity, schema and dependencies and checks the destination's original contents before importing a result. A concurrent edit is a conflict to resolve, not permission to overwrite the editor's work. Models cannot record approvals or publish content.

## Worker and runtime boundaries

Job records preserve attempts and outcomes. Local OS locks provide exclusive mutation and worker ownership; durable state records make interruption visible. Recovery cannot claim a still-running worker or child process. Retries are finite and apply only to retryable failures. Changed inputs, missing authority and invalid results require correction or review.

Configuration supplies explicit limits for queued work, attempts, calls, input/output/log bytes, time and stored automation work. Concurrency is one in this implementation. Reported provider cost and token data remain distinct from unavailable usage. Local call or reported-cost controls do not guarantee a provider-side billing cap.

Real runtime admission starts disabled. The operator must select an allowed model and usage policy and complete the image-capability probe before actual model work can run. No model allowance or billing consent is inferred from the instruction to implement Stage 6. Verification uses clearly labeled synthetic subprocess fixtures; those results do not prove that an installed provider/model is authenticated or can inspect real artwork.

OpenCode's documented CLI supports file attachments, JSON events and operation without external plugins. The adapter uses structured arguments and an isolated draft workspace with tools disabled. It does not use automatic permission approval or a shell command assembled from input data. Source files and canonical review histories stay outside the runtime's editable output contract.

References: [OpenCode CLI](https://opencode.ai/docs/cli/), [configuration](https://opencode.ai/docs/config/) and [permissions](https://opencode.ai/docs/permissions/). The fetched documentation is retained with implementation evidence.

## Review application

The app serves on loopback and validates request origins and a session mutation token. Artifact URLs identify registered review material; they are not arbitrary filesystem paths. HTML previews are protected and sandboxed. The owner can inspect the full composition, readable details and each language edition before deciding.

Source, product, creative, template, mockup and article decisions retain their existing authority boundaries. The displayed review token and hash are rechecked by the stage API under its existing lock. A stale view requires refreshed inspection and a new action. Polling does not silently change the version for which consent is requested. Arabic and English approvals remain separate, and RTL presentation never mirrors the artwork.

## Completion boundary

Stage 6 implements the queue, adapter and local review surface. It does not supply real clean masters, product evidence, artistic judgment, owner decisions or a configured provider allowance. Stage 7 migration, restore rehearsal and real pilot remain later work. Historical files remain readable, and full production readiness is not inferred from passing code tests.
