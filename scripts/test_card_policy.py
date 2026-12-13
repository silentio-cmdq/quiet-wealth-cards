#!/usr/bin/env python3
"""Tests for staging-card naming, the 24h retention rule, and dry-run scripts."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from card_policy import (
    ALLOWED_REPO,
    classify_names,
    parse_card_name,
)


NOW = datetime(2026, 12, 2, 15, 0, 0, tzinfo=timezone.utc)
SCRIPTS = Path(__file__).resolve().parent


class ParseCardNameTests(unittest.TestCase):
    def test_valid_png_and_jpg(self) -> None:
        png = parse_card_name("2026-12-01T1500Z-compound-interest.png")
        self.assertIsNotNone(png)
        assert png is not None
        self.assertEqual(png.post_time, datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc))
        jpg = parse_card_name("2026-12-01T0000Z-test.jpg")
        self.assertIsNotNone(jpg)

    def test_rejects_old_date_only_convention(self) -> None:
        self.assertIsNone(parse_card_name("2026-11-30-test-card.png"))

    def test_rejects_bad_slugs_and_extensions(self) -> None:
        self.assertIsNone(parse_card_name("2026-12-01T1500Z-Compound-Interest.png"))
        self.assertIsNone(parse_card_name("2026-12-01T1500Z-compound_interest.png"))
        self.assertIsNone(parse_card_name("2026-12-01T1500Z-.png"))
        self.assertIsNone(parse_card_name("2026-12-01T1500Z-compound-interest.PNG"))
        self.assertIsNone(parse_card_name("2026-12-01T1500Z-compound-interest.jpeg"))
        self.assertIsNone(parse_card_name("2026-12-01T1500Z-compound-interest.png.jpg"))

    def test_rejects_invalid_calendar_or_clock(self) -> None:
        self.assertIsNone(parse_card_name("2026-02-30T1500Z-test.png"))
        self.assertIsNone(parse_card_name("2026-13-01T1500Z-test.png"))
        self.assertIsNone(parse_card_name("2026-12-01T2460Z-test.png"))
        self.assertIsNone(parse_card_name("2026-12-01T1560Z-test.png"))

    def test_rejects_paths_and_hidden_files(self) -> None:
        self.assertIsNone(parse_card_name("cards/2026-12-01T1500Z-test.png"))
        self.assertIsNone(parse_card_name("../2026-12-01T1500Z-test.png"))
        self.assertIsNone(parse_card_name(".2026-12-01T1500Z-test.png"))


class RetentionTests(unittest.TestCase):
    def test_keeps_until_exactly_24h_then_expires(self) -> None:
        name = "2026-12-01T1500Z-compound-interest.png"
        before = classify_names([name], datetime(2026, 12, 2, 14, 59, 59, tzinfo=timezone.utc))
        self.assertEqual([c.name for c in before.pending], [name])
        self.assertEqual(before.expired, [])
        at = classify_names([name], datetime(2026, 12, 2, 15, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(at.pending, [])
        self.assertEqual([c.name for c in at.expired], [name])

    def test_unmatched_never_expired(self) -> None:
        names = ["2026-11-30-test-card.png", "README.txt", "2026-02-30T1500Z-bad.png"]
        result = classify_names(names, NOW)
        self.assertEqual(result.pending, [])
        self.assertEqual(result.expired, [])
        self.assertEqual(result.unmatched, sorted(names))

    def test_far_future_test_card_stays_pending(self) -> None:
        name = "2099-12-31T0000Z-test-card.png"
        result = classify_names([name], NOW)
        self.assertEqual([c.name for c in result.pending], [name])
        self.assertEqual(result.expired, [])


class ScriptDryRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="qwc-test-"))
        self.addCleanup(self._cleanup)
        (self.tmp / "cards").mkdir()
        (self.tmp / "scripts").mkdir()
        (self.tmp / ".github" / "workflows").mkdir(parents=True)
        (self.tmp / "README.md").write_text("# test\n", encoding="utf-8")
        (self.tmp / ".github" / "workflows" / "cleanup-cards.yml").write_text(
            "name: cleanup\n", encoding="utf-8"
        )
        # Copy the real scripts so imports work.
        for name in ("card_policy.py", "cleanup_cards.py", "squash_history.py"):
            (self.tmp / "scripts" / name).write_text(
                (SCRIPTS / name).read_text(encoding="utf-8"),
                encoding="utf-8",
            )
        # Fixture cards: one pending, one expired at NOW, one unmatched.
        (self.tmp / "cards" / "2099-12-31T0000Z-test-card.png").write_bytes(b"pending")
        (self.tmp / "cards" / "2026-12-01T1500Z-old-post.png").write_bytes(b"expired")
        (self.tmp / "cards" / "not-a-card.png").write_bytes(b"unmatched")
        subprocess.run(["git", "init", "-b", "main"], cwd=self.tmp, check=True, capture_output=True)
        subprocess.run(
            ["git", "remote", "add", "origin", f"https://github.com/{ALLOWED_REPO}.git"],
            cwd=self.tmp,
            check=True,
            capture_output=True,
        )

    def _cleanup(self) -> None:
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, script: str, *args: str) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["GITHUB_REPOSITORY"] = ALLOWED_REPO
        env.pop("GITHUB_ACTIONS", None)
        return subprocess.run(
            [sys.executable, str(self.tmp / "scripts" / script), *args],
            cwd=self.tmp,
            text=True,
            capture_output=True,
            env=env,
        )

    def test_cleanup_dry_run_reports_and_does_not_delete(self) -> None:
        result = self._run(
            "cleanup_cards.py",
            "--dry-run",
            "--now",
            "2026-12-02T1500Z",
            "--repo-root",
            str(self.tmp),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("delete 2026-12-01T1500Z-old-post.png", result.stdout)
        self.assertIn("keep  2099-12-31T0000Z-test-card.png", result.stdout)
        self.assertIn("not-a-card.png", result.stdout)
        self.assertIn("Dry run", result.stdout)
        self.assertTrue((self.tmp / "cards" / "2026-12-01T1500Z-old-post.png").exists())
        self.assertTrue((self.tmp / "cards" / "not-a-card.png").exists())

    def test_squash_dry_run_keeps_pending_and_unmatched(self) -> None:
        result = self._run(
            "squash_history.py",
            "--dry-run",
            "--now",
            "2026-12-02T1500Z",
            "--repo-root",
            str(self.tmp),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2099-12-31T0000Z-test-card.png", result.stdout)
        self.assertIn("not-a-card.png", result.stdout)
        self.assertIn("Would drop expired cards (1):", result.stdout)
        self.assertIn("2026-12-01T1500Z-old-post.png", result.stdout)
        self.assertIn("Dry run", result.stdout)

    def test_squash_apply_refused_outside_actions(self) -> None:
        result = self._run(
            "squash_history.py",
            "--apply",
            "--now",
            "2026-12-02T1500Z",
            "--repo-root",
            str(self.tmp),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refusing --apply outside GitHub Actions", result.stderr)

    def test_refuses_other_repository(self) -> None:
        env = os.environ.copy()
        env["GITHUB_REPOSITORY"] = "silentio-cmdq/some-other-repo"
        env.pop("GITHUB_ACTIONS", None)
        result = subprocess.run(
            [
                sys.executable,
                str(self.tmp / "scripts" / "cleanup_cards.py"),
                "--dry-run",
                "--repo-root",
                str(self.tmp),
            ],
            cwd=self.tmp,
            text=True,
            capture_output=True,
            env=env,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refusing to run", result.stderr)
        self.assertIn("some-other-repo", result.stderr)


if __name__ == "__main__":
    unittest.main()
