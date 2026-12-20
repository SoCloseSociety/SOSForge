#!/usr/bin/env python3
"""Fail the build when a vendored `alert-rules.json` has gone stale.

`backend/app/alert_rules.py` is the source of truth for the one alerting rule
table: the server, the desktop agent, the web and the Android app each answer
"does this concern you", and audited on 2026-12-20 they disagreed on
twenty-seven rules. The table is exported to `backend/app/data/alert-rules.json`
and VENDORED into the clients, because an alarm that waits for a network fetch
is an alarm that does not fire on a dead link -- which is exactly when it is
needed.

Vendoring is the right call and it has one failure mode: a copy that quietly
stops matching. Then the surfaces diverge again, silently, and the only sign
is a phone that stays quiet. This turns that into a red build.

It does NOT carry a list of client paths. It WALKS the repo for every file
named `alert-rules.json`, `alert_rules.json` or `alertRules.json` (skipping
`node_modules`, `.venv`, `build`, `dist` and the like) and asserts each one
byte-for-byte against what `alert_rules.table_json()` produces right now. A
lane that vendors a new copy anywhere is covered the moment it commits the
file, without touching this script. `alert-rules-matrix.json` is a different
artefact (a test matrix, not the table) and matches none of the three names,
so it is left alone.

The camelCase spelling is in that list because the web client vendors its copy
as `frontend/src/data/alertRules.json`, and for a while this script could not
see it: `make alert-rules` said it regenerated the table "everywhere" and
silently skipped the one copy the browser actually loads, so the next
`make alert-rules` left the web stale and only the frontend's own contract test
("the vendored table IS the generated table") caught it, one suite later.
Adding a fourth spelling is cheaper than that detour -- extend this set rather
than renaming a client's file to suit the script.

Usage:
    python3 tools/check_alert_rules.py            # check, exit 1 if stale
    python3 tools/check_alert_rules.py --list     # just list the copies found
    python3 tools/check_alert_rules.py --write    # regenerate every copy

`make alert-rules` runs `--write`; CI runs the bare check.
"""

from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
CANONICAL = BACKEND / "app" / "data" / "alert-rules.json"

VENDORED_NAMES = {"alert-rules.json", "alert_rules.json", "alertRules.json"}
SKIP_DIRS = {
    "node_modules",
    ".venv",
    ".git",
    "__pycache__",
    "build",
    "dist",
    ".gradle",
    ".idea",
    "downloads",
}


def expected_json() -> str:
    """The exact bytes the table should have, from the module of record."""
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    try:
        from app.alert_rules import table_json  # noqa: PLC0415 -- needs sys.path first
    except ImportError as exc:
        print(
            "check_alert_rules: cannot import backend/app/alert_rules.py "
            f"({exc}). Run `make install` first, or run this with the backend venv.",
            file=sys.stderr,
        )
        raise SystemExit(2) from exc
    return table_json()


def copies() -> list[Path]:
    found: list[Path] = []
    for path in REPO_ROOT.rglob("*.json"):
        if path.name not in VENDORED_NAMES:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(REPO_ROOT).parts):
            continue
        found.append(path)
    return sorted(found)


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="list the copies found and stop")
    parser.add_argument("--write", action="store_true", help="regenerate every copy")
    args = parser.parse_args()

    found = copies()
    if args.list:
        for path in found:
            print(rel(path))
        return 0

    expected = expected_json()

    if args.write:
        # The canonical path is written even when it does not exist yet.
        targets = sorted({CANONICAL, *found})
        for path in targets:
            path.parent.mkdir(parents=True, exist_ok=True)
            previous = path.read_text(encoding="utf-8") if path.is_file() else None
            path.write_text(expected, encoding="utf-8")
            verb = "unchanged" if previous == expected else "written "
            print(f"{verb}  {rel(path)}")
        return 0

    if CANONICAL not in found:
        print(
            f"check_alert_rules: the canonical export {rel(CANONICAL)} is missing. "
            "Run `make alert-rules`.",
            file=sys.stderr,
        )
        return 1

    stale: list[Path] = []
    for path in found:
        if path.read_text(encoding="utf-8") != expected:
            stale.append(path)

    if stale:
        print(f"check_alert_rules: {len(stale)} vendored copy/copies are STALE:")
        for path in stale:
            print(f"  - {rel(path)}")
            diff = difflib.unified_diff(
                path.read_text(encoding="utf-8").splitlines(keepends=True),
                expected.splitlines(keepends=True),
                fromfile=f"{rel(path)} (committed)",
                tofile="backend/app/alert_rules.py (generated)",
                n=1,
            )
            for line in list(diff)[:40]:
                print(f"    {line.rstrip()}")
        print(
            "\nRegenerate with `make alert-rules` and commit the result. "
            "If the table really changed, bump VERSION in backend/app/alert_rules.py."
        )
        return 1

    print(f"check_alert_rules: {len(found)} copy/copies, all current.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
