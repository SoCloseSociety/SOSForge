"""Where the agent lives and what it cares about.

One JSON file, written once. No service, no account, no telemetry: the
position never leaves the machine -- it is compared locally against a feed
that is public anyway.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_PATH = Path.home() / ".config" / "sosforge" / "agent.json"
DEFAULT_URL = "wss://sosforge.soclose.co/ws"


@dataclass
class Config:
    lat: float
    lon: float
    label: str = "home"
    # ISO2. The only locator an alert without coordinates carries -- and
    # without it such an alert cannot be judged at all (see proximity.py).
    country_code: str | None = None
    url: str = DEFAULT_URL
    min_severity: str = "moderate"
    max_distance_km: float = 300.0
    # Never more than this many notifications in an hour, whatever happens.
    # A swarm or a storm outbreak can produce dozens of qualifying events in
    # minutes, and a machine that buzzes forty times gets muted for good.
    max_per_hour: int = 12
    sound: bool = True
    # Alerts published with NO coordinates at all -- most of the WMO aggregate,
    # some national bulletins. Country is the only locator they carry, which is
    # a fine proxy for France and a useless one for the United States: measured
    # on a real day of the feed, someone in Los Angeles would have been woken
    # 63 times by marine warnings in Michigan, Florida and the Carolinas, while
    # someone in Paris got 2 genuinely local ones. Severity does not separate
    # them either -- all 63 were "extreme" too.
    #
    # So it is a choice, defaulted to silence, and `check` prints what turning
    # it on would cost YOU before you decide. The real remedy is upstream:
    # giving those alerts a position, the way NWS zones now are.
    #
    # Round 3 (2026-12-20) re-ran that measurement on 72 h of the real feed,
    # because the spec wanted this ON by default across all four surfaces: the
    # per-kind floor of rule 3 does NOT close it. See README, "what wakes you".
    # This is rule 4's `country_wide`, under the name the config file has
    # always used -- renaming it would silently discard the choice of every
    # reader who already set it (`Config.load` drops keys it does not know).
    zone_alerts: bool = False
    # Rule 6: a drill must never be announced as an emergency. `tools/drill.py`
    # serves its fire drills on loopback ONLY, by construction, and marks
    # every event (`source: "drill"`, an id starting `drill:`, `[DRILL]` in
    # the title). So None -- the default -- means "accept drill-marked events
    # from a loopback feed, refuse them from anywhere else", which keeps the
    # drill harness working and keeps a mislabelled production event quiet.
    # True or False overrides that rule.
    accept_drills: bool | None = None

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> Config:
        data = json.loads(path.read_text(encoding="utf-8"))
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self, path: Path = DEFAULT_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
