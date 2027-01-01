"""Exchanges messages with the React app over a local WebSocket."""
import asyncio
import contextlib
import json
import queue
import threading

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

HOST = "127.0.0.1"  # reachable from this Mac only
PORT = 8791
# Without this check, any website open in your browser could connect
# and receive your webcam video.
ALLOWED_ORIGINS = ["http://localhost:5191", "http://127.0.0.1:5191"]


class Broadcaster:
    def __init__(self):
        self.incoming = queue.Queue()  # messages from React, read by main.py
        self._clients = set()
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._error = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        self._ready.wait()
        if self._error:
            raise self._error

    def publish(self, message):
        """Called from the camera thread."""
        self._loop.call_soon_threadsafe(self._offer, message)

    @property
    def has_clients(self):
        return bool(self._clients)

    def _run(self):
        try:
            self._loop.run_until_complete(self._serve())
        except OSError as error:
            self._error = error
            self._ready.set()

    async def _serve(self):
        async with serve(self._handle, HOST, PORT, origins=ALLOWED_ORIGINS):
            self._ready.set()
            await asyncio.Future()

    async def _handle(self, socket):
        # Holds one message: a slow browser skips frames instead of lagging.
        outbox = asyncio.Queue(maxsize=1)
        self._clients.add(outbox)
        sender = asyncio.create_task(self._send(socket, outbox))
        try:
            with contextlib.suppress(ConnectionClosed):
                async for text in socket:
                    self.incoming.put(json.loads(text))
        finally:
            self._clients.discard(outbox)
            sender.cancel()

    async def _send(self, socket, outbox):
        with contextlib.suppress(ConnectionClosed):
            while True:
                await socket.send(await outbox.get())

    def _offer(self, message):
        for outbox in self._clients:
            if outbox.full():
                outbox.get_nowait()
            outbox.put_nowait(message)
