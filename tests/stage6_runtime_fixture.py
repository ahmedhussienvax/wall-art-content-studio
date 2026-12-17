"""Controllable SYNTHETIC ONLY subprocess, never a provider/model integration."""
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

EVIDENCE = "SYNTHETIC ONLY Stage 6 subprocess fixture; no real inspection, facts, research or consent."


def emit(document):
    print(json.dumps({"type": "text", "part": {"text": json.dumps(document, ensure_ascii=False)}}), flush=True)
    if os.environ.get("FRAMZIA_SYNTHETIC_MODE") != "no-usage":
        print(json.dumps({"type": "step_finish", "part": {"cost": 0.002, "tokens": {"input": 10, "output": 20}}}), flush=True)


def inspect_attachments(request):
    argv = sys.argv[1:]
    paths = [Path(argv[index + 1]) for index, argument in enumerate(argv) if argument == "--file"]
    references = request["inputs"]["attachments"]
    if len(paths) != len(references):
        raise ValueError("Synthetic boundary did not receive every full image attachment.")
    inspected = []
    for path, reference in zip(paths, references):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != reference["sha256"]:
            raise ValueError("Synthetic subprocess received altered attachment bytes.")
        with Image.open(path) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            inspected.append({"sha256": digest, "size": list(image.size), "left": image.getpixel((0, image.height // 2)),
                              "right": image.getpixel((image.width - 1, image.height // 2))})
    return inspected


def observations(request, inspected):
    batch = request["output"]["payload"]["batch"]
    entries = []
    for image in inspected:
        entries.append({"source_sha256": image["sha256"], "inspector": "SYNTHETIC ONLY local subprocess",
                        "method": "direct_image_view", "inspected_at": datetime.now().astimezone().date().isoformat(), "evidence": EVIDENCE,
                        "visual_description": f"{EVIDENCE} Raster dimensions {image['size']}; left edge {image['left']}, right edge {image['right']}.",
                        "interpretation": EVIDENCE + " Distinct left/right markers create an intentionally asymmetric fixture.",
                        "disposition": "include", "uncertainties": [], "exclusion_reason": None})
    return {"schema_version": 2, "kind": "observations-draft", "batch": batch, "observations": entries}


def probe_image_payload(request, actual):
    # Randomness is fixed at the external test boundary. Validate actual attached
    # pixels against the known challenge; do not manufacture a production probe.
    expected = Image.new("RGB", (640, 360), "white")
    draw = ImageDraw.Draw(expected)
    draw.text((48, 38), "12AB34CD", fill="black", font=ImageFont.load_default(size=60))
    draw.rectangle((55, 160, 190, 295), fill="red")
    draw.ellipse((350, 160, 490, 300), fill="blue")
    if ImageChops.difference(expected, actual.convert("RGB")).getbbox() is not None:
        raise ValueError("Synthetic probe attachment differs from its actual expected image.")
    if "12AB34CD" in json.dumps(request):
        raise ValueError("Image challenge answer leaked into text input.")
    return {"code": "12AB34CD", "shapes": "SYNTHETIC ONLY observed red square and blue circle."}


def probe_payload(request):
    argv = sys.argv[1:]
    path = Path(argv[argv.index("--file") + 1])
    with Image.open(path) as actual:
        return probe_image_payload(request, actual)


def main():
    request = json.load(sys.stdin)
    mode = os.environ.get("FRAMZIA_SYNTHETIC_MODE", "success")
    inspected = inspect_attachments(request)
    invocation = {"synthetic_only": True, "pid": os.getpid(), "argv": sys.argv[1:], "images": inspected,
                  "permissions": json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{}")), "cwd": str(Path.cwd())}
    Path("synthetic-invocation.json").write_text(json.dumps(invocation, indent=2), encoding="utf-8")
    control = Path(os.environ["FRAMZIA_SYNTHETIC_CONTROL"]) if os.environ.get("FRAMZIA_SYNTHETIC_CONTROL") else None
    if control:
        control.mkdir(parents=True, exist_ok=True)
        (control / f"started-{os.getpid()}.json").write_text(json.dumps(invocation), encoding="utf-8")
    if mode == "auth":
        print("SYNTHETIC ONLY authentication unavailable", file=sys.stderr)
        return 7
    if mode == "retryable":
        print("SYNTHETIC ONLY transient provider unavailable", file=sys.stderr)
        return 9
    if mode == "retryable-usage":
        print(json.dumps({"type": "step_finish", "part": {"cost": 0.002, "tokens": {"input": 10, "output": 20}}}), flush=True)
        print("SYNTHETIC ONLY transient provider failure after reported usage", file=sys.stderr)
        return 9
    if mode in ("oversized", "oversized-log"):
        stream = sys.stdout if mode == "oversized" else sys.stderr
        stream.write("x" * (10 * 1024 * 1024))
        stream.flush()
        return 0
    if mode in ("timeout", "barrier", "child"):
        if mode == "child":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if control:
                (control / "descendant-pid.txt").write_text(str(child.pid), encoding="utf-8")
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline and not (control and (control / "release").exists()):
            time.sleep(0.025)
    if mode == "malformed":
        print('{"type":"text","part":{"text":"not valid JSON"}}', flush=True)
        return 0
    if mode in ("non-object-event", "non-object-text-part", "non-object-finish-part"):
        events = {"non-object-event": [], "non-object-text-part": {"type": "text", "part": []},
                  "non-object-finish-part": {"type": "step_finish", "part": None}}
        print(json.dumps(events[mode]), flush=True)
        return 0
    envelope = dict(request["output"])
    task = envelope["task"]
    if task == "observations":
        envelope["payload"] = observations(request, inspected)
    elif task == "probe":
        envelope["payload"] = probe_payload(request)
    elif os.environ.get("FRAMZIA_SYNTHETIC_PAYLOAD"):
        envelope["payload"] = json.loads(Path(os.environ["FRAMZIA_SYNTHETIC_PAYLOAD"]).read_text(encoding="utf-8"))
    else:
        print("SYNTHETIC ONLY fixture payload not configured for " + task, file=sys.stderr)
        return 3
    if mode == "wrong-identity":
        envelope["job_id"] = "0" * 64
    if mode == "wrong-probe":
        envelope["payload"]["code"] = "wrong"
    if mode == "missing-image":
        envelope["payload"]["observations"].pop()
    if mode == "unknown-field":
        envelope["approval"] = "forbidden synthetic consent"
    emit(envelope)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
