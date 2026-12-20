"""Native desktop notifications, with no dependency and no daemon of our own.

Every platform already has a notification system that survives sleep, respects
Do Not Disturb and has a permission model. Shipping a tray icon and a
notification library to reimplement that badly would cost tens of megabytes of
resident memory on a machine that is supposed to not notice we are running.

Two of the three backends take a SCRIPT, not arguments, and the text we put in
it comes from nineteen public feeds we do not control: place names with
apostrophes ("Bahía de Tongoy"), quotes, parentheses, Japanese
(「津波予報」), and -- in a CAP headline -- newlines. A feed string that
escapes its literal is a broken notification at best. So the text is escaped
for AppleScript, and handed to PowerShell as base64, which has no character
that can end a literal.
"""

from __future__ import annotations

import base64
import logging
import platform
import shutil
import subprocess

log = logging.getLogger(__name__)

SYSTEM = platform.system()


def _run(argv: list[str]) -> bool:
    try:
        subprocess.run(argv, check=True, capture_output=True, timeout=10)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("notification failed (%s): %s", argv[0], exc)
        return False


# AppleScript's own escapes. A string literal cannot contain a raw newline at
# all -- `osascript` answers "Expected end of line but found end of script" and
# nothing reaches the screen -- so a newline becomes `\n` rather than being
# dropped: a CAP headline that arrives in two lines must still be readable.
_APPLESCRIPT_ESCAPES = (
    ("\\", "\\\\"),
    ('"', '\\"'),
    ("\n", "\\n"),
    ("\r", "\\r"),
    ("\t", "\\t"),
)


def _applescript_quote(text: str) -> str:
    """AppleScript string literals escape with backslashes, and a stray quote
    from a place name would otherwise turn the rest of an event title into
    code. Feed text is not trusted input."""
    for raw, escaped in _APPLESCRIPT_ESCAPES:
        text = text.replace(raw, escaped)
    # Anything else unprintable (a NUL, an ANSI escape from a feed that pastes
    # terminal output into a headline) is removed rather than escaped: it
    # cannot be displayed and it has no business in a script.
    return "".join(c for c in text if c.isprintable() or c == " ")


def _powershell_literal(text: str) -> str:
    """The text as a PowerShell expression that cannot be broken out of.

    A single-quoted here-string (`@'...'@`) looked safe -- PowerShell does not
    interpolate inside one -- but it ENDS at the first line that starts with
    `'@`, which is a line any feed could publish, and the text also had to
    survive `-Command` being parsed as a command line in the console's own
    code page (so Japanese arrived as question marks). Base64 of UTF-8 has
    neither problem: its alphabet is letters, digits, `+`, `/` and `=`.
    """
    blob = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return f"[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{blob}'))"


def notify(title: str, body: str, *, urgent: bool = False) -> bool:
    """Posts one notification. Returns whether the platform accepted it."""
    if SYSTEM == "Darwin":
        sound = "Sosumi" if urgent else "Submarine"
        script = (
            f'display notification "{_applescript_quote(body)}" '
            f'with title "{_applescript_quote(title)}" sound name "{sound}"'
        )
        return _run(["osascript", "-e", script])

    if SYSTEM == "Linux":
        if not shutil.which("notify-send"):
            log.warning("notify-send is not installed: no desktop notification")
            return False
        # `--` before the text: a title or a body that begins with a dash is
        # read as an option otherwise, and getopt answers "unrecognized option"
        # instead of showing the alert.
        return _run(
            [
                "notify-send",
                "--urgency",
                "critical" if urgent else "normal",
                "--",
                title,
                body,
            ]
        )

    if SYSTEM == "Windows":
        script = (
            "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
            " ContentType = WindowsRuntime] > $null; "
            "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
            "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
            "$n = $t.GetElementsByTagName('text'); "
            f"$n.Item(0).AppendChild($t.CreateTextNode({_powershell_literal(title)})) > $null; "
            f"$n.Item(1).AppendChild($t.CreateTextNode({_powershell_literal(body)})) > $null; "
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
            "'SOSForge').Show([Windows.UI.Notifications.ToastNotification]::new($t))"
        )
        return _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script])

    log.warning("no notification backend for %s", SYSTEM)
    return False
