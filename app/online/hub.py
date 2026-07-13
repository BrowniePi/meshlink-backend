"""In-process WebSocket registry for online-mode push.

One process, one hub: username -> live sockets. REST endpoints run in the
threadpool (they are sync `def`s), so pushes hop back onto each socket's
event loop via run_coroutine_threadsafe, fire-and-forget — delivery is
best-effort and the polling endpoints remain the source of truth. A missed
push costs one poll interval, never a message (messages sit in relay_messages
until acked).
"""
import asyncio
import logging
import threading

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class Hub:
    def __init__(self) -> None:
        self._conns: dict[str, set[tuple[WebSocket, asyncio.AbstractEventLoop]]] = {}
        self._lock = threading.Lock()

    def register(self, username: str, ws: WebSocket,
                 loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._conns.setdefault(username, set()).add((ws, loop))

    def unregister(self, username: str, ws: WebSocket) -> None:
        with self._lock:
            conns = self._conns.get(username)
            if not conns:
                return
            self._conns[username] = {c for c in conns if c[0] is not ws}
            if not self._conns[username]:
                del self._conns[username]

    def push(self, username: str, payload: dict) -> None:
        """Fire-and-forget JSON event to every live socket for `username`."""
        with self._lock:
            conns = list(self._conns.get(username, ()))
        for ws, loop in conns:
            try:
                asyncio.run_coroutine_threadsafe(ws.send_json(payload), loop)
            except RuntimeError:  # loop already closed
                logger.debug("push to %s dropped: loop closed", username)


hub = Hub()
