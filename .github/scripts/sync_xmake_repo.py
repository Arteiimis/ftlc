#!/usr/bin/env python3
"""Sync the latest stable FTLC release to xmake-io/xmake-repo.

The script keeps a single pull request open from a fixed fork branch. When a
newer FTLC release is published after the stability window, it either updates
that pull request or opens a new one from the current xmake-repo dev branch.
"""

from __future__ import annotations

import argparse
import base64
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

UPSTREAM_REPO = os.environ.get("XMAKE_UPSTREAM_REPO", "xmake-io/xmake-repo")
FORK_REPO = os.environ.get("XMAKE_FORK_REPO", "Arteiimis/xmake-repo")
BASE_BRANCH = os.environ.get("XMAKE_BASE_BRANCH", "dev")
SYNC_BRANCH = "auto/ftlc"
SOURCE_REPO = "rysana-os/ftlc"
RECIPE_PATH = "packages/f/ftlc/xmake.lua"
ASSETS = (
    "ftlc-x64-linux",
    "ftlc-a64-linux",
    "ftlc-a64-macos",
    "ftlc-x64-windows",
)
REQUIRED_ASSETS = ASSETS + ("checksums.txt",)
DEFAULT_STABLE_MINUTES = 360
MANUAL_CHANGES_MARKER = "<!-- ftlc-sync:manual-recipe-changes -->"
HTTP_TIMEOUT = 30


class SyncError(RuntimeError):
    pass


def _github_request(method, path, *, token, data=None):
    url = "https://api.github.com" + path
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ftlc-xmake-repo-sync",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")
        raise SyncError(
            f"GitHub API {method} {path} failed with HTTP {error.code}: {detail[:1000]}"
        ) from error
    except urllib.error.URLError as error:
        raise SyncError(f"GitHub API {method} {path} failed: {error}") from error
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as error:
        raise SyncError(f"GitHub API {method} {path} returned invalid JSON") from error


def _download_text(url):
    request = urllib.request.Request(url, headers={"User-Agent": "ftlc-xmake-repo-sync"})
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")
        raise SyncError(f"failed to download {url}: HTTP {error.code}: {detail[:500]}") from error
    except urllib.error.URLError as error:
        raise SyncError(f"failed to download {url}: {error}") from error


def _parse_version(value):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", value)
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def get_latest_stable_release(token):
    releases = _github_request(
        "GET",
        f"/repos/{SOURCE_REPO}/releases?per_page=100",
        token=token,
    )
    candidates = []
    for release in releases or []:
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name", "")
        parsed = _parse_version(tag)
        if parsed is None:
            continue
        candidates.append((parsed, release))
    if not candidates:
        raise SyncError(f"no stable semver release found for {SOURCE_REPO}")
    return max(candidates, key=lambda item: item[0])[1]


def _release_hashes(release):
    assets = {asset["name"]: asset for asset in release.get("assets", [])}
    missing = [name for name in REQUIRED_ASSETS if name not in assets]
    if missing:
        raise SyncError(
            f"FTLC {release['tag_name']} is missing expected release assets: {', '.join(missing)}"
        )
    checksums = _download_text(assets["checksums.txt"]["browser_download_url"])
    by_name = {}
    for raw_line in checksums.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = re.fullmatch(r"([0-9a-fA-F]{64})\s+\*?(.+)", line)
        if not match:
            raise SyncError(f"unexpected checksums.txt line for FTLC {release['tag_name']}: {line!r}")
        by_name[match.group(2).strip()] = match.group(1).lower()
    hashes = {}
    for asset in ASSETS:
        if asset not in by_name:
            raise SyncError(
                f"checksums.txt for FTLC {release['tag_name']} has no entry for {asset}"
            )
        hashes[asset] = by_name[asset]
    return hashes


def get_release_age(release):
    published_at = release.get("published_at")
    if not published_at:
        raise SyncError(f"FTLC {release.get('tag_name')} has no published_at timestamp")
    published = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    return published, datetime.now(timezone.utc) - published


def _stable_window_minutes():
    raw = os.environ.get("FTLC_SYNC_STABLE_MINUTES", str(DEFAULT_STABLE_MINUTES)).strip()
    try:
        minutes = int(raw)
    except ValueError as error:
        raise SyncError(f"invalid FTLC_SYNC_STABLE_MINUTES value: {raw!r}") from error
    if minutes < 0:
        raise SyncError("FTLC_SYNC_STABLE_MINUTES must not be negative")
    return minutes


def get_recipe(repo, ref, token):
    encoded_path = urllib.parse.quote(RECIPE_PATH, safe="")
    encoded_ref = urllib.parse.quote(ref, safe="")
    data = _github_request(
        "GET",
        f"/repos/{repo}/contents/{encoded_path}?ref={encoded_ref}",
        token=token,
    )
    try:
        return base64.b64decode(data["content"]).decode("utf-8")
    except (KeyError, ValueError) as error:
        raise SyncError(f"could not decode {RECIPE_PATH} from {repo}@{ref}") from error


def extract_versions(recipe):
    versions = set()
    for match in re.finditer(r'\badd_versions\(\s*"([^"]+)"\s*,', recipe):
        versions.add(match.group(1))
    for match in re.finditer(
        r'^[ \t]*\["(\d+\.\d+\.\d+)"\]\s*=\s*"[0-9a-fA-F]{64}"', recipe, re.MULTILINE
    ):
        versions.add(match.group(1))
    return versions


def latest_recipe_version(recipe):
    versions = extract_versions(recipe)
    if not versions:
        raise SyncError(f"could not find any ftlc versions in {RECIPE_PATH}")
    parsed = [_parse_version(version) for version in versions]
    if any(version is None for version in parsed):
        raise SyncError("ftlc recipe contains a non-semver version")
    return max(parsed)


def strip_versions(recipe, versions):
    if not versions:
        return recipe
    lines = []
    for line in recipe.splitlines(keepends=True):
        stripped = line.strip()
        remove = False
        for version in versions:
            escaped = re.escape(version)
            if re.match(rf'^\[["\']{escaped}["\']\]\s*=', stripped):
                remove = True
                break
            if re.match(rf'^add_versions\(\s*["\']{escaped}["\']\s*,', stripped):
                remove = True
                break
        if not remove:
            lines.append(line)
    return "".join(lines)


def validate_branch_recipe(branch_recipe, upstream_recipe):
    branch_versions = extract_versions(branch_recipe)
    upstream_versions = extract_versions(upstream_recipe)
    pending = branch_versions - upstream_versions
    missing = upstream_versions - branch_versions
    branch_base = strip_versions(branch_recipe, pending)
    expected_base = strip_versions(upstream_recipe, missing)
    return branch_base == expected_base, pending


def insert_version(recipe, version, hashes):
    if version in extract_versions(recipe):
        raise SyncError(f"ftlc {version} is already present in {RECIPE_PATH}")
    newline = "\r\n" if "\r\n" in recipe else "\n"
    updated = recipe
    for asset in ASSETS:
        pattern = re.compile(
            rf'(^[ \t]*\["{re.escape(asset)}"\]\s*=\s*\{{\s*\r?\n)'
            rf'([ \t]*)(\["\d+\.\d+\.\d+"\]\s*=\s*"[0-9a-fA-F]{{64}}")',
            re.MULTILINE,
        )
        replacement = (
            lambda match: (
                match.group(1)
                + match.group(2)
                + f'["{version}"] = "{hashes[asset]}",'
                + newline
                + match.group(2)
                + match.group(3)
            )
        )
        updated, count = pattern.subn(replacement, updated, count=1)
        if count != 1:
            raise SyncError(f"could not find the hash table for {asset} in {RECIPE_PATH}")

    add_versions_pattern = re.compile(
        r'(^[ \t]*if asset and hashes\[asset\] then\s*\r?\n'
        r'[ \t]*add_urls\([^\r\n]*\)\s*\r?\n)'
        r'([ \t]*)(add_versions\("[^"]+",\s*hashes\[asset\]\["[^"]+"\]\)\s*)',
        re.MULTILINE,
    )
    replacement = (
        lambda match: (
            match.group(1)
            + match.group(2)
            + f'add_versions("{version}", hashes[asset]["{version}"])'
            + newline
            + match.group(2)
            + match.group(3)
        )
    )
    updated, count = add_versions_pattern.subn(replacement, updated, count=1)
    if count != 1:
        raise SyncError(f"could not find add_versions in {RECIPE_PATH}")

    expected_versions = extract_versions(recipe) | {version}
    if extract_versions(updated) != expected_versions:
        raise SyncError("generated recipe has an unexpected version set")
    for asset in ASSETS:
        if updated.count(f'["{version}"] = "{hashes[asset]}"') != 1:
            raise SyncError(f"generated recipe is missing the {asset} hash for {version}")
    if updated.count(f'add_versions("{version}", hashes[asset]["{version}"])') != 1:
        raise SyncError(f"generated recipe is missing add_versions for {version}")
    return updated


def list_pulls(state, token):
    fork_owner = FORK_REPO.split("/", 1)[0]
    head = urllib.parse.quote(f"{fork_owner}:{SYNC_BRANCH}", safe="")
    base = urllib.parse.quote(BASE_BRANCH, safe="")
    pulls = _github_request(
        "GET",
        f"/repos/{UPSTREAM_REPO}/pulls?state={state}&head={head}&base={base}"
        "&sort=updated&direction=desc&per_page=100",
        token=token,
    )
    matches = []
    for pull in pulls or []:
        head_ref = pull.get("head", {})
        head_repo = (head_ref.get("repo") or {}).get("full_name", "")
        if head_ref.get("ref") == SYNC_BRANCH and head_repo.lower() == FORK_REPO.lower():
            matches.append(pull)
    return matches


def build_pr_body(version, hashes):
    rows = "\n".join(f"| `{asset}` | `{hashes[asset]}` |" for asset in ASSETS)
    return f"""Update `ftlc` to `{version}`.

Hashes are taken from the release `checksums.txt`:
https://github.com/{SOURCE_REPO}/releases/tag/{version}

| Asset | SHA256 |
| --- | --- |
{rows}

Generated by the FTLC package sync workflow.
"""


def _git(args, cwd, token):
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        errors = result.stderr
        if token:
            errors = errors.replace(token, "***")
            errors = errors.replace(urllib.parse.quote(token, safe=""), "***")
        raise SyncError(f"git {' '.join(args[:3])} failed: {errors.strip()}")
    return result.stdout.strip()


def _prepare_repo(workdir, token, user):
    fork_url = (
        f"https://x-access-token:{urllib.parse.quote(token, safe='')}"
        f"@github.com/{FORK_REPO}.git"
    )
    _git(["init"], workdir, token)
    _git(["remote", "add", "upstream", f"https://github.com/{UPSTREAM_REPO}.git"], workdir, token)
    _git(["remote", "add", "fork", fork_url], workdir, token)
    _git(["config", "user.name", user["login"]], workdir, token)
    _git(
        ["config", "user.email", f"{user['id']}+{user['login']}@users.noreply.github.com"],
        workdir,
        token,
    )
    _git(["sparse-checkout", "init", "--cone"], workdir, token)
    _git(["sparse-checkout", "set", "packages/f/ftlc"], workdir, token)


def _write_recipe_and_commit(workdir, recipe, version, token):
    recipe_file = Path(workdir) / RECIPE_PATH
    recipe_file.parent.mkdir(parents=True, exist_ok=True)
    with recipe_file.open("w", encoding="utf-8", newline="") as output:
        output.write(recipe)
    _git(["add", RECIPE_PATH], workdir, token)
    status = _git(["status", "--porcelain"], workdir, token)
    if not status:
        raise SyncError("generated recipe produced no git changes")
    _git(["commit", "-m", f"Update ftlc to {version}"], workdir, token)


def push_new_branch(recipe, version, token, user):
    with tempfile.TemporaryDirectory(prefix="ftlc-sync-") as workdir:
        _prepare_repo(workdir, token, user)
        _git(["fetch", "--depth=1", "upstream", BASE_BRANCH], workdir, token)
        _git(["checkout", "-B", SYNC_BRANCH, "FETCH_HEAD"], workdir, token)
        _write_recipe_and_commit(workdir, recipe, version, token)
        _git(["push", "--force", "fork", f"HEAD:refs/heads/{SYNC_BRANCH}"], workdir, token)


def update_existing_branch(recipe, version, token, user):
    with tempfile.TemporaryDirectory(prefix="ftlc-sync-") as workdir:
        _prepare_repo(workdir, token, user)
        _git(
            ["fetch", "--depth=1", "fork", f"refs/heads/{SYNC_BRANCH}"],
            workdir,
            token,
        )
        _git(["checkout", "-B", SYNC_BRANCH, "FETCH_HEAD"], workdir, token)
        _write_recipe_and_commit(workdir, recipe, version, token)
        _git(["push", "fork", f"HEAD:refs/heads/{SYNC_BRANCH}"], workdir, token)


def post_comment_once(pull_number, token, marker, body):
    comments = _github_request(
        "GET",
        f"/repos/{UPSTREAM_REPO}/issues/{pull_number}/comments?per_page=100",
        token=token,
    )
    if any(marker in comment.get("body", "") for comment in comments or []):
        return
    _github_request(
        "POST",
        f"/repos/{UPSTREAM_REPO}/issues/{pull_number}/comments",
        token=token,
        data={"body": f"{body}\n\n{marker}"},
    )


def write_summary(markdown):
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as output:
            output.write(markdown + "\n")


def print_recipe_diff(upstream_recipe, new_recipe, version):
    diff = difflib.unified_diff(
        upstream_recipe.splitlines(),
        new_recipe.splitlines(),
        fromfile=f"{RECIPE_PATH} (upstream/{BASE_BRANCH})",
        tofile=f"{RECIPE_PATH} (ftlc {version})",
        lineterm="",
    )
    print("\n".join(diff))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print planned changes without writing")
    parser.add_argument(
        "--force",
        action="store_true",
        help="ignore the stability window and closed-PR guard",
    )
    args = parser.parse_args()

    token = os.environ.get("XMAKE_REPO_TOKEN", "").strip()
    if not token and not args.dry_run:
        raise SyncError("XMAKE_REPO_TOKEN is not configured")
    force = args.force or os.environ.get("FTLC_SYNC_FORCE", "").lower() in ("1", "true", "yes")

    try:
        release = get_latest_stable_release(token)
        version = release["tag_name"]
        hashes = _release_hashes(release)
        upstream_recipe = get_recipe(UPSTREAM_REPO, BASE_BRANCH, token)
        current_version = latest_recipe_version(upstream_recipe)
        if _parse_version(version) <= current_version:
            print(
                f"xmake-repo already has ftlc {'.'.join(map(str, current_version))}; "
                f"latest stable release is {version}. Nothing to do."
            )
            return 0

        published, age = get_release_age(release)
        window = _stable_window_minutes()
        if not force and age < timedelta(minutes=window):
            remaining = timedelta(minutes=window) - age
            print(
                f"FTLC {version} was published at {published.isoformat()}; "
                f"waiting {remaining} before syncing (stability window: {window} minutes)."
            )
            return 0

        new_recipe = insert_version(upstream_recipe, version, hashes)
        open_pulls = list_pulls("open", token)
        if len(open_pulls) > 1:
            raise SyncError(
                f"found multiple open {SYNC_BRANCH} pull requests: "
                + ", ".join(f"#{pull['number']}" for pull in open_pulls)
            )

        if open_pulls:
            pull = open_pulls[0]
            pull_number = pull["number"]
            branch_recipe = get_recipe(FORK_REPO, SYNC_BRANCH, token)
            if branch_recipe == new_recipe:
                print(f"PR #{pull_number} already contains ftlc {version}. Nothing to do.")
                return 0
            safe, pending = validate_branch_recipe(branch_recipe, upstream_recipe)
            if not safe:
                message = (
                    f"Skipping ftlc {version}: `{SYNC_BRANCH}` contains recipe changes "
                    "that are not managed by this sync workflow. Resolve or close the PR first."
                )
                print(message)
                if not args.dry_run:
                    post_comment_once(pull_number, token, MANUAL_CHANGES_MARKER, message)
                return 0
            if args.dry_run:
                print_recipe_diff(upstream_recipe, new_recipe, version)
                print(f"Would update PR #{pull_number} to ftlc {version}.")
                return 0

            user = _github_request("GET", "/user", token=token)
            update_existing_branch(new_recipe, version, token, user)
            title = f"Update ftlc to {version}"
            body = build_pr_body(version, hashes)
            _github_request(
                "PATCH",
                f"/repos/{UPSTREAM_REPO}/pulls/{pull_number}",
                token=token,
                data={"title": title, "body": body},
            )
            if pending:
                pending_list = ", ".join(f"`{item}`" for item in sorted(pending))
                _github_request(
                    "POST",
                    f"/repos/{UPSTREAM_REPO}/issues/{pull_number}/comments",
                    token=token,
                    data={
                        "body": (
                            f"Updated to `{version}`; replaced unmerged version(s): "
                            f"{pending_list}."
                        )
                    },
                )
            url = pull.get("html_url", "")
            print(f"Updated PR #{pull_number} to ftlc {version}: {url}")
            write_summary(f"Updated xmake-repo PR #{pull_number} to FTLC `{version}`.")
            return 0

        if not force:
            closed_pulls = list_pulls("closed", token)
            if closed_pulls:
                latest_closed = max(
                    closed_pulls,
                    key=lambda pull: pull.get("closed_at")
                    or pull.get("updated_at")
                    or "",
                )
                if latest_closed.get("merged_at") is None:
                    print(
                        "Skipping automatic sync: the latest "
                        f"{SYNC_BRANCH} PR (#{latest_closed['number']}) was closed without merging. "
                        "Run the workflow manually with force enabled after resolving it."
                    )
                    return 0

        if args.dry_run:
            print_recipe_diff(upstream_recipe, new_recipe, version)
            print(f"Would open a new PR for ftlc {version} from {SYNC_BRANCH}.")
            return 0

        user = _github_request("GET", "/user", token=token)
        push_new_branch(new_recipe, version, token, user)
        fork_owner = FORK_REPO.split("/", 1)[0]
        pull = _github_request(
            "POST",
            f"/repos/{UPSTREAM_REPO}/pulls",
            token=token,
            data={
                "title": f"Update ftlc to {version}",
                "head": f"{fork_owner}:{SYNC_BRANCH}",
                "base": BASE_BRANCH,
                "body": build_pr_body(version, hashes),
            },
        )
        url = pull.get("html_url", "")
        print(f"Opened PR #{pull['number']} for ftlc {version}: {url}")
        write_summary(f"Opened xmake-repo PR #{pull['number']} for FTLC `{version}`.")
        return 0
    except SyncError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
