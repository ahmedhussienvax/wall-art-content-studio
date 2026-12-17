from pathlib import Path

from .artistic_candidates import submit_candidates
from .creative_reviews import compare_candidates, decide_creative, review_creative
from .observations import inspection_context, prepare_observations, submit_observations


def add_artistic_arguments(commands):
    observations = commands.add_parser("observations", help="Prepare bounded image context and record explicit inspections").add_subparsers(
        dest="observations_command", required=True)
    for name in ("prepare", "context"):
        command = observations.add_parser(name)
        command.add_argument("batch")
        command.add_argument("--identities", nargs="+")
        command.add_argument("--limit", type=int, default=25)
        command.add_argument("--offset", type=int, default=0)
    submission = observations.add_parser("submit")
    submission.add_argument("batch")
    submission.add_argument("draft", type=Path)
    candidates = commands.add_parser("candidates", help="Submit agent-authored artistic candidates and compare alternatives").add_subparsers(
        dest="candidates_command", required=True)
    for name in ("submit", "compare"):
        command = candidates.add_parser(name)
        command.add_argument("batch")
        command.add_argument("artifact", type=Path)
    add_creative_arguments(commands)


def add_creative_arguments(commands):
    creative = commands.add_parser("creative", help="Review artistic candidates and record exact-version owner feedback").add_subparsers(
        dest="creative_command", required=True)
    for name in ("review", "decide"):
        command = creative.add_parser(name)
        command.add_argument("batch")
        command.add_argument("candidate_id")
        if name == "decide":
            command.add_argument("decision", choices=("approve", "reject", "request-changes"))
            command.add_argument("--expected-hash", required=True)
            command.add_argument("--reviewer", required=True)
            command.add_argument("--evidence", required=True)


def observations_command(root, request):
    if request.observations_command == "prepare":
        return prepare_observations(root, request)
    if request.observations_command == "context":
        return inspection_context(root, request)
    return submit_observations(root, request.batch, request.draft)


def candidates_command(root, request):
    if request.candidates_command == "compare":
        return compare_candidates(root, request.batch, request.artifact)
    return submit_candidates(root, request.batch, request.artifact)


def creative_command(root, request):
    if request.creative_command == "review":
        return review_creative(root, request.batch, request.candidate_id)
    return decide_creative(root, request)


ARTISTIC_COMMANDS = {"observations": observations_command, "candidates": candidates_command, "creative": creative_command}
