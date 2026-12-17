"""Read-only Stage 5 discovery for batch status and selected readiness."""
from pathlib import Path
from urllib.parse import urlsplit

from ..seo import MARKDOWN_LINK
from .article_inputs import current_shared, draft_folder, shared_inputs
from .article_reviews import article_status
from .artistic_candidates import artistic_proposal
from .artistic_store import journal_ids
from .store import output_path


def _url_matches(target_url, candidate_url):
    if not target_url or not candidate_url:
        return False
    if not isinstance(target_url, str) or not isinstance(candidate_url, str):
        return False
    try:
        t = urlsplit(target_url.strip())
        c = urlsplit(candidate_url.strip())

        # Require https scheme
        if t.scheme.lower() != "https" or c.scheme.lower() != "https":
            return False

        # Reject credential-bearing URLs
        if "@" in t.netloc or "@" in c.netloc:
            return False

        # Host/netloc must match (case-insensitive)
        if t.netloc.lower() != c.netloc.lower():
            return False

        # Paths must match (normalized trailing slash)
        t_path = t.path.rstrip("/") or "/"
        c_path = c.path.rstrip("/") or "/"
        if t_path != c_path:
            return False

        # Query strings must match
        if t.query != c.query:
            return False

        return True
    except Exception:
        return False


def article_progress(root, batch):
    selections = []
    base = Path(batch) / "articles"
    for candidate_id in journal_ids(root, base):
        for template_id in journal_ids(root, base / candidate_id):
            selections.append(article_status(root, {"batch": batch, "candidate_id": candidate_id, "template_id": template_id}))
    return {"editorial": {"selected_arrangements": len(selections),
                           "bilingual_export_ready": sum(selection["bilingual_export_ready"] for selection in selections),
                           "selections": selections, "production_ready": False}}


def editorial_readiness(context, proposal, template_id):
    selection = {"batch": context.batch, "candidate_id": proposal["proposal_id"], "template_id": template_id}
    if template_id is None or not output_path(context.root, Path(context.batch) / "articles" / proposal["proposal_id"] / template_id).exists():
        return {"editorial_ready": False, "editorial_blockers": ["Prepare selected V2 bilingual briefs with v2 articles brief, then submit and review each edition."]}
    status = article_status(context.root, selection)
    blockers = list(status["export_issues"])
    shared = current_shared(context.root, selection)
    matches = artistic_proposal(proposal) == shared["payload"]["mockup"]["inputs"]["candidate"]["proposal"]
    if not matches:
        blockers.append("Declared proposal differs from the exact editorial candidate; its article decisions cannot be borrowed.")
    for language, edition in status["articles"].items():
        blockers.extend(f"{language}: {issue}" for issue in edition["issues"])
        if edition["decision_status"] != "approved":
            blockers.append(f"{language}: a current exact-version article approval is required.")
    return {"editorial_ready": status["bilingual_export_ready"] and matches, "editorial_blockers": blockers, "editorial_status": status}


def bilingual_progress(root, selection):
    root = Path(root).resolve()

    status = article_status(root, selection)
    try:
        shared_record = current_shared(root, selection)
        has_shared = True
    except (ValueError, OSError):
        shared_record = None
        has_shared = False

    try:
        current_shared_data = shared_inputs(root, selection)
    except (ValueError, OSError):
        current_shared_data = None

    drift = False
    drift_details = []
    if not has_shared:
        drift_details.append("Prepare the bilingual article brief first with v2 articles brief.")
    elif current_shared_data is not None:
        drift = shared_record["payload"] != current_shared_data
        if drift:
            if shared_record["payload"].get("mockup", {}).get("version") != current_shared_data.get("mockup", {}).get("version"):
                drift_details.append("Rendered mockup version changed since the brief was prepared.")
            if shared_record["payload"].get("products") != current_shared_data.get("products"):
                drift_details.append("Selected product facts changed since the brief was prepared.")
            if not drift_details:
                drift_details.append("Editorial shared inputs changed; brief refresh is required.")

    mockup = current_shared_data["mockup"] if current_shared_data else {}
    products = current_shared_data["products"] if current_shared_data else []
    wall_scale = mockup.get("scale", "illustrative")

    editions = {}
    for language in ("ar", "en"):
        lang_sel = {**selection, "language": language}
        edition_stat = status["articles"].get(language, {})
        folder_path = output_path(root, draft_folder(lang_sel))
        art_path = folder_path / "article.md"

        has_draft = art_path.is_file()
        draft_text = ""
        if has_draft:
            try:
                draft_text = art_path.read_bytes().decode("utf-8-sig")
            except Exception:
                draft_text = ""

        md_urls = {
            m.group(3).strip()
            for m in MARKDOWN_LINK.finditer(draft_text)
            if not m.group(1)
        }

        linked_products = []
        missing_products = []
        for prod in products:
            p_url = (prod.get("url") or "").strip()
            p_id = prod.get("product_id")
            if p_url and (p_url in md_urls or any(_url_matches(p_url, u) for u in md_urls)):
                linked_products.append(p_id)
            else:
                missing_products.append(p_id)

        has_scale_notice = (
            "illustrative" in draft_text.lower() or "توضيحي" in draft_text
            if wall_scale == "illustrative"
            else "measured" in draft_text.lower() or "قياس" in draft_text
        )

        editions[language] = {
            "decision_status": edition_stat.get("decision_status", "unreviewed"),
            "submitted_version": edition_stat.get("subject_version"),
            "review_hash": edition_stat.get("review_hash"),
            "issues": edition_stat.get("issues", []),
            "has_draft": has_draft,
            "product_link_coverage": {
                "linked": linked_products,
                "missing": missing_products,
                "complete": len(missing_products) == 0 if products else False,
            },
            "scale_notice_present": has_scale_notice,
        }

    return {
        "selection": selection,
        "bilingual_export_ready": status["bilingual_export_ready"],
        "shared_input_drift": drift,
        "drift_details": drift_details,
        "scale": wall_scale,
        "editions": editions,
        "export_issues": status.get("export_issues", []),
    }
