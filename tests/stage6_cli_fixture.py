"""SYNTHETIC ONLY native-adapter substitution; the CLI and subprocess runner stay real."""
import os
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY))
import workflow
from framzia.v2 import automation_config, automation_runtime, automation_worker

# The sole substituted boundary is native executable discovery/argv. Production
# configuration, probe, filesystem, locks, processes and result import run intact.
automation_config.native_executable = lambda config: sys.executable
automation_runtime.native_command = lambda config: [sys.executable, "-B", str(Path(__file__).with_name(
    "stage6_acp_fixture.py" if config.get("backend") == "antigravity" else "stage6_runtime_fixture.py"))]
random_token = automation_worker.secrets.token_hex
automation_worker.secrets.token_hex = lambda width=None: "12ab34cd" if width == 4 else random_token(width)
if os.environ.get("FRAMZIA_SYNTHETIC_INTERRUPT_APPLY") == "1":
    original_link = os.link

    def interrupt_receipt(source, destination, *arguments, **options):
        if Path(destination).name == "applied.json":
            os._exit(86)
        return original_link(source, destination, *arguments, **options)

    os.link = interrupt_receipt
if os.environ.get("FRAMZIA_SYNTHETIC_INTERRUPT_JOB") == "spec-only":
    original_link = os.link

    def interrupt_creation_event(source, destination, *arguments, **options):
        parent = Path(destination).parent
        if parent.name == "versions" and parent.parent.name == "events":
            os._exit(86)
        return original_link(source, destination, *arguments, **options)

    os.link = interrupt_creation_event
if os.environ.get("FRAMZIA_SYNTHETIC_INTERRUPT_JOB") == "pending-head":
    original_replace = os.replace

    def interrupt_creation_head(source, destination, *arguments, **options):
        target = Path(destination)
        if target.name == "current.json" and target.parent.name == "events":
            os._exit(86)
        return original_replace(source, destination, *arguments, **options)

    os.replace = interrupt_creation_head
if os.environ.get("FRAMZIA_SYNTHETIC_INTERRUPT_OBSERVATION") == "1":
    original_replace = os.replace

    def interrupt_observation_commit(source, destination, *arguments, **options):
        target = Path(destination)
        replaced = original_replace(source, destination, *arguments, **options)
        if target.name == "current.json" and target.parent.parent.name == "observations":
            os._exit(86)
        return replaced

    os.replace = interrupt_observation_commit
sys.argv[0] = str(REPOSITORY / "workflow.py")
raise SystemExit(workflow.main())
