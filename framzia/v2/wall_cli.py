from pathlib import Path

from .wall_mockups import render_mockup
from .wall_reviews import decide_wall, review_wall, wall_selection
from .wall_templates import prepare_template, submit_template


def add_wall_arguments(commands):
    templates = commands.add_parser("templates", help="Prepare, submit and review versioned 6–12-piece wall templates").add_subparsers(
        dest="templates_command", required=True)
    preparation = templates.add_parser("prepare")
    preparation.add_argument("batch")
    preparation.add_argument("--count", type=int, required=True, choices=range(6, 13))
    submission = templates.add_parser("submit")
    submission.add_argument("batch")
    submission.add_argument("draft", type=Path)
    validate_cmd = templates.add_parser("validate", help="Validate a template draft geometry and check resolution warnings")
    validate_cmd.add_argument("draft", type=Path)
    matrix_cmd = templates.add_parser("matrix", help="Run synthetic layout matrix check across piece counts 6-12")
    matrix_cmd.add_argument("batch", nargs="?", default="Batch_001")
    add_wall_review_arguments(templates, "template")
    mockups = commands.add_parser("mockups", help="Render complete wall compositions and review exact-version mockups").add_subparsers(
        dest="mockups_command", required=True)
    render = mockups.add_parser("render")
    render.add_argument("batch")
    render.add_argument("candidate_id")
    render.add_argument("template_id")
    add_wall_review_arguments(mockups, "mockup")


def add_wall_review_arguments(commands, stage):
    for name in ("review", "decide"):
        command = commands.add_parser(name)
        command.add_argument("batch")
        if stage == "mockup":
            command.add_argument("candidate_id")
        command.add_argument("template_id")
        if name == "decide":
            command.add_argument("decision", choices=("approve", "reject", "request-changes"))
            command.add_argument("--expected-hash", required=True)
            command.add_argument("--reviewer", required=True)
            command.add_argument("--evidence", required=True)


def templates_command(root, request):
    if request.templates_command == "prepare":
        return prepare_template(root, request.batch, request.count)
    if request.templates_command == "submit":
        return submit_template(root, request.batch, request.draft)
    if request.templates_command == "validate":
        from .store import read_document, rooted_path
        from .wall_geometry import validate_template_draft
        draft = read_document(rooted_path(root, request.draft))
        return validate_template_draft(draft)
    if request.templates_command == "matrix":
        from .wall_templates import template_matrix
        return template_matrix(root, request.batch or "Batch_001")
    selection = wall_selection(request, "template")
    if request.templates_command == "review":
        return review_wall(root, selection)
    return decide_wall(root, request, selection)


def mockups_command(root, request):
    if request.mockups_command == "render":
        return render_mockup(root, request.batch, request.candidate_id, request.template_id)
    selection = wall_selection(request, "mockup")
    if request.mockups_command == "review":
        return review_wall(root, selection)
    return decide_wall(root, request, selection)


WALL_COMMANDS = {"templates": templates_command, "mockups": mockups_command}
