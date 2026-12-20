"""The notifier had no tests at all, and two of its three backends build a
SCRIPT out of feed text.

The text comes from nineteen public sources nobody here controls. CLAUDE.md
alone names place and title strings with Japanese, full-width digits, quotes,
ampersands, parentheses and province codes; CAP headlines arrive with
newlines. A string that closes its own literal is a broken notification at
best, and on macOS it is a syntax error that reaches the screen as nothing at
all: the one failure this agent must not have is silence.

The AppleScript cases are checked against the REAL AppleScript parser, not
against our idea of it -- `osascript -e 'set x to "..."' -e 'return x'`
compiles the same literal `notify` builds and gives the string back, without
posting anything.
"""

from __future__ import annotations

import base64
import re
import shutil
import subprocess

import pytest

from sosforge_agent import notify as notify_module
from sosforge_agent.notify import _applescript_quote, _powershell_literal, notify

# Real strings from the sources this product reads (see CLAUDE.md).
HOSTILE = [
    "小笠原諸島西方沖",  # JMA, the Bonin Islands warning
    "「津波予報（若干の海面変動）」",  # JMA tsunami, the tier below an advisory
    "遠地地震に関する情報",  # JMA distant-quake bulletin
    'Potenza (PZ) -- "preliminary"',  # INGV province code plus a quote
    "East Sterea & Evvoia",  # Meteoalarm Greece, after decoding &amp;
    "Reykjaneshryggur",  # IMO Iceland: the Reykjanes RIDGE, offshore
    "Saipan, MP",  # an NWS territory, postal suffix
    "C:\\path\\like\\this",  # a backslash, which AppleScript escapes
    "WHAT: flooding\nWHERE: the valley",  # a CAP block, in two lines
    "tab\there",
    "-starts-with-a-dash",  # getopt reads this as an option
    'quote" and backslash\\ together',
    "レベル２ 火口周辺危険",  # JMA volcano, full-width digits
]


class _Recorder:
    def __init__(self) -> None:
        self.argv: list[str] | None = None

    def __call__(self, argv: list[str]) -> bool:
        self.argv = argv
        return True


@pytest.fixture
def ran(monkeypatch) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(notify_module, "_run", recorder)
    return recorder


real_applescript = pytest.mark.skipif(
    notify_module.platform.system() != "Darwin" or not shutil.which("osascript"),
    reason="needs the real AppleScript parser",
)


class TestTheAppleScriptLiteral:
    @real_applescript
    @pytest.mark.parametrize("text", HOSTILE)
    def test_the_real_parser_gives_the_string_back(self, text: str):
        """The round trip that matters: what AppleScript reads out of the
        literal is what the feed published. A raw newline inside a literal is
        not an escaping nicety -- `osascript` answers "Expected end of line"
        and the notification never exists."""
        quoted = _applescript_quote(text)
        out = subprocess.run(
            ["osascript", "-e", f'set x to "{quoted}"', "-e", "return x"],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        # `return` prints one line per line of the value; compare on the text
        # itself, with tabs and newlines put back the way the shell gives them.
        assert out.stdout.rstrip("\n") == text.replace("\r", "\n")

    @real_applescript
    def test_the_whole_notification_script_compiles(self, ran, monkeypatch):
        """Not just the literal: the command the agent actually runs.
        `osacompile` parses it without running it, so a syntax error is exit
        1 and nothing is ever posted."""
        monkeypatch.setattr(notify_module, "SYSTEM", "Darwin")
        notify('🌍 M7.4 "preliminary"\nquake', "小笠原諸島西方沖 · 210 km", urgent=True)
        assert ran.argv is not None
        parsed = subprocess.run(
            ["osacompile", "-o", "/dev/null", "-e", ran.argv[-1]],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert parsed.returncode == 0, parsed.stderr

    def test_a_quote_cannot_end_the_literal(self):
        assert _applescript_quote('a " b') == 'a \\" b'

    def test_a_backslash_is_escaped_before_anything_else(self):
        # `\"` in the feed must come out as an escaped backslash AND an
        # escaped quote, never as one escaped quote with a stray backslash.
        assert _applescript_quote('\\"') == '\\\\\\"'

    def test_a_newline_survives_as_an_escape(self):
        assert "\n" not in _applescript_quote("one\ntwo")
        assert _applescript_quote("one\ntwo") == "one\\ntwo"

    def test_a_control_character_is_dropped(self):
        """A NUL or an ANSI escape cannot be displayed and has no business in
        a script."""
        assert _applescript_quote("a\x00b\x1b[31mc") == "ab[31mc"

    def test_the_script_names_the_sound_outside_the_feed_text(self, ran, monkeypatch):
        monkeypatch.setattr(notify_module, "SYSTEM", "Darwin")
        notify('a " title', "body", urgent=True)
        assert ran.argv is not None
        assert ran.argv[0] == "osascript"
        assert 'sound name "Sosumi"' in ran.argv[-1]


class TestThePowerShellLiteral:
    @pytest.mark.parametrize("text", HOSTILE)
    def test_the_text_round_trips_through_base64(self, text: str):
        blob = re.search(r"FromBase64String\('([^']*)'\)", _powershell_literal(text))
        assert blob is not None
        assert base64.b64decode(blob.group(1)).decode("utf-8") == text

    def test_the_literal_contains_nothing_that_can_end_it(self):
        """The old here-string ended at any line starting with `'@`, which is
        a line a feed can publish. Base64's alphabet cannot."""
        literal = _powershell_literal("evil\n'@\n$(Get-Date)\n`whoami`")
        blob = re.search(r"'([^']*)'", literal)
        assert blob is not None
        assert re.fullmatch(r"[A-Za-z0-9+/=]*", blob.group(1))

    def test_the_hostile_text_never_appears_raw_in_the_script(self, ran, monkeypatch):
        monkeypatch.setattr(notify_module, "SYSTEM", "Windows")
        notify("'@ $(calc)", '`whoami` "x"', urgent=False)
        assert ran.argv is not None
        script = ran.argv[-1]
        assert "$(calc)" not in script
        assert "`whoami`" not in script
        assert script.count("FromBase64String") == 2

    def test_japanese_survives_the_command_line(self, ran, monkeypatch):
        """`-Command` is parsed in the console's own code page, where a
        Japanese place name became question marks. UTF-8 inside base64 is
        decoded by PowerShell itself, after the parsing."""
        monkeypatch.setattr(notify_module, "SYSTEM", "Windows")
        notify("🌊 津波警報", "小笠原諸島西方沖", urgent=True)
        assert ran.argv is not None
        blobs = re.findall(r"FromBase64String\('([^']*)'\)", ran.argv[-1])
        decoded = [base64.b64decode(b).decode("utf-8") for b in blobs]
        assert decoded == ["🌊 津波警報", "小笠原諸島西方沖"]


class TestTheLinuxBackend:
    def test_without_notify_send_it_says_so_and_fails(self, monkeypatch, caplog):
        monkeypatch.setattr(notify_module, "SYSTEM", "Linux")
        monkeypatch.setattr(notify_module.shutil, "which", lambda _name: None)

        def forbidden(argv):
            raise AssertionError("nothing may be run when notify-send is missing")

        monkeypatch.setattr(notify_module, "_run", forbidden)
        assert notify("title", "body") is False
        assert "notify-send" in caplog.text

    def test_the_text_is_passed_as_arguments_after_a_separator(self, ran, monkeypatch):
        """A title that begins with a dash is an option to getopt, and
        `notify-send` answers "unrecognized option" instead of showing the
        alert. `--` is what makes feed text positional."""
        monkeypatch.setattr(notify_module, "SYSTEM", "Linux")
        monkeypatch.setattr(notify_module.shutil, "which", lambda _name: "/usr/bin/notify-send")
        notify("-starts-with-a-dash", "--body", urgent=True)
        assert ran.argv == [
            "notify-send",
            "--urgency",
            "critical",
            "--",
            "-starts-with-a-dash",
            "--body",
        ]

    def test_urgency_follows_the_alarm(self, ran, monkeypatch):
        monkeypatch.setattr(notify_module, "SYSTEM", "Linux")
        monkeypatch.setattr(notify_module.shutil, "which", lambda _name: "/usr/bin/notify-send")
        notify("t", "b", urgent=False)
        assert ran.argv is not None
        assert ran.argv[2] == "normal"


class TestAnUnknownPlatform:
    def test_it_refuses_rather_than_pretending(self, monkeypatch, caplog):
        monkeypatch.setattr(notify_module, "SYSTEM", "Plan9")
        assert notify("t", "b") is False
        assert "no notification backend" in caplog.text


class TestTheProcessItself:
    def test_a_backend_that_fails_is_reported_not_raised(self, monkeypatch, caplog):
        """A notification that cannot be posted must not take the agent down
        with it: the next alert is seconds away."""

        def boom(*a, **k):
            raise OSError("no such file")

        monkeypatch.setattr(notify_module.subprocess, "run", boom)
        assert notify_module._run(["does-not-exist"]) is False
        assert "notification failed" in caplog.text
