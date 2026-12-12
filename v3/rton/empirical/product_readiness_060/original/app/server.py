"""
TEMPO Tactical Studio: FastAPI Application.
Powers interactive match scrubbing, retrospective candidate Domino inspection,
Spearman Pitch Control rendering, and fixed-context spatial comparisons.
"""

import copy
import os
import sys
import re
from pathlib import Path
from typing import Dict, Any, Optional
from xml.sax.saxutils import escape as xml_escape

# Add src to python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from tempo.data.episode_catalog import EpisodeCatalog
from tempo.causal.tactical_llm import GeminiTacticalNarrator
from tempo.security import (
    SecurityHardeningMiddleware,
    audit_logger,
    admin_auth,
    rate_limiter,
    SecretMasker
)


def _get_env_file() -> Path:
    """Resolves the active .env path, honoring TEMPO_ENV_FILE for isolated tests."""
    return Path(os.getenv("TEMPO_ENV_FILE", str(ROOT_DIR / ".env")))


# --------------------------------------------------------------------------
# Request Models
# --------------------------------------------------------------------------
class AdminLoginRequest(BaseModel):
    admin_key: str = Field(..., min_length=4, max_length=128)


class GeminiConfigPayload(BaseModel):
    gemini_key: str = Field(..., min_length=10, max_length=256)


class GeminiConfigClientPayload(BaseModel):
    api_key: str = Field(..., min_length=10, max_length=256)
    episode_id: Optional[str] = None


class CoachAIQueryPayload(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    episode_id: Optional[str] = None
    frame_idx: Optional[int] = None
    scenario_id: Optional[str] = None


app = FastAPI(
    title="TEMPO Tactical Studio",
    description="Causal Football Spatial Intelligence & Retrospective Candidate Domino Workbench",
    version="1.1.0",
    docs_url=None,
    redoc_url=None
)

# Mount security middleware (OWASP headers, audit logging, rate limiting, anti-traversal)
app.add_middleware(SecurityHardeningMiddleware)

# Initialize in-memory episode catalog, separate narration store & Gemini Narrator
catalog = EpisodeCatalog(str(ROOT_DIR / "data" / "metrica"))
narrator = GeminiTacticalNarrator()
_narration_store: Dict[str, Dict[str, Any]] = {}


def _invalidate_narrations() -> None:
    """Clears separate AI narration caches without touching deterministic catalog data."""
    _narration_store.clear()
    narrator._cache.clear()


# Segregated legacy static assets must not be served as live computed outputs.
@app.get("/static/data/{asset_path:path}")
@app.get("/static/studio.js")
@app.get("/static/Episode07Pitch.tsx")
async def archived_legacy_asset(asset_path: str = ""):
    raise HTTPException(
        status_code=404,
        detail="Legacy illustrative reference asset is segregated and not served by TEMPO Studio.",
    )


# Mount static assets
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

EPISODE_ID_REGEX = re.compile(r'^[a-zA-Z0-9_]{3,64}$')


def _require_admin(request: Request):
    """Enforces admin authentication on protected endpoints."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    auth_header = request.headers.get("Authorization") or request.headers.get("X-TEMPO-ADMIN-KEY")
    if not admin_auth.authenticate_header(auth_header, client_ip):
        locked, rem = admin_auth.is_ip_locked(client_ip)
        if locked:
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed authentication attempts. Locked out for {rem} seconds."
            )
        raise HTTPException(status_code=401, detail="Unauthorized: Invalid or missing administrator credentials.")


def _persist_gemini_key_to_env(key: Optional[str]) -> None:
    """Persists or clears GEMINI_API_KEY in the configured env file."""
    env_file = _get_env_file()
    existing_lines = []
    if env_file.exists():
        existing_lines = [l for l in env_file.read_text(encoding="utf-8").splitlines() if not l.startswith("GEMINI_API_KEY=")]
    if key is not None:
        existing_lines.append(f'GEMINI_API_KEY="{key}"')
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text("\n".join(existing_lines) + ("\n" if existing_lines else ""), encoding="utf-8")


# --------------------------------------------------------------------------
# Public Page Routes (Zero Secret Leakage)
# --------------------------------------------------------------------------
@app.get("/")
@app.get("/landing")
async def landing_page():
    """Serves the TEMPO Grand Landing Page."""
    landing_file = STATIC_DIR / "landing.html"
    if landing_file.exists():
        return FileResponse(landing_file)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/replay")
async def replay_page():
    """Additive licensed SkillCorner tracking preview."""
    return FileResponse(STATIC_DIR / "replay.html", headers={"Cache-Control": "no-store"})


@app.get("/matches")
@app.get("/studio")
async def match_center_page():
    """Serves the dedicated Match Center HTML page."""
    f = STATIC_DIR / "matches.html"
    if f.exists():
        return FileResponse(f)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/structure")
@app.get("/canvas")
async def structure_page():
    """Serves the dedicated Pitch Canvas & Structure HTML page."""
    f = STATIC_DIR / "structure.html"
    if f.exists():
        return FileResponse(f)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/warroom")
async def warroom_page():
    """Serves the dedicated War Room Sandbox HTML page."""
    f = STATIC_DIR / "warroom.html"
    if f.exists():
        return FileResponse(f)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/coach")
async def coach_page():
    """Serves the dedicated Coach AI Copilot HTML page."""
    f = STATIC_DIR / "coach.html"
    if f.exists():
        return FileResponse(f)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/analytics")
async def analytics_page():
    """Serves the dedicated Counterfactuals & Spatial Analysis HTML page."""
    f = STATIC_DIR / "analytics.html"
    if f.exists():
        return FileResponse(f)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/admin")
async def admin_portal():
    """Serves the isolated Admin Security & Observability Console."""
    admin_file = STATIC_DIR / "admin.html"
    if not admin_file.exists():
        return JSONResponse({"status": "Admin portal loading..."})
    return FileResponse(admin_file)


@app.get("/404")
async def page_404():
    """Serves the custom branded TEMPO 404 tactical error page."""
    f = STATIC_DIR / "404.html"
    if f.exists():
        return FileResponse(f, status_code=404)
    return JSONResponse(status_code=404, content={"detail": "Tactical coordinate out of bounds (404)"})


@app.exception_handler(404)
async def custom_404_handler(request: Request, exc: Exception):
    """Custom 404 handler: returns JSON for API routes, branded tactical HTML for browser navigation."""
    if request.url.path.startswith("/api/"):
        detail = getattr(exc, "detail", "Tactical endpoint not found.")
        return JSONResponse(status_code=404, content={"detail": detail})
    f = STATIC_DIR / "404.html"
    if f.exists():
        return FileResponse(f, status_code=404)
    return JSONResponse(status_code=404, content={"detail": "Tactical coordinate out of bounds (404)"})


# --------------------------------------------------------------------------
# Public Read-Only Data & Status Endpoints
# --------------------------------------------------------------------------
@app.get("/api/status")
@app.get("/api/health")
async def get_status():
    """System status and data availability check."""
    manifest = catalog.get_manifest()
    return {
        "status": "online",
        "engine": "TEMPO SCM Candidate Engine v1.1",
        "dataset": "Metrica Sports Game 1 (25 FPS Optical)",
        "indexed_moments_count": len(manifest),
        "physics_engine": "William Spearman (2018) PPCF",
        "security": "OWASP Defense-in-Depth Enabled"
    }


@app.get("/api/llm_status")
@app.get("/api/gemini_status")
async def get_llm_status():
    """Returns boolean status of whether Gemini API is active on server (Never leaks keys)."""
    return {
        "has_api_key": narrator.has_api_key(),
        "model": narrator.DEFAULT_MODEL,
        "last_error": narrator.last_error
    }


@app.post("/api/configure_gemini")
async def configure_gemini_client(payload: GeminiConfigClientPayload, request: Request):
    """
    Admin-authenticated endpoint to store or update the Gemini API key in the server vault.
    Validates key with Google API before activating. Raw key is NEVER echoed back.
    """
    _require_admin(request)

    client_ip = request.client.host if request.client else "127.0.0.1"
    allowed, count, retry = rate_limiter.check(client_ip, "llm")
    if not allowed:
        raise HTTPException(status_code=429, detail=f"Rate limit reached. Please wait {retry}s.")

    clean_key = payload.api_key.strip()
    is_valid, err_status, validation_res = narrator.validate_api_key_with_status(clean_key)
    if not is_valid:
        safe_detail = (
            "Google Gemini verification service is unavailable."
            if err_status in (502, 503)
            else "Google Gemini rejected the supplied API key."
        )
        raise HTTPException(status_code=err_status, detail=safe_detail)

    narrator.set_api_key(clean_key)
    try:
        _persist_gemini_key_to_env(clean_key)
    except Exception as e:
        print(f"[SECURITY WARNING] Failed to persist key to env file: {SecretMasker.mask(str(e))}")

    _invalidate_narrations()

    ai_dossier = None
    if payload.episode_id:
        if not EPISODE_ID_REGEX.match(payload.episode_id):
            raise HTTPException(status_code=400, detail="Invalid episode identifier format.")
        try:
            ep_data = catalog.get_episode_data(payload.episode_id)
            candidate_dossier = narrator.generate_dossier(ep_data)
            if candidate_dossier.get("source") == "gemini-ai":
                ai_dossier = copy.deepcopy(candidate_dossier)
                _narration_store[payload.episode_id] = copy.deepcopy(candidate_dossier)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"Episode {payload.episode_id} not found.")
        except Exception as e:
            print(f"[TEMPO Gemini AI] Immediate briefing generation warning: {SecretMasker.mask(str(e))}")

    audit_logger.record(
        client_ip=client_ip,
        method="POST",
        path="/api/configure_gemini",
        status_code=200,
        duration_ms=1.0,
        severity="INFO",
        message=f"Gemini API key configured and validated ({narrator.DEFAULT_MODEL})."
    )

    return {
        "status": "success",
        "message": f"Successfully activated Google Gemini ({narrator.DEFAULT_MODEL})!",
        "has_api_key": True,
        "model": narrator.DEFAULT_MODEL,
        "dossier": ai_dossier
    }


@app.post("/api/clear_gemini")
async def clear_gemini(request: Request):
    """Admin-authenticated endpoint to clear Gemini API key and revert to deterministic summaries."""
    _require_admin(request)
    client_ip = request.client.host if request.client else "127.0.0.1"

    narrator.clear_api_key()
    try:
        _persist_gemini_key_to_env(None)
    except Exception as e:
        print(f"[SECURITY WARNING] Failed to clear key from env file: {SecretMasker.mask(str(e))}")
    _invalidate_narrations()

    audit_logger.record(
        client_ip=client_ip,
        method="POST",
        path="/api/clear_gemini",
        status_code=200,
        duration_ms=1.0,
        severity="INFO",
        message="Gemini API key cleared from server vault by administrator."
    )
    return {
        "status": "success",
        "has_api_key": False,
        "message": "Gemini key removed. Engine reverted to deterministic rule summary."
    }


@app.get("/api/episodes")
async def list_episodes():
    """Returns the catalog manifest of all indexed goals and transition shots."""
    manifest = catalog.get_manifest()
    return {"episodes": manifest}


@app.get("/api/episode/{episode_id}")
async def get_episode(episode_id: str):
    """
    Returns deterministic tracking data and retrospective candidate diagnostics for an episode.
    Ordinary GET requests never trigger external LLM calls and never mutate catalog._cache.
    """
    if not EPISODE_ID_REGEX.match(episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier format.")

    try:
        data = catalog.get_episode_data(episode_id)
        if data.get("meta", {}).get("id") != episode_id:
            raise HTTPException(status_code=500, detail="Catalog episode identity mismatch.")
        stored_ai = _narration_store.get(episode_id)
        if stored_ai is not None and narrator.has_api_key():
            return {**data, "cf_dossier": copy.deepcopy(stored_ai)}
        return data
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode {episode_id} not found in catalog.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to load episode: {SecretMasker.mask(str(e))}")


@app.post("/api/generate_ai_dossier/{episode_id}")
async def generate_ai_dossier(episode_id: str):
    """
    Explicitly requested tactical narration using the server's vaulted Gemini key.
    Stores AI narrations separately from catalog._cache so base episode data stays immutable.
    """
    if not EPISODE_ID_REGEX.match(episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier format.")

    if not narrator.has_api_key():
        raise HTTPException(
            status_code=503,
            detail="External Gemini narration is unavailable: no server API key is configured."
        )

    try:
        ep_data = catalog.get_episode_data(episode_id)
        dossier = narrator.generate_dossier(ep_data)
        source = dossier.get("source", "unknown")
        if source != "gemini-ai":
            _narration_store.pop(episode_id, None)
            narrator._cache.pop(episode_id, None)
            return JSONResponse(
                status_code=502,
                content={
                    "status": "unavailable",
                    "source": source,
                    "model": dossier.get("model", "unknown"),
                    "detail": "External Gemini narration failed; showing deterministic summary.",
                    "dossier": dossier,
                },
            )
        _narration_store[episode_id] = copy.deepcopy(dossier)
        return {
            "status": "success",
            "source": source,
            "model": dossier.get("model", "unknown"),
            "dossier": dossier
        }
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode {episode_id} not found.")
    except HTTPException:
        raise
    except Exception as e:
        _narration_store.pop(episode_id, None)
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(e)))


@app.post("/api/coach_ai/query")
async def coach_ai_query(payload: CoachAIQueryPayload, request: Request):
    """
    Coach AI Copilot:
    Grounds answers in the selected episode's computed metrics and optional Gemini narration.
    Never silently falls back to a different episode or fabricates uncomputed metrics.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"
    allowed, count, retry = rate_limiter.check(client_ip, "llm")
    if not allowed:
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded. Please wait {retry}s.")

    query_text = payload.query.strip()
    manifest = catalog.get_manifest()
    if not manifest:
        raise HTTPException(status_code=404, detail="No match episodes available.")

    if payload.episode_id:
        if not EPISODE_ID_REGEX.match(payload.episode_id):
            raise HTTPException(status_code=400, detail="Invalid episode identifier format.")
        ep_id = payload.episode_id
    else:
        default_ep = next((m["id"] for m in manifest if m["id"] == "ep_07_goal_player10"), manifest[0]["id"])
        ep_id = default_ep

    try:
        ep_data = catalog.get_episode_data(ep_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode {ep_id} not found.")

    total_frames = ep_data["total_frames"]
    domino_idx = ep_data["domino_frame_idx"]
    requested_frame = payload.frame_idx if payload.frame_idx is not None else domino_idx
    if requested_frame < 0 or requested_frame >= total_frames:
        raise HTTPException(status_code=400, detail=f"Invalid frame_idx {requested_frame}; valid range is 0..{total_frames - 1}.")

    times_sec = ep_data.get("times_sec", [])
    selected_time_sec = times_sec[requested_frame] if requested_frame < len(times_sec) else ep_data["domino_time_sec"]
    domino_sec = ep_data["domino_time_sec"]

    def _fmt_clock(sec: float) -> str:
        mins = int(sec // 60)
        rem = sec % 60
        return f"{mins:02d}:{rem:04.1f}"

    domino_time_str = _fmt_clock(domino_sec)
    selected_time_str = _fmt_clock(selected_time_sec)

    jersey = ep_data.get("causal_defender_jersey") or "N/A"
    att_team = ep_data.get("attacking_team", "Unknown")
    def_team = ep_data.get("defending_team", "Unknown")
    lead_time = ep_data["lead_time_sec"]
    actual_gap = ep_data.get("actual_gap_width_m")
    cf_gap = ep_data.get("cf_gap_width_m")
    ppcf_act = ep_data["shot_zone_ppcf_actual"]
    ppcf_cf = ep_data["shot_zone_ppcf_cf"]
    delta_ppcf = ep_data["shot_zone_delta_ppcf"]
    risk_reduction = ep_data.get("risk_reduction_pct")

    gap_summary = (
        f"Max adjacent backline 2D gap at candidate frame is {actual_gap:.1f}m (fixed-context CF: {cf_gap:.1f}m)."
        if (actual_gap is not None and cf_gap is not None)
        else "Backline 2D gap is unavailable due to missing defender coordinates."
    )
    pct_summary = (
        f"{risk_reduction:+.1f}% relative reduction"
        if risk_reduction is not None
        else "relative % unavailable near zero baseline"
    )

    deterministic_answer = (
        f"[Selected Frame {requested_frame} @ {selected_time_str} | Candidate Domino Frame {domino_idx} @ {domino_time_str}]\n"
        f"Retrospective shot-conditioned candidate search for {ep_id} ({att_team} attacking vs {def_team} defending) "
        f"flagged {def_team} Defender #{jersey} {lead_time:.2f}s before the terminal shot. "
        f"{ep_data.get('causal_error_desc', '')}. {gap_summary} "
        f"Under the fixed-context illustrative anchor hold (unreactive attackers and teammates), "
        f"modelled shot-zone attacking PPCF shifts from {ppcf_act:.3f} to {ppcf_cf:.3f} "
        f"(signed delta {delta_ppcf:+.3f}, {pct_summary})."
    )

    res_data = {
        "status": "success",
        "query": query_text,
        "episode_id": ep_id,
        "attacking_team": att_team,
        "defending_team": def_team,
        "time_str": domino_time_str,
        "selected_time_str": selected_time_str,
        "frame_idx": requested_frame,
        "domino_frame_idx": domino_idx,
        "causal_jersey": jersey,
        "headline": f"Candidate Diagnostic: {def_team} Defender #{jersey} ({ep_id})",
        "answer": deterministic_answer,
        "evidence": {
            "episode_id": ep_id,
            "detection_mode": ep_data.get("detection_mode"),
            "counterfactual_mode": ep_data.get("counterfactual_mode"),
            "gap_definition": ep_data.get("gap_definition"),
            "domino_time_str": domino_time_str,
            "actual_gap_m": actual_gap,
            "cf_gap_m": cf_gap,
            "gap_reduction_m": round(actual_gap - cf_gap, 1) if (actual_gap is not None and cf_gap is not None) else None,
            "shot_zone_ppcf_actual": ppcf_act,
            "shot_zone_ppcf_cf": ppcf_cf,
            "shot_zone_delta_ppcf": delta_ppcf,
            "risk_reduction_pct": risk_reduction,
            "lead_time_sec": lead_time,
        },
        "source": "tempo-rule-engine",
        "model": "SCM Candidate Copilot v1.1 (Deterministic Summary)",
        "fallback_used": False,
        "ai_error": None,
    }

    if payload.scenario_id:
        try:
            scn = catalog.get_scenario(payload.scenario_id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"Scenario '{payload.scenario_id}' not found.")
        if scn.episode_id != ep_id:
            raise HTTPException(status_code=400, detail="Scenario episode_id does not match requested episode_id.")
        scn_clause = (
            f"\n[Scenario {scn.scenario_id} | {scn.action_type} | {scn.simulation_status}] "
            f"Target={scn.target_xy_normalized_m}, gap={scn.gap_observed_m}m->{scn.gap_scenario_m}m, "
            f"shot-zone PPCF delta={scn.shot_zone_delta_ppcf}, danger delta={scn.danger_space_delta_m2}m2 "
            f"(physically_feasible={scn.physically_feasible})."
        )
        res_data["answer"] += scn_clause
        res_data["evidence"]["scenario"] = {
            "scenario_id": scn.scenario_id,
            "action_type": scn.action_type,
            "player_id": scn.player_id,
            "realism_label": scn.realism_label,
            "physically_feasible": scn.physically_feasible,
            "simulation_status": scn.simulation_status,
            "target_xy_normalized_m": list(scn.target_xy_normalized_m),
            "gap_observed_m": scn.gap_observed_m,
            "gap_scenario_m": scn.gap_scenario_m,
            "gap_delta_m": scn.gap_delta_m,
            "shot_zone_ppcf_observed": scn.shot_zone_ppcf_observed,
            "shot_zone_ppcf_scenario": scn.shot_zone_ppcf_scenario,
            "shot_zone_delta_ppcf": scn.shot_zone_delta_ppcf,
            "danger_space_delta_m2": scn.danger_space_delta_m2,
        }

    if narrator.has_api_key():
        try:
            gemini_prompt = (
                f"You are Coach AI for TEMPO. Answer the analyst question strictly using the provided measurements "
                f"(do not invent xG values, offside margins, or unreactive-opponent outcomes).\n"
                f"Analyst question: \"{query_text}\"\n"
                f"Episode: {ep_data.get('meta', {}).get('label', ep_id)} (ID: {ep_id}, Attacking: {att_team}, Defending: {def_team})\n"
                f"Selected frame: {requested_frame} ({selected_time_str}); Candidate Domino frame: {domino_idx} ({domino_time_str}, {lead_time:.2f}s before shot)\n"
                f"Candidate Root Defender: {def_team} #{jersey} — {ep_data.get('causal_error_desc', '')}\n"
                f"{gap_summary}\n"
                f"Fixed-context illustrative shot-zone PPCF: {ppcf_act:.3f} -> {ppcf_cf:.3f} (delta {delta_ppcf:+.3f}, {pct_summary})."
            )
            gemini_text = narrator._call_gemini_raw_text(gemini_prompt)
            if gemini_text:
                res_data["answer"] = gemini_text
                res_data["source"] = "gemini-ai"
                res_data["model"] = narrator.DEFAULT_MODEL
            else:
                res_data["fallback_used"] = True
                res_data["ai_error"] = "Gemini returned an empty response; showing deterministic summary."
        except Exception as e:
            masked = SecretMasker.mask(str(e))
            res_data["fallback_used"] = True
            res_data["ai_error"] = masked
            print(f"[Coach AI] Gemini query error: {masked}")

    return res_data


@app.get("/api/search")
async def global_search(q: str = ""):
    """
    Global tactical search across indexed manifest episodes.
    Returns only observed manifest metadata without fabricated scores or pattern counts.
    """
    query = q.lower().strip()
    manifest = catalog.get_manifest()
    results = []

    for ep in manifest:
        match_score = 0
        reasons = []
        if not query or query in ep["label"].lower():
            match_score += 10
            reasons.append("Match Sequence Name")
        if query in ep["id"].lower():
            match_score += 8
            reasons.append("Sequence ID")
        if query and query in ep.get("team", "").lower():
            match_score += 6
            reasons.append("Attacking Team")
        if "goal" in query and ep["is_goal"]:
            match_score += 6
            reasons.append("Terminal Goal")

        if match_score > 0 or not query:
            mins = int(ep["start_time_sec"] // 60)
            secs = int(ep["start_time_sec"] % 60)
            results.append({
                "id": ep["id"],
                "label": ep["label"],
                "team": ep["team"],
                "player": ep["player"],
                "period": ep["period"],
                "is_goal": ep["is_goal"],
                "event_time": f"{mins:02d}:{secs:02d}",
                "match_reasons": reasons or ["Match Manifest"]
            })

    return {
        "query": q,
        "episodes": results[:8],
        "patterns": []
    }


@app.get("/api/export/sportscode/{episode_id}")
async def export_sportscode_xml(episode_id: str, scenario_id: Optional[str] = None):
    """Generates an XML Sportscode package consistent with API episode identity and provenance."""
    if not EPISODE_ID_REGEX.match(episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier.")

    try:
        ep = catalog.get_episode_data(episode_id)
        scn = None
        if scenario_id is not None:
            try:
                scn = catalog.get_scenario(scenario_id)
            except KeyError:
                raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found.")
            if scn.episode_id != episode_id:
                raise HTTPException(status_code=400, detail="Scenario episode_id mismatch for Sportscode export.")

        domino_start = max(0.0, ep["domino_time_sec"] - 5.0)
        domino_end = ep["threat_time_sec"] + 3.0
        lead_time = ep["lead_time_sec"]
        jersey = ep["causal_defender_jersey"] or "N/A"
        actual_gap = ep.get("actual_gap_width_m")
        cf_gap = ep.get("cf_gap_width_m")
        risk_red = ep.get("risk_reduction_pct")

        gap_text = f"{actual_gap:.1f}m" if actual_gap is not None else "unavailable"
        cf_gap_text = f"{cf_gap:.1f}m" if cf_gap is not None else "unavailable"
        risk_text = f"{risk_red:+.1f}%" if risk_red is not None else "unavailable"
        scn_xml_labels = ""
        if scn is not None:
            scn_xml_labels = f"""
      <label>
        <group>Scenario ID</group>
        <text>{xml_escape(scn.scenario_id)}</text>
      </label>
      <label>
        <group>Scenario Action &amp; Status</group>
        <text>{xml_escape(scn.action_type)} ({xml_escape(scn.simulation_status)}, physically_feasible={str(scn.physically_feasible).lower()})</text>
      </label>
      <label>
        <group>Scenario Player &amp; Target</group>
        <text>{xml_escape(scn.player_id)} -&gt; ({scn.target_xy_normalized_m[0]:.2f}, {scn.target_xy_normalized_m[1]:.2f})</text>
      </label>
      <label>
        <group>Scenario Shot-Zone Delta</group>
        <text>delta_ppcf={scn.shot_zone_delta_ppcf}, danger_delta={scn.danger_space_delta_m2}m2</text>
      </label>"""

        xml_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<file>
  <ALL_INSTANCES>
    <instance>
      <ID>1</ID>
      <start>{domino_start:.2f}</start>
      <end>{domino_end:.2f}</end>
      <code>TEMPO_CANDIDATE_DOMINO</code>
      <label>
        <group>Episode ID</group>
        <text>{xml_escape(ep['episode_id'])}</text>
      </label>
      <label>
        <group>Teams</group>
        <text>{xml_escape(ep['attacking_team'])} attacking vs {xml_escape(ep['defending_team'])} defending</text>
      </label>
      <label>
        <group>Candidate Root</group>
        <text>{xml_escape(ep['defending_team'])} Defender #{xml_escape(str(jersey))}</text>
      </label>
      <label>
        <group>Candidate Lead Time</group>
        <text>{lead_time:.2f}s</text>
      </label>
      <label>
        <group>Observed Backline 2D Gap</group>
        <text>{gap_text}</text>
      </label>
      <label>
        <group>Fixed-Context CF 2D Gap</group>
        <text>{cf_gap_text}</text>
      </label>
      <label>
        <group>Shot-Zone PPCF (Actual -&gt; CF)</group>
        <text>{ep['shot_zone_ppcf_actual']:.3f} -&gt; {ep['shot_zone_ppcf_cf']:.3f} (delta {ep['shot_zone_delta_ppcf']:+.4f}, reduction {risk_text})</text>
      </label>
      <label>
        <group>Provenance</group>
        <text>{xml_escape(ep['detection_mode'])} / {xml_escape(ep['counterfactual_mode'])}</text>
      </label>{scn_xml_labels}
    </instance>
  </ALL_INSTANCES>
</file>"""
        return Response(content=xml_content, media_type="application/xml", headers={
            "Content-Disposition": f'attachment; filename="tempo_{episode_id}_sportscode.xml"'
        })
    except HTTPException:
        raise
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode {episode_id} not found.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(e)))


@app.get("/api/pitch_control/{episode_id}/{frame_idx}")
async def get_frame_pitch_control(
    episode_id: str,
    frame_idx: int,
    counterfactual: bool = False,
    scenario_id: Optional[str] = None,
):
    """Returns authoritative per-frame Pitch Control surface computed via EpisodeCatalog's SpatialEngine."""
    if not EPISODE_ID_REGEX.match(episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier.")
    if scenario_id is not None and not re.match(r'^scn_[a-f0-9]{24}$', scenario_id):
        raise HTTPException(status_code=400, detail="Invalid scenario identifier format.")

    try:
        return catalog.get_frame_pitch_control_payload(
            episode_id=episode_id,
            frame_idx=frame_idx,
            counterfactual=counterfactual,
            downsample_stride=2,
            scenario_id=scenario_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc) or f"Episode {episode_id} or scenario not found.")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(e)))


@app.get("/api/tactical_state/{episode_id}")
async def get_episode_tactical_state(
    episode_id: str,
    frame_idx: Optional[int] = None,
    feature_mode: Optional[str] = None,
):
    """
    Returns Phase 04 causal tactical state timeline (or single frame snapshot if `frame_idx`
    is specified). Prospective mode defaults to `past_only_causal`. Never triggers LLMs.
    """
    if not EPISODE_ID_REGEX.match(episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier.")

    try:
        from tempo.data.world_state import FeatureMode

        fmode = FeatureMode.PAST_ONLY_CAUSAL
        if feature_mode is not None:
            try:
                fmode = FeatureMode(feature_mode)
            except ValueError as exc:
                raise ValueError(f"Unsupported feature_mode '{feature_mode}'.") from exc
            if fmode == FeatureMode.NONE:
                raise ValueError("feature_mode='none' is unsupported for tactical state evaluation.")

        timeline = catalog.get_episode_tactical_state(episode_id, feature_mode=fmode)
        if frame_idx is not None:
            if frame_idx < 0 or frame_idx >= len(timeline.frames):
                raise ValueError(f"Invalid frame_idx {frame_idx}; valid range is 0..{len(timeline.frames) - 1}.")
            return {
                "schema_version": timeline.schema_version,
                "episode_id": episode_id,
                "match_id": timeline.match_id,
                "feature_mode": timeline.feature_mode.value,
                "provenance": timeline.provenance,
                "frame": timeline.frames[frame_idx].model_dump(mode="json"),
            }
        return {"episode_id": episode_id, **timeline.to_json_dict()}
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode {episode_id} not found.")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(e)))


@app.get("/api/prospective_domino/{episode_id}")
async def get_episode_prospective_domino(
    episode_id: str,
    onset_threshold: Optional[float] = None,
    feature_mode: Optional[str] = None,
):
    """
    Returns Phase 05 causal prospective Domino detection & ranked mechanism hypotheses.
    Explicitly separated from legacy retrospective shot-conditioned analysis. Never calls LLMs.
    """
    if not EPISODE_ID_REGEX.match(episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier.")

    try:
        from tempo.data.world_state import FeatureMode

        fmode = FeatureMode.PAST_ONLY_CAUSAL
        if feature_mode is not None:
            try:
                fmode = FeatureMode(feature_mode)
            except ValueError as exc:
                raise ValueError(f"Unsupported feature_mode '{feature_mode}'.") from exc
            if fmode == FeatureMode.NONE:
                raise ValueError("feature_mode='none' is unsupported for prospective Domino detection.")

        if onset_threshold is not None and not (0.0 < float(onset_threshold) < 1.0):
            raise ValueError("onset_threshold must lie strictly within (0.0, 1.0).")

        return catalog.get_episode_prospective_domino(
            episode_id,
            onset_threshold=onset_threshold,
            feature_mode=fmode,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode {episode_id} not found.")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(e)))


@app.post("/api/scenarios/evaluate")
async def evaluate_scenario(payload: Dict[str, Any]):
    """Evaluates and stores a versioned ScenarioRequest via the single authoritative backend."""
    from tempo.causal.scenario_service import ScenarioRequest, ScenarioValidationError
    from pydantic import ValidationError

    try:
        req = ScenarioRequest.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid ScenarioRequest: {exc}")

    if not EPISODE_ID_REGEX.match(req.episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier format.")

    try:
        res = catalog.evaluate_scenario(req)
        return res.to_json_dict()
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode '{req.episode_id}' not found.")
    except ScenarioValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(exc)))


@app.get("/api/scenarios/{scenario_id}")
async def get_scenario_by_id(scenario_id: str):
    """Retrieves a previously evaluated cached ScenarioResult by canonical hash ID."""
    if not re.match(r'^scn_[a-f0-9]{24}$', scenario_id):
        raise HTTPException(status_code=400, detail="Invalid scenario identifier format.")
    try:
        return catalog.get_scenario(scenario_id).to_json_dict()
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found or evicted.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(exc)))


# --------------------------------------------------------------------------
# Admin Security & Observability Endpoints (Strictly Protected)
# --------------------------------------------------------------------------
@app.post("/api/admin/auth/login")
async def admin_login(payload: AdminLoginRequest, request: Request):
    """Authenticates an admin in constant-time and returns a signed session token."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    is_valid = admin_auth.verify_direct_key(payload.admin_key, client_ip)
    if not is_valid:
        locked, rem = admin_auth.is_ip_locked(client_ip)
        if locked:
            raise HTTPException(
                status_code=429,
                detail=f"Maximum authentication attempts exceeded. Locked out for {rem} seconds."
            )
        raise HTTPException(status_code=401, detail="Authentication failed: Invalid administrator key.")

    session_token = admin_auth.create_session_token()
    return {
        "status": "authenticated",
        "token": session_token,
        "expires_in_seconds": admin_auth.SESSION_LIFETIME_SEC,
        "message": "Admin session initialized successfully."
    }


@app.get("/api/admin/metrics")
async def get_admin_metrics(request: Request):
    """Real-time system telemetry, memory footprint, request rate, and security blocks."""
    _require_admin(request)
    telemetry = audit_logger.get_telemetry()
    telemetry["has_gemini_key"] = narrator.has_api_key()
    telemetry["model"] = narrator.DEFAULT_MODEL
    return telemetry


@app.get("/api/admin/audit_logs")
async def get_admin_audit_logs(request: Request, limit: int = 100, severity: Optional[str] = None):
    """Returns the recent rolling security audit trail with optional severity filtering."""
    _require_admin(request)
    capped_limit = max(1, min(limit, 500))
    events = audit_logger.get_events(limit=capped_limit, severity_filter=severity)
    return {
        "events": events,
        "count": len(events)
    }


@app.post("/api/admin/config/gemini")
async def configure_gemini_key(payload: GeminiConfigPayload, request: Request):
    """
    Safely stores or rotates the Gemini API key in the server vault.
    Key is NEVER echoed back to the client.
    """
    _require_admin(request)
    key = payload.gemini_key.strip()
    if len(key) < 10:
        raise HTTPException(status_code=400, detail="Invalid Gemini API key length.")

    is_valid, err_status, validation_res = narrator.validate_api_key_with_status(key)
    if not is_valid:
        safe_detail = (
            "Google Gemini verification service is unavailable."
            if err_status in (502, 503)
            else "Google Gemini rejected the supplied API key."
        )
        raise HTTPException(status_code=err_status, detail=safe_detail)

    narrator.set_api_key(key)

    try:
        _persist_gemini_key_to_env(key)
    except Exception as e:
        print(f"[SECURITY WARNING] Failed to persist key to env file: {SecretMasker.mask(str(e))}")

    _invalidate_narrations()

    audit_logger.record(
        client_ip=request.client.host if request.client else "127.0.0.1",
        method="POST",
        path="/api/admin/config/gemini",
        status_code=200,
        duration_ms=1.0,
        severity="INFO",
        message="Gemini API key updated in server vault by administrator."
    )
    return {
        "status": "success",
        "message": f"Google Gemini API key securely updated in backend vault using {narrator.DEFAULT_MODEL}.",
        "has_api_key": True,
        "model": narrator.DEFAULT_MODEL
    }


@app.post("/api/admin/system/flush_cache")
async def flush_system_cache(request: Request):
    """Flushes LLM and episode caches."""
    _require_admin(request)
    _invalidate_narrations()
    catalog.clear_caches()
    return {"status": "success", "message": "Tactical cache purged successfully."}


@app.get("/api/evaluation/readiness")
async def get_evaluation_readiness():
    """Returns Phase 09 model readiness matrix separating ready baselines from blocked calibrated models."""
    from tempo.eval.predictive_causal import get_system_evaluation_readiness

    return get_system_evaluation_readiness(empirical_matches_count=1).model_dump(mode="json")


@app.get("/api/evaluation/scenario/{scenario_id}")
async def get_scenario_estimand_evaluation(scenario_id: str):
    """Returns formal causal estimand, separated quantity bundle & sensitivity metadata for a scenario."""
    if not re.match(r'^scn_[a-f0-9]{24}$', scenario_id):
        raise HTTPException(status_code=400, detail="Invalid scenario identifier format.")
    from tempo.eval.predictive_causal import build_scenario_estimand_report

    try:
        scn = catalog.get_scenario(scenario_id)
        return build_scenario_estimand_report(scn, empirical_matches_count=1).model_dump(mode="json")
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=SecretMasker.mask(str(exc)))


@app.get("/api/video/status/{episode_id}")
async def get_local_video_status(episode_id: str):
    """
    Checks for an optional pre-licensed local match video directory (`TEMPO_VIDEO_DIR`).
    Never initiates external downloads; returns explicit unavailable state if unconfigured.
    """
    if not EPISODE_ID_REGEX.match(episode_id):
        raise HTTPException(status_code=400, detail="Invalid episode identifier format.")

    try:
        ep = catalog.get_episode_data(episode_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Episode '{episode_id}' not found.")

    video_dir_raw = os.environ.get("TEMPO_VIDEO_DIR", "").strip()
    resolved_video_path: Optional[str] = None
    if video_dir_raw:
        base_dir = Path(video_dir_raw).resolve()
        for ext in (".mp4", ".webm", ".mov"):
            cand = (base_dir / f"{episode_id}{ext}").resolve()
            if cand.parent == base_dir and cand.exists() and cand.is_file():
                resolved_video_path = cand.name
                break

    times_sec = ep.get("times_sec", [])
    start_sec = float(times_sec[0]) if times_sec else 0.0
    end_sec = float(times_sec[-1]) if times_sec else 0.0

    asset_present = resolved_video_path is not None
    # Synchronized tactical video playback requires frame-to-timestamp homography and player sync.
    # Currently, local media files on disk are uncalibrated and unsynchronized.
    synchronized_playback_ready = False

    return {
        "episode_id": episode_id,
        "match_id": ep.get("match_id"),
        "available": asset_present,
        "asset_present_on_disk": asset_present,
        "synchronized_playback_ready": synchronized_playback_ready,
        "status": "local_media_unsynchronized" if asset_present else "unavailable_no_licensed_local_video",
        "filename": resolved_video_path,
        "time_mapping": {
            "period": ep.get("period"),
            "window_start_sec": start_sec,
            "window_end_sec": end_sec,
            "fps": ep.get("fps"),
        },
        "note": (
            "Local media file present on disk, but timestamp homography/player sync is not validated. Synchronized playback disabled."
            if asset_present
            else "No licensed local video configured (set TEMPO_VIDEO_DIR to enable offline frame sync; downloads disabled)."
        ),
    }
