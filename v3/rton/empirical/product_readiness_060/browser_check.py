"""Exercise the workstation in installed Chrome with a synthetic loopback catalog."""

import argparse
from contextlib import contextmanager
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import urllib.request

from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]


class Browser:
    def __init__(self, websocket):
        self.websocket = websocket
        self.sequence = 0
        self.events = []

    def call(self, name, **params):
        self.sequence += 1
        self.websocket.send(json.dumps({"id": self.sequence, "method": name, "params": params}))
        while True:
            reply = json.loads(self.websocket.recv(timeout=15))
            if reply.get("id") == self.sequence:
                assert "error" not in reply, reply
                return reply.get("result", {})
            self.events.append(reply)

    def js(self, expression):
        result = self.call("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        assert "exceptionDetails" not in result, result.get("exceptionDetails")
        return result["result"].get("value")

    def until(self, expression, seconds=12):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                value = self.js(expression)
            except AssertionError as exc:
                if "Execution context was destroyed" not in str(exc):
                    raise
            else:
                if value:
                    return value
            time.sleep(0.06)
        raise AssertionError(f"Browser condition timed out: {expression}")

    def key(self, name, code):
        for kind in ("keyDown", "keyUp"):
            self.call("Input.dispatchKeyEvent", type=kind, key=name, code=name, windowsVirtualKeyCode=code)

    def shot(self, output, name):
        result = self.call("Page.captureScreenshot", format="png")
        (output / name).write_bytes(base64.b64decode(result["data"]))


@contextmanager
def local_workstation(directory):
    os.environ["TEMPO_ENV_FILE"] = str(directory / "absent-settings")
    os.environ["TEMPO_ADMIN_KEY"] = "synthetic-test-only"
    os.environ["TEMPO_VIDEO_DIR"] = str(directory / "no-video")
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        os.environ.pop(key, None)

    from app import server
    from tempo.data.episode_catalog import EpisodeCatalog
    from tests.synthetic_fixture import create_synthetic_metrica_dir
    from v3.rton.empirical.product_readiness_060.workstation_app import create_app
    import uvicorn

    server.catalog = EpisodeCatalog(str(create_synthetic_metrica_dir(directory / "synthetic")))
    episodes = server.catalog.get_manifest()
    workstation = uvicorn.Server(uvicorn.Config(create_app(), log_level="warning", access_log=False))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = Thread(target=workstation.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not workstation.started:
                assert thread.is_alive() and time.monotonic() < deadline, "Loopback app failed to start"
                time.sleep(0.03)
            yield f"http://127.0.0.1:{port}", episodes
        finally:
            workstation.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive(), "Loopback app did not stop"


@contextmanager
def installed_chrome(executable, directory):
    profile = directory / "chrome"
    command = [
        str(executable), "--headless=new", "--remote-debugging-port=0",
        f"--user-data-dir={profile}", "--disable-background-networking", "--disable-component-update",
        "--disable-sync", "--disable-default-apps", "--no-first-run", "--no-default-browser-check",
        "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost", "about:blank",
    ]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port_file = profile / "DevToolsActivePort"
        deadline = time.monotonic() + 15
        while not port_file.is_file():
            assert process.poll() is None and time.monotonic() < deadline, "Local Chrome failed to start"
            time.sleep(0.03)
        port = int(port_file.read_text(encoding="ascii").splitlines()[0])
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/json", timeout=5) as response:
            page = next(target for target in json.load(response) if target["type"] == "page")
        with connect(page["webSocketDebuggerUrl"], proxy=None, max_size=5_000_000) as websocket:
            browser = Browser(websocket)
            try:
                yield browser
            finally:
                try:
                    browser.call("Browser.close")
                except ConnectionClosed:
                    if process.poll() is None:
                        process.wait(timeout=8)
        process.wait(timeout=8)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=8)


SET_CONTROL = """
(id, value) => {
    const el = document.getElementById(id);
    el.value = value;
    el.dispatchEvent(new Event('change', {bubbles:true}));
}
"""
CONTRAST = r"""
(id) => {
    const element = document.getElementById(id);
    const rgb = (value) => value.match(/[\d.]+/g).map(Number);
    const luminance = (colors) => colors.slice(0, 3).map(channel => channel / 255)
        .map(x => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4)
        .reduce((total, x, i) => total + x * [.2126, .7152, .0722][i], 0);
    const fg = luminance(rgb(getComputedStyle(element).color));
    let bg = element;
    while (bg && rgb(getComputedStyle(bg).backgroundColor)[3] === 0) bg = bg.parentElement;
    const back = luminance(rgb(getComputedStyle(bg || document.body).backgroundColor));
    return (Math.max(fg, back) + .05) / (Math.min(fg, back) + .05);
}
"""


def check(browser, origin, episodes, output):
    first, second = (ep["id"] for ep in episodes)
    browser.call("Page.enable")
    browser.call("Runtime.enable")
    browser.call("Network.enable")
    browser.call("Network.setCacheDisabled", cacheDisabled=True)
    browser.call("Network.setBlockedURLs", urls=["https://*", "http://fonts.*"])
    version = browser.call("Browser.getVersion")["product"]
    browser.call("Page.addScriptToEvaluateOnNewDocument", source="""
        (() => {
            const mode = new URL(location.href).searchParams.get('fixture');
            if (!mode) return;
            const realFetch = window.fetch.bind(window);
            let failed = false;
            window.fetch = (input, ...args) => {
                if (input === '/api/episodes' && mode === 'empty')
                    return Promise.resolve(Response.json({episodes: []}));
                if (input === '/api/episodes' && mode === 'recover' && !failed) {
                    failed = true;
                    return Promise.resolve(new Response(null, {status: 503}));
                }
                return realFetch(input, ...args);
            };
        })();
    """)

    def size(width, height):
        browser.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

    def route(url, condition):
        result = browser.call("Page.navigate", url=f"{origin}{url}")
        assert not result.get("errorText"), result
        path = url.split("?")[0]
        browser.until(f"location.pathname === {json.dumps(path)} && document.readyState === 'complete'")
        browser.until(condition)

    def select(id, value):
        browser.js(f"({SET_CONTROL})({json.dumps(id)}, {json.dumps(value)})")

    size(1440, 900)
    route(f"/warroom?episode={second}", f"document.querySelector('#warroomCanvasId').textContent.includes('{second.upper()}')")
    browser.js("document.querySelector('#warroomHorizon').focus()")
    browser.key("Tab", 9)
    assert browser.js("document.activeElement.id") == "warroomSeed"
    assert browser.js("document.activeElement.matches(':focus-visible')")
    contrast = browser.js(f"({CONTRAST})('warroomHorizon')")
    assert contrast >= 4.5, contrast
    select("warroomSimMode", "reactive_target_position")
    select("warroomPolicyMode", "reactive_balanced_cover")
    select("warroomInputX", "86.5")
    select("warroomHorizon", "2")
    browser.js("document.querySelector('#applyWarRoomBtn').click()")
    scenario = browser.until("location.pathname === '/matches' && window.TempoMatchCenter?.getState().activeScenario")
    assert scenario["episode_id"] == second and scenario["horizon_frames"] == 50, (
        scenario["episode_id"], scenario["horizon_frames"]
    )
    assert scenario["action_type"] == "reactive_target_position", scenario["action_type"]
    scenario_id = scenario["scenario_id"]
    browser.shot(output, "matches_synthetic_desktop.png")

    route(f"/coach?episode={second}&scenario_id={scenario_id}", "!document.querySelector('#coachSendBtn').disabled && document.querySelector('#coachInitTitle').textContent.includes('ep_02')")
    browser.js("document.querySelector('#coachInputText').value = 'What changed in this scenario?'; document.querySelector('#coachSendBtn').click()")
    browser.until(f"document.querySelector('#coachChatStream').textContent.includes('{scenario_id}')")
    select("coachEpisodeSelect", first)
    browser.until(f"document.querySelector('#coachInitTitle').textContent.includes('{first}')")

    directions = []
    for episode_id in [first, second]:
        route(f"/replay?episode={episode_id}&frame=40", f"window.tempoEpisode?.episode_id === '{episode_id}' && !document.querySelector('#tempoEpisodes').disabled")
        position = browser.js("window.__viewer.state.pos")
        assert position == 40
        browser.js("document.querySelector('#stepFwdBtn').click()")
        assert browser.js("window.__viewer.state.pos") == position + 1
        browser.js("document.querySelector('#stepBackBtn').click()")
        assert browser.js("window.__viewer.state.pos") == position
        browser.js("document.querySelector('#playBtn').click()")
        browser.until("window.__viewer.state.pos > 41")
        browser.js("document.querySelector('#playBtn').click()")
        assert browser.js("!window.__viewer.state.playing")
        directions.append(browser.js("window.tempoEpisode.attacking_team"))
    assert set(directions) == {"Home", "Away"}
    browser.shot(output, "skillcorner_synthetic_desktop.png")

    size(390, 844)
    reflow = {}
    for name, condition in (("warroom", "#warroomEpisodeSelect"), ("coach", "#coachEpisodeSelect"),
                            ("matches", "#episodeSelect"), ("replay", "#tempoEpisodes")):
        route(f"/{name}?episode={second}", f"!document.querySelector('{condition}')?.disabled")
        reflow[name] = browser.js(
            f"""(() => {{
                const control = document.querySelector('{condition}');
                const bounds = control.getBoundingClientRect();
                return {{viewport: innerWidth, scroll_width: document.documentElement.scrollWidth,
                    selector_visible: bounds.width > 0 && bounds.right > 0 && bounds.left < innerWidth}};
            }})()"""
        )
        assert reflow[name]["scroll_width"] <= 390 and reflow[name]["selector_visible"], reflow[name]
    browser.shot(output, "skillcorner_synthetic_narrow.png")
    route("/replay?fixture=empty", "document.querySelector('#tempoStatus').textContent.includes('No episodes')")
    assert browser.js("document.querySelector('#tempoStatus').getAttribute('role')") == "status"
    assert browser.js("document.querySelector('#tempoEpisodes').disabled")
    route("/replay?fixture=recover", "document.querySelector('#tempoStatus').textContent.includes('503')")
    browser.js("document.querySelector('#tempoRetry').click()")
    browser.until("window.tempoEpisode && !document.querySelector('#tempoEpisodes').disabled")
    errors = [event["params"]["exceptionDetails"].get("text") for event in browser.events
              if event.get("method") == "Runtime.exceptionThrown"]
    requests = [event["params"]["request"]["url"] for event in browser.events
                if event.get("method") == "Network.requestWillBeSent"]
    unexpected = sorted({url for url in requests if not url.startswith((origin, "data:", "blob:"))})
    assert not errors and not unexpected, (errors, unexpected)
    return {"browser": version, "scenario_id": scenario_id, "horizon_frames": scenario["horizon_frames"],
            "warroom_horizon_contrast": round(contrast, 2), "keyboard_visible_focus": True,
            "replay_attacking_teams": directions, "narrow_layout": reflow,
            "replay_accessible_empty_catalog": True, "replay_catalog_error_retry": True,
            "runtime_exceptions": errors, "external_requests": unexpected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=False)
    with TemporaryDirectory(prefix="tempo-060-browser-") as temporary:
        directory = Path(temporary)
        with local_workstation(directory) as (origin, episodes), installed_chrome(args.chrome, directory) as browser:
            result = check(browser, origin, episodes, args.output)
    (args.output / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
