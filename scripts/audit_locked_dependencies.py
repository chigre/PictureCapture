"""Audit all unique registry package/version pairs in uv.lock against OSV.

Only dependency names and versions are transmitted; no source files, scan
pixels, credentials or project data. Custom registry entries are checked
against the public PyPI advisory namespace, not certified by this query.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen

import tomllib


def locked_registry_pairs(lock: dict) -> list[tuple[str, str]]:
    pairs = set()
    for row in lock["package"]:
        source = row["source"]
        if "registry" not in source:
            if not any(key in source for key in ("editable", "virtual", "directory")):
                raise ValueError(f"Non-registry dependency needs separate audit: {row['name']}")
            continue
        name = re.sub(r"[-_.]+", "-", row["name"]).lower()
        version = row["version"]
        if not name or not isinstance(version, str) or not version:
            raise ValueError("Invalid lockfile package identity")
        pairs.add((name, version))
    if not pairs:
        raise ValueError("No registry dependencies found")
    return sorted(pairs)


def query_osv(queries: list[dict]) -> dict:
    request = Request(
        "https://api.osv.dev/v1/querybatch",
        data=json.dumps({"queries": queries}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=45) as response:
        return json.load(response)


def collect_findings(pairs, query=query_osv):
    findings = []
    for start in range(0, len(pairs), 50):
        pending = [
            {"package": {"name": name, "ecosystem": "PyPI"}, "version": version}
            for name, version in pairs[start:start + 50]
        ]
        seen_tokens = set()
        while pending:
            results = query(pending)["results"]
            if not isinstance(results, list) or len(results) != len(pending):
                raise ValueError("Incomplete OSV response")
            next_queries = []
            for item, result in zip(pending, results):
                if (not isinstance(result, dict)
                        or set(result) - {"vulns", "next_page_token"}
                        or not isinstance(result.get("vulns", []), list)):
                    raise ValueError("Malformed OSV result")
                for vuln in result.get("vulns", []):
                    advisory = vuln["id"]
                    if not isinstance(advisory, str) or not advisory:
                        raise ValueError("Malformed OSV advisory ID")
                    findings.append((item["package"]["name"], item["version"], advisory))
                token = result.get("next_page_token")
                if token is not None and not isinstance(token, str):
                    raise ValueError("Malformed OSV pagination token")
                if token:
                    key = (item["package"]["name"], item["version"], token)
                    if key in seen_tokens or len(seen_tokens) >= 10000:
                        raise ValueError("Repeated or excessive OSV pagination")
                    seen_tokens.add(key)
                    next_queries.append({**item, "page_token": token})
            pending = next_queries
    return [{"name": name, "version": version, "advisory": advisory}
            for name, version, advisory in sorted(set(findings))]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, default=Path("uv.lock"))
    parser.add_argument("--output", type=Path, default=Path("dependency-audit.json"))
    args = parser.parse_args()
    result = {"status": "error"}
    try:
        lock_bytes = args.lock.read_bytes()
        result["lock_sha256"] = hashlib.sha256(lock_bytes).hexdigest()
        pairs = locked_registry_pairs(tomllib.loads(lock_bytes.decode("utf-8")))
        result["package_versions_checked"] = len(pairs)
        findings = collect_findings(pairs)
        result.update(status="findings" if findings else "pass", findings=findings)
        code = 1 if findings else 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        code = 2
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
