# Quiet Wealth cards

Public **staging** host for finished Quiet Wealth post images (PNG or JPG) so tools like Buffer can use a stable public URL. Images are not kept here long-term.

This repository must not contain secrets, personal data, or anything personal.

## File convention

Every card filename encodes the scheduled post time in UTC:

```
cards/YYYY-MM-DDTHHMMZ-slug.png
cards/YYYY-MM-DDTHHMMZ-slug.jpg
```

- `YYYY-MM-DDTHHMMZ` is the post time in UTC (`HHMM` is hours and minutes, 24-hour clock, with a literal `Z`).
- `slug` is lowercase letters, digits, and hyphens (no underscores or uppercase).
- Use `.png` or `.jpg` only (not `.jpeg` or `.PNG`).

Example: a post scheduled for 1 December 2026 at 15:00 UTC:

```
cards/2026-12-01T1500Z-compound-interest.png
```

A test image is kept at a far-future name so automatic cleanup will not delete it:

```
cards/2099-12-31T0000Z-test-card.png
```

Filenames that do not match this pattern are left in place and reported; they are never deleted.

## Raw URL pattern

```
https://raw.githubusercontent.com/silentio-cmdq/quiet-wealth-cards/main/cards/YYYY-MM-DDTHHMMZ-slug.png
```

Example:

```
https://raw.githubusercontent.com/silentio-cmdq/quiet-wealth-cards/main/cards/2026-12-01T1500Z-compound-interest.png
```

`raw.githubusercontent.com` can cache updates for about five minutes. Buffer should fetch the image at publish time, so do not delete a card until at least 24 hours after its scheduled post time.

## Cleanup

Two scheduled GitHub Actions run only in `silentio-cmdq/quiet-wealth-cards`. Each job hard-checks that repository name and will not touch any other repo.

1. **Hourly cleanup** (`.github/workflows/cleanup-cards.yml`) deletes a card only when `now >= post time + 24 hours`. It never deletes earlier. Unmatched filenames are reported and left in place.
2. **Weekly history squash** (`.github/workflows/squash-history.yml`, Sundays at 06:00 UTC) force-pushes a fresh orphan `main` that contains `README.md`, `.github/`, `scripts/`, `.gitignore`, still-pending cards, and any unmatched or unexpected files (those are reported, not dropped). Expired cards are omitted from the new tree so they also leave git history.

Both workflows accept `workflow_dispatch` with a `dry_run` input that **defaults to true**, so a manual run only prints what would happen unless you explicitly set `dry_run` to false. Scheduled runs apply the changes.

The weekly squash copies `.github/workflows/` verbatim. `GITHUB_TOKEN` cannot be granted a `workflows` permission, and GitHub rejects a push that creates or changes workflow files. The squash aborts if those files would change. A PAT or GitHub App token with the `workflow` scope would be required only if a squash ever needed to modify workflows; no such token is stored in this repository. `main` is not branch-protected, which the force-push requires; do not add protection that blocks GitHub Actions from force-pushing `main`.

Repo Action settings leave the default `GITHUB_TOKEN` at read access. Each workflow requests `contents: write` only for this job.

## Adding a card

Commit a file at `cards/YYYY-MM-DDTHHMMZ-slug.png` (or `.jpg`) on `main`.

The `user-GitHub-xai` connector tool `create_or_update_file` takes **plain text** `content` and base64-encodes it itself (`Do not base64-encode it`). That is not a binary-safe way to add a PNG or JPG: passing raw image bytes is not valid in the string argument, and passing base64 would store the base64 text instead of the image. `push_files` has the same string `content` field.

Add cards with a normal git commit and push (for example `gh` on the box), or with the Contents API, which expects base64 of the file bytes:

```bash
# Example only: replace the path and message. Do not print tokens.
gh api --method PUT   /repos/silentio-cmdq/quiet-wealth-cards/contents/cards/YYYY-MM-DDTHHMMZ-slug.png   -f message='Add YYYY-MM-DDTHHMMZ-slug card.'   -f branch=main   -f content="$(base64 -w0 /path/to/card.png)"
```

If the path already exists, pass the current blob SHA as well.
