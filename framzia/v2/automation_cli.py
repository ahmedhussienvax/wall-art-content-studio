"""Stage 6 commands for explicit intake, bounded workers and local review."""
from pathlib import Path

from .automation_config import configure, default_config
from .automation_plan import automation_status, plan, set_selection
from .automation_server import serve
from .automation_store import control_job, mark_complete
from .automation_worker import control_queue, probe_runtime, run_once, watch
from .runtime_backends import BACKENDS, configuration_template


def add_automation_arguments(commands):
    automation = commands.add_parser("automation", help="Explicit completed intake, bounded native drafts and local review").add_subparsers(dest="automation_command", required=True)
    for name in ("complete", "plan"):
        automation.add_parser(name).add_argument("batch")
    automation.add_parser("status").add_argument("batch", nargs="?")
    automation.add_parser("config-template").add_argument("--backend", choices=tuple(BACKENDS), default="opencode")
    automation.add_parser("configure").add_argument("configuration", type=Path)
    selected = automation.add_parser("select")
    selected.add_argument("batch")
    selected.add_argument("selection", type=Path)
    automation.add_parser("probe")
    automation.add_parser("run-once")
    for name in ("pause", "resume"):
        automation.add_parser(name)
    watching = automation.add_parser("watch")
    watching.add_argument("--batch")
    watching.add_argument("--ticks", type=int, default=100)
    watching.add_argument("--interval", type=int, default=5)
    job = automation.add_parser("job")
    job.add_argument("job_id")
    job.add_argument("action", choices=("pause", "resume", "retry", "cancel", "recover"))
    server = automation.add_parser("serve")
    server.add_argument("--port", type=int, default=8765)


def automation_command(root, request):
    name = request.automation_command
    simple = {"config-template": lambda: configuration_template(getattr(request, "backend", "opencode"), default_config()), "status": lambda: automation_status(root, request.batch),
              "complete": lambda: mark_complete(root, request.batch), "plan": lambda: plan(root, request.batch),
              "configure": lambda: configure(root, request.configuration), "select": lambda: set_selection(root, request.batch, request.selection),
              "probe": lambda: probe_runtime(root), "run-once": lambda: run_once(root), "watch": lambda: watch(root, request),
              "job": lambda: control_job(root, request.job_id, request.action), "serve": lambda: serve(root, request.port),
              "pause": lambda: control_queue(root, "pause"), "resume": lambda: control_queue(root, "resume")}
    return simple[name]()
