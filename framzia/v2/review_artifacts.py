import base64
from html import escape
import json
from pathlib import Path

from ..storage import digest_bytes, digest_json, identifier
from .fact_validation import fact_shape
from .facts import fact_version
from .registry import source_review_fields
from .sources import thumbnail
from .store import immutable_bytes, json_bytes, output_path, read_document, relative_path, verified_snapshot
from .validation import content_hash, envelope, object_fields


VIEW_FIELDS = ("schema_version", "kind", "batch", "stage", "identity", "content_fingerprint", "candidate_version",
               "candidate_origin", "candidate", "images", "provenance", "catalog_issues", "issues", "input_state",
               "current_decision", "history", "decision_status", "can_approve")


def review_folder(batch, stage, identity, fingerprint):
    if stage not in ("source", "product"):
        raise ValueError("Review stage must be source or product.")
    return (Path(identifier(batch)) / "reviews" / stage / content_hash(identity, "review photo identity")
            / content_hash(fingerprint, "review hash"))


def image_figure(root, reference, role):
    encoded = base64.b64encode(thumbnail(verified_snapshot(root, reference))).decode("ascii")
    fingerprint = reference["sha256"]
    label = "Source product photo" if role == "photo" else "Proposed artwork-only master"
    return (f'<figure><img src="data:image/jpeg;base64,{encoded}" alt="{label}" width="400" height="400">'
            f'<figcaption><strong>{label}</strong><p><code>{fingerprint}</code></p>'
            f'<a href="../../../../../blobs/{fingerprint}" download>Full original snapshot</a></figcaption></figure>')


def displayed_json(document):
    return '<pre dir="auto">' + escape(json.dumps(document, ensure_ascii=False, indent=2)) + '</pre>'


def report_html(root, view, fingerprint):
    figures = "".join(image_figure(root, reference, role) for role, reference in view["images"].items())
    issues = "".join(f'<li dir="auto">{escape(issue)}</li>' for issue in view["issues"] + view["catalog_issues"])
    body = (f'<h1>{escape(view["stage"].title())} review</h1><p>Current decision: <strong>{escape(view["decision_status"])}</strong></p>'
            '<p>This record captures what the operator reviews. A recorded decision is the operator’s stated evidence; '
            'it does not algorithmically prove a clean original or a real commercial fact.</p>'
            f'<p>Exact review hash: <code>{fingerprint}</code></p>'
            f'<p>Selected content fingerprint: <code>{view["content_fingerprint"]}</code></p>'
            f'<div class="pair">{figures}</div><section><h2>Unresolved requirements and catalog conflicts</h2>'
            f'<ul>{issues}</ul><p>{"Approval is blocked until these requirements are resolved." if view["issues"] else "Candidate is complete enough for an explicit review decision."}</p></section>'
            '<section><h2>Exact candidate</h2><p>Null and empty fields are unknown. Numeric zero borders require physical evidence. '
            'HTTPS syntax, reachability and product identity are separate claims; this workflow performs no automatic link fetch.</p>'
            + displayed_json(view["candidate"]) + '</section><section><h2>Current inputs and provenance</h2>'
            + displayed_json({"inputs": view["input_state"], "provenance": view["provenance"]})
            + '</section><section><h2>Decision history at this displayed version</h2>'
            + displayed_json(view["history"]) + '</section>')
    return ('''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>Framzia exact-version review</title><style>
body{font-family:system-ui,sans-serif;background:#f6f3ec;color:#282923;margin:0;padding:clamp(.75rem,3vw,2rem)}
main{max-width:1100px;margin:auto}h1{font-size:2rem}section{padding:1rem;margin:1.5rem 0;background:#fff;border:1px solid #d2d2c9}
.pair{display:flex;flex-wrap:wrap;gap:1rem}figure{margin:0;flex:1 1 260px;min-width:0;max-width:480px}
img{width:100%;height:auto;object-fit:contain}code,p,li{overflow-wrap:anywhere}p,li{line-height:1.5}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.85rem;line-height:1.5}a{color:#24504b}
</style></head><body><main>''' + body + '</main></body></html>').encode("utf-8")


def save_review(root, view):
    fingerprint = digest_json(view)
    folder = review_folder(view["batch"], view["stage"], view["identity"], fingerprint)
    report = report_html(root, view, fingerprint)
    manifest = {"view": view, "report_sha256": digest_bytes(report)}
    report_path = immutable_bytes(root, folder / "review.html", report)
    record_path = immutable_bytes(root, folder / "review.json", json_bytes(manifest))
    return {"review_hash": fingerprint, "review_path": relative_path(root, report_path),
            "record_path": relative_path(root, record_path)}


def stored_review(root, scope, fingerprint):
    batch, stage, identity = scope
    folder = review_folder(batch, stage, identity, fingerprint)
    manifest = read_document(output_path(root, folder / "review.json"))
    object_fields(manifest, ("view", "report_sha256"), "immutable review manifest")
    view = object_fields(manifest["view"], VIEW_FIELDS, "immutable review view")
    envelope(view, "decision-review")
    if (view["batch"], view["stage"], view["identity"]) != scope or digest_json(view) != fingerprint:
        raise ValueError("Review integrity failure or mismatched review identity.")
    if digest_bytes(output_path(root, folder / "review.html").read_bytes()) != manifest["report_sha256"]:
        raise ValueError("Immutable review report integrity failure.")
    validate_view_candidate(root, view)
    for reference in view["images"].values():
        verified_snapshot(root, reference)
    return view


def validate_view_candidate(root, view):
    content_hash(view["content_fingerprint"], "review content fingerprint")
    if view["stage"] == "product":
        fact_shape(view["candidate"])
        if view["candidate_version"]:
            candidate = fact_version(root, view["batch"], view["identity"], view["candidate_version"])
            if candidate["facts"] != view["candidate"] or candidate["content_fingerprint"] != view["content_fingerprint"]:
                raise ValueError("Product review does not match its immutable fact version.")
        return
    if digest_json(view["candidate"]) != view["content_fingerprint"]:
        raise ValueError("Source review does not match its selected-content fingerprint.")
    if view["candidate_origin"] is None:
        return
    origin = content_hash(view["candidate_origin"], "source candidate origin")
    source = read_document(output_path(root, Path(view["batch"]) / "source-reviews" / origin / "review.json"))
    if digest_json(source) != origin:
        raise ValueError("Source review origin integrity failure.")
    source_review_fields(source, view["batch"])
    expected = {category: [candidate for candidate in source[category] if candidate["photo_sha256"] == view["identity"]]
                for category in ("proposals", "ambiguous", "unsuitable", "unmatched")}
    if expected != view["provenance"]:
        raise ValueError("Source review provenance does not match the immutable source proposal.")
