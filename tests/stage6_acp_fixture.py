"""SYNTHETIC ONLY ACP peer; never a real Antigravity or provider invocation."""
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageOps
from stage6_runtime_fixture import EVIDENCE, observations, probe_image_payload

SESSION = "synthetic-acp-session"
MODEL = "synthetic-model"
MODE = os.environ.get("FRAMZIA_SYNTHETIC_MODE", "success")


def send(document):
    print(json.dumps({"jsonrpc": "2.0", **document}, ensure_ascii=False), flush=True)


def reply(request, response):
    send({"id": request["id"], "result": response})


def update(document):
    send({"method": "session/update", "params": {"sessionId": SESSION, "update": document}})


def inspected_images(prompt):
    images = [block for block in prompt if block.get("type") == "image"]
    request = json.loads(prompt[0]["text"])
    expected = request["inputs"]["attachments"]
    if len(images) != len(expected):
        raise ValueError("Synthetic ACP did not receive every image content block.")
    inspected = []
    for block, reference in zip(images, expected):
        content = base64.b64decode(block["data"], validate=True)
        sha256 = hashlib.sha256(content).hexdigest()
        if sha256 != reference["sha256"] or block["mimeType"] != reference["media_type"]:
            raise ValueError("Synthetic ACP received changed image bytes or MIME identity.")
        with Image.open(io.BytesIO(content)) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            inspected.append({"sha256": sha256, "size": list(image.size), "left": image.getpixel((0, image.height // 2)),
                              "right": image.getpixel((image.width - 1, image.height // 2))})
    return request, images, inspected


def payload(request, images, inspected):
    task = request["output"]["task"]
    if task == "probe":
        with Image.open(io.BytesIO(base64.b64decode(images[0]["data"]))) as image:
            returned = probe_image_payload(request, image)
        if MODE == "wrong-probe":
            returned["code"] = "wrong"
        return returned
    if task == "observations":
        return observations(request, inspected)
    if os.environ.get("FRAMZIA_SYNTHETIC_PAYLOAD"):
        return json.loads(Path(os.environ["FRAMZIA_SYNTHETIC_PAYLOAD"]).read_bytes())
    return {"summary": EVIDENCE, "issues": [], "refinement": EVIDENCE}


def invocation(prompt):
    request, images, inspected = inspected_images(prompt)
    control = Path(os.environ["FRAMZIA_SYNTHETIC_CONTROL"])
    control.mkdir(parents=True, exist_ok=True)
    record = {"synthetic_only": True, "pid": os.getpid(), "argv": sys.argv[1:], "images": inspected, "cwd": str(Path.cwd())}
    (control / f"started-{os.getpid()}.json").write_text(json.dumps(record), encoding="utf-8")
    Path("synthetic-native-output.txt").write_text("Must never become canonical output.", encoding="utf-8")
    if MODE in ("barrier", "timeout", "child"):
        if MODE == "child":
            descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            (control / "descendant-pid.txt").write_text(str(descendant.pid), encoding="utf-8")
        while not (control / "release").exists():
            time.sleep(0.025)
    return request, images, inspected


def generate(request):
    contract, images, inspected = invocation(request["params"]["prompt"])
    if MODE in ("host-read", "host-write", "terminal", "permission"):
        methods = {"host-read": "fs/read_text_file", "host-write": "fs/write_text_file", "terminal": "terminal/create", "permission": "session/request_permission"}
        send({"id": "synthetic-host-request", "method": methods[MODE], "params": {"sessionId": SESSION,
              "path": os.environ.get("FRAMZIA_SYNTHETIC_OUTSIDE", "outside-workspace.txt"), "content": "forbidden", "command": "forbidden"}})
        received = json.loads(sys.stdin.readline())
        Path(os.environ["FRAMZIA_SYNTHETIC_CONTROL"], "host-response.json").write_text(json.dumps(received), encoding="utf-8")
        return
    if MODE == "tool-call":
        update({"sessionUpdate": "tool_call", "toolCallId": "forbidden", "title": "SYNTHETIC forbidden tool", "kind": "read", "status": "in_progress"})
        time.sleep(30)
        return
    if MODE in ("oversized", "oversized-log", "native-log"):
        if MODE == "native-log":
            argv = sys.argv[1:]
            Path(argv[argv.index("--log-file") + 1]).write_bytes(b"x" * (2 * 1024 * 1024))
        else:
            stream = sys.stdout if MODE == "oversized" else sys.stderr
            stream.write("x" * (2 * 1024 * 1024))
            stream.flush()
        time.sleep(30)
        return
    update({"sessionUpdate": "usage_update", "cost": {"amount": 0.002, "currency": "USD"}})
    update({"sessionUpdate": "usage_update", "cost": {"amount": 0.004, "currency": "USD"}})
    if MODE in ("retryable", "auth"):
        explanation = "503 temporary service unavailable" if MODE == "retryable" else "Authentication unavailable"
        send({"id": request["id"], "error": {"code": -32603, "message": explanation}})
        return
    envelope = {**contract["output"], "payload": payload(contract, images, inspected)}
    if MODE == "wrong-identity":
        envelope["job_id"] = "0" * 64
    if MODE == "unknown-field":
        envelope["approval"] = "forbidden synthetic consent"
    text = "not JSON" if MODE == "malformed" else json.dumps(envelope, ensure_ascii=False)
    split = len(text) // 2
    for fragment in (text[:split], text[split:]):
        update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": fragment}})
    reply(request, {"stopReason": "end_turn"})


def main():
    for line in sys.stdin:
        request = json.loads(line)
        method = request.get("method")
        if method == "initialize":
            reply(request, {"protocolVersion": 1, "agentCapabilities": {"promptCapabilities": {"image": MODE != "no-image"}}})
        elif method == "session/new":
            if request["params"]["mcpServers"] != []:
                raise ValueError("Synthetic ACP received unexpected MCP servers.")
            choices = [{"modelId": MODEL}] if MODE != "unavailable-model" else [{"modelId": "different-model"}]
            reply(request, {"sessionId": SESSION, "models": {"availableModels": choices, "currentModelId": "synthetic-default"},
                            "modes": {"availableModes": [{"id": "plan"}], "currentModeId": "default"}})
        elif method == "session/set_mode":
            update({"sessionUpdate": "current_mode_update", "currentModeId": request["params"]["modeId"]})
            reply(request, {})
        elif method == "session/set_model":
            update({"sessionUpdate": "config_option_update", "configOptions": [{"id": "model", "currentValue": request["params"]["modelId"]}]})
            reply(request, {})
            if MODE == "blocked-input":
                time.sleep(120)
        elif method == "session/prompt":
            generate(request)


if __name__ == "__main__":
    main()
