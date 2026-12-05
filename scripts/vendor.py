#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Refresh or verify the vendored modules listed in vendor.lock. Standard library only.

  python3 scripts/vendor.py            Refresh every vendored file from its pinned source and rewrite the SHA-256 pins.
  python3 scripts/vendor.py --check    Fetch each pinned source and fail (exit 1) if a vendored file no longer matches.

Each entry in vendor.lock names a source repo, a tag (ref), the path in that repo, and the SHA-256 of the file as
vendored. Files sit at their original import paths and must never be edited in place (R2 spec section 4). A `pending`
entry (a tool not published yet) is verified against its fallback repo and ref until its real tag exists.

Sources are fetched over the GitHub contents API. For a private repository, set GITHUB_TOKEN (CI's GITHUB_TOKEN works).
"""
import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "vendor.lock"


def fetch(repo: str, ref: str, src: str) -> bytes:
    url = f"https://api.github.com/repos/{repo}/contents/{src}?ref={ref}"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github.raw+json"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read()
    # With the raw accept header GitHub returns the bytes directly; some proxies still return the JSON envelope.
    if body[:1] == b"{":
        obj = json.loads(body)
        if isinstance(obj, dict) and obj.get("encoding") == "base64":
            return base64.b64decode(obj["content"])
    return body


def source_for(entry: dict):
    """The (repo, ref) to verify against: the pin, or the fallback while the entry is pending and its tag is missing."""
    repo, ref = entry["repo"], entry["ref"]
    if entry.get("pending"):
        try:
            return repo, ref, fetch(repo, ref, entry["src"])
        except urllib.error.HTTPError as e:
            if e.code == 404 and entry.get("fallback_repo"):
                fr, fref = entry["fallback_repo"], entry["fallback_ref"]
                return fr, fref, fetch(fr, fref, entry["src"])
            raise
    return repo, ref, fetch(repo, ref, entry["src"])


def main() -> int:
    check = "--check" in sys.argv[1:]
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    bad = []
    for entry in lock["entries"]:
        dest = ROOT / entry["dest"]
        repo, ref, data = source_for(entry)
        upstream_sha = hashlib.sha256(data).hexdigest()
        if check:
            if not dest.is_file():
                bad.append(f"{entry['dest']}: missing on disk")
                continue
            disk_sha = hashlib.sha256(dest.read_bytes()).hexdigest()
            if disk_sha != entry["sha256"]:
                bad.append(f"{entry['dest']}: on-disk SHA-256 {disk_sha} != lock {entry['sha256']}")
            if upstream_sha != entry["sha256"]:
                bad.append(f"{entry['dest']}: {repo}@{ref} SHA-256 {upstream_sha} != lock {entry['sha256']}")
            if disk_sha == entry["sha256"] == upstream_sha:
                print(f"ok   {entry['dest']}  ({repo}@{ref})")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            entry["sha256"] = upstream_sha
            print(f"wrote {entry['dest']}  <- {repo}@{ref}  {upstream_sha}")
    if not check:
        LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
        print("vendor.lock updated")
        return 0
    if bad:
        print("\nVENDOR CHECK FAILED:", file=sys.stderr)
        for b in bad:
            print("  " + b, file=sys.stderr)
        return 1
    print("vendor check: all files match their pins")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
