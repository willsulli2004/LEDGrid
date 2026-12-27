"""A small HTTP API for hand-drawn frames: showing them, and saving them for later.

    GET  /frame                   what is on the display
    POST /frame                   show a frame
    GET  /drawings                the saved drawings
    POST /drawings                save one
    POST /drawings/<id>/show      show a saved one
    POST /drawings/<id>/delete    delete a saved one

It listens on this machine only. `tailscale serve` puts HTTPS in front of it and
makes it reachable from the tailnet (see the README).

The web server runs in its own threads, but it never touches the display. Each
request is put on a queue; the daemon's loop applies it, draws, then answers.
"""

import json
import logging
import queue
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .drawings import Drawings, DrawingsFull, clean_name
from .engine import Engine
from .layout import NUM_PIXELS

log = logging.getLogger(__name__)

MAX_BODY = 64 * 1024         # bytes; a frame is about 2 KB
ANSWER_TIMEOUT = 1.5         # seconds to wait for the display loop
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_DRAWING = re.compile(r"/drawings/([0-9a-f]{8})/(show|delete)")
NOT_FOUND = (404, {"ok": False, "error": "not found"})


def parse_frame(body: bytes) -> list[tuple[int, int, int]]:
    """The request body as 150 colours, row by row from the top-left."""
    return parse_pixels(parse_body(body))


def parse_body(body: bytes):
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        raise ValueError("the body is not valid JSON") from None


def parse_pixels(data) -> list[tuple[int, int, int]]:
    pixels = data.get("pixels") if isinstance(data, dict) else None
    if not isinstance(pixels, list):
        raise ValueError('expected {"pixels": [...]}')
    if len(pixels) != NUM_PIXELS:
        raise ValueError(f"expected {NUM_PIXELS} pixels, got {len(pixels)}")
    colors = []
    for i, text in enumerate(pixels):
        if not isinstance(text, str) or not _HEX.fullmatch(text):
            raise ValueError(f"pixel {i} is not a #RRGGBB colour")
        colors.append((int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)))
    return colors


class _Request:
    def __init__(self, pixels: list | None) -> None:
        self.pixels = pixels             # None = only read the display
        self.error: str | None = None
        self.answer: dict = {}
        self.done = threading.Event()


class FrameApi:
    def __init__(self, port: int, drawings: Drawings) -> None:
        self.drawings = drawings
        self._requests: queue.Queue[_Request] = queue.Queue()
        self._drawn: list[_Request] = []
        self._server = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, name="api", daemon=True).start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    # ---- called by the daemon's loop ----------------------------------------
    def apply(self, engine: Engine) -> None:
        """Before drawing: take the waiting frames."""
        while True:
            try:
                request = self._requests.get_nowait()
            except queue.Empty:
                return
            if request.pixels is not None:
                request.error = engine.handle({"cmd": "drawing", "pixels": request.pixels})
            self._drawn.append(request)

    def answer(self, engine: Engine) -> None:
        """After drawing: tell the callers what is on the display."""
        if not self._drawn:
            return
        showing = engine.showing.value
        for request in self._drawn:
            if request.pixels is None:
                request.answer = {"pixels": engine.grid.hex_pixels(), "mode": showing}
            else:
                request.answer = {"ok": True}
                if showing != "drawing":       # an alarm or a timer is in front of it
                    request.answer["covered_by"] = showing
            request.done.set()
        self._drawn.clear()

    # ---- called by the web server's threads ---------------------------------
    def ask(self, pixels: list | None) -> tuple[int, dict]:
        request = _Request(pixels)
        self._requests.put(request)
        if not request.done.wait(ANSWER_TIMEOUT):
            return 503, {"ok": False, "error": "the display did not answer in time"}
        if request.error:
            return 400, {"ok": False, "error": request.error}
        return 200, request.answer

    def save(self, body: bytes) -> tuple[int, dict]:
        data = parse_body(body)
        colors = parse_pixels(data)
        name = clean_name(data.get("name"))
        if not any(any(c) for c in colors):
            raise ValueError("the drawing is empty")
        return self._stored(lambda: {
            "drawing": self.drawings.save(["#%02X%02X%02X" % c for c in colors], name)})

    def show(self, drawing_id: str) -> tuple[int, dict]:
        drawing = self.drawings.get(drawing_id)
        return self.ask(drawing["pixels"]) if drawing else NOT_FOUND

    def delete(self, drawing_id: str) -> tuple[int, dict]:
        return self._stored(lambda: {} if self.drawings.delete(drawing_id) else None)

    @staticmethod
    def _stored(change) -> tuple[int, dict]:
        try:
            result = change()
        except OSError as err:
            log.error("could not write the saved drawings: %s", err)
            return 500, {"ok": False, "error": "could not write to the SD card"}
        return NOT_FOUND if result is None else (200, {"ok": True, **result})


def _handler(api: FrameApi) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        timeout = 5                      # seconds; a stuck client does not hold a thread

        def _reply(self, status: int, data: dict) -> None:
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _path(self) -> str:
            return self.path.split("?", 1)[0]

        def do_GET(self) -> None:
            if self._path() == "/frame":
                return self._reply(*api.ask(None))
            if self._path() == "/drawings":
                return self._reply(200, {"drawings": api.drawings.all()})
            self._reply(*NOT_FOUND)

        def do_POST(self) -> None:
            length = self.headers.get("Content-Length", "0")
            if "Transfer-Encoding" in self.headers or not (length.isascii() and length.isdigit()):
                return self._reply(411, {"ok": False, "error": "Content-Length is required"})
            if int(length) > MAX_BODY:
                return self._reply(400, {"ok": False, "error": "the body is too large"})
            body = self.rfile.read(int(length))
            try:
                self._reply(*self._post(body))
            except ValueError as err:
                self._reply(400, {"ok": False, "error": str(err)})
            except DrawingsFull as err:
                self._reply(409, {"ok": False, "error": str(err)})

        def _post(self, body: bytes) -> tuple[int, dict]:
            if self._path() == "/frame":
                return api.ask(parse_frame(body))
            if self._path() == "/drawings":
                return api.save(body)
            match = _DRAWING.fullmatch(self._path())
            if not match:
                return NOT_FOUND
            drawing_id, action = match.groups()
            return api.show(drawing_id) if action == "show" else api.delete(drawing_id)

        def log_message(self, format: str, *args) -> None:
            log.debug(format, *args)

    return Handler


def open_api(port: int, drawings: Drawings) -> FrameApi | None:
    """Start the API, or carry on without it. Port 0 switches it off."""
    if not port:
        return None
    try:
        api = FrameApi(port, drawings)
    except OSError as err:
        log.warning("the frame API is off (port %d): %s", port, err)
        return None
    log.info("frame API on http://127.0.0.1:%d/frame", api.port)
    return api
