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


def setup_browser(browser):
    browser.call("Page.enable")
    browser.call("Runtime.enable")
    browser.call("Network.enable")
    browser.call("Network.setCacheDisabled", cacheDisabled=True)
    browser.call("Network.setBlockedURLs", urls=["https://*", "http://fonts.*"])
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


def run_before(browser, origin, episodes, output):
    first, second = (ep["id"] for ep in episodes)
    setup_browser(browser)
    version = browser.call("Browser.getVersion")["product"]

    def size(width, height):
        browser.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

    def route(url, condition):
        from app import server
        server.rate_limiter._history.clear()
        result = browser.call("Page.navigate", url=f"{origin}{url}")
        assert not result.get("errorText"), result
        path = url.split("?")[0]
        query = url.split("?", 1)[1] if "?" in url else ""
        query_check = f" && location.search.includes({json.dumps(query)})" if query else ""
        browser.until(f"location.pathname === {json.dumps(path)}{query_check} && document.readyState === 'complete'")
        browser.until(condition)

    size(1440, 900)
    route(f"/matches?episode={second}", f"window.TempoMatchCenter?.getState().activeEpisodeId === '{second}' && window.TempoMatchCenter?.getState().data")
    time.sleep(0.2)
    matches_info = browser.js("""(() => ({
        hasUpstreamLink: !!document.getElementById('upstreamReplayLink'),
        usesSkillCornerCore: !!window.SkillCornerReplayCore,
        frame: Math.floor(window.TempoMatchCenter.getState().currentFrame),
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        canvasRect: document.getElementById('pitchCanvas')?.getBoundingClientRect().toJSON()
    }))()""")
    browser.shot(output, "matches_before_desktop.png")

    route(f"/replay?episode={second}&frame=40", f"window.tempoEpisode?.episode_id === '{second}' && !document.querySelector('#tempoEpisodes').disabled")
    time.sleep(0.2)
    replay_info = browser.js("""(() => ({
        pos: window.__viewer?.state?.pos,
        fps: window.__viewer?.state?.fps,
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth,
        canvasRect: document.getElementById('pitchCanvas')?.getBoundingClientRect().toJSON()
    }))()""")
    browser.shot(output, "replay_before_desktop.png")

    size(390, 844)
    route(f"/matches?episode={second}", f"window.TempoMatchCenter?.getState().activeEpisodeId === '{second}'")
    time.sleep(0.2)
    matches_narrow = browser.js("({viewport: innerWidth, scroll_width: document.documentElement.scrollWidth})")
    browser.shot(output, "matches_before_narrow.png")

    route(f"/replay?episode={second}&frame=40", f"window.tempoEpisode?.episode_id === '{second}' && !document.querySelector('#tempoEpisodes').disabled")
    time.sleep(0.2)
    replay_narrow = browser.js("({viewport: innerWidth, scroll_width: document.documentElement.scrollWidth})")
    browser.shot(output, "replay_before_narrow.png")

    errors = [event["params"]["exceptionDetails"].get("text") for event in browser.events
              if event.get("method") == "Runtime.exceptionThrown"]
    requests = [event["params"]["request"]["url"] for event in browser.events
                if event.get("method") == "Network.requestWillBeSent"]
    unexpected = sorted({url for url in requests if not url.startswith((origin, "data:", "blob:"))})
    assert not errors and not unexpected, (errors, unexpected)
    return {
        "mode": "before",
        "browser": version,
        "matches_desktop": matches_info,
        "replay_desktop": replay_info,
        "matches_narrow": matches_narrow,
        "replay_narrow": replay_narrow,
        "runtime_exceptions": errors,
        "external_requests": unexpected,
    }


def run_after(browser, origin, episodes, output):
    first, second = (ep["id"] for ep in episodes)
    setup_browser(browser)
    version = browser.call("Browser.getVersion")["product"]

    def size(width, height):
        browser.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

    def route(url, condition):
        from app import server
        server.rate_limiter._history.clear()
        result = browser.call("Page.navigate", url=f"{origin}{url}")
        assert not result.get("errorText"), result
        path = url.split("?")[0]
        query = url.split("?", 1)[1] if "?" in url else ""
        query_check = f" && location.search.includes({json.dumps(query)})" if query else ""
        browser.until(f"location.pathname === {json.dumps(path)}{query_check} && document.readyState === 'complete'")
        browser.until(condition)

    def select(id, value):
        browser.js(f"({SET_CONTROL})({json.dumps(id)}, {json.dumps(value)})")

    size(1440, 900)
    # 1. War Room -> Match Center 50-frame reactive scenario handoff
    route(f"/warroom?episode={second}", f"document.querySelector('#warroomCanvasId').textContent.includes('{second.upper()}')")
    time.sleep(0.15)
    browser.shot(output, "warroom_after_desktop.png")
    select("warroomSimMode", "reactive_target_position")
    select("warroomPolicyMode", "reactive_balanced_cover")
    select("warroomInputX", "86.5")
    select("warroomHorizon", "2")
    browser.js("document.querySelector('#applyWarRoomBtn').click()")
    scenario = browser.until("location.pathname === '/matches' && window.TempoMatchCenter?.getState().activeScenario")
    assert scenario["episode_id"] == second and scenario["horizon_frames"] == 50, scenario
    scenario_id = scenario["scenario_id"]

    # Wait for Match Center integrated replay to render
    browser.until("window.TempoMatchCenter?.getState().replay && !document.querySelector('#playTimelineBtn').disabled")
    time.sleep(0.2)

    # Verify integrated SkillCorner-style replay controls in Match Center
    mc_state0 = browser.js("""(() => {
        const st = window.TempoMatchCenter.getState();
        return {
            hasUpstreamLink: !!document.getElementById('upstreamReplayLink'),
            usesSharedEngine: Boolean(window.SkillCornerReplayCore && st.replay && st.replay.usesSkillCornerCore()),
            episodeId: st.activeEpisodeId,
            frame: Math.floor(st.currentFrame),
            scenarioId: st.activeScenario?.scenario_id,
            horizonFrames: st.activeScenario?.horizon_frames,
            clockText: document.getElementById('matchClock')?.textContent,
            hudClockText: document.getElementById('pitchHudClock')?.textContent,
            hudMetaText: document.getElementById('pitchHudMeta')?.textContent,
            frameLabel: document.getElementById('frameLabel')?.textContent,
            sportscodeHref: document.getElementById('exportSportscodeLink')?.getAttribute('href'),
            focusedReplayHref: document.getElementById('focusedReplayLink')?.getAttribute('href')
        };
    })()""")
    assert not mc_state0["hasUpstreamLink"], "Floating experimental /replay banner should be removed from Match Center"
    assert mc_state0["usesSharedEngine"], "Match Center should use shared SkillCorner replay engine"
    assert scenario_id in (mc_state0["sportscodeHref"] or ""), mc_state0["sportscodeHref"]
    assert f"/replay?episode={second}" in (mc_state0["focusedReplayHref"] or ""), mc_state0["focusedReplayHref"]
    browser.shot(output, "matches_after_desktop.png")
    browser.js("document.querySelector('#pitchScrubber')?.scrollIntoView({block:'center'})")
    time.sleep(0.1)
    browser.shot(output, "matches_after_transport_desktop.png")
    browser.js("window.scrollTo(0, 0)")

    # Test Step forward/back, Scrubber, Overlay toggle, Keyboard shortcuts & Play/Pause in Match Center
    f0 = mc_state0["frame"]
    browser.js("document.querySelector('#stepForwardBtn').click()")
    f_fwd = browser.js("Math.floor(window.TempoMatchCenter.getState().currentFrame)")
    assert f_fwd == f0 + 1, (f0, f_fwd)
    browser.js("document.querySelector('#stepBackBtn').click()")
    f_back = browser.js("Math.floor(window.TempoMatchCenter.getState().currentFrame)")
    assert f_back == f0, (f0, f_back)

    # Toggle Voronoi overlay on and verify state updates
    browser.js("document.querySelector('.layer-btn[data-layer=\"voronoi\"]').click()")
    assert browser.js("window.TempoMatchCenter.getState().layers.voronoi === true")
    browser.js("document.querySelector('.layer-btn[data-layer=\"voronoi\"]').click()")
    assert browser.js("window.TempoMatchCenter.getState().layers.voronoi === false")

    # Test scrubber input
    browser.js("const s = document.getElementById('pitchScrubber'); s.value = '40'; s.dispatchEvent(new Event('input', {bubbles:true}));")
    assert browser.js("Math.floor(window.TempoMatchCenter.getState().currentFrame)") == 40

    # Test keyboard focus & Play/Pause
    browser.js("document.querySelector('#stepBackBtn').focus()")
    browser.key("Tab", 9)
    assert browser.js("document.activeElement.id === 'playTimelineBtn' && document.activeElement.matches(':focus-visible')")
    browser.js("document.querySelector('#playTimelineBtn').click()")
    browser.until("Math.floor(window.TempoMatchCenter.getState().currentFrame) > 41")
    browser.js("document.querySelector('#playTimelineBtn').click()")
    assert browser.js("!window.TempoMatchCenter.getState().isPlaying")

    # Test both attacking directions in Match Center (first = Away attacking, second = Home attacking)
    mc_dirs = []
    for ep_id in (first, second):
        route(f"/matches?episode={ep_id}", f"window.TempoMatchCenter?.getState().activeEpisodeId === '{ep_id}' && window.TempoMatchCenter?.getState().data")
        mc_dirs.append(browser.js("window.TempoMatchCenter.getState().data.attacking_team"))
    assert set(mc_dirs) == {"Home", "Away"}, mc_dirs

    # 2. Coach handoff
    route(f"/coach?episode={second}&scenario_id={scenario_id}", f"!document.querySelector('#coachSendBtn').disabled && document.querySelector('#coachInitTitle').textContent.includes('{second}')")
    browser.js("document.querySelector('#coachInputText').value = 'What changed in this scenario?'; document.querySelector('#coachSendBtn').click()")
    browser.until(f"document.querySelector('#coachChatStream').textContent.includes('{scenario_id}')")
    select("coachEpisodeSelect", first)
    browser.until(f"document.querySelector('#coachInitTitle').textContent.includes('{first}')")

    # 3. Focused /replay backward compatibility + both attacking directions
    replay_dirs = []
    for ep_id in (first, second):
        route(f"/replay?episode={ep_id}&frame=40", f"window.tempoEpisode?.episode_id === '{ep_id}' && !document.querySelector('#tempoEpisodes').disabled")
        pos = browser.js("window.__viewer.state.pos")
        assert pos == 40
        browser.js("document.querySelector('#stepFwdBtn').click()")
        assert browser.js("window.__viewer.state.pos") == 41
        browser.js("document.querySelector('#stepBackBtn').click()")
        assert browser.js("window.__viewer.state.pos") == 40
        browser.js("document.querySelector('#playBtn').click()")
        browser.until("window.__viewer.state.pos > 41")
        browser.js("document.querySelector('#playBtn').click()")
        assert browser.js("!window.__viewer.state.playing")
        replay_dirs.append(browser.js("window.tempoEpisode.attacking_team"))
    assert set(replay_dirs) == {"Home", "Away"}
    browser.shot(output, "replay_after_desktop.png")

    route(f"/structure?episode={second}", "Boolean(window.SkillCornerReplayCore && document.querySelector('#structurePitchCanvas'))")
    time.sleep(0.15)
    browser.shot(output, "structure_after_desktop.png")

    # 4. Narrow 390px layout check across routes
    size(390, 844)
    reflow = {}
    for name, condition in (("warroom", "#warroomEpisodeSelect"), ("coach", "#coachEpisodeSelect"),
                            ("matches", "#episodeSelect"), ("replay", "#tempoEpisodes")):
        route(f"/{name}?episode={second}", f"!document.querySelector('{condition}')?.disabled")
        time.sleep(0.15)
        reflow[name] = browser.js(
            f"""(() => {{
                const control = document.querySelector('{condition}');
                const bounds = control.getBoundingClientRect();
                return {{viewport: innerWidth, scroll_width: document.documentElement.scrollWidth,
                    selector_visible: bounds.width > 0 && bounds.right > 0 && bounds.left < innerWidth}};
            }})()"""
        )
        assert reflow[name]["scroll_width"] <= 390 and reflow[name]["selector_visible"], reflow[name]
        if name == "matches":
            browser.shot(output, "matches_after_narrow.png")
        elif name == "replay":
            browser.shot(output, "replay_after_narrow.png")

    # 5. Accessible empty & 503 retry in Match Center and Replay
    route("/matches?fixture=empty", "document.querySelector('#findingTitle')?.textContent.includes('No indexed episodes')")
    route("/matches?fixture=recover", "document.querySelector('#matchesErrorBanner')?.style.display === 'flex'")
    browser.js("document.querySelector('#matchesRetryBtn').click()")
    browser.until("window.TempoMatchCenter?.getState().data && document.querySelector('#matchesErrorBanner')?.style.display === 'none'")

    route("/replay?fixture=empty", "document.querySelector('#tempoStatus')?.textContent.includes('No episodes')")
    assert browser.js("document.querySelector('#tempoStatus')?.getAttribute('role')") == "status"
    assert browser.js("document.querySelector('#tempoEpisodes')?.disabled")
    route("/replay?fixture=recover", "document.querySelector('#tempoStatus')?.textContent.includes('503')")
    browser.js("document.querySelector('#tempoRetry').click()")
    browser.until("window.tempoEpisode && !document.querySelector('#tempoEpisodes').disabled")

    errors = [event["params"]["exceptionDetails"].get("text") for event in browser.events
              if event.get("method") == "Runtime.exceptionThrown"]
    requests = [event["params"]["request"]["url"] for event in browser.events
                if event.get("method") == "Network.requestWillBeSent"]
    unexpected = sorted({url for url in requests if not url.startswith((origin, "data:", "blob:"))})
    assert not errors and not unexpected, (errors, unexpected)
    return {
        "mode": "after",
        "browser": version,
        "scenario_id": scenario_id,
        "horizon_frames": scenario["horizon_frames"],
        "matches_state": mc_state0,
        "matches_attacking_teams": mc_dirs,
        "replay_attacking_teams": replay_dirs,
        "narrow_layout": reflow,
        "matches_empty_and_retry": True,
        "replay_empty_and_retry": True,
        "runtime_exceptions": errors,
        "external_requests": unexpected,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=["before", "after"], required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="tempo-062-browser-") as temporary:
        directory = Path(temporary)
        with local_workstation(directory) as (origin, episodes), installed_chrome(args.chrome, directory) as browser:
            if args.mode == "before":
                result = run_before(browser, origin, episodes, args.output)
            else:
                result = run_after(browser, origin, episodes, args.output)
    (args.output / "results.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
