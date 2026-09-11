#!/usr/bin/env python3
"""Publish prebuilt Trilobite artifacts to the public release-only GitHub repo.

This script is deliberately independent from GitHub Actions. It is intended to
run after a build in Gitee Go or a trusted native runner, and reads the upload
token only from ``GITHUB_RELEASE_TOKEN``. A release is a draft by default, so
users never see a partial runtime catalog or a half-uploaded installer.
"""

from __future__ import annotations

import argparse
from http.client import HTTPSConnection
import json
import mimetypes
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


API_ROOT = "https://api.github.com"
REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
TAG_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="GitHub OWNER/REPOSITORY")
    parser.add_argument("--tag", required=True, help="immutable release tag, e.g. v0.1.0-beta.1")
    parser.add_argument("--title", help="release title (defaults to --tag)")
    parser.add_argument("--notes-file", type=Path, help="UTF-8 Markdown release notes")
    parser.add_argument(
        "--asset",
        type=Path,
        action="append",
        default=[],
        help="asset to upload; repeat for every installer/runtime/manifest",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="publish after every upload succeeds (default: leave the release as a draft)",
    )
    return parser.parse_args()


def request_json(method: str, url: str, token: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(
        url,
        data=payload,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2026-03-10",
            **({"Content-Type": "application/json"} if payload else {}),
        },
    )
    try:
        with urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code == 404:
            raise
        detail = error.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"GitHub API returned HTTP {error.code}: {detail}") from error
    except URLError as error:
        raise RuntimeError(f"unable to contact GitHub API: {error.reason}") from error


def find_or_create_draft(args: argparse.Namespace, token: str, notes: str) -> dict[str, Any]:
    endpoint = f"{API_ROOT}/repos/{args.repository}/releases/tags/{quote(args.tag, safe='')}"
    try:
        release = request_json("GET", endpoint, token)
    except HTTPError as error:
        if error.code != 404:
            raise
        release = request_json(
            "POST",
            f"{API_ROOT}/repos/{args.repository}/releases",
            token,
            {
                "tag_name": args.tag,
                "name": args.title or args.tag,
                "body": notes,
                "draft": True,
                "prerelease": "-" in args.tag,
            },
        )
    if not release.get("draft"):
        raise RuntimeError(f"release {args.tag} is already public; refusing to mutate it")
    return release


def upload_asset(upload_url: str, path: Path, token: str) -> None:
    if not path.is_file():
        raise RuntimeError(f"asset does not exist or is not a regular file: {path}")
    endpoint = upload_url.split("{", 1)[0]
    name = quote(path.name, safe="")
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    parsed = urlsplit(f"{endpoint}?name={name}")
    request_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    connection = HTTPSConnection(parsed.netloc, timeout=600)
    try:
        connection.putrequest("POST", request_path)
        connection.putheader("Accept", "application/vnd.github+json")
        connection.putheader("Authorization", f"Bearer {token}")
        connection.putheader("X-GitHub-Api-Version", "2026-03-10")
        connection.putheader("Content-Type", mime_type)
        connection.putheader("Content-Length", str(path.stat().st_size))
        connection.endheaders()
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                connection.send(chunk)
        response = connection.getresponse()
        if response.status not in {200, 201}:
            detail = response.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"upload failed for {path.name}: HTTP {response.status}: {detail}")
        response.read()
    except OSError as error:
        raise RuntimeError(f"upload failed for {path.name}: {error}") from error
    finally:
        connection.close()


def main() -> None:
    args = parse_args()
    if not REPOSITORY_RE.fullmatch(args.repository):
        raise SystemExit("--repository must be OWNER/REPOSITORY")
    if not TAG_RE.fullmatch(args.tag):
        raise SystemExit("--tag must use an immutable vX.Y.Z or vX.Y.Z-prerelease format")
    token = os.environ.get("GITHUB_RELEASE_TOKEN", "").strip()
    if not token:
        raise SystemExit("GITHUB_RELEASE_TOKEN is required and must be supplied by the build environment")
    if not args.asset:
        raise SystemExit("at least one --asset is required")
    notes = args.notes_file.read_text(encoding="utf-8") if args.notes_file else ""

    release = find_or_create_draft(args, token, notes)
    for asset in args.asset:
        print(f"uploading {asset.name}", flush=True)
        upload_asset(str(release["upload_url"]), asset, token)
    if args.publish:
        release = request_json(
            "PATCH",
            f"{API_ROOT}/repos/{args.repository}/releases/{release['id']}",
            token,
            {"draft": False},
        )
    print(f"release_url={release['html_url']}")
    print(f"published={str(not release['draft']).lower()}")


if __name__ == "__main__":
    main()
