"""uvicorn's websocket protocol, without its keepalive ping on idle sockets.

uvicorn pings every websocket every 20 s. The client answers inside its
library: no code of the app sees it, and a phone's radio never gets to sleep,
whatever the beat. A `/ws?tick=idle` socket is therefore not pinged: its beat
is the traffic, and a phone that vanished is found when TCP gives up on it.
Every other socket keeps the ping.

Selected with `--ws app.ws_protocol:IdleAwareProtocol` (Dockerfile). Without
it everything works, and idle phones are woken every 20 s.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

from uvicorn.protocols.websockets.websockets_sansio_impl import WebSocketsSansIOProtocol


def is_idle(path: str) -> bool:
    return parse_qs(path.partition("?")[2]).get("tick") == ["idle"]


class IdleAwareProtocol(WebSocketsSansIOProtocol):
    def handle_connect(self, event: Any) -> None:
        if is_idle(event.path):
            # read by `start_keepalive`; None means "no ping"
            self.ping_interval = None
        super().handle_connect(event)
