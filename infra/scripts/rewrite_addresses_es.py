"""Rewrite old address prefixes in ClearML event documents (Elasticsearch).

Run by rewrite-addresses.sh: rewrite_addresses_es.py <es-url> <mapping-json> <dry-run>
Walks every events-* index and updates top-level string fields (plot tables,
log lines, debug image URLs) that contain an old prefix. Standard library only.
"""

import json
import sys
import urllib.request


def request(base: str, path: str, body=None, ndjson: bool = False):
    data = None
    headers = {"Content-Type": "application/json"}
    if body is not None:
        data = body.encode() if ndjson else json.dumps(body).encode()
        if ndjson:
            headers["Content-Type"] = "application/x-ndjson"
    req = urllib.request.Request(base + path, data=data, headers=headers)
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def main() -> None:
    base, mapping_json, dry_run = sys.argv[1], sys.argv[2], sys.argv[3] == "true"
    mapping = json.loads(mapping_json)

    def rewrite(text: str) -> str:
        for old, new in mapping:
            text = text.replace(old, new)
        return text

    indices = [
        i["index"]
        for i in request(base, "/_cat/indices?format=json")
        if i["index"].startswith("events-")
    ]
    for index in sorted(indices):
        updates = []
        page = request(
            base, f"/{index}/_search?scroll=2m", {"size": 1000, "query": {"match_all": {}}}
        )
        while page["hits"]["hits"]:
            for hit in page["hits"]["hits"]:
                changed = {
                    k: rewrite(v)
                    for k, v in hit["_source"].items()
                    if isinstance(v, str) and rewrite(v) != v
                }
                if changed:
                    updates.append((hit["_id"], changed))
            page = request(
                base, "/_search/scroll", {"scroll": "2m", "scroll_id": page["_scroll_id"]}
            )
        if not updates:
            continue
        print(f"{index}: {len(updates)} documents {'would change' if dry_run else 'updated'}")
        if dry_run:
            continue
        for start in range(0, len(updates), 500):
            lines = []
            for doc_id, fields in updates[start : start + 500]:
                lines.append(json.dumps({"update": {"_index": index, "_id": doc_id}}))
                lines.append(json.dumps({"doc": fields}))
            result = request(base, "/_bulk?refresh=true", "\n".join(lines) + "\n", ndjson=True)
            if result.get("errors"):
                failed = [i for i in result["items"] if i["update"].get("error")]
                raise SystemExit(
                    f"{index}: {len(failed)} updates failed: {failed[0]['update']['error']}"
                )


if __name__ == "__main__":
    main()
