"""Bounded image-only ACP requests to the installed native Antigravity CLI."""
import base64
import json
import math
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

from ..storage import digest_bytes, timestamp
from . import automation_runtime as runtime
from .acp_io import PacketWrite
from .automation_process import child_ownership
from .store import decoded_document, json_bytes


def object_value(document, field):
    field_value = document.get(field)
    if not isinstance(field_value, dict):
        raise runtime.RuntimeFailure("Antigravity ACP returned a malformed " + field + " object.", "validation")
    return field_value


def available_ids(document, field):
    entries = document.get(field)
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise runtime.RuntimeFailure("Antigravity ACP returned malformed mode/model choices.", "validation")
    return entries


def prompt_blocks(job, attachments, allowance):
    blocks = [{"type": "text", "text": json.dumps(runtime.prompt_document(job), ensure_ascii=False)}]
    for path, reference in zip(attachments, job["spec"]["inputs"]["attachments"]):
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise runtime.RuntimeFailure("Antigravity attachments must be ordinary staged files.", "validation")
        with path.open("rb") as stream:
            content = stream.read(allowance + 1)
        if len(content) > allowance or digest_bytes(content) != reference["sha256"]:
            raise runtime.RuntimeFailure("An Antigravity attachment changed or exceeded its allowance.", "stale")
        blocks.append({"type": "text", "text": "Full image SHA256: " + reference["sha256"]})
        blocks.append({"type": "image", "mimeType": reference["media_type"],
                       "data": base64.b64encode(content).decode("ascii")})
    return blocks


def native_arguments(config, folder):
    # A relative app-data name is required; the Gemini directory anchors it in the owned temporary root.
    return runtime.native_command(config) + ["acp", "--stdio", "--sandbox", "--include-default-customizations=false",
        "--gemini-dir", str(folder.parent / "gemini"), "--app-data-dir", "framzia-runtime",
        "--log-file", str(folder / "native.log")]


def request_failure(method, message):
    details = object_value(message, "error")
    explanation = str(details.get("message", "")).lower()
    transient = any(marker in explanation for marker in ("429", "503", "temporar", "rate limit", "quota", "timeout", "exhaust"))
    category = "retryable" if transient else "input"
    return runtime.RuntimeFailure("Antigravity " + method + " failed; inspect retained logs and native authentication/model configuration.", category)


def reported_usage(stdout):
    usage = None
    for line in stdout.splitlines():
        try:
            event = decoded_document(line, "Antigravity usage event")
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("method") != "session/update":
            continue
        parameters = event.get("params", {})
        update = parameters.get("update", {}) if isinstance(parameters, dict) else {}
        if isinstance(update, dict) and update.get("sessionUpdate") == "usage_update":
            usage = update.get("cost")
    cost = usage.get("amount") if isinstance(usage, dict) and usage.get("currency") == "USD" else None
    if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
        cost = None
    return {"cost_usd": cost, "tokens": None}


class BoundedMessages:
    def __init__(self, stream, allowance):
        self.stream, self.allowance = stream, allowance
        self.captured = bytearray()
        self.messages = queue.Queue(maxsize=256)
        self.overflow = threading.Event()
        self.thread = threading.Thread(target=self.read, daemon=True)

    def publish(self, message):
        try:
            self.messages.put_nowait(message)
        except queue.Full:
            self.overflow.set()

    def decode_line(self, line):
        if not line.strip():
            return
        try:
            event = decoded_document(line, "Antigravity ACP event")
            if not isinstance(event, dict) or event.get("jsonrpc") != "2.0":
                raise ValueError("ACP output must contain JSON-RPC objects.")
        except ValueError:
            self.publish(runtime.RuntimeFailure("Antigravity emitted invalid ACP output.", "validation"))
            return
        self.publish(event)

    def read(self):
        pending = bytearray()
        while chunk := self.stream.read1(4096):
            remaining = self.allowance - len(self.captured)
            stored = chunk[:max(0, remaining)]
            self.captured.extend(stored)
            if len(chunk) > remaining:
                self.overflow.set()
            if self.overflow.is_set():
                continue
            pending.extend(stored)
            while b"\n" in pending:
                line, _, pending = pending.partition(b"\n")
                self.decode_line(bytes(line))
        if pending and not self.overflow.is_set():
            self.decode_line(bytes(pending))
        self.publish(None)
        self.stream.close()


class AntigravitySession:
    def __init__(self, child, request):
        self.child, self.config, self.folder = child, request["config"], request["folder"]
        self.control = request["control"]
        self.deadline = time.monotonic() + self.config["limits"]["timeout_seconds"]
        self.incoming = BoundedMessages(child.stdout, self.config["limits"]["max_output_bytes"])
        self.stderr, self.log_overflow = bytearray(), threading.Event()
        self.error_reader = threading.Thread(target=runtime.read_bounded,
            args=(child.stderr, self.config["limits"]["max_log_bytes"], self.stderr, self.log_overflow), daemon=True)
        self.request_id, self.session_id = 0, None
        self.context_sha256 = request["context_sha256"]
        self.writers = []
        self.fragments, self.options = [], {}
        self.mode_id, self.model_id = None, None

    def start(self):
        self.incoming.thread.start()
        self.error_reader.start()

    def native_log_size(self):
        path = self.folder / "native.log"
        if not path.exists():
            return 0
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            raise runtime.RuntimeFailure("Native diagnostic log must be an ordinary owned file.", "validation")
        return path.stat().st_size

    def check_output_limits(self):
        if self.incoming.overflow.is_set() or self.log_overflow.is_set():
            raise runtime.RuntimeFailure("Antigravity output/log allowance exceeded.", "validation")
        if len(self.stderr) + self.native_log_size() > self.config["limits"]["max_log_bytes"]:
            raise runtime.RuntimeFailure("Antigravity native diagnostic log allowance exceeded.", "validation")
        if runtime.temporary_bytes(self.folder.parent) > self.config["storage_allowance"]:
            raise runtime.RuntimeFailure("Antigravity isolated state exceeded the stored-work allowance.", "input")

    def check_limits(self):
        requested = self.control(self.child.pid)
        if requested:
            raise runtime.RuntimeFailure("Worker " + requested + " requested; Antigravity stopped.", requested)
        self.check_output_limits()
        if time.monotonic() >= self.deadline:
            raise runtime.RuntimeFailure("Antigravity timeout; owned process tree stopped.")

    def send(self, document):
        content = json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
        if len(content) > self.config["limits"]["max_input_bytes"]:
            raise runtime.RuntimeFailure("Encoded Antigravity request exceeds the input allowance.", "input")
        packet = PacketWrite(self.child.stdin, content)
        self.writers.append(packet)
        packet.thread.start()
        while not packet.completed.wait(timeout=0.05):
            self.check_limits()
        if packet.failure:
            raise runtime.RuntimeFailure("Antigravity closed its input before completing the request.", "input") from packet.failure

    def next_message(self):
        while True:
            self.check_limits()
            try:
                message = self.incoming.messages.get(timeout=0.05)
            except queue.Empty:
                continue
            if isinstance(message, runtime.RuntimeFailure):
                raise message
            if message is None:
                raise runtime.RuntimeFailure("Antigravity ended before returning a complete ACP result.", "input")
            return message

    def request(self, method, parameters):
        self.request_id += 1
        requested = self.request_id
        self.send({"jsonrpc": "2.0", "id": requested, "method": method, "params": parameters})
        while True:
            message = self.next_message()
            if "method" in message:
                self.dispatch(message)
                continue
            if message.get("id") != requested:
                raise runtime.RuntimeFailure("Antigravity returned an unmatched response identity.", "validation")
            if "error" in message:
                raise request_failure(method, message)
            return object_value(message, "result")

    def deny_host_request(self, message):
        if message["method"] == "session/request_permission":
            reply = {"result": {"outcome": {"outcome": "cancelled"}}}
        else:
            reply = {"error": {"code": -32601, "message": "Host tool access is disabled for draft generation."}}
        self.send({"jsonrpc": "2.0", "id": message["id"], **reply})
        raise runtime.RuntimeFailure("Antigravity requested forbidden host/tool access; no draft imported.", "input")

    def read_request(self, message):
        parameters = object_value(message, "params")
        supplied = parameters.get("path")
        expected = self.folder / "request.json"
        allowed = isinstance(supplied, str) and Path(supplied).resolve() == expected
        if not allowed or expected.resolve() != expected or expected.stat().st_nlink != 1:
            self.deny_host_request(message)
        content = expected.read_bytes()
        if len(content) > self.config["limits"]["max_input_bytes"]:
            raise runtime.RuntimeFailure("Staged context exceeds its allowance.", "input")
        if digest_bytes(content) != self.context_sha256:
            raise runtime.RuntimeFailure("Staged Antigravity context changed before reading.", "validation")
        self.send({"jsonrpc": "2.0", "id": message["id"], "result": {"content": content.decode("utf-8")}})

    def dispatch(self, message):
        if not isinstance(message.get("method"), str):
            raise runtime.RuntimeFailure("Antigravity configuration update must be an ACP notification.", "validation")
        if "id" in message:
            if message["method"] == "fs/read_text_file":
                self.read_request(message)
            else:
                self.deny_host_request(message)
        elif message["method"] == "session/update":
            self.session_update(object_value(message, "params"))

    def session_update(self, parameters):
        if self.session_id and parameters.get("sessionId") != self.session_id:
            raise runtime.RuntimeFailure("Antigravity sent another session's update.", "validation")
        update = object_value(parameters, "update")
        kind = update.get("sessionUpdate")
        if kind in ("tool_call", "tool_call_update"):
            raise runtime.RuntimeFailure("Antigravity attempted tool use in a direct-image draft request.", "input")
        if kind == "current_mode_update":
            self.mode_id = update.get("currentModeId")
        elif kind == "config_option_update":
            options = available_ids(update, "configOptions")
            if not all(isinstance(option.get("id"), str) for option in options):
                raise runtime.RuntimeFailure("Antigravity configuration option IDs must be text.", "validation")
            self.options.update({option.get("id"): option.get("currentValue") for option in options})
        elif kind == "agent_message_chunk":
            content = object_value(update, "content")
            if content.get("type") != "text" or not isinstance(content.get("text"), str):
                raise runtime.RuntimeFailure("Antigravity draft text must be a text content block.", "validation")
            self.fragments.append(content["text"])

    def configured(self):
        model = self.config["model"]
        reported = self.options.get("model", self.model_id)
        match = re.fullmatch(r"(gemini-.+)-(low|medium|high)", model)
        model_matches = reported == model or bool(match and reported == match[1] and self.options.get("thought_level") == match[2])
        return self.mode_id == "plan" and model_matches

    def configure(self):
        initialized = self.request("initialize", {"protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": True, "writeTextFile": True}, "terminal": False},
            "clientInfo": {"name": "framzia-draft-worker", "version": "1"}})
        capabilities = object_value(object_value(initialized, "agentCapabilities"), "promptCapabilities")
        if type(initialized.get("protocolVersion")) is not int or initialized["protocolVersion"] != 1 or capabilities.get("image") is not True:
            raise runtime.RuntimeFailure("Antigravity must support ACP v1 and direct image input.", "input")
        session = self.request("session/new", {"cwd": str(self.folder), "mcpServers": []})
        self.session_id = session.get("sessionId")
        if not isinstance(self.session_id, str) or not self.session_id:
            raise runtime.RuntimeFailure("Antigravity returned no session identity.", "validation")
        self.select_mode_and_model(session)
        while not self.configured():
            self.dispatch(self.next_message())

    def select_mode_and_model(self, session):
        modes, models = object_value(session, "modes"), object_value(session, "models")
        if not any(mode.get("id") == "plan" for mode in available_ids(modes, "availableModes")):
            raise runtime.RuntimeFailure("Antigravity has no plan mode; draft-only execution is blocked.", "input")
        if not any(model.get("modelId") == self.config["model"] for model in available_ids(models, "availableModels")):
            raise runtime.RuntimeFailure("The exact configured Antigravity model is unavailable; no fallback is allowed.", "input")
        self.mode_id, self.model_id = modes.get("currentModeId"), models.get("currentModelId")
        self.request("session/set_mode", {"sessionId": self.session_id, "modeId": "plan"})
        self.request("session/set_model", {"sessionId": self.session_id, "modelId": self.config["model"]})

    def generate(self, blocks):
        self.configure()
        response = self.request("session/prompt", {"sessionId": self.session_id, "prompt": blocks})
        if response.get("stopReason") != "end_turn":
            raise runtime.RuntimeFailure("Antigravity did not finish the requested draft turn.", "validation")
        self.check_limits()
        if not self.fragments:
            raise runtime.RuntimeFailure("Antigravity returned no structured draft text.", "validation")
        draft = decoded_document("".join(self.fragments).encode("utf-8"), "Antigravity draft")
        if not isinstance(draft, dict):
            raise runtime.RuntimeFailure("Antigravity draft must be a JSON object.", "validation")
        return draft

    def retained_logs(self):
        for packet in self.writers:
            packet.thread.join(timeout=5)
        self.incoming.thread.join(timeout=5)
        self.error_reader.join(timeout=5)
        allowance = self.config["limits"]["max_log_bytes"]
        diagnostic = bytes(self.stderr)
        path = self.folder / "native.log"
        if path.exists():
            self.native_log_size()
            marker = b"\n--- Antigravity native diagnostic prefix ---\n"
            remaining = max(0, allowance - len(diagnostic) - len(marker))
            if remaining:
                with path.open("rb") as stream:
                    diagnostic += marker + stream.read(remaining)
        return bytes(self.incoming.captured), diagnostic[:allowance]


def start_native_session(root, job, request):
    folder, config = request["folder"], request["config"]
    attachments = runtime.prepare_workspace(root, job, folder, config)
    blocks = prompt_blocks(job, attachments, config["limits"]["max_input_bytes"])
    request = {**request, "context_sha256": digest_bytes(json_bytes(runtime.prompt_document(job)))}
    try:
        child = subprocess.Popen(native_arguments(config, folder), cwd=folder, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **runtime.child_options())
    except OSError as error:
        raise runtime.RuntimeFailure("Could not start native Antigravity: " + str(error), "input") from error
    return AntigravitySession(child, request), blocks


def run_native_session(session, blocks):
    child = session.child
    with child_ownership(child):
        try:
            return session.generate(blocks)
        except runtime.RuntimeFailure:
            raise
        except ValueError as error:
            raise runtime.RuntimeFailure(str(error), "validation") from error
        except OSError as error:
            raise runtime.RuntimeFailure("Isolated Antigravity I/O failed: " + str(error), "input") from error
        except KeyboardInterrupt as error:
            raise runtime.RuntimeFailure("Foreground Antigravity worker interrupted; child cleanup completed.", "paused") from error
        finally:
            runtime.terminate_child(child)


def retain_session_logs(session):
    runtime.terminate_child(session.child)
    stdout, stderr = session.retained_logs()
    (session.folder / "stdout.jsonl").write_bytes(stdout)
    (session.folder / "stderr.log").write_bytes(stderr)
    try:
        session.child.stdin.close()
    except BrokenPipeError:
        pass  # A stopped ACP peer may have already closed its input.
    return stdout


def execute_isolated(root, job, request):
    session, blocks = start_native_session(root, job, request)
    try:
        session.start()
        try:
            draft = run_native_session(session, blocks)
        finally:
            stdout = retain_session_logs(session)
        session.check_output_limits()
    except runtime.RuntimeFailure as error:
        error.usage = reported_usage(bytes(session.incoming.captured))
        raise
    return {"draft": draft, "usage": reported_usage(stdout), "finished_at": timestamp()}
