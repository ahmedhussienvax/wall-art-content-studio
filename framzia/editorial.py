from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import __version__ as pillow_version

from .storage import digest_bytes, digest_json, read_json, write_json


def languages(root):
    configured = read_json(root / "workflow_config.json").get("article_languages")
    if configured is None:
        return []
    if not isinstance(configured, list) or sorted(configured) != ["ar", "en"]:
        raise ValueError("article_languages must contain Arabic 'ar' and English 'en' exactly once.")
    return configured


def edition_folder(root, folder, language):
    configured = languages(root)
    if language not in configured:
        raise ValueError("Choose one configured article edition with --language ar or --language en.")
    return folder / "articles" / language


def approval_location(root, folder, stage, language):
    if stage not in ("set", "mockup", "article"):
        raise ValueError("Unknown review stage.")
    if stage == "article" and languages(root):
        return edition_folder(root, folder, language)
    if language:
        raise ValueError("--language is only supported for bilingual article reviews.")
    return folder


def output_contract():
    source = Path(__file__).parent
    modules = {"editorial.py", "seo.py", "media.py"}
    modules.update(path.name for path in source.glob("seo_*.py"))
    return {"modules": {name: digest_bytes((source / name).read_bytes()) for name in sorted(modules)},
            "pillow": pillow_version}


def shared_context(root, folder, proposal):
    from .pipeline import mockup_hash, require_text, set_hash

    config = read_json(root / "workflow_config.json")
    require_text(config, "target_market")
    require_text(config, "site_url")
    return {"set_hash": set_hash(folder, proposal), "mockup_hash": mockup_hash(folder),
            "batch_revision": proposal["batch_revision"], "configuration": config}


def alternate_urls(root, folder):
    alternates = {}
    for language in languages(root):
        metadata_path = edition_folder(root, folder, language) / "metadata.json"
        if metadata_path.exists():
            canonical = read_json(metadata_path).get("canonical_url", "")
            if canonical:
                alternates[language] = canonical
    return alternates


def create_briefs(root, folder, proposal, products):
    context = shared_context(root, folder, proposal)
    requirements = [
        "Inspect the approved mockup; write specific visual observations and styling advice.",
        "Research an artwork/decor search intent for Egypt; record sources in the draft.",
        "Check work/TOPICS.md before choosing the intent. Do not copy another site's keywords.",
        "Link to these verified products; do not invent prices, materials, stock or sizes.",
        "Complete metadata.json with verified publication URLs; do not invent URL routes.",
        "Write article.md in this edition's language with exactly one H1 and ordered headings.",
        "Run SEO audit and preview, then obtain explicit approval of this exact edition hash."]
    for language in languages(root):
        destination = edition_folder(root, folder, language)
        brief_path = destination / "article-brief.json"
        if brief_path.exists() and read_json(brief_path).get("context") != context:
            old = read_json(brief_path)
            write_json(destination / "brief-history" / f"{digest_json(old)}.json", old)
        if not brief_path.exists() or read_json(brief_path).get("context") != context:
            write_json(brief_path, {"language": language, "target_market": context["configuration"]["target_market"],
                                   "context": context, "set": proposal, "products": products,
                                   "requirements": requirements})
        metadata_path = destination / "metadata.json"
        if not metadata_path.exists():
            write_json(metadata_path, {"language": language, "title": "", "seo_title": "",
                                      "meta_description": "", "slug": "", "canonical_url": "",
                                      "og_image_url": "", "image_alt": "", "intent": "",
                                      "internal_links": []})


def article_hash(root, folder, proposal, language):
    destination = edition_folder(root, folder, language)
    fingerprints = {}
    for filename in ("article-brief.json", "metadata.json", "article.md"):
        content = (destination / filename).read_bytes()
        if not content.strip():
            raise ValueError(f"{language}/{filename} is empty.")
        fingerprints[filename] = digest_bytes(content)
    return digest_json({"language": language, "files": fingerprints,
                        "shared_context": shared_context(root, folder, proposal),
                        "alternate_urls": alternate_urls(root, folder), "output_contract": output_contract()})


def stage_review(root, folder, proposal, selection):
    from .pipeline import approved, article_hash as legacy_article_hash, mockup_hash, set_hash

    stage, language = selection
    destination = approval_location(root, folder, stage, language)
    filenames = {"set": ["proposal.json", "review-board.png"],
                 "mockup": ["mockup.png", "mockup.webp", "arrangement.png", "render.json"],
                 "article": ["article-brief.json", "article.md"]}[stage]
    if language:
        filenames.append("metadata.json")
    review = {"stage": stage, "language": language, "content_hash": None, "approved": False,
              "files": [str(destination / filename) for filename in filenames], "errors": []}
    try:
        if stage == "set":
            content_hash = set_hash(folder, proposal)
        elif stage == "mockup":
            content_hash = mockup_hash(folder)
        else:
            content_hash = (article_hash(root, folder, proposal, language) if language
                            else legacy_article_hash(root, folder, proposal))
        review.update(content_hash=content_hash, approved=approved(destination, stage, content_hash))
    except (FileNotFoundError, ValueError) as error:
        review["errors"].append(str(error))
    review["status"] = "blocked" if review["errors"] else "approved" if review["approved"] else "needs_review"
    return review


def audit_edition(destination, language, products, site_url):
    from .seo import audit_article

    missing = [filename for filename in ("article-brief.json", "metadata.json", "article.md")
               if not (destination / filename).exists()]
    if missing:
        return {"passed": False, "checks": [], "errors": [f"{language}: missing {', '.join(missing)}; create a brief and draft."],
                "warnings": [], "deferred": []}
    metadata = read_json(destination / "metadata.json")
    report = audit_article((destination / "article.md").read_text(encoding="utf-8"), metadata, products, site_url)
    if metadata.get("language") != language:
        report["errors"].append(f"metadata.language must be {language} for this edition.")
        report["passed"] = False
    return report


def edition_quality(root, folder, proposal, products, language):
    from .seo_inventory import audit_unique_metadata

    destination = edition_folder(root, folder, language)
    config = read_json(root / "workflow_config.json")
    report = audit_edition(destination, language, products, config["site_url"])
    brief_path, metadata_path = destination / "article-brief.json", destination / "metadata.json"
    if brief_path.exists() and read_json(brief_path).get("context") != shared_context(root, folder, proposal):
        report["errors"].append("Article brief is stale. Run brief again and review the current facts before approval.")
    if metadata_path.exists():
        uniqueness = audit_unique_metadata(root, destination, read_json(metadata_path))
        for kind in ("errors", "warnings"):
            report[kind].extend(uniqueness[kind])
    report["passed"] = not report["errors"]
    return report


def require_article_quality(root, folder, proposal, selection):
    from .pipeline import verified_products

    report, language = selection
    if not languages(root):
        return
    audit = edition_quality(root, folder, proposal, verified_products(proposal, report), language)
    if not audit["passed"]:
        raise ValueError(f"{language} SEO audit failed: " + "; ".join(audit["errors"]))


def audit_set(root, batch, set_id, language=None):
    from .pipeline import current_set, verified_products

    folder, proposal, report = current_set(root, batch, set_id)
    configured = languages(root)
    if not configured:
        raise ValueError("Bilingual SEO requires article_languages: ['ar', 'en'] and per-language metadata.")
    selected = [language] if language else configured
    products = verified_products(proposal, report)
    reports = {}
    for edition in selected:
        seo_report = edition_quality(root, folder, proposal, products, edition)
        review = stage_review(root, folder, proposal, ("article", edition))
        reports[edition] = {**seo_report, "review": review, "content_hash": review["content_hash"]}
        reports[edition]["errors"] = list(dict.fromkeys(seo_report["errors"] + review["errors"]))
        reports[edition]["passed"] = seo_report["passed"] and not review["errors"]
    return {"batch": batch, "set_id": set_id, "passed": all(entry["passed"] for entry in reports.values()),
            "articles": reports}


def next_article_action(root, folder, proposal):
    from .pipeline import approved

    for language in languages(root):
        destination = edition_folder(root, folder, language)
        if not (destination / "article-brief.json").exists():
            return f"AGENT: create Arabic/English briefs ({language} is missing)"
        if not (destination / "article.md").exists():
            return f"AGENT: write {language} article from its brief"
        from .pipeline import current_set, verified_products
        batch = folder.parents[3].name
        _, _, inventory = current_set(root, batch, proposal["set_id"])
        products = verified_products(proposal, inventory)
        report = edition_quality(root, folder, proposal, products, language)
        if not report["passed"]:
            return f"AGENT: fix {language} SEO: " + "; ".join(report["errors"])
        if not approved(destination, "article", article_hash(root, folder, proposal, language)):
            return f"USER: review {language} article with its current hash"
    return "COMPLETE: Arabic and English articles approved; export locally or request publication separately"


def ready_set(root, batch, set_id):
    from .pipeline import current_set, mockup_hash, require_approval, set_hash, verified_products

    folder, proposal, report = current_set(root, batch, set_id)
    require_approval(folder, "set", set_hash(folder, proposal))
    require_approval(folder, "mockup", mockup_hash(folder))
    return folder, proposal, verified_products(proposal, report)


def render_edition(folder, language, destination, context):
    from .media import prepare_web_images
    from .seo import render_article

    source = folder / "articles" / language
    metadata = read_json(source / "metadata.json")
    media = prepare_web_images(folder / "mockup.png", destination)
    article = (source / "article.md").read_text(encoding="utf-8")
    html = render_article(article, metadata, {**context, "hero": media["hero"]})
    (destination / "article.html").write_text(html, encoding="utf-8")
    write_json(destination / "metadata.json", metadata)
    write_json(destination / "media.json", {
        "source_sha256": digest_bytes((folder / "mockup.png").read_bytes()),
        "hero": media["hero"], "og": media["og"],
        "public_og_mapping": {"url": metadata["og_image_url"], "file": media["og"]["src"]},
        "files": [{key: value for key, value in record.items() if key != "path"} for record in media["files"]]})


def render_context(root, folder, products, preview):
    config = read_json(root / "workflow_config.json")
    return {"products": products, "preview": preview, "site_url": config["site_url"],
            "alternate_urls": alternate_urls(root, folder)}


def preview_edition(root, batch, set_id, language):
    folder, proposal, products = ready_set(root, batch, set_id)
    edition_folder(root, folder, language)
    content_hash = article_hash(root, folder, proposal, language)
    destination = root / "work" / "previews" / batch / set_id / content_hash / language
    render_edition(folder, language, destination, render_context(root, folder, products, True))
    if article_hash(root, folder, proposal, language) != content_hash:
        raise ValueError("Article changed during preview. Rebuild the preview before review.")
    return destination / "article.html"


def export_hashes(root, folder, proposal):
    from .pipeline import require_approval

    fingerprints = {}
    for language in languages(root):
        destination = edition_folder(root, folder, language)
        content_hash = article_hash(root, folder, proposal, language)
        require_approval(destination, "article", content_hash)
        fingerprints[language] = content_hash
    return fingerprints


def manifest_files(destination):
    return {path.relative_to(destination).as_posix(): digest_bytes(path.read_bytes())
            for path in sorted(destination.rglob("*")) if path.is_file() and path != destination / "manifest.json"}


def verify_export(destination, fingerprints):
    manifest = read_json(destination / "manifest.json")
    if manifest["article_hashes"] != fingerprints or manifest["files"] != manifest_files(destination):
        raise ValueError("Existing export package was modified. Preserve it and review a new version.")


def export_set(root, batch, set_id):
    folder, proposal, products = ready_set(root, batch, set_id)
    if not languages(root):
        raise ValueError("Export requires independently approved Arabic and English editions.")
    audit = audit_set(root, batch, set_id)
    if not audit["passed"]:
        errors = [error for report in audit["articles"].values() for error in report["errors"]]
        raise ValueError("Export SEO audit failed: " + "; ".join(errors))
    fingerprints = export_hashes(root, folder, proposal)
    destination = root / "exports" / batch / set_id / digest_json(fingerprints)
    if destination.exists():
        verify_export(destination, fingerprints)
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".pending-", dir=destination.parent) as staging:
        package = Path(staging) / "package"
        for language in languages(root):
            render_edition(folder, language, package / language, render_context(root, folder, products, False))
        if export_hashes(root, folder, proposal) != fingerprints:
            raise ValueError("Articles changed during export. Review the changed editions again.")
        write_json(package / "manifest.json", {"batch": batch, "set_id": set_id,
                   "article_hashes": fingerprints, "files": manifest_files(package),
                   "publication": "Local export only; live hosting and URL checks remain required."})
        package.rename(destination)
    return destination
