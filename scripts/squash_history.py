#!/usr/bin/env python3
"""Force-push a fresh orphan main that keeps only still-needed staging files.

The new tree contains README.md, .github/, scripts/, still-pending cards,
and unmatched or unexpected files (those are reported and never dropped).
Expired cards (now >= post time + 24h) are omitted from the new tree.

Default is --dry-run. --apply is allowed only inside GitHub Actions for
silentio-cmdq/quiet-wealth-cards. Workflow files are copied verbatim; the
apply step aborts if .github/workflows contents would change, because
GITHUB_TOKEN cannot update workflow files.
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from card_policy import (
    ALLOWED_REPO,
    CARDS_DIRNAME,
    KEEP_ALWAYS,
    assert_allowed_repo,
    classify_cards_dir,
    repo_root_from_script,
    utcnow,
)

# Destinations the orphan commit may push to. Hard-coded; never taken from input.
ALLOWED_PUSH_URL = f"https://github.com/{ALLOWED_REPO}.git"
WORKFLOWS_SUBDIR = Path(".github") / "workflows"


def parse_now(value: str | None) -> datetime:
    if not value:
        return utcnow()
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    now = datetime.fromisoformat(text)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def run_git(
    repo_root: Path,
    args: list[str],
    *,
    check: bool = True,
    env: dict | None = None,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        check=check,
        text=True,
        capture_output=True,
        env=env,
    )


def iter_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            files.append(Path(dirpath) / name)
    return files


def list_unexpected_top_level(repo_root: Path) -> list[str]:
    names = []
    for path in repo_root.iterdir():
        if path.name in {".git", *KEEP_ALWAYS, CARDS_DIRNAME}:
            continue
        if path.name.startswith("."):
            # Hidden files other than .github are unexpected; keep and report.
            names.append(path.name)
            continue
        names.append(path.name)
    return sorted(names)


def workflow_snapshot(repo_root: Path) -> dict[str, str]:
    """Map repo-relative workflow paths to their file contents (bytes hash)."""
    import hashlib

    workflows = repo_root / WORKFLOWS_SUBDIR
    snapshot: dict[str, str] = {}
    if not workflows.is_dir():
        return snapshot
    for path in sorted(workflows.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo_root).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        snapshot[rel] = digest
    return snapshot


def copy_keep_tree(
    repo_root: Path,
    dest: Path,
    *,
    keep_cards: list[str],
    unexpected: list[str],
) -> None:
    for name in KEEP_ALWAYS:
        src = repo_root / name
        target = dest / name
        if src.is_dir():
            shutil.copytree(src, target, symlinks=False)
        elif src.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
    cards_src = repo_root / CARDS_DIRNAME
    cards_dest = dest / CARDS_DIRNAME
    cards_dest.mkdir(parents=True, exist_ok=True)
    for name in keep_cards:
        src = cards_src / name
        if not src.is_file() or src.is_symlink():
            raise SystemExit(f"Refusing to copy unexpected card path: {name}")
        shutil.copy2(src, cards_dest / name)
    for name in unexpected:
        src = repo_root / name
        target = dest / name
        if src.is_symlink():
            raise SystemExit(f"Refusing to copy symlink: {name}")
        if src.is_dir():
            shutil.copytree(src, target, symlinks=False)
        elif src.is_file():
            shutil.copy2(src, target)


def chmod_tree_writable(path: Path) -> None:
    for file in iter_files(path):
        mode = file.stat().st_mode
        os.chmod(file, mode | stat.S_IWRITE)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the new tree without force-pushing (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Force-push a fresh orphan main. Actions only.",
    )
    parser.add_argument(
        "--now",
        help="Override current time (ISO-8601, UTC). For tests only.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Repository root (defaults to the parent of scripts/).",
    )
    args = parser.parse_args()
    dry_run = not args.apply
    repo_root = (args.repo_root or repo_root_from_script()).resolve()
    assert_allowed_repo(repo_root)
    now = parse_now(args.now)
    classification = classify_cards_dir(repo_root / CARDS_DIRNAME, now)
    unexpected = list_unexpected_top_level(repo_root)
    keep_cards = [card.name for card in classification.pending] + list(
        classification.unmatched
    )
    dropped_cards = [card.name for card in classification.expired]

    print(f"Repository: {ALLOWED_REPO}")
    print(f"Now (UTC): {now.strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print("Would keep always:")
    for name in KEEP_ALWAYS:
        print(f"  {name}")
    print(f"Would keep cards ({len(keep_cards)}):")
    for name in keep_cards:
        print(f"  {name}")
    print(f"Would drop expired cards ({len(dropped_cards)}):")
    for name in dropped_cards:
        print(f"  {name}")
    print(f"Unmatched cards (kept, not deleted): {len(classification.unmatched)}")
    for name in classification.unmatched:
        message = (
            f"{name} does not match cards/YYYY-MM-DDTHHMMZ-slug.png|jpg "
            "and was left in place"
        )
        print(f"  warn  {message}")
        print(f"::warning title=Unmatched card filename::{message}")
    print(f"Unexpected top-level paths (kept, not deleted): {len(unexpected)}")
    for name in unexpected:
        message = f"{name} is not a known path and was left in place"
        print(f"  warn  {message}")
        print(f"::warning title=Unexpected repository path::{message}")

    if dry_run:
        print("Dry run: no orphan commit was created, and nothing was pushed.")
        return 0

    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit(
            "Refusing --apply outside GitHub Actions. Use --dry-run."
        )

    source_workflows = workflow_snapshot(repo_root)
    if not source_workflows:
        raise SystemExit("Refusing to squash: no workflow files found to keep.")

    work = Path(tempfile.mkdtemp(prefix="quiet-wealth-squash-"))
    try:
        copy_keep_tree(
            repo_root,
            work,
            keep_cards=keep_cards,
            unexpected=unexpected,
        )
        dest_workflows = workflow_snapshot(work)
        if dest_workflows != source_workflows:
            raise SystemExit(
                "Refusing to squash: .github/workflows contents would change, "
                "and GITHUB_TOKEN cannot update workflow files."
            )

        run_git(work, ["init", "-b", "main"])
        run_git(work, ["config", "user.name", "github-actions[bot]"])
        run_git(
            work,
            [
                "config",
                "user.email",
                "41898282+github-actions[bot]@users.noreply.github.com",
            ],
        )
        run_git(work, ["add", "-A"])
        run_git(
            work,
            [
                "commit",
                "-m",
                "Squash history; keep only pending staging cards and tooling.",
            ],
        )
        run_git(work, ["remote", "add", "origin", ALLOWED_PUSH_URL])

        # Reuse the Actions checkout credential without printing it.
        header_result = run_git(
            repo_root,
            ["config", "--get", "http.https://github.com/.extraheader"],
            check=False,
        )
        header = header_result.stdout.strip()
        if not header:
            raise SystemExit(
                "Refusing to squash: no git HTTP credentials available."
            )
        run_git(
            work,
            ["config", "http.https://github.com/.extraheader", header],
        )
        push = run_git(work, ["push", "--force", "origin", "main"], check=False)
        if push.returncode != 0:
            # Do not print credential material that might appear in verbose git output.
            err = push.stderr
            if header and header in err:
                err = err.replace(header, "[redacted]")
            sys.stderr.write(err)
            raise SystemExit(
                "git push --force failed. If the refusal mentions workflow "
                "files, GITHUB_TOKEN lacks the workflows permission; a PAT "
                "or GitHub App token with the workflow scope would be needed."
            )
        print("Force-pushed a fresh orphan main.")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
