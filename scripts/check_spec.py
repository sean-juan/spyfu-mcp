"""Compare this server's endpoint list with SpyFu's own published API description.

SpyFu keeps machine-readable descriptions of its API at
https://github.com/spyfu/spyfu_api_docs (the "reference" folder). This script
reads them and reports every endpoint or parameter in spyfu_mcp/endpoints.py
that SpyFu no longer lists, so a change on their side shows up here first.

    python scripts/check_spec.py                 # download SpyFu's files, then check
    python scripts/check_spec.py --ref <commit>  # check against one commit or branch
    python scripts/check_spec.py --dir <folder>  # check against files already on disk

SpyFu's files are downloaded to .spyfu-spec/ (ignored by git). They are never
copied into this repository.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from typing import Dict, List, Set

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spyfu_mcp.endpoints import COUNTRIES, ENDPOINTS  # noqa: E402

REPO = "spyfu/spyfu_api_docs"
# The commit this server was last checked against.
PINNED_REF = "553d9eec34eca75953b8ea2a9c6d16fc36fdeb27"
FILES = (
    "SpyFu.Account.Api.json",
    "SpyFu.AdHistory.Research.Api.json",
    "SpyFu.CloudSerp.SerpResearch.Api_ppc.json",
    "SpyFu.CloudSerp.SerpResearch.Api_seo.json",
    "SpyFu.Competitors.Research.Api.json",
    "SpyFu.DomainStats.Research.Api.json",
    "SpyFu.Keyword.KeywordResearch.Api_kombat.json",
    "SpyFu.Keyword.KeywordResearch.Api_ppc.json",
    "SpyFu.Keyword.KeywordResearch.Api_related.json",
    "SpyFu.OrganicHistory.Research.Api.json",
)
API_ROOT = "https://api.spyfu.com/apis"


def download(ref: str, target: Path) -> Path:
    folder = target / ref
    folder.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        destination = folder / name
        if destination.exists():
            continue
        url = f"https://raw.githubusercontent.com/{REPO}/{ref}/reference/{name}"
        with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 (fixed https host)
            destination.write_bytes(response.read())
    return folder


def _resolve(spec: dict, node):
    while isinstance(node, dict) and "$ref" in node:
        target = spec
        for part in node["$ref"].split("/")[1:]:
            target = target[part]
        node = target
    return node


def load(folder: Path) -> Dict[str, Dict[str, dict]]:
    """Every GET endpoint SpyFu describes: full path -> {parameter name: schema}."""
    found: Dict[str, Dict[str, dict]] = {}
    files = sorted(folder.glob("*.json"))
    if not files:
        raise SystemExit(f"No SpyFu description files in {folder}")
    for file in files:
        spec = json.loads(file.read_text(encoding="utf-8"))
        if "paths" not in spec:
            continue
        base = (spec.get("servers") or [{}])[0].get("url", "").replace(API_ROOT, "")
        for path, operations in spec["paths"].items():
            operation = operations.get("get")
            if not isinstance(operation, dict):
                continue
            parameters = {}
            for parameter in operation.get("parameters", []):
                parameter = _resolve(spec, parameter)
                parameters[parameter["name"]] = {
                    "in": parameter.get("in"),
                    "required": bool(parameter.get("required")),
                    "schema": _resolve(spec, parameter.get("schema", {})),
                }
            found[base + path] = parameters
    return found


def compare(described: Dict[str, Dict[str, dict]]) -> List[str]:
    """Problems found, as sentences. An empty list means everything matches."""
    problems: List[str] = []
    by_lower = {path.lower(): path for path in described}
    countries: Set[str] = set()
    for key, endpoint in ENDPOINTS.items():
        actual = by_lower.get(endpoint.path.lower())
        if actual is None:
            problems.append(f"{key}: SpyFu no longer lists {endpoint.path}")
            continue
        parameters = described[actual]
        for name in endpoint.params:
            if name not in parameters:
                problems.append(f"{key}: {endpoint.path} has no parameter '{name}'")
        for name, details in parameters.items():
            if details["in"] == "path":
                if "{" + name + "}" not in endpoint.path:
                    problems.append(f"{key}: path parameter '{name}' is not in our path")
            elif details["required"] and name not in endpoint.params:
                problems.append(f"{key}: SpyFu requires '{name}', which we never send")
        size = parameters.get("pageSize", {}).get("schema", {}).get("maximum")
        if size is not None and "pageSize" in endpoint.params and size < endpoint.max_rows:
            problems.append(f"{key}: SpyFu's row ceiling is {size}, ours is {endpoint.max_rows}")
        countries |= set(parameters.get("countryCode", {}).get("schema", {}).get("enum") or [])
    if countries and countries != set(COUNTRIES):
        problems.append(
            "country list differs: "
            f"only SpyFu {sorted(countries - set(COUNTRIES))}, only ours {sorted(set(COUNTRIES) - countries)}"
        )
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ref", default=PINNED_REF, help="commit or branch of SpyFu's repository")
    parser.add_argument("--dir", help="folder that already holds SpyFu's description files")
    args = parser.parse_args()

    folder = Path(args.dir) if args.dir else download(args.ref, ROOT / ".spyfu-spec")
    problems = compare(load(folder))
    if problems:
        print(f"{len(problems)} difference(s) from SpyFu's description:")
        for problem in problems:
            print(f"  - {problem}")
        raise SystemExit(1)
    print(f"All {len(ENDPOINTS)} endpoints match SpyFu's description ({folder.name}).")


if __name__ == "__main__":
    main()
