"""Read-only 058 evidence view on the optimized workstation factory."""
from hashlib import sha256
import json
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.routing import APIRoute

from v3.rton.empirical.product_readiness_060.workstation_app import create_app as legacy

HERE = Path(__file__).resolve().parent
ACCEPTANCE = HERE.parent / "phase2_058/acceptance"
SEALS = {
    "READY_058.json": "9c1b296df8f69135df55ff94b93239bada7d3350dd46cd7a7c04f8dcc74bce74",
    "Phase2_GATE_058.json": "8c139042a25162c28eaf03767da807b513ca99f73e18e1ff8b751a5bf45a37e8",
}
MATCHES_SHA = "bd6849bf67c074f2236151d8ee49fc9646af027bf063a74627da02de7f4ce7c3"


def project():
    """Only verified aggregate counts leave this function."""
    artifacts = {}
    for name, expected in SEALS.items():
        content = (ACCEPTANCE / name).read_bytes()
        if sha256(content).hexdigest() != expected:
            raise ValueError("Evidence integrity check failed")
        artifacts[name] = json.loads(content)
    gate_name = "Phase2_GATE_058.json"
    if artifacts["READY_058.json"]["files_sha256"][gate_name] != SEALS[gate_name]:
        raise ValueError("Evidence binding failed")
    gate = artifacts[gate_name]
    totals = gate["tactical_status_totals"]
    horizons = []
    for key, seconds in (("2/5", 0.4), ("1/1", 1), ("2/1", 2)):
        possible = totals["E"].get(key + ":VALID", 0)
        horizons.append({
            "seconds": seconds,
            "evaluated": possible + totals["E"].get(key + ":INVALID", 0),
            "possible": possible,
            "robust": totals["R"].get(key + ":VALID", 0),
            "unknown_anchors": 0 if key == "2/5" else gate["denominators"]["prior_failed_primaries"],
        })
    return {
        "case_label": "One historical tracking match",
        "horizons": horizons,
        "summary": "Nine of ten starting points completed all three time windows. "
                   "The first has unresolved results at one and two seconds. "
                   "These counts describe hypothetical plans in sealed pilot 058. "
                   "The current replay has no verified link to these starting points.",
    }


def case_data(request: Request):
    if request.query_params:
        raise HTTPException(400, "This case has a fixed source and fixed time windows.")
    try:
        data = project()
    except (OSError, ValueError, KeyError):
        raise HTTPException(503, "Verified case evidence is unavailable.") from None
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


def case_page():
    return FileResponse(HERE / "ui/case.html", headers={"Cache-Control": "no-store"})


def create_app():
    app = legacy()
    template = (HERE.parents[3] / "app/static/matches.html").read_bytes()
    if sha256(template).hexdigest() != MATCHES_SHA:
        raise RuntimeError("Review the changed Match Center template before enabling the case link")
    marker = b'<a class="side-link" href="/analytics">'
    case_link = b'<a class="side-link" href="/rton-case"><span>Research case</span></a>'
    linked = template.replace(marker, case_link + marker, 1)

    def match_page():
        return HTMLResponse(linked)

    app.router.routes = [
        APIRoute(route.path, match_page, methods=["GET"], name=route.name)
        if route.path in {"/matches", "/studio"} else route
        for route in app.routes
    ]
    app.add_api_route("/api/rton-case", case_data, methods=["GET"])
    app.add_api_route("/rton-case", case_page, methods=["GET"])
    return app
