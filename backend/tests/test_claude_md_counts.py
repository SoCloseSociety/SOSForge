"""The numbers in CLAUDE.md are checked against the code that defines them.

CLAUDE.md's own first paragraph says the source count "is authoritative in
exactly one place -- the code", and that it "now has a checker behind it
instead of a human's memory". For a day that was not true: `make check-env`
checks that every setting is DOCUMENTED, which is a different thing, and
nothing compared the prose count with the registry. In that day the line
drifted again -- `felt` became a supervised source with its own health row, so
34 ran while the file said 33.

This is that checker. It is deliberately blunt: it reads the number WORDS out
of the file and compares them with `LABELS` and `build_sources()`. A count is
cheap to write and expensive to be wrong about, because it is the first thing
anyone reads about this product.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.main import build_sources
from app.sources.base import LABELS
from app.sources.licences import LICENCES

CLAUDE_MD = Path(__file__).resolve().parents[2] / "CLAUDE.md"

WORDS = {
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "thirty-one": 31,
    "thirty-two": 32,
    "thirty-three": 33,
    "thirty-four": 34,
    "thirty-five": 35,
    "thirty-six": 36,
    "thirty-seven": 37,
}


def _headline() -> tuple[int, int]:
    """The two numbers in "**N sources registered, M enabled by default**"."""
    text = CLAUDE_MD.read_text(encoding="utf-8")
    m = re.search(
        r"\*\*([A-Za-z-]+) sources registered, ([A-Za-z-]+) enabled by default\*\*",
        text,
    )
    assert m, "CLAUDE.md no longer states the source count in the expected words"
    registered, enabled = m.group(1).lower(), m.group(2).lower()
    assert registered in WORDS, f"unknown number word {registered!r}"
    assert enabled in WORDS, f"unknown number word {enabled!r}"
    return WORDS[registered], WORDS[enabled]


class TestTheSourceCount:
    def test_registered_matches_the_label_map(self):
        registered, _ = _headline()
        assert registered == len(LABELS), (
            f"CLAUDE.md says {registered} sources are registered; the code "
            f"registers {len(LABELS)}. Fix the prose, not this test."
        )

    def test_enabled_matches_what_the_app_actually_builds(self):
        _, enabled = _headline()
        built = build_sources()
        assert enabled == len(built), (
            f"CLAUDE.md says {enabled} sources are enabled by default; "
            f"build_sources() builds {len(built)}: "
            f"{sorted(s.name for s in built)}"
        )

    def test_the_one_source_off_by_default_is_still_ukea(self):
        """CLAUDE.md names it in the same sentence, with the reason."""
        off = set(LABELS) - {s.name for s in build_sources()}
        assert off == {"ukea"}, f"off by default: {sorted(off)}"
        assert "UKEA ships" in CLAUDE_MD.read_text(encoding="utf-8")


class TestTheLicenceSplit:
    def test_the_commercial_split_matches_the_licence_table(self):
        """The sentence someone will plan a paid tier on: "21 of the 34 enabled
        permit commercial redistribution, 13 do not"."""
        text = CLAUDE_MD.read_text(encoding="utf-8")
        m = re.search(
            r"(\d+) of\s+> the (\d+) enabled permit commercial redistribution, (\d+) do not",
            text,
        )
        if m is None:  # the line may be rewrapped; try it on one line
            m = re.search(
                r"(\d+) of the (\d+) enabled permit commercial redistribution, (\d+) do not",
                text.replace("\n> ", " ").replace("\n", " "),
            )
        assert m, "CLAUDE.md no longer states the commercial split in the expected words"
        says_yes, says_total, says_no = (int(g) for g in m.groups())

        enabled = {s.name for s in build_sources()}
        yes = [n for n in enabled if LICENCES[n].commercial == "yes"]
        not_yes = [n for n in enabled if LICENCES[n].commercial != "yes"]
        assert says_total == len(enabled), f"{says_total} vs {len(enabled)} enabled"
        assert says_yes == len(yes), f"CLAUDE.md says {says_yes} sellable; table says {sorted(yes)}"
        assert says_no == len(not_yes), (
            f"CLAUDE.md says {says_no} not sellable; table says {sorted(not_yes)}"
        )
