import argparse
from contextlib import contextmanager
import json
import os
import sys
from pathlib import Path
import time

from framzia.intake import batch_signature, scan
from framzia import pipeline
from framzia.pipeline import approve, brief, render, submit, write_status


@contextmanager
def workspace_lock(root):
    lock_path = root / ".workflow.lock"
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ValueError("Workflow is busy. If a prior process crashed, verify it stopped before removing .workflow.lock.") from None
    try:
        os.write(descriptor, str(os.getpid()).encode())
        os.close(descriptor)
        yield
    finally:
        lock_path.unlink()


def parser():
    command_parser = argparse.ArgumentParser(description="Framzia artwork workflow; read START_HERE.md")
    command_parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    commands = command_parser.add_subparsers(dest="command", required=True)
    for name in ("scan", "status", "watch"):
        commands.add_parser(name)
    submit_parser = commands.add_parser("submit")
    submit_parser.add_argument("batch")
    submit_parser.add_argument("draft", type=Path)
    for name in ("render", "brief", "approve", "review", "preview", "export"):
        stage_parser = commands.add_parser(name)
        stage_parser.add_argument("batch")
        stage_parser.add_argument("set_id")
        if name in ("approve", "review"):
            stage_parser.add_argument("stage", choices=("set", "mockup", "article"))
            stage_parser.add_argument("--language", choices=("ar", "en"))
        if name == "approve":
            stage_parser.add_argument("--reviewer", required=True)
            stage_parser.add_argument("--evidence", required=True, help="Exact user approval or review reference")
            stage_parser.add_argument("--expected-hash", required=True,
                                      help="Content hash from the exact review version shown to the owner")
        if name == "preview":
            stage_parser.add_argument("--language", required=True, choices=("ar", "en"))
    seo_commands = commands.add_parser("seo").add_subparsers(dest="seo_command", required=True)
    set_audit = seo_commands.add_parser("set", help="Audit current bilingual articles and SEO metadata")
    set_audit.add_argument("batch")
    set_audit.add_argument("set_id")
    set_audit.add_argument("--language", choices=("ar", "en"))
    for name in ("page", "extract"):
        seo_commands.add_parser(name).add_argument("url")
    seo_commands.add_parser("slug", help="Suggest a slug; never changes a published URL").add_argument("title")
    link_commands = commands.add_parser("links").add_subparsers(dest="link_command", required=True)
    link_commands.add_parser("check").add_argument("urls", nargs="+")
    site_commands = commands.add_parser("site").add_subparsers(dest="site_command", required=True)
    site_commands.add_parser("audit", help="Read-only checks of an intended public page").add_argument("url")
    site_commands.add_parser("vitals", help="Interpret an actual saved PageSpeed Insights response").add_argument("report", type=Path)
    image_commands = commands.add_parser("image").add_subparsers(dest="image_command", required=True)
    optimize = image_commands.add_parser("optimize")
    optimize.add_argument("source", type=Path)
    optimize.add_argument("destination", type=Path)
    optimize.add_argument("--width", type=int, default=1600)
    from framzia.v2.cli import add_arguments
    add_arguments(commands)
    return command_parser


def execute(root, request):
    if request.command == "v2":
        from framzia.v2.cli import execute as execute_v2
        return execute_v2(root, request)
    if request.command in ("links", "site", "image") or (
        request.command == "seo" and request.seo_command != "set"
    ):
        return helper_command(request)
    with workspace_lock(root):
        if request.command == "review":
            return pipeline.review_state(root, request.batch, request.set_id, request.stage, request.language)
        if request.command == "seo":
            return pipeline.audit(root, request.batch, request.set_id, request.language)
        response = None
        if request.command == "scan":
            scan(root)
        elif request.command == "submit":
            submit(root, request.batch, request.draft)
        elif request.command == "render":
            render(root, request.batch, request.set_id)
        elif request.command == "brief":
            brief(root, request.batch, request.set_id)
        elif request.command == "approve":
            approve(root, request)
        elif request.command == "preview":
            response = {"preview_path": str(pipeline.preview(root, request.batch, request.set_id, request.language))}
        elif request.command == "export":
            response = {"export_path": str(pipeline.export(root, request.batch, request.set_id))}
        write_status(root, quiet=response is not None)
        return response


def helper_command(request):
    from framzia import seo, web

    if request.command == "links":
        return web.check_links(request.urls)
    if request.command == "site":
        if request.site_command == "audit":
            return web.audit_site(request.url)
        return web.parse_pagespeed(json.loads(request.report.read_text(encoding="utf-8-sig")))
    if request.command == "image":
        from framzia.media import optimize_image
        return optimize_image(request.source, request.destination, max_width=request.width)
    if request.seo_command == "slug":
        return {"suggested_slug": seo.suggest_slug(request.title), "changed_urls": False}
    if request.seo_command == "page":
        return web.audit_site(request.url)
    fetched = web.fetch_page(request.url)
    if fetched.get("error") or not fetched.get("html"):
        return {"passed": False, "retrieval": fetched}
    return {"retrieval": {key: value for key, value in fetched.items() if key != "html"},
            "elements": seo.extract_html(fetched["html"], fetched["final_url"])}


def watch(root):
    previous, scanned = None, None
    print("Watching inbox every 5 seconds. Stable batches are prepared; no agent is launched. Ctrl+C stops.", flush=True)
    while True:
        snapshot = {path.name: batch_signature(path) for path in sorted((root / "inbox").iterdir()) if path.is_dir()}
        if snapshot == previous and snapshot != scanned:
            try:
                with workspace_lock(root):
                    scan(root)
                    write_status(root)
                scanned = snapshot
            except (OSError, ValueError) as error:
                print(f"Intake pending: {error}", flush=True)
        previous = snapshot
        time.sleep(5)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    request = parser().parse_args()
    try:
        root = request.root.resolve()
    except (OSError, RuntimeError) as error:
        raise SystemExit(f"Workflow error: Cannot resolve workspace root: {error}") from None
    try:
        from framzia.v2.blockers import WorkflowError
    except ImportError:
        WorkflowError = ()

    try:
        if request.command == "watch":
            watch(root)
        else:
            response = execute(root, request)
            if response is not None:
                print(json.dumps(response, ensure_ascii=False, indent=2))
                if response.get("passed") is False:
                    return 1
    except (ValueError, OSError, KeyError, TypeError, WorkflowError) as error:
        diag = getattr(error, "diagnostic_code", None)
        remedy = getattr(error, "remedy", None)
        msg = f"Workflow error: {error}"
        if diag:
            msg += f" [{diag}]"
        if remedy:
            msg += f" Remedy: {remedy}"
        raise SystemExit(msg) from None
    except KeyboardInterrupt:
        print("Watcher stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
