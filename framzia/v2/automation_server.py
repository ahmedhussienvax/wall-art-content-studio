"""Loopback-only local review HTTP application with bounded session mutations."""
from copy import deepcopy
import errno
import json
import re
import secrets
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .app_identity import application_identity
from .automation_plan import automation_overview, automation_status, plan
from .automation_review import ReviewSession, list_reviews
from .automation_store import control_job, mark_complete
from .automation_worker import control_queue, run_once
from .store import decoded_document
from .validation import object_fields
from ..storage import identifier

MAX_REQUEST = 64 * 1024
DISCONNECTED_ERRORS = (BrokenPipeError, ConnectionAbortedError, ConnectionResetError)
ASSETS = {"/": ("index.html", "text/html"), "/assets/app.css": ("app.css", "text/css"),
          "/assets/app.js": ("app.js", "text/javascript")}


def get_article_draft_state(root, selection):
    from .article_inputs import draft_folder
    from .store import output_path, mutation_lock
    from .safe_io import recover_coherent_draft_state
    folder = draft_folder(selection)
    folder_path = output_path(root, folder)
    with mutation_lock(root):
        return recover_coherent_draft_state(folder_path)


def apply_action(root, payload):
    from .blockers import ConflictError, InvalidInputError, MutationLockedError
    if not isinstance(payload, dict) or "action" not in payload or not isinstance(payload.get("action"), str):
        raise InvalidInputError("Application action must be a JSON object with text 'action'.")
    action = payload["action"]
    if action == "save-setup-draft":
        allowed_keys = {"action", "batch", "draft", "expected_fingerprint", "lease_token"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        from .owner_setup import save_setup_draft
        raw_batch = payload.get("batch", "Batch_001")
        if not isinstance(raw_batch, str):
            raise InvalidInputError("Batch identifier must be text.")
        batch = identifier(raw_batch)
        draft = payload.get("draft")
        if not isinstance(draft, dict):
            raise InvalidInputError("Draft payload must be an object.")
        if "batch" in draft and draft["batch"] != batch:
            raise ConflictError(
                f"Draft payload batch '{draft['batch']}' does not match target request batch '{batch}'.",
                diagnostic_code="BATCH_MISMATCH",
                stage="setup",
                actor="owner",
                remedy="Target draft to the active batch."
            )
        # Bounded validation of merged draft BEFORE authority check
        from .owner_setup import merge_setup_draft, load_setup_draft, validate_setup_draft
        existing = load_setup_draft(root, batch)
        merged = merge_setup_draft(existing, draft)
        val = validate_setup_draft(root, merged)
        if not val["valid"]:
            raise InvalidInputError(
                f"Cannot save invalid setup draft: {'; '.join(val['issues'])}",
                diagnostic_code=val["diagnostic_codes"][0] if val["diagnostic_codes"] else "INVALID_INPUT",
                stage="setup",
                actor="owner",
                remedy="Correct the setup draft fields and retry.",
            )

        expected_fp = payload.get("expected_fingerprint")
        lease_token = payload.get("lease_token")
        if expected_fp is None:
            raise ConflictError(
                "Expected fingerprint/revision is required to save setup draft.",
                diagnostic_code="MISSING_REVISION_AUTHORITY",
                stage="setup",
                actor="owner",
                remedy="Provide expected_fingerprint from current setup draft (or 64 zeros for initial draft).",
            )
        return save_setup_draft(root, batch, draft, expected_fingerprint=expected_fp, lease_token=lease_token)
    if action == "preview-setup":
        allowed_keys = {"action", "batch"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        from .owner_setup import preview_setup
        raw_batch = payload.get("batch", "Batch_001")
        if not isinstance(raw_batch, str):
            raise InvalidInputError("Batch identifier must be text.")
        batch = identifier(raw_batch)
        return preview_setup(root, batch)
    if action == "apply-setup":
        allowed_keys = {"action", "batch", "expected_fingerprint", "preview_authority"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        from .owner_setup import apply_setup
        raw_batch = payload.get("batch", "Batch_001")
        if not isinstance(raw_batch, str):
            raise InvalidInputError("Batch identifier must be text.")
        batch = identifier(raw_batch)
        expected_fp = payload.get("expected_fingerprint")
        preview_auth = payload.get("preview_authority")
        return apply_setup(root, batch, preview_authority=preview_auth, expected_fingerprint=expected_fp)
    if action == "save-article-draft":
        from .article_inputs import draft_folder
        from .store import output_path, mutation_lock
        from .draft_leases import get_draft_lease, save_attempted_mutation
        from ..storage import digest_json

        allowed_keys = {"action", "batch", "candidate_id", "template_id", "language", "article", "metadata", "expected_revision", "lease_token"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        batch = identifier(payload["batch"])
        candidate_id = identifier(payload["candidate_id"])
        template_id = identifier(payload["template_id"])
        language = payload["language"]
        if language not in ("ar", "en"):
            raise InvalidInputError("Language must be 'ar' or 'en'.")

        # D01: Full bounded validation BEFORE any write
        if "article" in payload:
            if not isinstance(payload["article"], str):
                raise InvalidInputError("Article content must be text.", diagnostic_code="INVALID_INPUT", stage="article")
            if len(payload["article"]) > 500000:
                raise InvalidInputError("Article content exceeds maximum length (500,000 characters).", diagnostic_code="INVALID_INPUT", stage="article")

        if "metadata" in payload:
            meta = payload["metadata"]
            if not isinstance(meta, dict):
                raise InvalidInputError("Metadata must be a dictionary.", diagnostic_code="INVALID_INPUT", stage="article")
            for k, v in meta.items():
                if not isinstance(k, str) or len(k) > 100:
                    raise InvalidInputError(f"Invalid metadata key: {k}", diagnostic_code="INVALID_INPUT", stage="article")
                if v is not None and not isinstance(v, (str, int, float, bool, list, dict)):
                    raise InvalidInputError(f"Invalid metadata value for {k}", diagnostic_code="INVALID_INPUT", stage="article")
            if len(json.dumps(meta, ensure_ascii=False)) > 100000:
                raise InvalidInputError("Metadata exceeds maximum permitted size (100,000 bytes).", diagnostic_code="INVALID_INPUT", stage="article")

        selection = {"batch": batch, "candidate_id": candidate_id, "template_id": template_id, "language": language}
        folder = draft_folder(selection)
        rel_draft_path = str(folder.as_posix())

        expected_rev = payload.get("expected_revision")
        lease_token = payload.get("lease_token")

        with mutation_lock(root):
            cur_art, cur_meta, cur_rev = get_article_draft_state(root, selection)

            if expected_rev is None:
                save_attempted_mutation(root, rel_draft_path, payload, reason="missing_authority")
                raise ConflictError(
                    "Article draft requires expected_revision (pass 64 zeros for initial draft).",
                    diagnostic_code="MISSING_REVISION_AUTHORITY",
                    stage="article",
                    actor="editor",
                    remedy="Provide expected_revision from current draft.",
                )
            if expected_rev != cur_rev:
                save_attempted_mutation(root, rel_draft_path, payload, reason="stale_revision")
                raise ConflictError(
                    f"Article draft was modified concurrently: expected revision '{expected_rev}', current revision is '{cur_rev}'.",
                    diagnostic_code="STALE_REVISION",
                    stage="article",
                    actor="editor",
                    remedy="Reload the draft to view concurrent changes and retry.",
                )

            from .draft_leases import check_mutation_authority
            check_mutation_authority(root, rel_draft_path, expected_rev, lease_token, cur_rev, actor="editor")

            new_art = payload["article"] if "article" in payload else cur_art
            new_meta = deepcopy(cur_meta)
            if "metadata" in payload:
                new_meta.update(payload["metadata"])

            folder_path = output_path(root, folder)
            from .safe_io import atomic_write_draft_pair
            try:
                write_res = atomic_write_draft_pair(folder_path, new_art, new_meta, expected_revision=expected_rev)
                new_rev = write_res["revision"]
            except Exception as err:
                save_attempted_mutation(root, rel_draft_path, payload, reason=f"write_failure: {err}")
                raise

        return {"ok": True, "saved": True, "selection": selection, "revision": new_rev}
    if action == "get-article-draft":
        from .article_inputs import draft_folder
        batch = identifier(payload["batch"])
        candidate_id = identifier(payload["candidate_id"])
        template_id = identifier(payload["template_id"])
        language = payload["language"]
        selection = {"batch": batch, "candidate_id": candidate_id, "template_id": template_id, "language": language}
        folder = draft_folder(selection)
        rel_draft_path = str(folder.as_posix())
        art_text, meta_dict, revision = get_article_draft_state(root, selection)
        return {
            "ok": True,
            "draft": {"article": art_text, "metadata": meta_dict},
            "selection": selection,
            "revision": revision,
            "canonical_path": rel_draft_path,
            "lease_path": rel_draft_path,
        }
    if action == "acquire-draft-lease":
        allowed_keys = {"action", "path", "session_id", "owner_name", "timeout_seconds", "expected_fingerprint"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        from .draft_leases import acquire_draft_lease
        return acquire_draft_lease(
            root,
            payload["path"],
            payload["session_id"],
            payload["owner_name"],
            timeout_seconds=payload.get("timeout_seconds", 300),
            expected_fingerprint=payload.get("expected_fingerprint")
        )
    if action == "renew-draft-lease":
        allowed_keys = {"action", "path", "session_id", "timeout_seconds"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        from .draft_leases import renew_draft_lease
        return renew_draft_lease(
            root,
            payload["path"],
            payload["session_id"],
            timeout_seconds=payload.get("timeout_seconds", 300)
        )
    if action == "release-draft-lease":
        allowed_keys = {"action", "path", "session_id", "force"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        from .draft_leases import release_draft_lease
        return {"released": release_draft_lease(root, payload["path"], payload["session_id"], force=payload.get("force", False))}
    if action == "export-articles":
        from .article_exports import export_articles
        allowed = {"action", "batch", "candidate_id", "template_id"}
        if set(payload) != allowed:
            raise InvalidInputError("Bilingual export requires exactly batch, candidate_id and template_id.")
        selection = {key: identifier(payload[key]) for key in ("batch", "candidate_id", "template_id")}
        return export_articles(root, selection)
    if action == "audit-article-edition":
        from .article_inputs import current_shared
        from .article_versions import audit_content, read_draft
        batch = identifier(payload["batch"])
        candidate_id = identifier(payload["candidate_id"])
        template_id = identifier(payload["template_id"])
        language = payload["language"]
        selection = {"batch": batch, "candidate_id": candidate_id, "template_id": template_id, "language": language}
        shared = current_shared(root, selection)
        content = read_draft(root, selection, shared)
        report = audit_content(root, selection, shared, content)
        return {"ok": True, "report": report}
    if action == "submit-article-edition":
        from .article_versions import submit_edition
        batch = identifier(payload["batch"])
        candidate_id = identifier(payload["candidate_id"])
        template_id = identifier(payload["template_id"])
        language = payload["language"]
        selection = {"batch": batch, "candidate_id": candidate_id, "template_id": template_id, "language": language}
        res = submit_edition(root, selection)
        return {"ok": True, "submission": res}
    if action == "refresh-shared-inputs":
        from .article_inputs import prepare_brief, subject_selection
        batch = identifier(payload["batch"])
        candidate_id = identifier(payload["candidate_id"])
        template_id = identifier(payload["template_id"])
        selection = subject_selection({"batch": batch, "candidate_id": candidate_id, "template_id": template_id})
        res = prepare_brief(root, selection, refresh=True)
        return {"ok": True, "refreshed": res}
    if action in ("get-product-facts", "save-product-facts", "validate-product-facts", "submit-product-facts"):
        from .facts_editor import editor_facts, save_editor_facts, validate_editor_facts, submit_editor_facts
        actions = {
            "get-product-facts": (editor_facts, {"action", "batch", "identity"}),
            "save-product-facts": (save_editor_facts, {"action", "batch", "identity", "facts", "expected_revision", "lease_token"}),
            "validate-product-facts": (validate_editor_facts, {"action", "batch", "identity"}),
            "submit-product-facts": (submit_editor_facts, {"action", "batch", "expected_revision", "lease_token"}),
        }
        operation, allowed = actions[action]
        if set(payload) - allowed:
            raise InvalidInputError(f"Unknown action fields: {sorted(set(payload) - allowed)}")
        return operation(root, payload)
    if action == "get-job-conflict":
        if set(payload) != {"action", "batch", "job_id"}:
            raise InvalidInputError('Conflict comparison requires exactly action, batch and job_id.')
        from .job_conflicts import conflict_comparison
        return conflict_comparison(root, payload['batch'], payload['job_id'])
    if action == "get-source-draft":
        from .source_editor import source_editor_draft
        from .store import mutation_lock
        batch = identifier(payload["batch"])
        with mutation_lock(root):
            doc, rev = source_editor_draft(root, batch)
            return {
                "ok": True,
                "draft": doc,
                "revision": rev,
                "canonical_path": f"{batch}/source-mapping.draft.json",
                "lease_path": f"{batch}/source-mapping.draft.json",
            }
    if action == "save-source-draft":
        from .source_editor import source_editor_draft
        from .store import update_document, mutation_lock
        from .draft_leases import check_mutation_authority, save_attempted_mutation
        from ..storage import digest_json
        batch = identifier(payload["batch"])
        mappings = payload.get("mappings", [])
        if not isinstance(mappings, list):
            raise InvalidInputError("Source mappings must be a list.", diagnostic_code="INVALID_INPUT", stage="source")
        rel_str = f"{batch}/source-mapping.draft.json"
        canon_rel = Path(batch) / "source-mapping.draft.json"
        expected_rev = payload.get("expected_revision")
        lease_token = payload.get("lease_token")
        with mutation_lock(root):
            cur_doc, cur_rev = source_editor_draft(root, batch)

            if expected_rev is None:
                save_attempted_mutation(root, rel_str, payload, reason="missing_authority")
                raise ConflictError(
                    "Expected revision is required to save sources draft.",
                    diagnostic_code="MISSING_REVISION_AUTHORITY",
                    stage="source",
                    actor="editor",
                    remedy="Provide expected_revision from current sources draft (or 64 zeros for initial).",
                )
            if expected_rev != cur_rev:
                save_attempted_mutation(root, rel_str, payload, reason="stale_revision")
                raise ConflictError(
                    f"Sources draft was modified concurrently: expected revision '{expected_rev}', current revision is '{cur_rev}'.",
                    diagnostic_code="STALE_REVISION",
                    stage="source",
                    actor="editor",
                    remedy="Reload sources draft to view concurrent changes and retry.",
                )

            check_mutation_authority(root, rel_str, expected_rev, lease_token, cur_rev, actor="editor")

            doc = {**cur_doc, "schema_version": 2, "kind": "source-mapping-draft", "batch": batch, "mappings": mappings}
            update_document(root, canon_rel, doc)
            update_document(root, Path(batch) / "sources-draft.json", doc)
            new_rev = digest_json(doc)
            return {"ok": True, "saved": True, "revision": new_rev, "canonical_path": rel_str}
    if action in ("submit-source-mapping", "validate-source-mapping"):
        allowed_keys = {"action", "batch", "expected_revision", "lease_token"}
        unknown = set(payload) - allowed_keys
        if unknown:
            raise InvalidInputError(f"Unknown action fields: {sorted(unknown)}")
        from .sources import submit_source_mapping, validate_source_mapping
        from .draft_leases import check_mutation_authority
        from .store import mutation_lock, output_path, read_document
        from ..storage import digest_json
        batch = identifier(payload["batch"])
        with mutation_lock(root):
            canonical = f"{batch}/source-mapping.draft.json"
            path = output_path(root, canonical)
            if not path.is_file():
                path = output_path(root, Path(batch) / "sources-draft.json")
            draft = read_document(path)
            revision = digest_json(draft)
            if action == "validate-source-mapping":
                try:
                    pairs = validate_source_mapping(root, batch, draft)
                    return {"ok": True, "valid": True, "issues": [], "pairs": pairs, "revision": revision}
                except ValueError as error:
                    return {"ok": True, "valid": False, "issues": [str(error)], "revision": revision}
            check_mutation_authority(root, canonical, payload.get("expected_revision", revision),
                                     payload.get("lease_token"), revision, actor="editor")
            res = submit_source_mapping(root, batch)
            return {"ok": True, "submitted": True, "submission": res, "revision": revision}
    if action == "get-template-authoring":
        if set(payload) != {"action", "batch", "template_id"}:
            raise InvalidInputError("Template authoring requires exactly action, batch and template_id.")
        from .wall_templates import authoring_context
        return authoring_context(root, identifier(payload["batch"]), identifier(payload["template_id"]))
    if action == "save-template-draft":
        allowed = {"action", "batch", "template_id", "draft", "expected_revision", "lease_token"}
        if set(payload) - allowed or not isinstance(payload.get("draft"), dict):
            raise InvalidInputError("Template save requires a bounded draft object and revision authority.")
        from .wall_templates import save_authoring_draft
        return save_authoring_draft(root, payload)
    if action == "submit-template-draft":
        if set(payload) != {"action", "batch", "template_id", "expected_revision", "lease_token"}:
            raise InvalidInputError("Template submission requires exact draft revision and lease authority.")
        from .wall_templates import authoring_context, save_authoring_draft, submit_template
        from .store import mutation_lock
        with mutation_lock(root):
            current = authoring_context(root, identifier(payload["batch"]), identifier(payload["template_id"]))
            save_authoring_draft(root, {**payload, "draft": current["draft"]})
            submitted = submit_template(root, current["batch"], f"work/v2/{current['draft_path']}")
        return {"ok": True, "submitted": True, "submission": submitted}
    if action == "preview-provisional-template":
        allowed = {"action", "batch", "candidate_id", "draft", "artworks", "example_mode", "expected_candidate_version", "expected_template_version"}
        if set(payload) - allowed:
            raise InvalidInputError("Unknown provisional render request fields.")
        from .wall_templates import provisional_render
        draft = payload.get("draft")
        if not isinstance(draft, dict):
            raise InvalidInputError("Template draft must be an object.")
        # D07: Strict schema validation - never silently substitute user slots
        layout = draft.get("layout")
        if not isinstance(layout, dict) or "schema_version" not in layout or "slots" not in layout:
            raise InvalidInputError("Template draft layout must declare schema_version and slots explicitly. Silent substitution is prohibited.")
        artworks = payload.get("artworks") or draft.get("artworks")
        batch = payload.get("batch") or draft.get("batch")
        candidate_id = payload.get("candidate_id") or draft.get("candidate_id")
        if draft.get("batch") is not None and draft["batch"] != batch:
            raise InvalidInputError("Template selection batch does not match the request batch.")
        if draft.get("candidate_id") is not None and draft["candidate_id"] != candidate_id:
            raise InvalidInputError("Template candidate selection does not match the request candidate.")
        example_mode = payload.get("example_mode", draft.get("example_mode", False))
        if type(example_mode) is not bool:
            raise InvalidInputError("example_mode must be a boolean.")
        if not candidate_id and not artworks and not example_mode:
            raise InvalidInputError("Choose a saved candidate or explicitly select example_mode=True; no implicit placeholder substitution.")
        res = provisional_render(root, draft, artworks=artworks, batch=batch, candidate_id=candidate_id, example_mode=example_mode,
                                 expected_candidate_version=payload.get("expected_candidate_version"),
                                 expected_template_version=payload.get("expected_template_version"))
        return {"ok": True, "preview": res}
    if action in ("complete", "plan"):
        if set(payload) != {"action", "batch"} or not isinstance(payload["batch"], str):
            raise InvalidInputError("Batch action requires exactly action and batch as text.")
        return {"complete": mark_complete, "plan": plan}[action](root, identifier(payload["batch"]))
    if action == "run-once":
        if set(payload) != {"action"}:
            raise InvalidInputError("Run once accepts no batch or job override.")
        return run_once(root)
    if action in ("pause", "resume", "retry", "cancel", "recover"):
        if "job_id" in payload and set(payload) == {"action", "job_id"}:
            if not isinstance(payload["job_id"], str):
                raise InvalidInputError("Job action requires text job_id.")
            return control_job(root, payload["job_id"], action)
        if set(payload) == {"action"}:
            return control_queue(root, action)
    raise InvalidInputError(f"Unknown or unsupported application action '{action}'.")


class LocalReviewServer(ThreadingHTTPServer):
    # server_close joins accepted handlers after shutdown interrupts idle clients.
    daemon_threads = False
    block_on_close = True
    allow_reuse_address = False

    def __init__(self, root, port=8765):
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("Local review port must be 0–65535.")
        self.active_connections = set()
        self.connection_lock = threading.Lock()
        self._closing = False
        super().__init__(("127.0.0.1", port), LocalReviewHandler)
        self.root = Path(root).resolve()
        self.csrf_token = secrets.token_urlsafe(32)
        self.review_session = ReviewSession(self.root)
        self.session_lock = threading.Lock()
        self.connections = threading.BoundedSemaphore(16)
        self.origin = "http://127.0.0.1:" + str(self.server_port)

    def process_request(self, request, client_address):
        if not self.connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            with self.connection_lock:
                self.active_connections.add(request)
            super().process_request(request, client_address)
        except OSError:
            with self.connection_lock:
                self.active_connections.discard(request)
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.connection_lock:
                self.active_connections.discard(request)
            self.connections.release()

    def shutdown(self):
        # Invalidate accepted keep-alive clients before stopping the listener.
        # A restarted listener must never leave an older authorized handler alive.
        self._closing = True
        self.csrf_token = secrets.token_urlsafe(32)
        with self.session_lock:
            self.review_session = ReviewSession(self.root)
        super().shutdown()
        self._interrupt_connections()

    def server_close(self):
        self._closing = True
        self._interrupt_connections()
        super().server_close()

    def handle_error(self, request, client_address):
        error = sys.exception()
        if (self._closing and request.fileno() == -1 and isinstance(error, OSError)
                and (error.errno in (errno.EBADF, errno.ENOTSOCK, 10038)
                     or getattr(error, "winerror", None) == 10038)):
            return
        super().handle_error(request, client_address)

    def _interrupt_connections(self):
        with self.connection_lock:
            clients = list(self.active_connections)
        for client in clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # The request thread may have completed concurrently.
            # makefile readers retain socket references on Windows. Detach first
            # so later reader cleanup cannot close a reused descriptor.
            descriptor = client.detach()
            if descriptor != -1:
                socket.close(descriptor)


class LocalReviewHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle(self):
        try:
            super().handle()
        except DISCONNECTED_ERRORS:
            self.close_connection = True

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, format_string, *arguments):
        return

    def verify_request_origin(self, mutation=False):
        if self.headers.get_all("Host") != ["127.0.0.1:" + str(self.server.server_port)]:
            raise PermissionError("Only the exact loopback Host is accepted.")
        origin = self.headers.get("Origin")
        if origin is not None and origin != self.server.origin:
            raise PermissionError("Cross-origin requests are not accepted.")
        site = self.headers.get("Sec-Fetch-Site")
        if site not in (None, "none", "same-origin"):
            raise PermissionError("Cross-site requests are not accepted.")
        if mutation:
            tokens = self.headers.get_all("X-Framzia-Token", [])
            if len(tokens) != 1 or not tokens[0].isascii() or not secrets.compare_digest(tokens[0], self.server.csrf_token):
                raise PermissionError("Missing or invalid session mutation token.")

    def respond(self, status, content, media_type):
        # Capacity bounds active work, not idle browser/API keep-alive pools.
        self.close_connection = True
        try:
            self.send_response(status)
            self.send_header("Content-Type", media_type + ("; charset=utf-8" if media_type.startswith("text/") or media_type == "application/json" else ""))
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            if self.close_connection:
                self.send_header("Connection", "close")
            artifact = self.path.startswith("/artifacts/")
            policy = ("sandbox allow-same-origin; default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; frame-ancestors 'self'; form-action 'none'; base-uri 'none'"
                      if artifact else "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
            self.send_header("Content-Security-Policy", policy)
            self.end_headers()
            self.wfile.write(content)
        except DISCONNECTED_ERRORS + (TimeoutError,):
            self.close_connection = True

    def respond_json(self, status, document):
        self.respond(status, json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8"), "application/json")

    def error_response(self, error):
        from .blockers import WorkflowError
        self.close_connection = True
        if isinstance(error, WorkflowError):
            status = error.status
            code = error.code
            doc = error.to_dict()
        elif isinstance(error, PermissionError):
            status, code = 403, "forbidden"
            doc = {"ok": False, "error": str(error), "code": code, "status": status, "stage": "security", "actor": "owner", "remedy": "Check permissions and try again."}
        elif isinstance(error, FileNotFoundError):
            status, code = 404, "not-found"
            doc = {"ok": False, "error": str(error), "code": code, "status": status, "stage": "system", "actor": "agent", "remedy": "Verify requested resource."}
        else:
            stale = bool(re.search(r'\b(stale|changed|concurrent)\b', str(error).lower()))
            conflict = stale or bool(re.search(r'\b(busy|conflict|locked)\b', str(error).lower()))
            status, code = (409, "conflict") if conflict else (400, "invalid-request")
            doc = {"ok": False, "error": str(error), "code": code, "status": status, "actor": "operator", "remedy": "Correct input data and retry."}
            if conflict:
                doc["category"] = "stale_state"
                doc["actor"] = "owner" if stale else "system"
                doc["diagnostic_code"] = "STALE_REVIEW" if stale else "MUTATION_LOCKED"
                doc["remedy"] = "Refresh the latest state and reconcile changes."
        doc['diagnostic_code'] = doc.get('diagnostic_code') or code.upper().replace('-', '_')
        doc['stage'] = doc.get('stage') or 'system'
        doc['category'] = doc.get('category') or ('stale_state' if status == 409 else 'agent_work')
        doc['remedy'] = doc.get('remedy') or doc.get('next_action') or 'Correct the request fields and retry.'
        doc['next_action'] = doc.get('next_action') or doc['remedy']
        self.respond_json(status, doc)

    def error_response_500(self, error):
        import traceback
        traceback.print_exc()
        self.close_connection = True
        doc = {
            "ok": False,
            "status": 500,
            "code": "internal-error",
            "diagnostic_code": "INTERNAL_ERROR",
            "stage": "system",
            "category": "integrity_failure",
            "error": f"Internal server error occurred: {type(error).__name__}: {error}",
            "actor": "system",
            "remedy": "Check server diagnostics and logs.",
            "next_action": "Check server diagnostics and logs.",
        }
        self.respond_json(500, doc)

    def do_GET(self):
        from .blockers import WorkflowError
        try:
            self.verify_request_origin()
            parsed = urlsplit(self.path)
            if parsed.scheme or parsed.netloc or len(self.path) > 4096:
                raise ValueError("Invalid local application URL.")
            self.get_route(parsed)
        except DISCONNECTED_ERRORS:
            self.close_connection = True
        except (OSError, ValueError, TypeError, WorkflowError) as error:
            self.error_response(error)
        except Exception as error:
            self.error_response_500(error)

    def get_route(self, parsed):
        if parsed.path == "/health" and not parsed.query:
            self.respond_json(200, application_identity(self.server.root))
            return
        if parsed.path in ASSETS and not parsed.query:
            name, media_type = ASSETS[parsed.path]
            path = Path(__file__).parent / "app" / name
            if path.resolve() != path or path.stat().st_nlink > 1 or path.stat().st_size > 2 * 1024 * 1024:
                raise ValueError("Local application assets cannot use linked or oversized files.")
            self.respond(200, path.read_bytes(), media_type)
            return
        if parsed.path.startswith("/artifacts/") and not parsed.query:
            token = parsed.path.removeprefix("/artifacts/")
            if not token or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in token):
                raise FileNotFoundError("Unknown registered artifact.")
            with self.server.session_lock:
                content, media_type = self.server.review_session.artifact(token)
            self.respond(200, content, media_type)
            return
        if parsed.path.startswith("/provisional/") and not parsed.query:
            from .store import output_path
            from .safe_io import is_link_or_junction
            from PIL import Image
            import io
            filename = parsed.path.removeprefix("/provisional/")
            if not filename or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in filename) or ".." in filename or "/" in filename or "\\" in filename:
                raise FileNotFoundError("Invalid provisional filename.")
            prov_dir = output_path(self.server.root, Path(".tmp/provisional"))
            prov_file = prov_dir / filename

            # D03: Validate complete lexical path and every ancestor before resolution
            for ancestor in [prov_file] + list(prov_file.parents):
                if ancestor.exists() and is_link_or_junction(ancestor):
                    raise PermissionError(f"Provisional path or ancestor cannot be a symlink or junction: {ancestor}")

            if not prov_file.is_file():
                raise FileNotFoundError("Provisional artifact not found.")

            resolved = prov_file.resolve()
            try:
                resolved.relative_to(prov_dir.resolve())
            except ValueError:
                raise PermissionError("Provisional artifact path traversed outside .tmp/provisional.")

            for ancestor in [resolved] + list(resolved.parents):
                if ancestor.exists() and is_link_or_junction(ancestor):
                    raise PermissionError(f"Resolved provisional path or ancestor cannot be a symlink or junction: {ancestor}")

            # D03: Reject hard-linked files (st_nlink > 1)
            stat = prov_file.stat()
            if stat.st_nlink > 1:
                raise PermissionError("Provisional artifact cannot be a hard-linked file.")

            if stat.st_size > 25 * 1024 * 1024:
                raise ValueError("Provisional artifact exceeds maximum allowed size.")

            content = prov_file.read_bytes()
            try:
                img = Image.open(io.BytesIO(content))
                img.verify()
            except Exception as e:
                raise ValueError(f"Invalid image format: {e}")

            self.respond(200, content, "image/png")
            return
        if parsed.path == "/api/session" and not parsed.query:
            self.respond_json(200, {"csrf_token": self.server.csrf_token, "api_version": 1})
            return
        query = parse_qs(parsed.query, strict_parsing=True)
        if any(len(entries) != 1 for entries in query.values()):
            raise ValueError("Duplicate query parameters are not supported.")
        batch = query.get("batch", [None])[0]
        if parsed.path == "/api/status":
            if set(query) - {"batch"}:
                raise ValueError("Only one explicit batch query parameter is supported.")
            self.respond_json(200, automation_status(self.server.root, batch))
        elif parsed.path == "/api/overview":
            if set(query) - {"batch"}:
                raise ValueError("Only one explicit batch query parameter is supported.")
            self.respond_json(200, automation_overview(self.server.root, batch))
        elif parsed.path == "/api/diagnostics":
            if set(query) - {"batch"}:
                raise ValueError("Only one explicit batch query parameter is supported.")
            from .diagnostics import run_diagnostics
            self.respond_json(200, run_diagnostics(self.server.root, batch=batch or "Batch_001"))
        elif parsed.path == "/api/setup-draft":
            if set(query) - {"batch"}:
                raise ValueError("Only one explicit batch query parameter is supported.")
            from .owner_setup import load_setup_draft, preview_setup
            b = batch or "Batch_001"
            draft = load_setup_draft(self.server.root, b)
            preview = preview_setup(self.server.root, b)
            self.respond_json(200, {
                "draft": draft,
                "preview": preview,
                "draft_fingerprint": preview.get("draft_revision") or preview.get("draft_fingerprint"),
            })
        elif parsed.path == "/api/reviews" and batch:
            allowed_review_params = {"batch", "stage", "status", "search"}
            if set(query) - allowed_review_params:
                raise ValueError("Unsupported query parameters for reviews.")
            stage = query.get("stage", [None])[0]
            status_filter = query.get("status", [None])[0]
            search = query.get("search", [None])[0]
            self.respond_json(200, list_reviews(self.server.root, batch, stage=stage, status_filter=status_filter, search=search, session=self.server.review_session))
        else:
            raise FileNotFoundError("Unknown local application endpoint.")

    def request_document(self):
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise ValueError("Mutation requests require application/json.")
        lengths = self.headers.get_all("Content-Length")
        if self.headers.get("Transfer-Encoding") or not lengths or len(lengths) != 1 or not lengths[0].isdigit():
            raise ValueError("Provide one bounded Content-Length; transfer encoding is not supported.")
        length = int(lengths[0])
        if not 0 < length <= MAX_REQUEST:
            raise ValueError("Request body must be 1–65536 bytes.")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Incomplete JSON request body.")
        return decoded_document(raw, "application request")

    def do_POST(self):
        from .blockers import WorkflowError
        try:
            self.verify_request_origin(mutation=True)
            payload = self.request_document()
            if self.path == "/api/action":
                response = apply_action(self.server.root, payload)
            elif self.path == "/api/review":
                object_fields(payload, ("selection",), "review request")
                with self.server.session_lock:
                    response = self.server.review_session.open_review(payload["selection"])
                self.respond_json(200, response)
                return
            elif self.path == "/api/decision":
                with self.server.session_lock:
                    response = self.server.review_session.decide(payload)
                try:
                    response = {**response, "continuation": plan(self.server.root, payload["selection"]["batch"])}
                except (OSError, ValueError, Exception) as error:
                    response = {**response, "continuation": {"next_actions": [{"kind": "needs-input", "message": str(error)}]}}
            else:
                raise FileNotFoundError("Unknown local mutation endpoint.")
            self.respond_json(200, {"ok": True, "result": response})
        except DISCONNECTED_ERRORS:
            self.close_connection = True
        except (OSError, ValueError, TypeError, WorkflowError) as error:
            self.error_response(error)
        except Exception as error:
            self.error_response_500(error)


def serve(root, port=8765):
    with LocalReviewServer(root, port) as server:
        print(json.dumps({"url": server.origin, "message": "Local review application; Ctrl+C stops it."}), flush=True)
        try:
            server.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
    return {"stopped": True, "production_ready": False}
