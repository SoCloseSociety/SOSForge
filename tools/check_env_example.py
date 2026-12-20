#!/usr/bin/env python3
"""Fail the build when a setting the code reads is absent from `.env.example`.

Why this exists. `.env.example` is the only place an operator learns that a
lever exists. On 2026-12-20 it documented 13 `SOS_ENABLE_*` flags while the
code read 34, so 20 of the 33 live sources could not be switched off without a
code change and a rebuild -- discovered while PHIVOLCS had been failing 1094
polls out of 1110 for 37 h. Documentation that drifts silently is the problem;
a build that fails is the fix.

How it works. It does NOT carry a list of settings: it WALKS the tree at
runtime, parses every Python file under `backend/app/` with `ast`, finds every
`pydantic_settings.BaseSettings` subclass that declares an `env_prefix`, and
derives the environment variable of each annotated field. That is why it keeps
working when a lane adds a settings block (`stats_token`, the `place_*` block)
or a whole new settings class: nothing here needs editing.

Direction matters, and it is deliberate:

  * a setting read by the code and MISSING from `.env.example` is an ERROR
    (exit 1). That is the doc rot this exists to stop.
  * a key documented in `.env.example` that the code does NOT read is a
    WARNING only (exit 0). Documenting a setting that is about to land on a
    branch is useful, and failing on it would make the file impossible to keep
    ahead of a merge.

Usage:
    python3 tools/check_env_example.py            # check, exit 1 if incomplete
    python3 tools/check_env_example.py --list     # print every setting found
    python3 tools/check_env_example.py --missing  # print only what is missing
    python3 tools/check_env_example.py --app-dir DIR --env-example FILE
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APP_DIR = REPO_ROOT / "backend" / "app"
DEFAULT_ENV_EXAMPLE = REPO_ROOT / ".env.example"

# `SOS_HOST=0.0.0.0`, and also a commented default `# SOS_WINDY_API_KEY=`.
# A commented key counts as documented: several settings are deliberately
# shown commented out because their default is the right answer.
ENV_KEY_RE = re.compile(r"^\s*#?\s*([A-Z][A-Z0-9_]*)\s*=")


class Setting:
    """One environment variable a settings class reads."""

    def __init__(self, env_name: str, field: str, cls: str, source: Path, lineno: int):
        self.env_name = env_name
        self.field = field
        self.cls = cls
        self.source = source
        self.lineno = lineno

    def where(self) -> str:
        try:
            rel: Path | str = self.source.relative_to(REPO_ROOT)
        except ValueError:
            rel = self.source
        return f"{rel}:{self.lineno}"


def _is_settings_base(node: ast.ClassDef) -> bool:
    """True when the class inherits from BaseSettings, however it is imported."""
    for base in node.bases:
        name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", None)
        if name == "BaseSettings":
            return True
    return False


def _env_prefix(node: ast.ClassDef) -> str | None:
    """The `env_prefix=` of the class's `model_config = SettingsConfigDict(...)`.

    Returns None when the class declares no model_config at all, so a settings
    class that reads unprefixed variables is still picked up (prefix "").
    """
    for stmt in node.body:
        if not isinstance(stmt, ast.Assign):
            continue
        targets = [t.id for t in stmt.targets if isinstance(t, ast.Name)]
        if "model_config" not in targets:
            continue
        if not isinstance(stmt.value, ast.Call):
            continue
        for kw in stmt.value.keywords:
            if kw.arg == "env_prefix" and isinstance(kw.value, ast.Constant):
                value = kw.value.value
                return value if isinstance(value, str) else None
        return ""
    return None


def settings_from_file(path: Path) -> list[Setting]:
    """Every environment variable the settings classes in `path` read."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError) as exc:  # a half-written file must not pass silently
        print(f"check_env_example: cannot parse {path}: {exc}", file=sys.stderr)
        raise

    found: list[Setting] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef) or not _is_settings_base(node):
            continue
        prefix = _env_prefix(node)
        if prefix is None:
            prefix = ""
        for stmt in node.body:
            # Only annotated assignments are pydantic fields. `model_config`
            # is a plain assignment and `cors_list` is a @property, so both
            # fall out here without a special case.
            if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
                continue
            field = stmt.target.id
            if field.startswith("_") or field == "model_config":
                continue
            found.append(
                Setting(
                    env_name=f"{prefix}{field}".upper(),
                    field=field,
                    cls=node.name,
                    source=path,
                    lineno=stmt.lineno,
                )
            )
    return found


def discover(app_dir: Path) -> list[Setting]:
    """Walk the app tree. No hardcoded file list, on purpose."""
    found: list[Setting] = []
    for path in sorted(app_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        found.extend(settings_from_file(path))
    return found


def documented(env_example: Path) -> set[str]:
    keys: set[str] = set()
    for line in env_example.read_text(encoding="utf-8").splitlines():
        match = ENV_KEY_RE.match(line)
        if match:
            keys.add(match.group(1))
    return keys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--app-dir", type=Path, default=DEFAULT_APP_DIR)
    parser.add_argument("--env-example", type=Path, default=DEFAULT_ENV_EXAMPLE)
    parser.add_argument("--list", action="store_true", help="print every setting found")
    parser.add_argument("--missing", action="store_true", help="print only the missing names")
    args = parser.parse_args()

    if not args.app_dir.is_dir():
        print(f"check_env_example: no such directory: {args.app_dir}", file=sys.stderr)
        return 2
    if not args.env_example.is_file():
        print(f"check_env_example: no such file: {args.env_example}", file=sys.stderr)
        return 2

    found = discover(args.app_dir)
    if not found:
        # An empty result would make this check pass for the wrong reason.
        print(
            f"check_env_example: found NO settings class under {args.app_dir}. "
            "That is almost certainly a bug in this checker, not an empty config.",
            file=sys.stderr,
        )
        return 2

    by_name: dict[str, Setting] = {}
    for setting in found:
        by_name.setdefault(setting.env_name, setting)

    if args.list:
        for name in sorted(by_name):
            setting = by_name[name]
            print(f"{name}\t{setting.cls}\t{setting.where()}")
        return 0

    have = documented(args.env_example)
    missing = sorted(name for name in by_name if name not in have)
    known = set(by_name)
    extra = sorted(name for name in have if name.startswith("SOS_") and name not in known)

    if args.missing:
        for name in missing:
            print(name)
        return 1 if missing else 0

    try:
        rel_env: Path | str = args.env_example.relative_to(REPO_ROOT)
    except ValueError:
        rel_env = args.env_example

    if extra:
        # Not an error: a lane may document a setting that lands with its
        # merge. Printed so it cannot rot unnoticed either.
        print(f"check_env_example: {len(extra)} key(s) documented but not read by the code:")
        for name in extra:
            print(f"  ~ {name}")

    if missing:
        print(
            f"check_env_example: {len(missing)} setting(s) read by the code "
            f"are NOT documented in {rel_env}:"
        )
        for name in missing:
            setting = by_name[name]
            print(f"  - {name}  ({setting.cls}.{setting.field}, {setting.where()})")
        print(
            "\nAdd them to .env.example (see its header for how to regenerate), "
            "then re-run `make check-env`."
        )
        return 1

    print(f"check_env_example: {len(by_name)} settings, all documented in {rel_env}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
