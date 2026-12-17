"""Small public CLI for migration, snapshots, handoff and pilot assessment."""
import json
from pathlib import Path

from .handoff import create_handoff, verify_handoff
from .migration import migration
from .pilot import pilot
from .snapshots import create_snapshot, restore_snapshot, verify_snapshot
from .transfer_store import DEFAULT_LIMITS, direct, separate

OPERATIONS = {"migration", "snapshot", "handoff", "pilot"}


def add_operations_arguments(commands):
    for name in ("migration", "pilot"):
        parser = commands.add_parser(name)
        parser.add_argument("batch")
        if name == "pilot":
            parser.add_argument("--evidence", type=Path)
            parser.add_argument("--prepare", type=Path, help="Prepare pilot evidence draft outside workspace")
            parser.add_argument("--accept", type=Path, help="Record owner acceptance for an evidence draft")
            parser.add_argument("--other-batches", nargs="*", default=[], help="Additional batch names for pilot")
            parser.add_argument("--snapshot", type=Path, help="External snapshot path")
            parser.add_argument("--restore", type=Path, help="External restore destination")
            parser.add_argument("--handoffs", nargs="*", type=Path, help="External handoff paths")
            parser.add_argument("--reviewer", help="Owner/reviewer identity")
            parser.add_argument("--reviewer-evidence", help="Owner review evidence text")
            parser.add_argument("--reference", help="Owner reference link/citation")
            parser.add_argument("--expected-scope-hash", help="Exact 64-char lowercase SHA256 operating scope hash displayed to the owner")
            parser.add_argument("--selections-file", type=Path, help="JSON file containing list of per-batch selection specifications")
            parser.add_argument("--proposal-path", type=Path, help="Path to proposal JSON file")
            parser.add_argument("--template-id", help="Selected template ID")
            parser.add_argument("--candidate-id", help="Selected candidate ID")
            parser.add_argument("--readiness-fingerprint", help="Pre-computed readiness fingerprint")
            parser.add_argument("--synthetic-only", action="store_true", help="Explicitly allow synthetic drill scope without real proposal files")
    snapshot = commands.add_parser("snapshot").add_subparsers(dest="snapshot_command", required=True)
    create = snapshot.add_parser("create")
    create.add_argument("destination", type=Path)
    create.add_argument("--max-files", type=int, default=DEFAULT_LIMITS["max_files"])
    create.add_argument("--max-bytes", type=int, default=DEFAULT_LIMITS["max_bytes"])
    snapshot.add_parser("verify").add_argument("snapshot", type=Path)
    restore = snapshot.add_parser("restore")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("destination", type=Path)
    handoff = commands.add_parser("handoff").add_subparsers(dest="handoff_command", required=True)
    handoff_create = handoff.add_parser("create")
    handoff_create.add_argument("batch")
    handoff_create.add_argument("output", type=Path)
    handoff.add_parser("verify").add_argument("artifact", type=Path)


def operations_command(root, request):
    root = direct(request.root)
    if request.v2_command == "migration":
        return migration(root, request.batch)
    if request.v2_command == "pilot":
        if getattr(request, "prepare", None):
            from .pilot_prep import prepare_pilot_evidence
            if getattr(request, "selections_file", None):
                selections_path = direct(request.selections_file)
                if not selections_path.exists():
                    raise FileNotFoundError(f"Selections file missing at '{request.selections_file}'.")
                batch_specs = json.loads(selections_path.read_text(encoding="utf-8"))
                if not isinstance(batch_specs, list) or len(batch_specs) < 2:
                    raise ValueError("Selections file must contain a JSON list of at least two batch specifications.")
            else:
                batches = [request.batch] + (request.other_batches or [])
                batch_specs = []
                for b in batches:
                    spec = {"batch": b}
                    if getattr(request, "proposal_path", None):
                        spec["proposal_path"] = str(request.proposal_path)
                    if getattr(request, "template_id", None):
                        spec["template_id"] = request.template_id
                    if getattr(request, "candidate_id", None):
                        spec["candidate_id"] = request.candidate_id
                    if getattr(request, "readiness_fingerprint", None):
                        spec["readiness_fingerprint"] = request.readiness_fingerprint
                    batch_specs.append(spec)
            return prepare_pilot_evidence(
                root,
                batch_specs,
                destination_path=request.prepare,
                snapshot_path=request.snapshot,
                restore_destination=request.restore,
                handoff_paths=request.handoffs,
                synthetic_only=bool(getattr(request, "synthetic_only", False)),
            )
        if getattr(request, "accept", None):
            from .pilot_prep import record_pilot_acceptance
            if not getattr(request, "expected_scope_hash", None):
                raise ValueError("Pilot acceptance requires --expected-scope-hash displayed to the owner.")
            return record_pilot_acceptance(
                request.accept,
                expected_scope_hash=request.expected_scope_hash,
                reviewer=request.reviewer or "",
                evidence=request.reviewer_evidence or "",
                reference=request.reference or "",
            )
        return pilot(root, request.batch, request.evidence)
    if request.v2_command == "handoff":
        if request.handoff_command == "create":
            return create_handoff(root, request.batch, request.output)
        return verify_handoff(root, request.artifact)
    if request.snapshot_command == "create":
        return create_snapshot(root, request.destination, {"max_files": request.max_files, "max_bytes": request.max_bytes})
    if request.snapshot_command == "verify":
        return verify_snapshot(request.snapshot)
    separate(root, request.destination)
    return restore_snapshot(request.snapshot, request.destination)
