"""Non-secret identity shared by the local listener and its launcher."""
import os
from pathlib import Path

from ..storage import digest_bytes


def application_identity(root):
    workspace = os.path.normcase(str(Path(root).resolve()))
    return {"app_id": "framzia-local-review", "workspace_id": digest_bytes(workspace.encode("utf-8")),
            "api_version": 1}
