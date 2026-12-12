"""Exercise ui/case.html in transient installed Chrome on a synthetic loopback server."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import time
import urllib.request

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
import uvicorn
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

UI_DIR = Path(__file__).resolve().parent
CASE_HTML = UI_DIR / "case.html"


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
            time.sleep(0.05)
        raise AssertionError(f"Browser condition timed out: {expression}")

    def key(self, name, code):
        for kind in ("keyDown", "keyUp"):
            self.call("Input.dispatchKeyEvent", type=kind, key=name, code=name, windowsVirtualKeyCode=code)


@contextmanager
def synthetic_loopback():
    state = {
        "mode": "normal",
        "failed_once": False,
        "api_requests": [],
    }
    app = FastAPI()

    @app.get("/rton-case")
    async def get_rton_case_page():
        return FileResponse(CASE_HTML, media_type="text/html")

    @app.get("/api/rton-case")
    async def get_rton_case_api(request: Request):
        state["api_requests"].append(dict(request.query_params))
        if state["mode"] == "empty":
            return {
                "case_label": "Synthetic Empty Horizons Case",
                "summary": "Synthetic fixture with no horizon rows.",
                "horizons": [],
            }
        if state["mode"] == "recover_503" and not state["failed_once"]:
            state["failed_once"] = True
            return JSONResponse({"detail": "Transient synthetic 503"}, status_code=503)
        return {
            "case_label": "Synthetic RTON Case A",
            "summary": "Synthetic nine-world aggregated plan evidence across horizons.",
            "horizons": [
                {"seconds": 0.4, "evaluated": 0, "possible": 0, "robust": 0, "unknown_anchors": 2},
                {"seconds": 0.8, "evaluated": 12, "possible": 7, "robust": 3, "unknown_anchors": 1},
                {"seconds": 1.2, "evaluated": 9, "possible": 5, "robust": 2, "unknown_anchors": 0},
            ],
        }

    @app.get("/")
    async def workstation_home():
        return HTMLResponse("<!doctype html><html lang='en'><body><h1>Workstation Overview</h1></body></html>")

    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, "Loopback server failed to start"
                time.sleep(0.03)
            yield f"http://127.0.0.1:{port}", state
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive(), "Loopback server did not stop"


@contextmanager
def installed_chrome(executable, directory):
    profile = directory / "chrome"
    command = [
        str(executable),
        "--headless=new",
        "--remote-debugging-port=0",
        f"--user-data-dir={profile}",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-sync",
        "--disable-default-apps",
        "--no-first-run",
        "--no-default-browser-check",
        "--proxy-server=http://127.0.0.1:9",
        "--proxy-bypass-list=127.0.0.1;localhost",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
        "about:blank",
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


def run_checks(chrome_path: Path):
    with TemporaryDirectory(prefix="tempo-063-ui-") as tmp:
        directory = Path(tmp)
        with synthetic_loopback() as (origin, state), installed_chrome(chrome_path, directory) as browser:
            browser.call("Page.enable")
            browser.call("Runtime.enable")
            browser.call("Network.enable")
            browser.call("Network.setCacheDisabled", cacheDisabled=True)
            browser.call("Network.setBlockedURLs", urls=["https://*", "http://fonts.*"])
            version = browser.call("Browser.getVersion")["product"]

            def resize(width, height):
                browser.call(
                    "Emulation.setDeviceMetricsOverride",
                    width=width,
                    height=height,
                    deviceScaleFactor=1,
                    mobile=width < 600,
                )

            def navigate(path, condition):
                res = browser.call("Page.navigate", url=f"{origin}{path}")
                assert not res.get("errorText"), res
                browser.until("document.readyState === 'complete'")
                browser.until(condition)

            # 1. Desktop (1440x900) normal synthetic payload, verifying query params are NOT sent to API
            resize(1440, 900)
            state["mode"] = "normal"
            navigate("/rton-case?episode=ignored&horizon=0.8", "document.querySelectorAll('#horizonList .horizon-card').length === 3")
            desktop = browser.js("""(() => {
                const cards = [...document.querySelectorAll('#horizonList .horizon-card')].map(c => ({
                    title: c.querySelector('.horizon-title')?.textContent,
                    badge: c.querySelector('.badge')?.textContent,
                    text: c.innerText,
                    rect: c.getBoundingClientRect().toJSON(),
                }));
                const navLinks = [...document.querySelectorAll('.top-nav .nav-link')].map(a => ({
                    href: a.getAttribute('href'),
                    text: a.textContent.trim(),
                    current: a.getAttribute('aria-current'),
                }));
                return {
                    title: document.getElementById('caseTitle')?.textContent,
                    summary: document.getElementById('caseSummary')?.textContent,
                    bodyText: document.body.innerText,
                    errorHidden: document.getElementById('caseErrorBanner')?.hidden,
                    unavailableHidden: document.getElementById('unavailableState')?.hidden,
                    scrollWidth: document.documentElement.scrollWidth,
                    innerWidth: window.innerWidth,
                    cards,
                    navLinks,
                };
            })()""")
            assert desktop["title"] == "Synthetic RTON Case A", desktop
            assert desktop["errorHidden"] is True and desktop["unavailableHidden"] is True
            assert desktop["scrollWidth"] <= 1440, desktop
            assert "nominal" not in desktop["bodyText"].lower(), "Existential E must not be labeled nominal"
            assert "Works in at least one modeled case" in desktop["bodyText"]
            assert "Works in all nine" in desktop["bodyText"]
            assert "Counts unresolved anchors, not plans" in desktop["bodyText"]
            c0 = desktop["cards"][0]
            assert c0["title"] == "0.4 s" and c0["badge"] == "No eligible plans", c0
            assert "unavailable" not in c0["text"].lower() and "failed" not in c0["text"].lower(), c0

            # Keyboard focus check
            browser.js("document.querySelector('.top-nav .nav-link').focus()")
            browser.key("Tab", 9)
            focus_ok = browser.js("document.activeElement?.matches('.nav-link:focus-visible')")
            assert focus_ok, "Expected visible keyboard focus on workstation nav link"

            # 2. Empty horizons treated as unavailable
            state["mode"] = "empty"
            navigate("/rton-case", "!document.getElementById('unavailableState').hidden")
            empty_check = browser.js("""({
                errorHidden: document.getElementById('caseErrorBanner').hidden,
                unavailableHidden: document.getElementById('unavailableState').hidden,
                horizonsHidden: document.getElementById('horizonsSection').hidden,
                statusText: document.getElementById('caseStatusBanner').textContent,
            })""")
            assert empty_check["errorHidden"] is True
            assert empty_check["unavailableHidden"] is False
            assert empty_check["horizonsHidden"] is True
            assert "unavailable" in empty_check["statusText"].lower()

            # 3. HTTP 503 error + Retry recovery
            state["mode"] = "recover_503"
            state["failed_once"] = False
            navigate("/rton-case", "!document.getElementById('caseErrorBanner').hidden")
            assert "503" in browser.js("document.getElementById('caseErrorText').textContent")
            browser.js("document.getElementById('caseRetryBtn').click()")
            browser.until("document.getElementById('caseErrorBanner').hidden && document.querySelectorAll('#horizonList .horizon-card').length === 3")

            # 4. Narrow 390x844 viewport layout check
            resize(390, 844)
            state["mode"] = "normal"
            navigate("/rton-case", "document.querySelectorAll('#horizonList .horizon-card').length === 3")
            narrow = browser.js("""(() => {
                const cards = [...document.querySelectorAll('#horizonList .horizon-card')].map(c => c.getBoundingClientRect().toJSON());
                const refreshRect = document.getElementById('caseRefreshBtn').getBoundingClientRect().toJSON();
                return {
                    viewport: window.innerWidth,
                    scrollWidth: document.documentElement.scrollWidth,
                    refreshRight: refreshRect.right,
                    maxCardRight: Math.max(...cards.map(r => r.right)),
                    minCardLeft: Math.min(...cards.map(r => r.left)),
                };
            })()""")
            assert narrow["scrollWidth"] <= 390, narrow
            assert narrow["maxCardRight"] <= 390 and narrow["minCardLeft"] >= 0, narrow
            assert narrow["refreshRight"] <= 390, narrow

            # 5. Navigate back to workstation overview via top nav link
            browser.js("document.querySelector('.top-nav a[href=\"/\"]').click()")
            browser.until("location.pathname === '/' && document.body.innerText.includes('Workstation Overview')")

            # Verify zero query parameters sent to /api/rton-case across all requests
            assert all(q == {} for q in state["api_requests"]), state["api_requests"]

            errors = [
                ev["params"]["exceptionDetails"].get("text")
                for ev in browser.events
                if ev.get("method") == "Runtime.exceptionThrown"
            ]
            requests = [
                ev["params"]["request"]["url"]
                for ev in browser.events
                if ev.get("method") == "Network.requestWillBeSent"
            ]
            unexpected = sorted({u for u in requests if not u.startswith((origin, "data:", "blob:"))})
            assert not errors and not unexpected, (errors, unexpected)

            return {
                "browser": version,
                "desktop_viewport": {"width": 1440, "height": 900, "scrollWidth": desktop["scrollWidth"], "cards": len(desktop["cards"])},
                "narrow_viewport": narrow,
                "api_request_count": len(state["api_requests"]),
                "api_query_params_all_empty": True,
                "empty_horizons_unavailable": empty_check,
                "retry_503_recovered": True,
                "workstation_back_navigation": True,
                "keyboard_focus_visible": focus_ok,
                "runtime_exceptions": errors,
                "external_requests": unexpected,
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--chrome",
        type=Path,
        default=Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    )
    args = parser.parse_args()
    receipt = run_checks(args.chrome)
    print(json.dumps(receipt, indent=2))
