"""Download every stored model and artifact file through the public file URL.

Proves a reviewer can open each pipeline step's output after a migration:
lists all models and all task artifacts that live on the ClearML file server,
fetches each one with a ClearML token, and fails if any download is not a
non-empty 200. Standard library only; run on the node:

    set -a; . ~/.mlops-secrets/agent.env; set +a
    python3 infra/scripts/verify_artifacts.py <api-url> <files-url>
"""

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def main() -> None:
    api_url, files_url = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/")
    creds = f"{os.environ['CLEARML_AGENT_ACCESS_KEY']}:{os.environ['CLEARML_AGENT_SECRET_KEY']}"
    basic = "Basic " + base64.b64encode(creds.encode()).decode()

    def call(endpoint: str, body: dict, auth: str) -> dict:
        req = urllib.request.Request(
            f"{api_url}/{endpoint}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": auth},
        )
        with urllib.request.urlopen(req) as resp:
            return json.load(resp)["data"]

    token = "Bearer " + call("auth.login", {}, basic)["token"]
    urls = []
    for model in call("models.get_all", {"page_size": 5000, "only_fields": ["uri"]}, token)[
        "models"
    ]:
        urls.append(("model", model.get("uri") or ""))
    tasks = call(
        "tasks.get_all",
        {"page_size": 5000, "search_hidden": True, "only_fields": ["execution.artifacts"]},
        token,
    )["tasks"]
    for task in tasks:
        artifacts = task.get("execution", {}).get("artifacts") or []
        for artifact in artifacts.values() if isinstance(artifacts, dict) else artifacts:
            urls.append(("artifact", artifact.get("uri") or ""))

    ours = [(kind, url) for kind, url in urls if url.startswith(files_url + "/")]
    foreign = sorted(
        {
            urllib.parse.urlsplit(url).netloc or urllib.parse.urlsplit(url).scheme + "://"
            for _, url in urls
            if "://" in url and not url.startswith(files_url)
        }
    )
    failures, total_bytes = [], 0
    for kind, url in ours:
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers={"Authorization": token})
            ) as resp:
                size = len(resp.read())
            total_bytes += size
            if size == 0:
                failures.append((kind, url, "empty"))
        except urllib.error.HTTPError as err:
            failures.append((kind, url, err.code))

    models = sum(1 for kind, _ in ours if kind == "model")
    artifacts = len(ours) - models
    print(
        f"checked {len(ours)} files on {files_url} ({models} models, {artifacts} artifacts), "
        f"{total_bytes / 2**20:.1f} MiB downloaded"
    )
    if foreign:
        print(f"links to other hosts (not checked): {', '.join(foreign)}")
    for kind, url, reason in failures:
        print(f"FAILED {kind}: {url} -> {reason}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
