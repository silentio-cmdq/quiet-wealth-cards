#!/usr/bin/env python3
"""Shared naming and retention rules for Quiet Wealth staging cards.

Filenames must be:

    cards/YYYY-MM-DDTHHMMZ-slug.png
    cards/YYYY-MM-DDTHHMMZ-slug.jpg

where the timestamp is the scheduled post time in UTC and slug is
lowercase letters, digits, and hyphens. A card may be deleted only when
now >= post time + 24 hours. Names that do not match this pattern are
never deleted.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

ALLOWED_REPO = "silentio-cmdq/quiet-wealth-cards"
ALLOWED_REMOTES = (
    f"https://github.com/{ALLOWED_REPO}.git",
    f"https://github.com/{ALLOWED_REPO}",
    f"git@github.com:{ALLOWED_REPO}.git",
    f"git@github.com:{ALLOWED_REPO}",
)
CARDS_DIRNAME = "cards"
RETENTION = timedelta(hours=24)
# Keep workflow tooling and docs across history squashes.
KEEP_ALWAYS = (".github", "scripts", "README.md", ".gitignore")

CARD_NAME_RE = re.compile(
    r"^(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})"
    r"T(?P<hour>\d{2})(?P<minute>\d{2})Z-"
    r"(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*)"
    r"\.(?P<ext>png|jpg)$"
)


@dataclass(frozen=True)
class CardFile:
    name: str
    post_time: datetime

    @property
    def expires_at(self) -> datetime:
        return self.post_time + RETENTION

    def is_expired(self, now: datetime) -> bool:
        return now >= self.expires_at


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_card_name(name: str) -> CardFile | None:
    """Return a CardFile if name is a valid staging card filename."""
    if not name or "/" in name or name in {".", ".."}:
        return None
    match = CARD_NAME_RE.fullmatch(name)
    if not match:
        return None
    try:
        post_time = datetime(
            int(match["year"]),
            int(match["month"]),
            int(match["day"]),
            int(match["hour"]),
            int(match["minute"]),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None
    return CardFile(name=name, post_time=post_time)


@dataclass
class Classification:
    pending: list[CardFile]
    expired: list[CardFile]
    unmatched: list[str]


def classify_names(names: list[str], now: datetime) -> Classification:
    pending: list[CardFile] = []
    expired: list[CardFile] = []
    unmatched: list[str] = []
    for name in sorted(names):
        card = parse_card_name(name)
        if card is None:
            unmatched.append(name)
            continue
        if card.is_expired(now):
            expired.append(card)
        else:
            pending.append(card)
    return Classification(pending=pending, expired=expired, unmatched=unmatched)


def list_card_names(cards_dir: Path) -> list[str]:
    if not cards_dir.is_dir():
        return []
    return sorted(
        path.name
        for path in cards_dir.iterdir()
        if path.is_file() and not path.name.startswith(".")
    )


def classify_cards_dir(cards_dir: Path, now: datetime) -> Classification:
    return classify_names(list_card_names(cards_dir), now)


def normalize_remote(url: str) -> str:
    return url.strip().removesuffix(".git")


def remote_is_allowed(url: str) -> bool:
    cleaned = url.strip()
    if cleaned in ALLOWED_REMOTES:
        return True
    # Tolerate an origin URL that includes credentials, without storing them.
    if cleaned.endswith(f"github.com/{ALLOWED_REPO}.git") or cleaned.endswith(
        f"github.com/{ALLOWED_REPO}"
    ):
        return True
    if cleaned.endswith(f"github.com:{ALLOWED_REPO}.git") or cleaned.endswith(
        f"github.com:{ALLOWED_REPO}"
    ):
        return True
    return False


def git_origin_url(repo_root: Path) -> str | None:
    result = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def assert_allowed_repo(repo_root: Path) -> None:
    """Refuse to run unless this is the dedicated staging repository."""
    github_repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if github_repository and github_repository != ALLOWED_REPO:
        raise SystemExit(
            f"Refusing to run in {github_repository}; "
            f"this tool only runs in {ALLOWED_REPO}."
        )
    origin = git_origin_url(repo_root)
    if origin and not remote_is_allowed(origin):
        raise SystemExit(
            f"Refusing to run; origin is not {ALLOWED_REPO}."
        )
    if not github_repository and not origin:
        raise SystemExit(
            f"Refusing to run; cannot confirm this is {ALLOWED_REPO}."
        )
    if github_repository == ALLOWED_REPO:
        return
    if origin and remote_is_allowed(origin):
        return
    raise SystemExit(
        f"Refusing to run; cannot confirm this is {ALLOWED_REPO}."
    )


def repo_root_from_script() -> Path:
    return Path(__file__).resolve().parent.parent
