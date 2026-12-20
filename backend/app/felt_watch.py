"""EMSC felt reports, as a supervised source with a health row.

`sources/felt.py` holds the cache and the API's traps; this is the loop that
runs it next to the real sources instead of beside them.

Two things were wrong with running it as a bare task. It was wrapped in one
`try` that logged and RETURNED, and `FeltReportCache` is not a `Source`, so
it got none of `Source.supervise`'s capped-exponential restart: any exception
that escaped the cache's own per-cycle guard -- building the HTTP client, a
DNS failure at construction, anything raised between two cycles -- killed
felt reports for the life of the process, with one line in the log and no
other trace. And it had no `SourceHealth` at all, so despite its own enable
flag it appeared in neither `/api/sources` nor `/readyz`: an enrichment that
had been dead for a week looked exactly like one that was working.

It is a `Source` subclass and nothing more: `supervise` gives it the restart,
`health` gives it the row. It emits no event of its own -- it hands back an
event the store already holds, with its felt count set -- so `ingested` for
it counts the REVISIONS it caused, which is the honest number.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx

from app.models.event import Event
from app.sources.base import Emit, Source, SourceHealth
from app.sources.felt import FeltReportCache

# What the EMSC testimonies service is told we are. The same string
# `sources/felt.py` uses, kept here because this module owns the client.
USER_AGENT = "SOSForge/1.0 (+https://soclose.co)"

Lookup = Callable[[str], Event | None]


class FeltReportSource(Source):
    """How many people reported feeling it, arriving as a revision.

    Not a feed: it adds nothing, it corrects something already in the store.
    The count is what answers "did anyone else feel this", which the
    magnitude cannot -- and it only exists minutes AFTER the quake, growing
    from a dozen to a thousand. Measured: present on 40% of M>=5 events and
    4% overall, so this is a detail, not a headline.
    """

    name = "felt"
    kind = "poll"

    def __init__(self, lookup: Lookup, cache: FeltReportCache | None = None):
        super().__init__()
        self.lookup = lookup
        self.cache = cache or FeltReportCache()
        self.health = SourceHealth(self.name)  # label from sources.base.LABELS

    async def run(self, emit: Emit) -> None:
        """One poll per cycle, each one marked on the health row.

        The loop is here rather than in `FeltReportCache.run` so that a
        failed cycle is VISIBLE: the cache swallows its own errors by design
        (an enrichment must never take down what is actually reporting an
        earthquake), and a source that swallows errors silently is one the
        footer calls green while it delivers nothing.
        """
        headers = {"User-Agent": USER_AGENT}
        async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
            while True:
                try:
                    changed = await self.cache.poll(client)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    # Counted and shown, then retried on the next cycle. The
                    # capped-exponential restart in `Source.supervise` is for
                    # what escapes THIS guard.
                    self.health.fail(exc)
                    await asyncio.sleep(self.cache.poll_seconds)
                    continue
                revised = 0
                for unid, count in changed.items():
                    event = self.lookup(f"emsc:{unid}")
                    if event is None or event.felt_reports == count:
                        continue
                    # Back through the pipeline so it becomes an ordinary
                    # revision: the fingerprint covers `felt_reports`, so
                    # open tabs learn about it.
                    updated = event.model_copy(deep=True)
                    updated.felt_reports = count
                    await emit(updated)
                    revised += 1
                self.health.ok(revised)
                await asyncio.sleep(self.cache.poll_seconds)
