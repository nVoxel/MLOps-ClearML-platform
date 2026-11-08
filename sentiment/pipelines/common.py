"""Helpers shared by the ClearML pipelines."""

import subprocess
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

REPO_ROOT = Path(__file__).resolve().parents[2]


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()


def repo_ref() -> dict:
    """Remote URL and commit of the current checkout, for pipeline steps.

    Steps run on the agent from a fresh clone at exactly this commit, so it
    must be pushed. Credentials an agent may have put into the remote URL
    are stripped so they never end up in task metadata.
    """
    parts = urlsplit(_git("config", "--get", "remote.origin.url"))
    url = urlunsplit(parts._replace(netloc=parts.hostname or parts.netloc))
    return {"repo": url, "repo_commit": _git("rev-parse", "HEAD")}


def requirements() -> list[str]:
    """Pinned runtime dependencies (exported from uv.lock) for step tasks."""
    lines = (REPO_ROOT / "requirements.txt").read_text().splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith(("#", "-"))]
