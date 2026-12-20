"""`python -m sosforge_agent` -- set it up once, then let it run.

Deliberately not a GUI. A menu-bar app would mean a UI framework, a render
loop and tens of megabytes resident, to display one icon. The agent's job is
to be invisible until it has something to say.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import urllib.parse
import urllib.request
from dataclasses import replace
from pathlib import Path

from .agent import Agent, api_base_of, main_async
from .config import DEFAULT_PATH, DEFAULT_URL, Config
from .notify import notify


def geocode(api_base: str, query: str) -> list[dict]:
    """Resolves a place name through SOSForge's OWN geocoder.

    Not a third-party service: the product already proxies Nominatim, with the
    rate limit their policy requires and a cache. Using it here means one less
    dependency, no separate quota, and the same answers the site's search bar
    gives.
    """
    url = f"{api_base}/api/geocode?q={urllib.parse.quote(query)}"
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return json.load(response).get("results") or []
    except Exception as exc:  # noqa: BLE001 -- offline, DNS, a proxy: all the same here
        print(f"Could not reach the geocoder ({exc}).", file=sys.stderr)
        return []


def ask_for_a_place(api_base: str) -> tuple[float, float, str, str | None] | None:
    """Asks, once, in the terminal. Only when there is a terminal to ask in."""
    if not sys.stdin.isatty():
        return None
    try:
        query = input("Which town or area are you in? (e.g. Paris, or Sendai) ").strip()
    except (EOFError, KeyboardInterrupt):
        return None
    if not query:
        return None

    results = geocode(api_base, query)
    if not results:
        print(f"Nothing found for {query!r}.", file=sys.stderr)
        return None

    for index, row in enumerate(results[:5], start=1):
        print(f"  {index}. {row['name']}")
    try:
        picked = input(f"Which one? [1-{min(len(results), 5)}, Enter for 1] ").strip() or "1"
        row = results[: min(len(results), 5)][int(picked) - 1]
    except (ValueError, IndexError, EOFError, KeyboardInterrupt):
        return None
    return float(row["lat"]), float(row["lon"]), row["name"], row.get("country_code")


def cmd_setup(args: argparse.Namespace) -> int:
    path = Path(args.config)
    lat, lon, label = args.lat, args.lon, args.label
    country = args.country
    api_base = api_base_of(args.url)

    # Two ways in, and NEITHER of them tells anyone where you are. Coordinates
    # you typed, or a place you named -- looked up through SOSForge's own
    # geocoder, which is the service this agent already talks to.
    #
    # There used to be a third: ipapi.co, asked for a position "from your IP".
    # That sent the owner's IP address to a third party nobody chose, to
    # produce a city-level guess, in a program whose own module docstring
    # promises that the position never leaves the machine. The promise and the
    # code now agree (round 3, item 8).
    if (lat is None or lon is None) and args.city:
        found = geocode(api_base, args.city)
        if not found:
            print(f"Nothing found for {args.city!r}.", file=sys.stderr)
            return 2
        row = found[0]
        lat, lon = float(row["lat"]), float(row["lon"])
        label = label or row["name"]
        country = country or row.get("country_code")
        print(f"Found: {row['name']}")

    if lat is None or lon is None:
        guess = ask_for_a_place(api_base)
        if guess is None:
            print(
                "\nSOSForge needs to know where you are, and it will not guess:\n"
                '  --city "Sendai"                               look it up by name\n'
                "  --lat 38.2682 --lon 140.8694 --country JP     exact coordinates\n"
                "Both stay in the configuration file on this machine. Nothing about\n"
                "you is sent anywhere -- the feed is public and the comparison is local.",
                file=sys.stderr,
            )
            return 2
        lat, lon, guessed, guessed_country = guess
        label = label or guessed
        country = country or guessed_country
        print(f"Position: {lat:.4f}, {lon:.4f} ({guessed})")

    config = Config(
        lat=lat,
        lon=lon,
        label=label or "home",
        url=args.url,
        country_code=country,
        min_severity=args.min_severity,
        max_distance_km=args.radius,
    )
    config.save(path)
    print(f"Saved to {path}")
    print(f"  position     {config.lat:.4f}, {config.lon:.4f}  ({config.label})")
    print(f"  feed         {config.url}")
    print(f"  speaks about {config.min_severity} and above, within {config.max_distance_km:.0f} km")
    print(
        f"  country      {config.country_code or '(unknown -- alerts published without'}"
        f"{'' if config.country_code else ' coordinates cannot be judged)'}"
    )
    print(f"  ceiling      {config.max_per_hour} notifications per hour")
    print("\nTry it:   python -m sosforge_agent test")
    print("Run it:   python -m sosforge_agent run")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    """Proves the notification actually reaches the screen.

    Worth its own command: on macOS the first notification is what triggers
    the permission prompt, and an agent whose permission was never granted is
    an agent that fails silently for months.
    """
    ok = notify(
        "🌍 SOSForge agent is running",
        "This is a test. Real alerts look like this one.",
        urgent=False,
    )
    print("notification delivered" if ok else "the platform refused the notification")
    return 0 if ok else 1


def cmd_run(args: argparse.Namespace) -> int:
    path = Path(args.config)
    if not path.exists():
        print(f"No configuration at {path}. Run: python -m sosforge_agent setup", file=sys.stderr)
        return 2
    config = Config.load(path)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
    )
    # --verbose is for OUR decisions -- why this event rang and that one did
    # not. The websockets library at DEBUG logs every frame, which buries
    # exactly that and turns a quiet log file into a growing one.
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("sosforge.agent").info(
        "watching %.4f, %.4f (%s) -- %s and above within %.0f km",
        config.lat,
        config.lon,
        config.label,
        config.min_severity,
        config.max_distance_km,
    )
    try:
        asyncio.run(main_async(config))
    except KeyboardInterrupt:
        return 0
    return 0


def replay(config: Config, events: list[dict]) -> list[dict]:
    """Every event the agent would have spoken about, in order.

    Each event is judged AT THE MOMENT IT ARRIVED, not now: `received_at` is
    when this agent would have seen it, so an event the feed backfilled three
    days late is three days old when it lands -- which is exactly what rule 5
    refuses, and exactly what this replay must reproduce. Judging them all
    against the clock of the moment `check` runs would say every one of them
    is stale and report nothing.
    """
    spoken: list[dict] = []

    def said(*_a: object, **_k: object) -> bool:
        return True

    # The hourly ceiling is a real-time protection; applying it to a replay of
    # a whole day would silently truncate the very count this command exists
    # to show.
    agent = Agent(replace(config, max_per_hour=10**6), notifier=said)
    for event in events:
        when = event.get("received_at") or event.get("time")
        if agent.handle(
            {
                "type": "event",
                "event": event,
                "primary": True,
                "breaking": False,
                "server_time": when,
            }
        ):
            spoken.append(event)
    return spoken


def cmd_check(args: argparse.Namespace) -> int:
    """Replays the recent real feed and says what it WOULD have said.

    The honest way to choose a threshold: not by guessing, but by seeing how
    often this machine would actually have buzzed.
    """
    path = Path(args.config)
    if not path.exists():
        print(f"No configuration at {path}. Run: python -m sosforge_agent setup", file=sys.stderr)
        return 2
    config = Config.load(path)
    api = api_base_of(config.url)
    url = f"{api}/api/events?limit=2000&hours={args.hours}"
    with urllib.request.urlopen(url, timeout=60) as response:
        payload = json.load(response)
    events = payload["events"] if isinstance(payload, dict) else payload

    spoken = replay(config, events)
    print(f"Over the last {args.hours} h, {len(events)} events reached the feed.")
    print(f"This machine would have notified you {len(spoken)} time(s):")
    for event in spoken:
        print(f"  {event.get('severity') or '?'!s:9s} {str(event.get('place'))[:56]}")
    if not spoken:
        print("  (nothing -- quiet where you are)")

    # And what the coordinate-less alerts WOULD add, so the choice is a number
    # rather than a guess. This is the measurement that kept `zone_alerts` off
    # by default, and it is YOUR number, not the one in the README.
    if config.country_code:
        other = replay(replace(config, zone_alerts=not config.zone_alerts), events)
        placed = {str(e.get("id")) for e in spoken}
        delta = [e for e in other if str(e.get("id")) not in placed]
        word = "stop" if config.zone_alerts else "add"
        print(
            f"\nTurning zone_alerts {'off' if config.zone_alerts else 'on'} would "
            f"{word} {len(delta)} alert(s) with no position at all,"
        )
        print(f"located only by country ({config.country_code}):")
        for event in delta[:8]:
            print(f"  {event.get('severity') or '?'!s:9s} {str(event.get('place'))[:56]}")
        if not delta:
            print("  (none over this window)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sosforge-agent", description=__doc__)
    parser.add_argument("--config", default=str(DEFAULT_PATH))
    sub = parser.add_subparsers(dest="command", required=True)

    setup = sub.add_parser("setup", help="write the configuration file")
    setup.add_argument("--lat", type=float)
    setup.add_argument("--lon", type=float)
    setup.add_argument(
        "--city", default=None, help='look the position up by name, e.g. --city "Sendai"'
    )
    setup.add_argument("--label", default=None)
    setup.add_argument(
        "--country",
        default=None,
        help="ISO2, e.g. FR. Used for alerts published without coordinates",
    )
    setup.add_argument("--url", default=DEFAULT_URL)
    setup.add_argument(
        "--min-severity",
        default="moderate",
        choices=["info", "minor", "moderate", "severe", "extreme"],
    )
    setup.add_argument(
        "--radius", type=float, default=300.0, help="km, for hazards that are not earthquakes"
    )
    setup.set_defaults(func=cmd_setup)

    sub.add_parser("test", help="send one test notification").set_defaults(func=cmd_test)

    run = sub.add_parser("run", help="listen to the feed until stopped")
    run.add_argument("--verbose", action="store_true")
    run.set_defaults(func=cmd_run)

    check = sub.add_parser("check", help="replay the recent feed and show what it would have said")
    check.add_argument("--hours", type=float, default=24.0)
    check.set_defaults(func=cmd_check)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
