"""Genuine source-only staging and verification outside workspace (Findings S03, T03)."""
import os
import argparse
from pathlib import Path
import sys
import tempfile
import uuid

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from framzia.v2.release import stage_clean_source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description='Stage verified source into a new, disjoint directory without overwriting existing data.')
    parser.add_argument('--destination', default=os.environ.get('FRAMZIA_CLEAN_DEST'),
                        help='New directory outside the workspace. Defaults to a unique system-temp path.')
    arguments = parser.parse_args()
    target = arguments.destination or str(Path(tempfile.gettempdir()) / ('framzia-source-clean-' + uuid.uuid4().hex))
    stage_clean_source(target, repo_root=REPO)
