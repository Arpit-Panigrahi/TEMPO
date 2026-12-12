"""Exercise the successor's real navigation and sealed projection with a synthetic replay."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[3]), str(HERE.parents[3] / "src")]
from v3.rton.empirical.product_readiness_062.browser_check import installed_chrome, local_workstation


def verify(directory, executable):
    import os
    os.environ["TEMPO_ENV_FILE"] = str(directory / "absent-settings")
    os.environ["TEMPO_ADMIN_KEY"] = "synthetic-test-only"
    from v3.rton.empirical.product_readiness_060 import workstation_app
    from v3.rton.empirical.product_readiness_063.workstation import create_app
    with patch.object(workstation_app, "create_app", create_app), local_workstation(directory) as (origin, _):
        with installed_chrome(executable, directory) as browser:
            for domain in ("Runtime", "Network", "Page"):
                browser.call(domain + ".enable")
            sizes = []
            for width in (1440, 390):
                browser.call("Emulation.setDeviceMetricsOverride", width=width, height=900,
                             deviceScaleFactor=1, mobile=False)
                browser.call("Page.navigate", url=origin + "/matches")
                browser.until("location.pathname === '/matches' && !!document.querySelector('a[href=\"/rton-case\"]')")
                browser.until("document.readyState === 'complete' && !!window.TempoMatchCenter")
                if width == 390:
                    browser.js("document.querySelector('#mobileMenuBtn').click()")
                browser.until("document.querySelector('a[href=\"/rton-case\"]').getBoundingClientRect().x >= 0")
                browser.js("document.querySelector('a[href=\"/rton-case\"]').click()")
                browser.until("location.pathname === '/rton-case' && document.body.innerText.includes('221')")
                assert browser.js("document.documentElement.scrollWidth <= innerWidth")
                assert browser.js("document.body.innerText.includes('259')")
                browser.js("document.querySelector('a[href=\"/matches\"]').click()")
                browser.until("location.pathname === '/matches' && !!document.querySelector('#focusedReplayLink')")
                sizes.append(width)
            errors = [e for e in browser.events if e["method"] == "Runtime.exceptionThrown"]
            external = [e["params"]["request"]["url"] for e in browser.events
                        if e["method"] == "Network.requestWillBeSent"
                        and not e["params"]["request"]["url"].startswith((origin + "/", "data:", "blob:"))]
            assert not errors and not external, (len(errors), external)
            return {"widths": sizes, "route_sequence": ["/matches", "/rton-case", "/matches"],
                    "browser": browser.call("Browser.getVersion")["product"],
                    "runtime_exceptions": len(errors), "external_requests": external}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="tempo-063-") as temp:
        print(json.dumps(verify(Path(temp), Path(sys.argv[1])), indent=2))


