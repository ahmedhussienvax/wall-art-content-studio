"""Session-scoped exact review exposure and existing stage decision adapters."""
import base64
import os
import secrets
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from urllib.parse import unquote, urlsplit

from ..storage import digest_bytes, identifier
from . import article_reviews
from .article_inputs import LANGUAGES
from .article_reviews import decide_edition, review_edition
from .artistic_store import journal_ids
from .creative_reviews import (
    creative_history,
    creative_view,
    decide_creative,
    review_creative,
)
from .decisions import decision_history
from .review_context import review_context
from .reviews import decide, displayed_view, review
from .store import output_path, rooted_path
from .validation import content_hash, object_fields
from .wall_reviews import decide_wall, review_wall, wall_decision_history, wall_view

SELECTION_FIELDS = {"source": ("identity",), "product": ("identity",), "creative": ("candidate_id",),
                    "template": ("template_id",), "mockup": ("candidate_id", "template_id"),
                    "article": ("candidate_id", "template_id", "language")}
REVIEW_MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".webp": "image/webp", ".html": "text/html"}
MAX_ARTIFACT_BYTES = 128 * 1024 * 1024


def bounded_artifact_bytes(path):
    with path.open("rb") as source:
        metadata = os.fstat(source.fileno())
        if metadata.st_nlink > 1 or metadata.st_size > MAX_ARTIFACT_BYTES:
            raise ValueError("Review artifacts must be bounded ordinary files without links.")
        content = source.read(MAX_ARTIFACT_BYTES + 1)
    if len(content) > MAX_ARTIFACT_BYTES:
        raise ValueError("Review artifact exceeded its byte allowance while being read.")
    return content


def validate_selection(selection):
    if not isinstance(selection, dict) or not isinstance(selection.get("stage"), str) or selection["stage"] not in SELECTION_FIELDS:
        raise ValueError("Select a supported review stage.")
    object_fields(selection, ("batch", "stage", *SELECTION_FIELDS[selection["stage"]]), "review selection")
    if not all(isinstance(entry, str) for entry in selection.values()):
        raise ValueError("Review selection fields must be text.")
    identifier(selection["batch"])
    for field in SELECTION_FIELDS[selection["stage"]]:
        if field == "identity":
            content_hash(selection[field], "review source identity")
        elif field == "language":
            if selection[field] not in ("ar", "en"):
                raise ValueError("Select ar or en explicitly for an article review.")
        else:
            identifier(selection[field])
    return selection


def stage_review(root, selection):
    selection = validate_selection(selection)
    stage = selection["stage"]
    if stage in ("source", "product"):
        return review(root, selection["batch"], stage, selection["identity"])
    if stage == "creative":
        return review_creative(root, selection["batch"], selection["candidate_id"])
    if stage == "article":
        return review_edition(root, {key: entry for key, entry in selection.items() if key != "stage"})
    return review_wall(root, {"candidate_id": None, **selection})


def stage_decision(root, selection, payload):
    request = SimpleNamespace(**selection, **{field: payload[field] for field in ("decision", "expected_hash", "reviewer", "evidence")})
    stage = selection["stage"]
    if stage in ("source", "product"):
        return decide(root, request)
    if stage == "creative":
        return decide_creative(root, request)
    if stage == "article":
        return decide_edition(root, {key: entry for key, entry in selection.items() if key != "stage"}, request)
    return decide_wall(root, request, {"candidate_id": None, **selection})


def compose_candidate_composition_preview(root, batch, candidate_id, c_view, session):
    from PIL import Image
    from .store import verified_snapshot
    from .wall_raster import decode_raster
    images = c_view.get("images", {})
    if not images:
        return None
    assignments = c_view.get("candidate", {}).get("proposal", {}).get("assignments", [])
    ordered_refs = []
    if assignments:
        for asgn in assignments:
            sha = asgn.get("source_sha256")
            if sha and sha in images:
                ordered_refs.append(images[sha])
    if not ordered_refs:
        ordered_refs = list(images.values())

    if len(ordered_refs) == 1:
        first_ref = ordered_refs[0]
        return session.register_image(
            first_ref["snapshot"],
            sha256=first_ref["sha256"],
            media_type=first_ref.get("media_type", "image/jpeg"),
        )

    loaded_imgs = []
    for ref in ordered_refs:
        loaded_imgs.append(decode_raster(verified_snapshot(root, ref)))

    if not loaded_imgs:
        return None
    if len(loaded_imgs) == 1:
        first_ref = ordered_refs[0]
        return session.register_image(first_ref["snapshot"], sha256=first_ref["sha256"], media_type=first_ref.get("media_type", "image/jpeg"))

    count = len(loaded_imgs)
    cols = count if count <= 4 else (3 if count <= 6 else 4)
    rows = (count + cols - 1) // cols
    target_h = 240
    thumbs = []
    for img in loaded_imgs:
        aspect = img.width / max(1, img.height)
        new_w = max(40, min(500, round(target_h * aspect)))
        thumbs.append(img.resize((new_w, target_h), Image.Resampling.LANCZOS))

    row_widths = []
    padding = 24
    gap = 16
    for r in range(rows):
        row_slice = thumbs[r * cols : (r + 1) * cols]
        w = sum(t.width for t in row_slice) + gap * max(0, len(row_slice) - 1)
        row_widths.append(w)

    max_row_w = max(row_widths)
    total_w = max_row_w + 2 * padding
    total_h = rows * target_h + gap * (rows - 1) + 2 * padding

    canvas = Image.new("RGB", (total_w, total_h), (244, 243, 239))
    y = padding
    for r in range(rows):
        row_slice = thumbs[r * cols : (r + 1) * cols]
        row_w = row_widths[r]
        x = padding + (max_row_w - row_w) // 2
        for t in row_slice:
            canvas.paste(t, (x, y))
            x += t.width + gap
        y += target_h + gap

    import io
    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    composite_bytes = buf.getvalue()
    comp_sha = digest_bytes(composite_bytes)

    dest_dir = output_path(root, Path(batch) / "creative" / "candidates" / identifier(candidate_id))
    dest_dir.mkdir(parents=True, exist_ok=True)
    comp_file = dest_dir / f"composition_{comp_sha[:12]}.png"
    if not comp_file.is_file():
        comp_file.write_bytes(composite_bytes)

    return session.register_image(
        comp_file.relative_to(root),
        sha256=comp_sha,
        media_type="image/png",
        role="preview",
    )


def list_reviews(root, batch, stage=None, status_filter=None, search=None, session=None):
    identifier(batch)
    if stage is not None and stage not in SELECTION_FIELDS:
        raise ValueError('Unknown review stage filter.')
    if status_filter is not None and status_filter.lower() not in VALID_STATUS_FILTERS:
        raise ValueError('Unknown review status filter.')
    context = review_context(root, batch)
    entries, issues = [], []
    for identity in sorted({source["sha256"] for source in context.preparation["files"]}):
        for s in ("source", "product"):
            selected = {"batch": batch, "stage": s, "identity": identity}
            view = displayed_view(context, s, identity, decision_history(root, (batch, s, identity)))
            entries.append(review_summary(selected, view))
    for candidate_id in journal_ids(root, Path(batch) / "creative/candidates"):
        selected = {"batch": batch, "stage": "creative", "candidate_id": candidate_id}
        c_view = creative_view(context, candidate_id, creative_history(context, candidate_id))
        c_summary = review_summary(selected, c_view)
        if session and c_view.get("images"):
            preview_url = compose_candidate_composition_preview(root, batch, candidate_id, c_view, session)
            if preview_url:
                c_summary["preview_url"] = preview_url
        entries.append(c_summary)
    for template_id in journal_ids(root, Path(batch) / "templates"):
        selected = {"batch": batch, "stage": "template", "template_id": template_id}
        wall = {"candidate_id": None, **selected}
        entries.append(review_summary(selected, wall_view(context, wall, wall_decision_history(context, wall))))
    for candidate_id in journal_ids(root, Path(batch) / "mockups"):
        for template_id in journal_ids(root, Path(batch) / "mockups" / candidate_id):
            selected = {"batch": batch, "stage": "mockup", "candidate_id": candidate_id, "template_id": template_id}
            entries.append(review_summary(selected, wall_view(context, selected, wall_decision_history(context, selected))))
    for candidate_id in journal_ids(root, Path(batch) / "articles"):
        for template_id in journal_ids(root, Path(batch) / "articles" / candidate_id):
            selection = {"batch": batch, "candidate_id": candidate_id, "template_id": template_id}
            for language in LANGUAGES:
                summary, blocked_issues = article_review_summary(root, {**selection, "language": language})
                if summary is not None:
                    entries.append(summary)
                issues.extend(blocked_issues)
    if stage or status_filter or search:
        entries = [e for e in entries if matches_review_filter(e, stage, status_filter, search)]
    return {"reviews": entries, "issues": list(dict.fromkeys(issues))}


def article_review_summary(root, selection):
    try:
        state = article_reviews.current_state(root, selection)
        history = article_reviews.decision_history(root, selection)
    except (OSError, ValueError) as error:
        return None, [str(error)]
    view = {"decision_status": article_reviews.decision_status(state, history),
            "can_approve": not state["issues"], "issues": state["issues"],
            "title": state["content"]["metadata"].get("title", "")}
    return review_summary({**selection, "stage": "article"}, view), []


VALID_STATUS_FILTERS = {
    "ready",
    "unresolved",
    "pending",
    "unreviewed",
    "approved",
    "rejected",
    "changes-requested",
    "changes_requested",
    "stale",
    "unsuitable",
    "ambiguous",
}


def matches_review_filter(entry, stage=None, status_filter=None, search=None):
    if stage and entry["stage"] != stage:
        return False
    if status_filter:
        s = status_filter.lower()
        if s not in VALID_STATUS_FILTERS:
            raise ValueError(
                f"Unknown status_filter '{status_filter}'. Supported filters: {sorted(VALID_STATUS_FILTERS)}"
            )
        if s == "ready":
            if not entry.get("can_approve"):
                return False
        elif s in ("unresolved", "pending"):
            if entry["decision_status"] not in (
                "unreviewed",
                "pending",
                "needs-input",
                "blocked",
                "uninspected",
                "changes_requested",
                "changes-requested",
                "stale",
            ):
                return False
        elif s == "unreviewed":
            if entry["decision_status"] not in ("unreviewed", "uninspected"):
                return False
        elif s == "approved":
            if entry["decision_status"] != "approved":
                return False
        elif s == "rejected":
            if entry["decision_status"] != "rejected":
                return False
        elif s in ("changes-requested", "changes_requested"):
            if entry["decision_status"] not in ("changes-requested", "changes_requested"):
                return False
        elif s == "stale":
            if entry["decision_status"] != "stale":
                return False
        elif s == "unsuitable":
            if entry["decision_status"] != "unsuitable" and not any("unsuitable" in i.lower() for i in entry.get("issues", [])):
                return False
        elif s == "ambiguous":
            if not any("ambiguous" in i.lower() or "conflict" in i.lower() for i in entry.get("issues", [])):
                return False
    if search:
        query = search.strip().lower()
        fields_to_search = [
            entry.get("title", ""),
            entry.get("stage", ""),
            entry.get("product_id", ""),
            entry["selection"].get("identity", ""),
            entry["selection"].get("candidate_id", ""),
            entry["selection"].get("template_id", ""),
            *entry.get('filename_aliases', []),
        ]
        if not any(query in str(f).lower() for f in fields_to_search):
            return False
    return True


def review_summary(selection, view):
    stage = selection["stage"]
    title = selection.get("candidate_id") or selection.get("template_id") or selection.get("identity", "")[:12]
    if view.get("candidate", {}).get("proposal"):
        title = view["candidate"]["proposal"]["name"]
    if stage == "article":
        title = view.get("title") or view.get("state", {}).get("content", {}).get("metadata", {}).get("title") or title
    product_id = None
    aliases = view.get('input_state', {}).get('photo_aliases', [])
    if stage in ('source', 'product'):
        title = (view.get('candidate', {}).get('name') if stage == 'product' else None) or (Path(aliases[0]).name if aliases else title)
    if isinstance(view.get("candidate"), dict):
        product_id = view["candidate"].get("product_id") or view["candidate"].get("facts", {}).get("product_id")
    summary = {"selection": selection, "title": title, "stage": stage, "decision_status": view["decision_status"],
               "can_approve": view.get("can_approve", False), "issues": view.get("issues", [])}
    if aliases:
        summary['filename_aliases'] = aliases
    if stage == 'creative':
        summary['candidate_version'] = view.get('candidate_version')
        summary['inspection_coverage'] = {
            'selected': len(view.get('images', {})),
            'inspected': sum(bool(state.get('observation')) for state in view.get('observations', {}).values()),
        }
    if product_id:
        summary["product_id"] = product_id
    if stage == "creative" and isinstance(view.get("candidate"), dict):
        cand = view["candidate"]
        curation = cand.get("curation", {})
        summary["rationale"] = cand.get("proposal", {}).get("rationale")
        summary["idea"] = curation.get("idea")
        summary["room_relationship"] = curation.get("room_relationship")
        summary["hierarchy"] = curation.get("hierarchy")
        summary["roles"] = curation.get("roles", {})
        assignments = cand.get("proposal", {}).get("assignments", [])
        summary["assignments_count"] = len(assignments)
        uncertainties = []
        exclusions = []
        for ident, obs in view.get("observations", {}).items():
            inspection = obs.get("observation") or {}
            if inspection.get("disposition") == "exclude":
                exclusions.append({"source": ident[:8], "reason": inspection.get("exclusion_reason") or "Excluded"})
            if inspection.get("uncertainties"):
                uncertainties.extend(inspection.get("uncertainties"))
        summary["uncertainties"] = uncertainties
        summary["exclusions"] = exclusions
    return summary


def artifact_references(view):
    references = [{"path": view["review_path"], "role": "review", "media_type": "text/html", "required": True}]
    for reference in view.get("images", {}).values():
        references.append({"path": reference["snapshot"], "sha256": reference["sha256"], "role": "source",
                           "media_type": reference["media_type"], "required": True})
    for name, reference in view.get("artifacts", {}).get("files", {}).items():
        references.append({**reference, "role": "full" if name == "full.png" else "detail", "media_type": "image/png", "required": True})
    if "presentation" in view:
        for name, fingerprint in view["presentation"]["files"].items():
            media_type = REVIEW_MEDIA.get(Path(name).suffix.lower())
            if media_type and (media_type.startswith("image/") or name == "article.html"):
                visible = name in ("article.html", "full.png") or name.startswith("detail-") and "/" not in name
                references.append({"path": str(Path(view["presentation"]["folder"]) / name), "sha256": fingerprint,
                                   "role": "article" if name == "article.html" else "full" if name == "full.png" else "detail",
                                   "media_type": media_type, "required": visible, "visible": visible})
    return references


class SafeReviewHTML(HTMLParser):
    TAGS: ClassVar[set[str]] = {"html", "head", "body", "main", "header", "footer", "title", "meta", "style", "section", "article", "aside", "nav", "div", "span", "p", "strong", "em", "b", "i", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "figure", "figcaption", "a", "img", "pre", "code", "details", "summary", "table", "thead", "tbody", "tr", "th", "td", "picture", "source"}
    ATTRS: ClassVar[set[str]] = {"class", "id", "lang", "dir", "title", "alt", "width", "height", "role", "aria-label", "aria-labelledby", "name", "content", "charset", "sizes", "loading", "decoding", "open", "colspan", "rowspan"}

    def __init__(self, folder, known):
        super().__init__(convert_charrefs=False)
        self.folder, self.known, self.parts, self.suppressed = folder, known, [], 0

    def safe_url(self, address):
        if address.startswith("#"):
            return address
        if address.startswith(("data:image/jpeg;base64,", "data:image/png;base64,", "data:image/webp;base64,")):
            return address
        parsed = urlsplit(address)
        if parsed.scheme or parsed.netloc or "\\" in unquote(address):
            return "#external-link-disabled"
        target = (self.folder / unquote(parsed.path)).resolve()
        return self.known.get(target, "#unregistered-artifact")

    def handle_starttag(self, tag, attributes):
        if tag in ("script", "iframe", "object", "form", "svg", "math"):
            self.suppressed += 1
        if self.suppressed or tag not in self.TAGS:
            return
        attrs = []
        for name, content in attributes:
            if content is None:
                continue
            if name in ("href", "src"):
                attrs.append((name, self.safe_url(content)))
            elif name == "srcset":
                entries = [part.strip().split() for part in content.split(",")]
                attrs.append((name, ", ".join(self.safe_url(entry[0]) + (" " + entry[1] if len(entry) > 1 else "") for entry in entries if entry)))
            elif name == "loading":
                attrs.append((name, "eager"))
            elif name in self.ATTRS:
                attrs.append((name, content))
        self.parts.append("<" + tag + "".join(" " + name + '="' + escape(content, quote=True) + '"' for name, content in attrs) + ">")

    def handle_endtag(self, tag):
        if tag in ("script", "iframe", "object", "form", "svg", "math"):
            self.suppressed = max(0, self.suppressed - 1)
            return
        if not self.suppressed and tag in self.TAGS:
            self.parts.append("</" + tag + ">")

    def handle_data(self, text):
        if not self.suppressed:
            self.parts.append(text)

    def handle_entityref(self, name):
        if not self.suppressed:
            self.parts.append("&" + name + ";")

    def handle_charref(self, name):
        if not self.suppressed:
            self.parts.append("&#" + name + ";")


class EmbeddedImageBindings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.bindings = []

    def handle_starttag(self, tag, attributes):
        if tag != "img":
            return
        address = dict(attributes).get("src", "") or ""
        for media_type in ("image/jpeg", "image/png", "image/webp"):
            prefix = f"data:{media_type};base64,"
            if address.startswith(prefix):
                content = base64.b64decode(address[len(prefix):], validate=True)
                self.bindings.append({"media_type": media_type, "sha256": digest_bytes(content)})


class ReviewSession:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.artifacts, self.reviews, self.served = {}, {}, set()
        self.review_artifact_ids = {}

    def open_review(self, selection):
        if len(self.reviews) >= 100:
            raise ValueError("Session review allowance reached; restart the local review application.")
        view = stage_review(self.root, selection)
        review_token = secrets.token_urlsafe(32)
        registered, artifact_ids, inline_bindings = [], [], []
        for reference in artifact_references(view):
            path = rooted_path(self.root, reference["path"])
            content = bounded_artifact_bytes(path)
            fingerprint = digest_bytes(content)
            if reference["media_type"] == "text/html":
                parser = EmbeddedImageBindings()
                parser.feed(content.decode("utf-8"))
                inline_bindings.extend(parser.bindings)
            if reference.get("sha256", fingerprint) != fingerprint:
                raise ValueError("Registered review artifact integrity failure.")
            token = secrets.token_urlsafe(24)
            artifact = {"id": token, "url": "/artifacts/" + token, "name": path.name, "media_type": reference["media_type"],
                        "role": reference["role"], "required": reference["required"], "sha256": fingerprint}
            self.artifacts[token] = {**artifact, "path": path, "sha256": fingerprint, "review_token": review_token}
            artifact_ids.append(token)
            if reference.get("visible", True):
                registered.append(artifact)
        preview_url = next((a["url"] for a in registered if a["media_type"].startswith("image/")), None)
        summary = {**review_summary(selection, view), "review_hash": view["review_hash"], "review_token": review_token,
                   "language": selection.get("language"), "artifacts": registered, "details": view, "preview_url": preview_url,
                   "image_bindings": [{key: self.artifacts[token][key] for key in ("url", "sha256", "media_type")}
                                      for token in artifact_ids if self.artifacts[token]["media_type"].startswith("image/")],
                   "inline_image_bindings": inline_bindings}
        self.reviews[review_token] = summary
        self.review_artifact_ids[review_token] = tuple(artifact_ids)
        return summary

    def register_image(self, path, sha256=None, media_type="image/jpeg", role="preview"):
        p = rooted_path(self.root, path)
        if not p.is_file():
            return None
        content = bounded_artifact_bytes(p)
        fingerprint = digest_bytes(content)
        if sha256 and sha256 != fingerprint:
            return None
        token = secrets.token_urlsafe(24)
        artifact = {"id": token, "url": "/artifacts/" + token, "name": p.name, "media_type": media_type,
                    "role": role, "required": False}
        self.artifacts[token] = {**artifact, "path": p, "sha256": fingerprint, "review_token": None}
        return artifact["url"]

    def read_artifact(self, token):
        reference = self.artifacts.get(token)
        if reference is None:
            raise FileNotFoundError("Artifact was not registered by this review session.")
        path = rooted_path(self.root, reference["path"].relative_to(self.root))
        try:
            content = bounded_artifact_bytes(path)
        except ValueError as error:
            raise ValueError("Displayed artifact changed; refresh this exact review.") from error
        if digest_bytes(content) != reference["sha256"]:
            raise ValueError("Displayed artifact changed; refresh this exact review.")
        return content, reference["media_type"]

    def artifact(self, token):
        content, media_type = self.read_artifact(token)
        reference = self.artifacts[token]
        if reference["media_type"] == "text/html":
            related = (self.artifacts[artifact_id] for artifact_id in self.review_artifact_ids.get(reference.get("review_token"), ()))
            known = {entry["path"]: entry["url"] for entry in related}
            parser = SafeReviewHTML(reference["path"].parent, known)
            parser.feed(content.decode("utf-8"))
            content = "".join(parser.parts).encode("utf-8")
        self.served.add(token)
        return content, media_type

    def decide(self, payload):
        object_fields(payload, ("selection", "expected_hash", "review_token", "decision", "reviewer", "evidence"), "browser decision")
        selection = validate_selection(payload["selection"])
        if not all(isinstance(payload[field], str) for field in ("expected_hash", "review_token", "decision", "reviewer", "evidence")):
            raise ValueError("Decision fields must be text.")
        shown = self.reviews.get(payload["review_token"])
        if not shown or shown["selection"] != selection or shown["review_hash"] != payload["expected_hash"]:
            raise ValueError("Stale or mismatched session review; show the exact stage and language before deciding.")
        if any(artifact["required"] and artifact["id"] not in self.served for artifact in shown["artifacts"]):
            raise ValueError("Open every required exact review, article and image artifact before recording a decision.")
        for artifact_id in self.review_artifact_ids[payload["review_token"]]:
            self.read_artifact(artifact_id)
        return stage_decision(self.root, selection, payload)
