"""Selected V2 authority and immutable bilingual brief inputs."""
from pathlib import Path

from ..editorial import languages, output_contract
from ..seo import _public_https, _same_site
from ..storage import digest_bytes, digest_json, identifier
from .artistic_store import committed_records, pending_records, publish_version
from .review_context import review_context
from .store import mutation_lock, output_path, read_document, relative_path, update_document
from .validation import object_fields
from .wall_mockups import mockup_state
from .wall_reviews import wall_decision_history, wall_decision_status
from .wall_templates import verified_artifacts


LANGUAGES = ("ar", "en")
REQUIREMENTS = [
    "This brief is not an article or an inspection. Inspect the exact selected full and detail images.",
    "Write original Arabic and English articles for Egypt from the selected artwork and room-styling rationale.",
    "Link every selected individual product. Do not invent bundles, materials, prices, stock or dimensions.",
    "Preserve the stated scale limitations; illustrative room geometry is not a measured installation claim.",
    "Record research sources and the editorial concept in work/TOPICS.md before drafting.",
    "Complete actual intended canonical and OG destinations, audit, inspect the preview and request exact-language consent."]


def article_selection(request):
    return {field: identifier(getattr(request, field)) for field in ("batch", "candidate_id", "template_id")}


def subject_selection(selection):
    return {field: selection[field] for field in ("batch", "candidate_id", "template_id")}


def article_folder(selection):
    return Path(selection["batch"]) / "articles" / selection["candidate_id"] / selection["template_id"]


def article_scope(selection, stage):
    return article_folder(selection) / stage, "article-" + stage.replace("/", "-")


def language_selection(selection, language):
    if language not in LANGUAGES:
        raise ValueError("Select --language ar or --language en.")
    return {**selection, "language": language}


def draft_folder(selection):
    return article_folder(selection) / "drafts" / selection["language"]


def editorial_configuration(root):
    configured = languages(root)
    config = read_document(root / "workflow_config.json")
    if sorted(configured) != list(LANGUAGES) or config.get("target_market") != "Egypt":
        raise ValueError("V2 editorial requires Arabic and English editions for target_market Egypt.")
    site = config.get("site_url")
    if not _public_https(site) or not _same_site(site, "https://framzia.com"):
        raise ValueError("V2 editorial site_url must be the actual HTTPS Framzia destination.")
    sales = config.get("sales_mode", "individual_products")
    if sales != "individual_products":
        raise ValueError("V2 editorial currently supports verified individual product links.")
    return {"article_languages": list(LANGUAGES), "target_market": "Egypt", "site_url": site, "sales_mode": sales}


def article_output_contract():
    sources = Path(__file__).parent
    return {"legacy": output_contract(), "v2": {
        path.name: digest_bytes(path.read_bytes()) for path in sorted(sources.glob("article_*.py"))}}


def selected_products(mockup):
    proposal = mockup["inputs"]["candidate"]["proposal"]
    slots = {slot["slot_id"]: slot for slot in proposal["layout"]["slots"]}
    products = []
    for dependency in mockup["inputs"]["source_product"]["dependencies"]:
        if dependency.get("resolved"):
            products.append({**dependency["product"]["facts"], "slot_id": dependency["slot_id"],
                             "selected_dimensions": slots[dependency["slot_id"]],
                             "authority": {key: dependency[key] for key in ("source", "product")}})
    return products


def shared_inputs(root, selection):
    selection = subject_selection(selection)
    context = review_context(root, selection["batch"])
    mockup = mockup_state(context, selection["candidate_id"], selection["template_id"])
    wall = {**selection, "stage": "mockup"}
    history = wall_decision_history(context, wall)
    status = wall_decision_status(mockup, history)
    issues = list(mockup["issues"])
    if status != "approved":
        issues.append("Mockup requires a current exact-version approval before article approval or export.")
    return {"selection": selection, "configuration": editorial_configuration(root), "mockup": mockup,
            "mockup_authority": {"decision_status": status, "decision_id": history[-1]["version"] if history else None},
            "products": selected_products(mockup), "issues": list(dict.fromkeys(issues))}


def validate_shared_records(root, selection, history):
    for record in history:
        payload = object_fields(record["payload"], ("selection", "configuration", "mockup", "mockup_authority", "products", "issues"), "article shared inputs")
        if payload["selection"] != selection or digest_json(payload) != record["content_fingerprint"]:
            raise ValueError("Article shared-input history identity or fingerprint mismatch.")
        if record["request_fingerprint"] != record["content_fingerprint"]:
            raise ValueError("Article shared-input request fingerprint mismatch.")
        verified_artifacts(root, payload["mockup"]["artifacts"])


def shared_history(root, selection):
    selection = subject_selection(selection)
    history = committed_records(root, article_scope(selection, "shared"))
    validate_shared_records(root, selection, history)
    return history


def current_shared(root, selection):
    history = shared_history(root, selection)
    if not history:
        raise ValueError("Prepare the bilingual article brief first with v2 articles brief.")
    return history[-1]


def brief_document(record, language):
    shared = record["payload"]
    mockup = shared["mockup"]
    return {"schema_version": 2, "kind": "article-brief", "language": language,
            "shared_version": record["version"], "target_market": "Egypt", "sales_mode": "individual_products",
            "selection": shared["selection"], "candidate": mockup["inputs"]["candidate"],
            "products": shared["products"], "images": mockup["artifacts"],
            "scale": mockup["scale"], "provenance": shared,
            "requirements": REQUIREMENTS, "issues": shared["issues"], "production_ready": False}


def initialize_drafts(root, selection, record):
    drafts = {}
    for language in LANGUAGES:
        folder = draft_folder(language_selection(selection, language))
        update_document(root, folder / "article-brief.json", brief_document(record, language))
        metadata = output_path(root, folder / "metadata.json")
        if not metadata.exists():
            update_document(root, folder / "metadata.json", {"language": language, "title": "", "seo_title": "",
                            "meta_description": "", "slug": "", "canonical_url": "", "og_image_url": "",
                            "image_alt": "", "intent": "", "internal_links": []})
        drafts[language] = {"draft_path": relative_path(root, output_path(root, folder)),
                            "brief_path": relative_path(root, output_path(root, folder / "article-brief.json")),
                            "article_path": relative_path(root, output_path(root, folder / "article.md")),
                            "metadata_path": relative_path(root, metadata)}
    return drafts


def prepare_brief(root, selection, refresh):
    with mutation_lock(root):
        scope = article_scope(selection, "shared")
        history, pending = pending_records(root, scope)
        validate_shared_records(root, selection, history + ([pending] if pending else []))
        shared = shared_inputs(root, selection)
        if history and history[-1]["payload"] != shared and not refresh:
            raise ValueError("Selected editorial inputs changed. Inspect the current render/facts, then use brief --refresh to adopt them explicitly; drafts are preserved.")
        fingerprint = digest_json(shared)
        record, repeated = publish_version(root, scope, {"content_fingerprint": fingerprint,
                            "request_fingerprint": fingerprint, "payload": shared})
        drafts = initialize_drafts(root, selection, record)
        return {**selection, "shared_version": record["version"], "record_path": record["record_path"],
                "idempotent": repeated, "articles": drafts, "issues": shared["issues"],
                "eligible_for_approval": not shared["issues"], "new_approvals": 0, "production_ready": False}
