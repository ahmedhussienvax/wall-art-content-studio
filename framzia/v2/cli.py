from pathlib import Path

from .article_cli import add_article_arguments, articles_command
from .artistic_cli import ARTISTIC_COMMANDS, add_artistic_arguments
from .automation_cli import add_automation_arguments, automation_command
from .facts import prepare_facts, submit_facts
from .operations_cli import OPERATIONS, add_operations_arguments, operations_command
from .readiness import readiness
from .registry import prepare, status
from .reviews import decide, review
from .sources import sources
from .validation import validate_file
from .wall_cli import WALL_COMMANDS, add_wall_arguments


def add_arguments(commands):
    v2_commands = commands.add_parser("v2", help="Prepare, review and check V2 source/product evidence").add_subparsers(
        dest="v2_command", required=True)
    for name in ("prepare", "status"):
        v2_commands.add_parser(name).add_argument("batch")
    source_parser = v2_commands.add_parser("sources", help="Prepare source mapping proposals, without recording approval")
    source_parser.add_argument("batch")
    source_parser.add_argument("--masters", required=True, type=Path)
    source_parser.add_argument("--pairs", type=Path)
    v2_commands.add_parser("validate", help="Validate a declared layout or proposal").add_argument("artifact", type=Path)
    add_fact_arguments(v2_commands)
    add_review_arguments(v2_commands)
    readiness_parser = v2_commands.add_parser("readiness", help="Resolve proposal sources and facts against recorded decisions")
    readiness_parser.add_argument("batch")
    readiness_parser.add_argument("artifact", type=Path)
    readiness_parser.add_argument("--template-id", help="Check only the selected template and its current rendered mockup")
    add_artistic_arguments(v2_commands)
    add_wall_arguments(v2_commands)
    add_article_arguments(v2_commands)
    add_automation_arguments(v2_commands)
    add_operations_arguments(v2_commands)
    for name in ("diagnostics", "doctor"):
        diag = v2_commands.add_parser(name, help="Unified read-only setup and machine readiness diagnostic report")
        diag.add_argument("batch", nargs="?")
        diag.add_argument("--expensive", action="store_true", help="Run expensive whole-workspace verification")
        diag.add_argument("--summary", action="store_true", help="Format report as human-readable text")
    baseline_parser = v2_commands.add_parser("baseline", help="Record and verify implementation baseline and protected data")
    baseline_parser.add_argument("baseline_action", choices=("record", "verify", "run-tests"))
    baseline_parser.add_argument("--output", type=Path)
    baseline_parser.add_argument("--baseline", type=Path)
    setup_parser = v2_commands.add_parser("setup", help="Safe guided owner setup worksheet, draft validation, preview and application")
    setup_parser.add_argument("setup_action", choices=("init", "status", "validate", "preview", "apply"))
    setup_parser.add_argument("batch", nargs="?", default="Batch_001")
    setup_parser.add_argument("--preview-authority", dest="preview_authority", help="Authority hash obtained from setup preview required to apply configuration")
    topics_parser = v2_commands.add_parser("topics", help="Inspect topic register and check for repeated search intent")
    topics_parser.add_argument("topics_action", choices=("list", "check"))
    topics_parser.add_argument("--intent")
    topics_parser.add_argument("--set-id")
    bench_parser = v2_commands.add_parser("benchmark", help="Measure performance and profiling of repeated status and review work")
    bench_parser.add_argument("batch", nargs="?", default="Batch_001")
    bench_parser.add_argument("--output", type=Path)
    rel_parser = v2_commands.add_parser("release", help="Build and verify reproducible local release manifest")
    rel_parser.add_argument("release_action", choices=("build", "verify"))
    rel_parser.add_argument("--output", type=Path)
    rel_parser.add_argument("--manifest", type=Path)


def add_fact_arguments(commands):
    facts_commands = commands.add_parser("facts", help="Prepare and submit unverified product facts").add_subparsers(
        dest="facts_command", required=True)
    facts_commands.add_parser("prepare").add_argument("batch")
    submission = facts_commands.add_parser("submit")
    submission.add_argument("batch")
    submission.add_argument("draft", type=Path)


def add_review_arguments(commands):
    for name in ("review", "decide"):
        command = commands.add_parser(name, help="Review exact source/product evidence" if name == "review" else "Record an explicit exact-version decision")
        command.add_argument("batch")
        command.add_argument("stage", choices=("source", "product"))
        command.add_argument("identity", help="Prepared source-photo SHA256, including for product reviews")
        if name == "decide":
            command.add_argument("decision", choices=("approve", "reject", "request-changes"))
            command.add_argument("--expected-hash", required=True, help="Exact review_hash displayed to the operator")
            command.add_argument("--reviewer", required=True)
            command.add_argument("--evidence", required=True, help="Actual approval evidence or rejection/change feedback")


def execute(root, request):
    if request.v2_command in ("diagnostics", "doctor"):
        from .diagnostics import format_diagnostic_summary, run_diagnostics
        report = run_diagnostics(root, batch=request.batch, expensive_verify=request.expensive)
        if request.summary:
            print(format_diagnostic_summary(report))
            return None
        return report
    if request.v2_command == "baseline":
        from .baseline import compare_protected_data, record_baseline, run_tests
        if request.baseline_action == "record":
            record, path = record_baseline(root, request.output)
            return {"recorded": True, "path": path, "code_fingerprint": record["code"]["fingerprint"],
                    "protected_fingerprint": record["protected_data"]["fingerprint"],
                    "protected_file_count": record["protected_data"]["file_count"]}
        if request.baseline_action == "verify":
            baseline_file = request.baseline or (root / ".tmp/baseline/baseline-record.json")
            return compare_protected_data(root, baseline_file)
        if request.baseline_action == "run-tests":
            return run_tests(root, request.output)
    if request.v2_command == "setup":
        from .owner_setup import (
            apply_setup,
            default_setup_draft,
            load_setup_draft,
            preview_setup,
            save_setup_draft,
            validate_setup_draft,
        )
        batch = request.batch or "Batch_001"
        if request.setup_action == "init":
            draft = default_setup_draft(batch)
            return save_setup_draft(root, batch, draft)
        if request.setup_action == "status":
            draft = load_setup_draft(root, batch)
            return {"batch": batch, "draft": draft, "validation": validate_setup_draft(root, draft)}
        if request.setup_action == "validate":
            draft = load_setup_draft(root, batch)
            return validate_setup_draft(root, draft)
        if request.setup_action == "preview":
            return preview_setup(root, batch)
        if request.setup_action == "apply":
            return apply_setup(root, batch, preview_authority=request.preview_authority)
    if request.v2_command == "topics":
        from .topic_index import detect_topic_conflicts, parse_topics
        if request.topics_action == "list":
            return {"topics": parse_topics(root)}
        if request.topics_action == "check":
            return {"conflicts": detect_topic_conflicts(root, request.intent, current_set_id=request.set_id)}
    if request.v2_command == "benchmark":
        from .benchmark import run_status_benchmark
        return run_status_benchmark(root, batch=request.batch or "Batch_001", output_file=request.output)
    if request.v2_command == "release":
        from .release import build_release_manifest, verify_release_manifest
        if request.release_action == "build":
            out_file = request.output or (root / ".tmp/release/release-manifest.json")
            return build_release_manifest(root, output_file=out_file)
        if request.release_action == "verify":
            return verify_release_manifest(root, manifest_path=request.manifest)
    if request.v2_command in OPERATIONS:
        return operations_command(root, request)
    if request.v2_command == "automation":
        return automation_command(root, request)
    if request.v2_command == "articles":
        return articles_command(root, request)
    if request.v2_command in WALL_COMMANDS:
        return WALL_COMMANDS[request.v2_command](root, request)
    if request.v2_command in ARTISTIC_COMMANDS:
        return ARTISTIC_COMMANDS[request.v2_command](root, request)
    if request.v2_command == "prepare":
        return prepare(root, request.batch)
    if request.v2_command == "status":
        return status(root, request.batch)
    if request.v2_command == "sources":
        return sources(root, request.batch, request.masters, request.pairs)
    if request.v2_command == "facts":
        if request.facts_command == "prepare":
            return prepare_facts(root, request.batch)
        return submit_facts(root, request.batch, request.draft)
    if request.v2_command == "review":
        return review(root, request.batch, request.stage, request.identity)
    if request.v2_command == "decide":
        return decide(root, request)
    if request.v2_command == "readiness":
        return readiness(root, request.batch, request.artifact, request.template_id)
    return validate_file(root, request.artifact)
