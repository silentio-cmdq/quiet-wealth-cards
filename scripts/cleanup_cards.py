#!/usr/bin/env python3
"""Delete staging cards only after scheduled post time + 24 hours.

Unmatched filenames are left in place and reported. Never deletes earlier
than the retention window. Use --dry-run to print actions without changing
anything (the default). Pass --apply only when a real deletion is intended.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from card_policy import (
    ALLOWED_REPO,
    CARDS_DIRNAME,
    RETENTION,
    assert_allowed_repo,
    classify_cards_dir,
    repo_root_from_script,
    utcnow,
)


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


def run_git(repo_root: Path, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        check=check,
        text=True,
        capture_output=True,
    )


def report(classification, now: datetime) -> None:
    print(f"Repository: {ALLOWED_REPO}")
    print(f"Now (UTC): {now.strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print(f"Retention: {int(RETENTION.total_seconds() // 3600)} hours after post time")
    print(f"Pending: {len(classification.pending)}")
    for card in classification.pending:
        print(
            f"  keep  {card.name}  (post {card.post_time.strftime('%Y-%m-%dT%H:%MZ')}, "
            f"eligible {card.expires_at.strftime('%Y-%m-%dT%H:%MZ')})"
        )
    print(f"Expired: {len(classification.expired)}")
    for card in classification.expired:
        print(
            f"  delete {card.name}  (post {card.post_time.strftime('%Y-%m-%dT%H:%MZ')}, "
            f"eligible {card.expires_at.strftime('%Y-%m-%dT%H:%MZ')})"
        )
    print(f"Unmatched (left in place): {len(classification.unmatched)}")
    for name in classification.unmatched:
        message = (
            f"{name} does not match cards/YYYY-MM-DDTHHMMZ-slug.png|jpg "
            "and was left in place"
        )
        print(f"  warn  {message}")
        print(f"::warning title=Unmatched card filename::{message}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be deleted without changing the repo (default).",
    )
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Delete expired cards, commit, and push.",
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
    cards_dir = repo_root / CARDS_DIRNAME
    classification = classify_cards_dir(cards_dir, now)
    report(classification, now)

    if dry_run:
        print("Dry run: no files were deleted, and nothing was committed.")
        return 0

    if not classification.expired:
        print("Nothing to delete.")
        return 0

    deleted = []
    for card in classification.expired:
        path = cards_dir / card.name
        # Only delete a regular file in cards/ whose name already passed the
        # pattern and retention checks. Never follow a path with slashes.
        if not path.is_file() or path.is_symlink() or path.resolve().parent != cards_dir.resolve():
            raise SystemExit(f"Refusing to delete unexpected path: {card.name}")
        run_git(repo_root, ["rm", "--", f"{CARDS_DIRNAME}/{card.name}"])
        deleted.append(card.name)

    if os.environ.get("GITHUB_ACTIONS") == "true":
        run_git(repo_root, ["config", "user.name", "github-actions[bot]"])
        run_git(
            repo_root,
            ["config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"],
        )

    message = "Remove staging cards past post time + 24h."
    run_git(repo_root, ["commit", "-m", message])
    pull = run_git(
        repo_root,
        ["pull", "--rebase", "--autostash", "origin", "main"],
        check=False,
    )
    if pull.returncode != 0:
        sys.stderr.write(pull.stderr)
        raise SystemExit("git pull --rebase failed; not pushing.")
    push = run_git(repo_root, ["push", "origin", "main"], check=False)
    if push.returncode != 0:
        sys.stderr.write(push.stderr)
        raise SystemExit("git push failed.")
    print(f"Deleted {len(deleted)} expired card(s): {', '.join(deleted)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
