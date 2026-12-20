# SOSForge local agent

A background process that watches the SOSForge feed and tells this machine
when something is happening **near it**. No browser, no tray icon, no account.

## What it costs

Measured on this machine, connected to the live feed for 90 seconds:

| | |
|---|---|
| Resident memory | **22 MB**, flat |
| CPU | **0.0 - 0.3 %** |
| Network | one websocket, ~1 small JSON frame per second. The heartbeat is the LIGHT one (`tick=lite`): 267 B per tick against 13 451 B measured on production, a 50x reduction -- the agent was downloading the health of every source on the planet, every second, to decide nothing with it |
| Disk | one config file, one zone cache. No database |

There is no polling loop and no timer: the process sleeps inside `recv()` and
the kernel wakes it when a frame arrives. That is the whole design.

## Install

```bash
python3 -m pip install websockets           # the only dependency

cd agent
PYTHONPATH=. python3 -m sosforge_agent setup --city "Sendai"                           # look it up by name
PYTHONPATH=. python3 -m sosforge_agent setup --lat 48.8566 --lon 2.3522 --country FR   # or be exact

PYTHONPATH=. python3 -m sosforge_agent test           # one test notification
PYTHONPATH=. python3 -m sosforge_agent check          # what it WOULD have said over the last 24 h
PYTHONPATH=. python3 -m sosforge_agent run            # listen until stopped
```

Then, to have it run all the time:

```bash
./install-macos.sh        # launchd service, starts at login, background priority
./uninstall-macos.sh      # removes it
```

On Linux the same `run` command works under a systemd user unit; on Windows,
under Task Scheduler at logon. Notifications use `notify-send` and the
PowerShell toast API respectively.

## `check` before you trust it

`check` replays the real last 24 hours of the feed through your exact settings
and prints what would have reached you. Use it to pick a threshold, and use it
again after changing one. It is the only honest way to answer "will this thing
be useful or annoying", and it has already caught two bad rules in this file's
own history:

- "notify on any extreme alert with no coordinates" rang **79 times in a day**
  for someone in Los Angeles -- marine warnings in South Carolina, Texas
  counties, Canadian parks. Alerts without geometry needed a locator, and the
  only one they carry is the country.
- Country alone was still too coarse for a country the size of the United
  States, which pushed the fix upstream: the server now resolves the UGC zones
  NWS publishes, and **11% of US alerts had a position before, 100% after**.
- What remains are alerts with no position anywhere in the payload -- most of
  the WMO aggregate, most of Meteoalarm. Those are off by default
  (`zone_alerts`), because country is the only locator they carry. **Re-measured
  on 2026-12-20** against the round-3 spec, which proposed turning them on
  everywhere: 72 h of the live feed (2279 events, every non-earthquake kind
  complete), fifteen cities, **+22 alarms, of which about three are arguably
  relevant**. Los Angeles, which gave the original 63, now gains **0** -- the
  server resolves NWS zones, so only one positionless US alert exists in the
  whole window and it is below the severe gate. The noise simply moved:
  **Madrid +11**, every one an Atlantic or Cantabrian COASTAL flood warning
  400 to 900 km away; **Lisbon +10**, which is every district of Portugal,
  Lisboa included; **Sydney +1**, a heat warning for Western Australia. A
  positionless severe warning is almost never national: it is a regional
  warning nobody draws, repeated once per administrative area. The per-kind
  floor does not close it (all of those pass their floor), so the default
  stays OFF -- the same conclusion the server, the web and Android reached.
  `check` prints your own number so the choice is informed rather than
  guessed.

## What wakes you, and what does not

| Situation | Behaviour |
|---|---|
| The events already in the feed when it first connects | Silent. That is history, not news -- and the agent asks for a PINNED snapshot (`chunks=1`), so every running severe alert is in it, not just the latest 300. Without the pin, the first revision of a three-day-old red cyclone arrived unknown and rang as brand new |
| Events that landed while the connection was down | Judged on reconnect exactly as they would have been live. Only the FIRST snapshot is history |
| The same event revised at the same severity (an early warning re-issued, a magnitude corrected) | Silent after the first |
| The same event escalating (an early warning upgraded from moderate to extreme) | Rings again, once per higher severity, when the server flags it `escalated` -- a rise inside its 15-minute breaking window. Falling back and climbing again to a severity already announced stays silent |
| A small quake far away | Silent -- the radius grows with magnitude, from ~26 km at M3 to 2000 km at M8, and below its kind's severity floor nothing rings at any distance |
| A moderate drought 200 km away | Silent. Each hazard has its own floor: a quake, a tsunami, a landslide and an avalanche speak from `moderate`; a volcano, cyclone, flood, storm or wildfire from `severe`; heat, cold, drought, space weather and air quality from `extreme`. The same table the web and the app use (`sosforge_agent/alert_rules.json`) |
| A large quake far away | Rings. A M7.8 four hundred kilometres away is felt, and on a coast it is the thing you needed to hear |
| A swarm producing forty qualifying events | At most `max_per_hour` (12 by default). A machine that buzzes forty times gets muted, and then protects nobody |
| An alert with no coordinates | Silent by default -- see below |
| An alert the feed delivers hours or days after it happened (a source coming back from an outage, a newly enabled source, the 3-day horizon) | Silent, unless it is still running or the server flags it `breaking`. It used to buzz for every one of them, up to twelve times an hour |
| An alert past its own `expires`, one its issuer lifted (`AllClear`), or a drill | Silent, always |
| An alert the server withdraws and the source then re-lists (the JMA tsunami list does this every five minutes) | The withdrawal is said once. It never alarms again |
| A warning published hours before it starts | Rings. Advance notice is what the feature exists for |
| A preliminary solution | Rings, and says "preliminary, may be revised" |

## Configuration

`~/.config/sosforge/agent.json`

```json
{
  "lat": 48.8566,
  "lon": 2.3522,
  "label": "Paris",
  "country_code": "FR",
  "url": "wss://sosforge.soclose.co/ws",
  "min_severity": "moderate",
  "max_distance_km": 300.0,
  "max_per_hour": 12,
  "sound": true,
  "zone_alerts": false,
  "accept_drills": null
}
```

Point `url` at `ws://127.0.0.1:8300/ws` to run it against a local backend. The
agent appends `?chunks=1&tick=lite` to it, after asking `/api/version` which
of the two that server offers, and never asks again for one it has refused.

`accept_drills: null` means "accept a drill-marked event from a loopback feed,
refuse it from anywhere else", which is what keeps `tools/drill.py` -- the
only end-to-end notification harness this product has -- working, while a
drill-marked event arriving from production stays silent. `true` or `false`
overrides it.

## One rule, four surfaces

What this agent considers near, recent and bad enough is not its own opinion:
it is `sosforge_agent/alert_rules.json`, vendored byte for byte from
`backend/app/data/alert-rules.json`, which the server, the web and the Android
app also read. `tests/test_contract.py` asserts that what the code here
actually does is what that table says, case by case, plus the shared fixture
matrix. A surface that drifts fails its own build -- which is the whole point:
before this, the same event could legitimately wake the phone, stay silent on
the laptop and show nothing in the browser, each one correct per its own
file.

## Privacy

The position stays in that file. It is compared locally against a feed that is
public to everyone; nothing about you is sent anywhere, and the socket carries
no scope, so the server is never told where you are either.

`setup` used to offer a third way to find you: ipapi.co, asked for a position
"from your IP". That sent the owner's address to a third party nobody chose,
in a program whose own configuration module promises that the position never
leaves the machine. It is gone (2026-12-20). What is left is `--lat/--lon`,
`--city` -- resolved through SOSForge's own geocoder, the service this agent
already talks to -- or being asked, in the terminal, once.

The only other request the agent makes is `GET /api/version` on the same
server, to find out whether it may ask for a chunked snapshot and the light
heartbeat. It sends nothing but the request.
