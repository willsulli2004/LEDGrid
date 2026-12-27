"""Hand-drawn frames: the drawing mode and the HTTP API in front of it."""

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from ledgrid import mqtt
from ledgrid.api import FrameApi, open_api, parse_frame
from ledgrid.config import Config
from ledgrid.drawings import MAX_DRAWINGS, Drawings, DrawingsFull
from ledgrid.engine import Engine
from ledgrid.grid import Grid, NullOutput
from ledgrid.layout import COLS, NUM_PIXELS
from ledgrid.modes import Showing
from ledgrid.power import estimate_amps

BLACK = "#000000"


def frame_with(*indexes, color="#FF0000"):
    return [color if i in indexes else BLACK for i in range(NUM_PIXELS)]


def make_engine():
    return Engine(Config(), Grid(NullOutput()))


def push(engine, pixels):
    assert engine.handle({"cmd": "drawing", "pixels": pixels}) is None
    engine.render(0.025)


# ---- the drawing mode ----------------------------------------------------------

@pytest.mark.parametrize("index,bulb", [
    (0, 149), (14, 135),          # top row: the strand ends at the top-left
    (15, 120), (29, 134),         # second row runs the other way
    (135, 0), (149, 14),          # bottom row: the strand starts at the bottom-left
])
def test_logical_order_reaches_the_right_bulb(index, bulb):
    engine = make_engine()
    push(engine, frame_with(index))
    assert [i for i, c in enumerate(engine.grid.output.frame) if any(c)] == [bulb]


def test_white_drawing_stays_within_the_current_limit():
    engine = make_engine()
    engine.handle({"cmd": "light", "brightness": 255})
    push(engine, ["#FFFFFF"] * NUM_PIXELS)
    assert engine.grid.limiter_scale < 1
    assert estimate_amps(engine.grid.output.frame) <= engine.cfg.max_amps + 1e-6


def test_drawing_holds_until_the_mode_changes_and_can_be_picked_again():
    engine = make_engine()
    push(engine, frame_with(3))
    for _ in range(200):
        engine.render(0.025)
    engine.handle({"cmd": "light", "brightness": 50, "color": "00ff00"})
    engine.render(0.025)
    assert engine.showing is Showing.DRAWING and engine.grid.hex_pixels() == frame_with(3)
    engine.handle({"cmd": "light", "effect": "fire"})
    engine.render(0.025)
    assert engine.showing is Showing.EFFECT
    engine.handle({"cmd": "mode", "mode": "drawing"})
    engine.render(0.025)
    assert engine.grid.hex_pixels() == frame_with(3)


def test_drawing_switches_the_display_on_and_home_assistant_sees_it():
    engine = make_engine()
    engine.handle({"cmd": "mode", "mode": "off"})
    push(engine, frame_with(0))
    state = mqtt.state_messages(engine.cfg, engine)
    assert state["ledgrid/mode/state"] == state["ledgrid/showing/state"] == "drawing"
    assert json.loads(state["ledgrid/light/state"])["state"] == "ON"


def test_drawing_survives_a_restart():
    engine = make_engine()
    push(engine, frame_with(7, color="#12AB9F"))
    other = make_engine()
    other.restore(json.loads(json.dumps(engine.snapshot())))
    other.render(0.025)
    assert other.showing is Showing.DRAWING
    assert other.grid.hex_pixels() == frame_with(7, color="#12AB9F")


def test_damaged_saved_drawing_is_ignored():
    engine = make_engine()
    engine.restore({"mode": "drawing", "drawing": ["#FF0000"]})
    engine.render(0.025)
    assert engine.grid.hex_pixels() == [BLACK] * NUM_PIXELS


# ---- the request body ----------------------------------------------------------

def test_hex_case_does_not_matter():
    assert parse_frame(json.dumps({"pixels": ["#aBcDeF"] * 150}).encode()) == [(171, 205, 239)] * 150


@pytest.mark.parametrize("body", [
    b"", b"nope", b"\xff\xfe", b"[]", b"{}", b'{"pixels": "red"}',
    json.dumps({"pixels": [BLACK] * 149}).encode(),
    json.dumps({"pixels": [BLACK] * 151}).encode(),
    *(json.dumps({"pixels": [BLACK] * 149 + [bad]}).encode()
      for bad in ("#12345", "#GG0000", "FF0000", "#FF0000\n", "#+10000", None, 5, ["#FF0000"])),
])
def test_bad_bodies_are_refused(body):
    with pytest.raises(ValueError):
        parse_frame(body)


# ---- over HTTP -----------------------------------------------------------------

@pytest.fixture
def served(tmp_path):
    """An API with a display loop behind it, as the daemon runs them."""
    engine = make_engine()
    api = FrameApi(0, Drawings(tmp_path / "drawings.json"))
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            api.apply(engine)
            engine.render(0.01)
            api.answer(engine)
            time.sleep(0.005)

    thread = threading.Thread(target=loop)
    thread.start()
    yield engine, f"http://127.0.0.1:{api.port}"
    stop.set()
    thread.join()
    api.stop()


def call(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    try:
        reply = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as err:
        reply = err
    with reply:
        assert reply.headers["Content-Type"] == "application/json"
        return reply.status, json.loads(reply.read())


def test_post_then_get_returns_what_was_sent(served):
    _, url = served
    diagonal = frame_with(*(i * COLS + i for i in range(10)))
    assert call(url + "/frame", {"pixels": diagonal}) == (200, {"ok": True})
    assert call(url + "/frame") == (200, {"pixels": diagonal, "mode": "drawing"})


def test_get_reports_other_modes(served):
    _, url = served
    status, data = call(url + "/frame")
    assert status == 200 and data["mode"] == "effect" and len(data["pixels"]) == NUM_PIXELS


def test_bad_frame_gets_400_and_changes_nothing(served):
    engine, url = served
    status, data = call(url + "/frame", {"pixels": ["#FF0000"] * 3})
    assert status == 400 and "150" in data["error"]
    assert engine.showing is Showing.EFFECT


def test_an_alarm_stays_in_front_and_the_reply_says_so(served):
    engine, url = served
    engine.handle({"cmd": "alert", "state": "ON"})
    assert call(url + "/frame", {"pixels": frame_with(0)}) == (
        200, {"ok": True, "covered_by": "alarm"})
    assert call(url + "/frame")[1]["mode"] == "alarm"
    engine.handle({"cmd": "alert", "state": "OFF"})
    time.sleep(0.1)
    assert call(url + "/frame")[1] == {"pixels": frame_with(0), "mode": "drawing"}


def test_unknown_path_and_oversized_body(served):
    _, url = served
    assert call(url + "/")[0] == 404
    assert call(url + "/other", {"pixels": []})[0] == 404
    assert call(url + "/frame", {"pixels": ["#FF0000"] * 10000})[0] == 400


def test_no_display_loop_gives_503_not_a_hang(tmp_path):
    api = FrameApi(0, Drawings(tmp_path / "drawings.json"))
    try:
        assert call(f"http://127.0.0.1:{api.port}/frame")[0] == 503
    finally:
        api.stop()


def test_port_zero_switches_it_off(tmp_path):
    assert open_api(0, Drawings(tmp_path / "drawings.json")) is None


# ---- saved drawings --------------------------------------------------------------

def test_save_list_show_and_delete(served):
    engine, url = served
    heart = frame_with(1, 2, color="#ff00aa")
    status, data = call(url + "/drawings", {"pixels": heart, "name": "  My \n heart "})
    saved = data["drawing"]
    assert status == 200 and saved["name"] == "My heart"
    assert saved["pixels"] == frame_with(1, 2, color="#FF00AA")
    assert engine.showing is Showing.EFFECT            # saving does not change the display
    second = call(url + "/drawings", {"pixels": frame_with(9)})[1]["drawing"]
    assert second["name"] == "Drawing 1"
    assert call(url + "/drawings") == (200, {"drawings": [second, saved]})

    assert call(f"{url}/drawings/{saved['id']}/show", {}) == (200, {"ok": True})
    assert call(url + "/frame")[1] == {"pixels": saved["pixels"], "mode": "drawing"}

    assert call(f"{url}/drawings/{saved['id']}/delete", {}) == (200, {"ok": True})
    assert call(f"{url}/drawings/{saved['id']}/delete", {})[0] == 404
    assert call(f"{url}/drawings/{saved['id']}/show", {})[0] == 404
    assert call(url + "/drawings")[1]["drawings"] == [second]


def test_post_without_a_body_works(served):
    _, url = served
    saved = call(url + "/drawings", {"pixels": frame_with(0)})[1]["drawing"]
    request = urllib.request.Request(f"{url}/drawings/{saved['id']}/show", method="POST")
    with urllib.request.urlopen(request, timeout=5) as reply:
        assert json.loads(reply.read()) == {"ok": True}


@pytest.mark.parametrize("body", [
    {}, [], {"pixels": ["#FF0000"] * 3}, {"pixels": [BLACK] * 150},
    {"pixels": ["#FF0000"] * 150, "name": 5}, {"pixels": ["#FF0000"] * 150, "name": "x" * 41},
])
def test_bad_saves_are_refused(served, body):
    _, url = served
    status, data = call(url + "/drawings", body)
    assert status == 400 and data["error"]
    assert call(url + "/drawings")[1] == {"drawings": []}


def test_saving_twice_keeps_one_and_a_name_renames_it(tmp_path):
    store = Drawings(tmp_path / "d.json")
    first = store.save(frame_with(1))
    assert store.save(frame_with(1)) == first
    renamed = store.save(frame_with(1), "Dot")
    assert renamed == {**first, "name": "Dot"} and store.all() == [renamed]


def test_a_taken_name_gets_a_number_instead_of_replacing(tmp_path):
    store = Drawings(tmp_path / "d.json")
    for i in range(3):
        store.save(frame_with(i), "Dot")
    assert [d["name"] for d in store.all()] == ["Dot (3)", "Dot (2)", "Dot"]


def test_drawings_are_on_disk_and_limited(tmp_path):
    path = tmp_path / "new" / "d.json"
    store = Drawings(path)
    for i in range(MAX_DRAWINGS):
        store.save(frame_with(i))
    with pytest.raises(DrawingsFull):
        store.save(frame_with(MAX_DRAWINGS))
    assert Drawings(path).all() == store.all() and len(store.all()) == MAX_DRAWINGS


def test_a_failed_write_changes_nothing(tmp_path, monkeypatch):
    store = Drawings(tmp_path / "d.json")
    kept = store.save(frame_with(0))
    monkeypatch.setattr("ledgrid.drawings.os.fsync", lambda fd: (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        store.save(frame_with(1))
    assert store.all() == [kept]


def test_a_damaged_file_is_kept_aside(tmp_path):
    path = tmp_path / "d.json"
    path.write_text("[{", encoding="utf-8")
    store = Drawings(path)
    store.save(frame_with(0))
    assert (tmp_path / "d.damaged.json").read_text(encoding="utf-8") == "[{"
    assert len(Drawings(path).all()) == 1


def test_a_slow_state_save_does_not_freeze_the_display(tmp_path, monkeypatch):
    from ledgrid import daemon
    gaps, saved = [], []

    def render(self, dt, real=Engine.render):
        gaps.append(dt)
        real(self, dt)

    def slow_save(path, data):
        time.sleep(0.6)
        saved.append(data)

    monkeypatch.setattr(Engine, "render", render)
    monkeypatch.setattr(daemon, "save_state", slow_save)
    daemon.run(Config(state_file=str(tmp_path / "state.json"), api_port=0, control_port=0),
               use_mqtt=False, headless=True, seconds=1.0)
    assert len(saved) >= 2 and max(gaps) < 0.4


# ---- the Saved drawing dropdown in Home Assistant --------------------------------

def test_dropdown_shows_a_saved_drawing_and_follows_the_display(tmp_path):
    store = Drawings(tmp_path / "d.json")
    cfg = Config()
    engine = Engine(cfg, Grid(NullOutput()), saved=store)

    def state(key):
        return mqtt.state_messages(cfg, engine)[f"ledgrid/saved_drawing/{key}"]

    assert (state("state"), state("available")) == ("None", "offline")
    store.save(frame_with(1), "Dot")
    store.save(frame_with(2), "Other")
    assert (state("state"), state("available")) == ("None", "online")
    options = mqtt.discovery(cfg, ["fire"], store.names())[mqtt.saved_drawing_topic(cfg)]["options"]
    assert options == ["Other", "Dot"]

    assert "ledgrid/saved_drawing/set" in mqtt.command_topics(cfg)
    engine.handle({"cmd": "mode", "mode": "off"})
    assert engine.handle(mqtt.parse_command(cfg, "ledgrid/saved_drawing/set", "Dot")) is None
    engine.render(0.025)
    assert engine.grid.hex_pixels() == frame_with(1) and state("state") == "Dot"
    push(engine, frame_with(5))                        # a drawing that is not saved
    assert state("state") == "None"
    engine.handle({"cmd": "saved_drawing", "name": "Dot"})
    engine.handle({"cmd": "light", "effect": "fire"})
    assert state("state") == "None"
    assert "gone" in engine.handle({"cmd": "saved_drawing", "name": "gone"})


def test_reading_does_not_wait_for_a_save(tmp_path):
    store = Drawings(tmp_path / "d.json")
    store.save(frame_with(1), "Dot")
    with store._lock:                                  # as if a write were under way
        assert store.named("Dot") and store.names() == ["Dot"] and store.all()


def test_home_assistant_gets_the_new_list_then_the_state(tmp_path, monkeypatch):
    """The whole daemon, with the broker replaced by a list."""
    from ledgrid import daemon
    sent = []

    class Client:
        def is_connected(self): return True
        def connect_async(self, *a, **k): pass
        def loop_start(self): pass
        def loop_stop(self): pass
        def disconnect(self): pass

        def publish(self, topic, payload, **k):
            sent.append((topic, payload))
            return self

        def wait_for_publish(self, timeout): pass

    real_init = mqtt.Bridge.__init__

    def init(self, *args):
        real_init(self, *args)
        self.client = Client()

    monkeypatch.setattr(mqtt.Bridge, "__init__", init)
    monkeypatch.setattr(daemon, "SETTLE_SECONDS", 0.2)
    cfg = Config(state_file=str(tmp_path / "state.json"), control_port=0, api_port=18766,
                 mqtt_host="broker.invalid")
    url = f"http://127.0.0.1:{cfg.api_port}"

    def use():
        time.sleep(0.4)
        call(url + "/frame", {"pixels": frame_with(1)})
        call(url + "/drawings", {"pixels": frame_with(1), "name": "Dot"})

    thread = threading.Thread(target=use)
    thread.start()
    daemon.run(cfg, headless=True, seconds=1.5)
    thread.join()
    topics = [t for t, _ in sent]
    listed = topics.index(mqtt.saved_drawing_topic(cfg))
    assert json.loads(sent[listed][1])["options"] == ["Dot"]
    assert ("ledgrid/saved_drawing/state", "Dot") in sent[listed:]
