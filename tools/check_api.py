"""Check the frame API from any device on the tailnet. Needs only Python.

    python tools/check_api.py https://ledboard.<tailnet>.ts.net

Shows three frames, a few seconds each, so you can check them on the real grid,
and checks that GET /frame returns what was sent. Then it saves a test drawing,
shows it and deletes it again. Your own saved drawings are not touched.
"""

import json
import sys
import time
import urllib.error
import urllib.request

COLS, ROWS = 15, 10
RED, OFF = "#FF0000", "#000000"
FRAMES = [
    ("all red", [RED] * (COLS * ROWS)),
    ("only the top-left corner", [RED] + [OFF] * (COLS * ROWS - 1)),
    ("a diagonal from the top-left corner down to the right",
     [RED if x == y else OFF for y in range(ROWS) for x in range(COLS)]),
]


def call(url: str, body: dict | None = None) -> tuple[int, dict, float]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    start = time.monotonic()
    try:
        reply = urllib.request.urlopen(request, timeout=30)
    except urllib.error.HTTPError as err:
        reply = err
    with reply:
        return reply.status, json.loads(reply.read()), time.monotonic() - start


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    base = sys.argv[1].rstrip("/")
    url = base + "/frame"
    failed = False

    def check(name: str, ok: bool, took: float, detail: object = "") -> None:
        nonlocal failed
        failed |= not ok
        print(f"{'ok  ' if ok else 'FAIL'}  {name} ({took:.2f} s) {'' if ok else detail}")

    for name, pixels in FRAMES:
        status, data, took = call(url, {"pixels": pixels})
        check(f"POST {name}", status == 200 and data.get("ok") is True, took, (status, data))
        if data.get("covered_by"):
            print(f"      (hidden behind: {data['covered_by']})")
        status, data, took = call(url)
        check("GET returns it", status == 200 and data.get("pixels") == pixels
              and data.get("mode") == "drawing", took, (status, data.get("mode")))
        time.sleep(4)
    status, data, took = call(url, {"pixels": [RED] * 3})
    check("a wrong frame is refused with 400", status == 400, took, (status, data))

    # Colours nobody would draw, so this cannot be one of your own drawings.
    test = [f"#01{i:02X}02" for i in range(COLS * ROWS)]
    status, data, took = call(base + "/drawings", {"pixels": test, "name": "API check"})
    saved = data.get("drawing", {})
    check("save a drawing", status == 200 and saved.get("pixels") == test, took, (status, data))
    if saved:
        status, data, took = call(base + "/drawings")
        check("it is in the list", saved in data.get("drawings", []), took, status)
        status, data, took = call(f"{base}/drawings/{saved['id']}/show", {})
        check("show it", status == 200, took, (status, data))
        status, data, took = call(f"{base}/drawings/{saved['id']}/delete", {})
        check("delete it", status == 200, took, (status, data))
        call(url, {"pixels": FRAMES[-1][1]})
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
