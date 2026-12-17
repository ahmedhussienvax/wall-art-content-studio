"""Bilingual V2 editorial commands; all publication artifacts stay local."""
from .article_exports import export_articles
from .article_inputs import article_selection, language_selection, prepare_brief
from .article_progress import bilingual_progress
from .article_reviews import article_status, decide_edition, review_edition
from .article_versions import audit_edition, submit_edition


def add_article_arguments(commands):
    articles = commands.add_parser("articles", help="Prepare, review and export selected V2 bilingual articles").add_subparsers(
        dest="articles_command", required=True)
    for name in ("brief", "submit", "audit", "preview", "review", "decide", "status", "progress", "export"):
        command = articles.add_parser(name)
        for identity in ("batch", "candidate_id", "template_id"):
            command.add_argument(identity)
        if name == "brief":
            command.add_argument("--refresh", action="store_true", help="Explicitly adopt changed shared facts/images while retaining article drafts")
        if name in ("submit", "audit", "preview", "review", "decide"):
            command.add_argument("--language", required=True, choices=("ar", "en"))
        if name == "decide":
            command.add_argument("decision", choices=("approve", "reject", "request-changes"))
            for field in ("expected-hash", "reviewer", "evidence"):
                command.add_argument("--" + field, required=True)


EDITION_COMMANDS = {"submit": submit_edition, "audit": audit_edition, "preview": review_edition, "review": review_edition}


def articles_command(root, request):
    selection = article_selection(request)
    if request.articles_command == "brief":
        return prepare_brief(root, selection, request.refresh)
    if request.articles_command == "status":
        return article_status(root, selection)
    if request.articles_command == "progress":
        return bilingual_progress(root, selection)
    if request.articles_command == "export":
        return export_articles(root, selection)
    selection = language_selection(selection, request.language)
    if request.articles_command == "decide":
        return decide_edition(root, selection, request)
    return EDITION_COMMANDS[request.articles_command](root, selection)
