"""Reuse the installed SEO/media engine for protected and public V2 editions."""
from html import escape
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from ..editorial import manifest_files
from ..media import prepare_web_images
from ..seo import PAGE_CSS, audit_article, render_article
from ..storage import digest_bytes, digest_json
from .article_inputs import article_folder, article_output_contract, shared_history
from .store import immutable_bytes, json_bytes, output_path, relative_path, rooted_path
from .validation import content_hash, object_fields


SCALE_LABELS = {
    "ar": {"illustrative": "تصوّر توضيحي لتنسيق اللوحات؛ أبعاد الغرفة ليست قياسات فعلية للتركيب.",
           "measured": "يعتمد مقياس هذا التصوّر على القياسات المسجلة للقالب؛ تحقّق من جدارك قبل التركيب."},
    "en": {"illustrative": "Illustrative wall visualization; room dimensions are not measured installation instructions.",
           "measured": "This visualization uses the template's recorded measurements; verify your own wall before installation."}}


def state_shared(root, selection, state):
    return next(record["payload"] for record in shared_history(root, selection)
                if record["version"] == state["shared_version"])


def prepare_media(root, package, shared):
    artifacts = shared["mockup"]["artifacts"]["files"]
    full = rooted_path(root, artifacts["full.png"]["path"])
    media = prepare_web_images(full, package)
    package.joinpath("full.png").write_bytes(full.read_bytes())
    details = []
    for product in shared["products"]:
        slot = product["slot_id"]
        filename = f"detail-{slot}.png"
        source = rooted_path(root, artifacts[filename]["path"])
        package.joinpath(filename).write_bytes(source.read_bytes())
        derivative = prepare_web_images(source, package / "details" / slot)
        details.append({"slot_id": slot, "product": product, "original": filename, "hero": derivative["hero"]})
    return {"hero": media["hero"], "og": media["og"], "details": details,
            "source_sha256": artifacts["full.png"]["sha256"], "original": "full.png"}


def detail_gallery(media, language):
    labels = {"ar": "تفاصيل اللوحة", "en": "Artwork detail"}
    figures = []
    for detail in media["details"]:
        hero, product = detail["hero"], detail["product"]
        prefix = "details/" + detail["slot_id"] + "/"
        srcset = ", ".join(prefix + entry.strip() for entry in hero["srcset"].split(","))
        title = labels[language] + ": " + (product["name"] or detail["slot_id"])
        figures.append(f'<figure><a href="{escape(detail["original"], quote=True)}"><img '
                       f'src="{escape(prefix + hero["src"], quote=True)}" srcset="{escape(srcset, quote=True)}" '
                       f'sizes="(max-width:800px) 100vw, 800px" width="{hero["width"]}" height="{hero["height"]}" '
                       f'alt="{escape(title, quote=True)}" loading="lazy" decoding="async"></a>'
                       f'<figcaption>{escape(title)}</figcaption></figure>')
    return "\n".join(figures)


def supplemental_html(shared, media, language):
    scale = shared["mockup"]["scale"]
    label = SCALE_LABELS[language][scale]
    original = "الصورة الكاملة الأصلية" if language == "ar" else "Original full image"
    return (f'<aside aria-label="{escape(label, quote=True)}"><p>{escape(label)}</p>'
            f'<p><a href="full.png">{original}</a></p></aside>' + detail_gallery(media, language))


def scale_notice(shared, language):
    return '<aside><p>' + escape(SCALE_LABELS[language][shared["mockup"]["scale"]]) + '</p></aside>'


def article_html(state, shared, media, exposure):
    content = state["content"]
    context = {"products": shared["products"], "preview": exposure == "protected",
               "site_url": shared["configuration"]["site_url"], "alternate_urls": state["alternate_urls"], "hero": media["hero"]}
    page = render_article(content["article"], content["metadata"], context)
    notice = scale_notice(shared, content["metadata"]["language"])
    if exposure == "protected" and state["issues"]:
        notice += '<aside><strong>Approval blocked</strong><ul>' + ''.join('<li>' + escape(issue) + '</li>' for issue in state["issues"]) + '</ul></aside>'
    page = page.replace("<article>", "<article>" + notice)
    supplementary = supplemental_html(shared, media, content["metadata"]["language"])
    return page.replace("</article>", supplementary + "</article>")


def blocked_html(state, shared, media, language):
    direction = "rtl" if language == "ar" else "ltr"
    issues = "".join("<li>" + escape(issue) + "</li>" for issue in state["issues"])
    content = escape(state["content"]["article"])
    return (f'<!doctype html><html lang="{language}-EG" dir="{direction}"><head><meta charset="utf-8">'
            f'<meta name="robots" content="noindex, nofollow"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Article review blocked</title><style>{PAGE_CSS}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}</style></head>'
            f'<body><main><h1>Article review blocked</h1><ul>{issues}</ul><pre>{content}</pre>'
            f'<figure><img src="full.png" alt="Full selected arrangement" width="{media["hero"]["width"]}" '
            f'height="{media["hero"]["height"]}"></figure>{supplemental_html(shared, media, language)}</main></body></html>')


def render_package(root, selection, state, package):
    shared = state_shared(root, selection, state)
    media = prepare_media(root, package, shared)
    audit = audit_article(state["content"]["article"], state["content"]["metadata"], shared["products"], shared["configuration"]["site_url"])
    page = (article_html(state, shared, media, "protected") if audit["passed"] and
            state["content"]["metadata"].get("language") == selection["language"] else
            blocked_html(state, shared, media, selection["language"]))
    package.joinpath("article.html").write_bytes(page.encode("utf-8"))
    package.joinpath("article.md").write_bytes(state["content"]["article"].encode("utf-8"))
    package.joinpath("metadata.json").write_bytes(json_bytes(state["content"]["metadata"]))
    package.joinpath("media.json").write_bytes(json_bytes({**media, "public_og_mapping": {
        "url": state["content"]["metadata"].get("og_image_url", ""), "file": media["og"]["src"]}}))
    package.joinpath("brief.json").write_bytes(json_bytes(shared))


def save_presentation(root, selection, state):
    fingerprint = digest_json({"state": state, "output_contract": article_output_contract()})
    relative = article_folder(selection) / "presentations" / selection["language"] / fingerprint
    with TemporaryDirectory(prefix=".article-", dir=output_path(root, article_folder(selection))) as staging:
        package = Path(staging)
        render_package(root, selection, state, package)
        files = manifest_files(package)
        for filename in files:
            immutable_bytes(root, relative / filename, package.joinpath(filename).read_bytes())
    return {"folder": relative_path(root, output_path(root, relative)), "files": files}


def verify_presentation(root, selection, presentation):
    object_fields(presentation, ("folder", "files"), "article presentation")
    folder = rooted_path(root, presentation["folder"])
    if not folder.is_relative_to(output_path(root, article_folder(selection))) or not isinstance(presentation["files"], dict):
        raise ValueError("Article presentation path or file manifest is invalid.")
    if not {"article.html", "article.md", "metadata.json", "media.json", "brief.json", "full.png"} <= presentation["files"].keys():
        raise ValueError("Article presentation is incomplete.")
    for filename, expected in presentation["files"].items():
        content_hash(expected, "article presentation SHA256")
        path = rooted_path(root, Path(presentation["folder"]) / filename)
        if not path.is_relative_to(folder) or path.stat().st_nlink > 1 or digest_bytes(path.read_bytes()) != expected:
            raise ValueError("Article presentation was modified or is missing.")
    if manifest_files(folder) != presentation["files"]:
        raise ValueError("Article presentation file inventory was modified.")
    return folder


def review_page(root, folder, view, fingerprint):
    language = view["selection"]["language"]
    direction = "rtl" if language == "ar" else "ltr"
    preview = rooted_path(root, view["presentation"]["folder"]) / "article.html"
    href = Path(os.path.relpath(preview, output_path(root, folder))).as_posix()
    issues = ''.join('<li>' + escape(issue) + '</li>' for issue in view["issues"])
    status = "Eligible for an exact-language decision" if view["can_approve"] else "Approval blocked"
    return (f'<!doctype html><html lang="{language}-EG" dir="{direction}"><head><meta charset="utf-8">'
            f'<meta name="robots" content="noindex, nofollow"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Exact article review</title><style>{PAGE_CSS}code{{overflow-wrap:anywhere}}</style></head>'
            f'<body><main><h1>Exact article review: {language}</h1><p>{status}</p><ul>{issues}</ul>'
            f'<p>Review hash: <code>{fingerprint}</code></p><p>Article version: <code>{view["state"]["subject_version"]}</code></p>'
            f'<p><a href="{escape(href, quote=True)}">Inspect the complete protected article and its exact images</a></p>'
            f'<p>This is a local review; no consent or publication is inferred.</p></main></body></html>').encode("utf-8")
