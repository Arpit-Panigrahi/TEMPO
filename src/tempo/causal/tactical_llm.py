"""
TEMPO Gemini AI Tactical Narrator.
Integrates Google Gemini to generate high-fidelity, lucid tactical debriefs,
causal domino explanations, and training ground prescriptions from quantitative tracking metrics.
Includes automated fallback to TEMPO rule-based heuristic engine when offline or unauthenticated.
"""

import copy
import os
import json
import urllib.request
import urllib.error
from pathlib import Path
from typing import Dict, Any, Optional
from tempo.security.audit import SecretMasker, audit_logger


class GeminiTacticalNarrator:
    """Generates broadcast-grade tactical debriefs and counterfactual analyses using Gemini."""

    CANDIDATE_MODELS = [
        "gemini-flash-lite-latest",
        "gemini-flash-latest",
        "gemini-3-flash-preview",
        "gemini-3.1-flash-lite-preview",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-1.5-pro",
    ]
    DEFAULT_MODEL = "gemini-flash-lite-latest"
    _last_validation_status_code: int = 400
    _last_validation_kind: str = "rejected"

    def __init__(self, api_key: Optional[str] = None):
        self._api_key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not self._api_key:
            # Check configured or local .env securely
            env_file = Path(os.getenv("TEMPO_ENV_FILE", ".env"))
            if env_file.exists():
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("GEMINI_API_KEY="):
                        self._api_key = line.split("=", 1)[1].strip().strip("\"'")
                        break
        self._cache: Dict[str, Dict[str, Any]] = {}
        self.last_error: Optional[str] = None

    @classmethod
    def validate_api_key(cls, api_key: str) -> tuple:
        """
        Validates the given Gemini API key with Google's API without consuming generation tokens.
        Differentiates invalid input / provider rejection (400/401/403 -> HTTP 400)
        from upstream transport or availability failures (network/timeout/5xx -> HTTP 503).
        """
        cls._last_validation_status_code = 400
        cls._last_validation_kind = "rejected"

        if not api_key or len(api_key.strip()) < 10:
            cls._last_validation_kind = "invalid_input"
            return False, "API key must be at least 10 characters."

        clean_key = api_key.strip()
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={clean_key}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "TEMPO-Tactical-Studio/2.0"}
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    avail_models = [m.get("name", "").split("/")[-1] for m in data.get("models", [])]
                    cls._last_validation_status_code = 200
                    cls._last_validation_kind = "ok"
                    for cand in cls.CANDIDATE_MODELS:
                        if cand in avail_models:
                            return True, cand
                    return True, cls.DEFAULT_MODEL
                cls._last_validation_status_code = 503
                cls._last_validation_kind = "unavailable"
                return False, f"Google Gemini validation returned HTTP {resp.status}."
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                cls._last_validation_status_code = 400
                cls._last_validation_kind = "rejected"
                return False, f"Provider rejected API key (HTTP {e.code})."
            cls._last_validation_status_code = 503
            cls._last_validation_kind = "unavailable"
            return False, f"Google Gemini verification service unavailable (HTTP {e.code})."
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError):
            cls._last_validation_status_code = 503
            cls._last_validation_kind = "unavailable"
            return False, "Google Gemini verification service is unreachable."
        except Exception:
            cls._last_validation_status_code = 503
            cls._last_validation_kind = "unavailable"
            return False, "Google Gemini verification service unavailable."

    def validate_api_key_with_status(self, api_key: str) -> tuple:
        """
        Calls `validate_api_key` and returns `(is_valid, http_status_code, detail)` cleanly,
        resetting class state before invocation so instance mocks default to HTTP 400.
        """
        type(self)._last_validation_status_code = 400
        type(self)._last_validation_kind = "rejected"
        is_valid, detail = self.validate_api_key(api_key)
        if is_valid:
            return True, 200, detail
        status_code = type(self)._last_validation_status_code
        if status_code not in (400, 502, 503):
            status_code = 400
        return False, status_code, detail

    def set_api_key(self, api_key: str):
        """Updates the active Gemini API key in memory securely and flushes cache."""
        if api_key and api_key.strip():
            self._api_key = api_key.strip()
            self._cache.clear()
            self.last_error = None

    def clear_api_key(self):
        """Removes the active Gemini API key and flushes cache."""
        self._api_key = None
        self._cache.clear()
        self.last_error = None

    def has_api_key(self) -> bool:
        """Returns True if a valid API key is configured."""
        return bool(self._api_key and len(self._api_key) > 10)

    def generate_dossier(self, episode_data: Dict[str, Any], api_key: Optional[str] = None) -> Dict[str, Any]:
        """
        Generates an in-depth tactical dossier.
        If Gemini API key is available, calls Gemini LLM across candidate models.
        Otherwise, falls back to the deterministic TEMPO heuristic dossier.
        """
        active_key = api_key or self._api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        ep_id = episode_data.get("meta", {}).get("id", "episode")

        # Check cache
        cache_key = f"{ep_id}_{bool(active_key)}"
        if cache_key in self._cache:
            audit_logger.record_llm_call(cache_hit=True)
            return copy.deepcopy(self._cache[cache_key])

        # If API key available, attempt Gemini generation across candidate models
        if active_key and len(active_key) > 10:
            try:
                ai_dossier = self._call_gemini(episode_data, active_key)
                if ai_dossier:
                    audit_logger.record_llm_call(cache_hit=False)
                    self._cache[cache_key] = copy.deepcopy(ai_dossier)
                    self.last_error = None
                    return copy.deepcopy(ai_dossier)
            except Exception as e:
                masked_err = SecretMasker.mask(str(e))
                self.last_error = masked_err
                print(f"[TEMPO Gemini AI] API Call failed: {masked_err}. Falling back to rule engine.")

        # Fallback to rule engine (do not cache if key was provided so retries can succeed)
        fallback = self._build_fallback_dossier(episode_data)
        if self.last_error:
            fallback["ai_error"] = self.last_error
        if not (active_key and len(active_key) > 10):
            self._cache[cache_key] = copy.deepcopy(fallback)
        return fallback

    def _call_gemini(self, ep: Dict[str, Any], api_key: str) -> Optional[Dict[str, Any]]:
        """Calls Google Generative Language API with structured JSON output."""
        meta = ep.get("meta", {})
        jersey = ep.get("causal_defender_jersey") or "N/A"
        lead_time = ep.get("lead_time_sec", 0.0)
        domino_time = ep.get("domino_time_sec", 0.0)
        actual_gap = ep.get("actual_gap_width_m")
        cf_gap = ep.get("cf_gap_width_m")
        risk_reduction = ep.get("risk_reduction_pct")
        ppcf_act = ep.get("shot_zone_ppcf_actual")
        ppcf_cf = ep.get("shot_zone_ppcf_cf")
        error_desc = ep.get("causal_error_desc", "Candidate backline departure")
        label = meta.get("label", "Match Sequence")
        att_team = ep.get("attacking_team", "Unknown")
        def_team = ep.get("defending_team", "Unknown")

        mins = int(domino_time // 60)
        secs = domino_time % 60
        gap_str = f"{actual_gap:.1f}m -> {cf_gap:.1f}m" if (actual_gap is not None and cf_gap is not None) else "unavailable"
        ctrl_str = f"{ppcf_act:.3f} -> {ppcf_cf:.3f}" if (ppcf_act is not None and ppcf_cf is not None) else "unavailable"
        pct_str = f"{risk_reduction:+.1f}%" if risk_reduction is not None else "unavailable (near-zero baseline)"

        prompt = f"""You are a tactical football analyst summarizing quantitative tracking diagnostics from TEMPO.
Be strictly faithful to the provided measurements; do NOT invent xG values, offside margins, or unreactive-opponent outcomes not present below.

Context from Metrica Sports Game 1 tracking data:
- Episode Context: {label} (Attacking: {att_team}, Defending: {def_team})
- Candidate Retrospective Inflection: {mins:02d}:{secs:04.1f} ({lead_time:.2f}s before terminal shot)
- Candidate Root Defender: {def_team} Player #{jersey}
- Diagnostic: {error_desc}
- Max Adjacent Backline 2D Gap (actual -> fixed-context CF): {gap_str}
- Shot-Zone Attacking PPCF (actual -> fixed-context CF): {ctrl_str} (signed relative reduction: {pct_str}; note fixed-context keeps attackers unreactive)

Generate a concise tactical debrief formatted as strict JSON with this exact schema:
{{
  "headline": "Short factual tactical title",
  "executive_summary": "2-3 sentences explaining the observed candidate inflection and fixed-context spatial comparison without inventing unmeasured xG or offside claims.",
  "actual_reality": {{
    "label": "Observed Tracking Snapshot",
    "trigger": "Sentence describing the candidate inflection timestamp and attacking context.",
    "error_mechanism": "Explanation of {def_team} Player #{jersey}'s observed positioning.",
    "tactical_cost": "Explanation of the observed backline gap and shot-zone PPCF."
  }},
  "counterfactual_simulation": {{
    "label": "Fixed-Context Illustrative Perturbation",
    "action": "Anchor-depth hold for Defender #{jersey} (other players unreactive).",
    "channel_denial": "Observed vs counterfactual backline gap ({gap_str}).",
    "offside_trap": "Note that offside outcome is not simulated under fixed-context.",
    "pitch_control_impact": "Shot-zone PPCF change ({ctrl_str}, {pct_str})."
  }},
  "coaching_directives": {{
    "player_instruction": "Film-review cue for {def_team} Player #{jersey}.",
    "unit_coordination": "Backline spacing and depth synchronization cue.",
    "training_drill": "Relevant defensive line coordination drill."
  }}
}}"""

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json"
            }
        }

        for model in self.CANDIDATE_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            try:
                with urllib.request.urlopen(req, timeout=12) as response:
                    if response.status == 200:
                        body = json.loads(response.read().decode("utf-8"))
                        candidates = body.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            if parts:
                                text = parts[0].get("text", "").strip()
                                if text.startswith("```json"):
                                    text = text[7:]
                                elif text.startswith("```"):
                                    text = text[3:]
                                if text.endswith("```"):
                                    text = text[:-3]
                                data = json.loads(text.strip())
                                data["source"] = "gemini-ai"
                                data["model"] = model
                                self.DEFAULT_MODEL = model
                                print(f"[TEMPO Gemini AI] Successfully generated tactical dossier using {model}!")
                                return data
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    print(f"[TEMPO Gemini AI] Model {model} returned 404, falling back to next candidate model...")
                    continue
                else:
                    masked_err = SecretMasker.mask(str(e))
                    print(f"[TEMPO Gemini AI] API Call failed on {model} with status {e.code}: {masked_err}")
                    continue
            except Exception as e:
                masked_err = SecretMasker.mask(str(e))
                print(f"[TEMPO Gemini AI] Model {model} error: {masked_err}")
                continue

        return None

    def _call_gemini_raw_text(self, prompt: str) -> Optional[str]:
        """Calls Google Generative Language API with unstructured text generation."""
        api_key = self._api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key or len(api_key) < 10:
            return None

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.4,
                "maxOutputTokens": 600
            }
        }

        for model in self.CANDIDATE_MODELS:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )
            try:
                with urllib.request.urlopen(req, timeout=12) as response:
                    if response.status == 200:
                        body = json.loads(response.read().decode("utf-8"))
                        candidates = body.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            if parts:
                                return parts[0].get("text", "").strip()
            except Exception as e:
                masked_err = SecretMasker.mask(str(e))
                print(f"[TEMPO Coach AI] Model {model} error: {masked_err}")
                continue
        return None

    def _build_fallback_dossier(self, ep: Dict[str, Any]) -> Dict[str, Any]:
        """Deterministic rule-based summary strictly grounded in computed episode values."""
        jersey = ep.get("causal_defender_jersey") or "N/A"
        def_team = ep.get("defending_team", "Defending")
        att_team = ep.get("attacking_team", "Attacking")
        lead_time = ep.get("lead_time_sec", 0.0)
        domino_time = ep.get("domino_time_sec", 0.0)
        actual_gap = ep.get("actual_gap_width_m")
        cf_gap = ep.get("cf_gap_width_m")
        risk_reduction = ep.get("risk_reduction_pct")
        ppcf_act = ep.get("shot_zone_ppcf_actual", 0.0)
        ppcf_cf = ep.get("shot_zone_ppcf_cf", 0.0)
        delta_ppcf = ep.get("shot_zone_delta_ppcf", ppcf_act - ppcf_cf)
        error_desc = ep.get("causal_error_desc", "Candidate backline departure")
        mins = int(domino_time // 60)
        secs = domino_time % 60

        gap_str = (
            f"{actual_gap:.1f}m to {cf_gap:.1f}m (delta {actual_gap - cf_gap:+.1f}m)"
            if (actual_gap is not None and cf_gap is not None)
            else "unavailable"
        )
        pct_str = f"{risk_reduction:+.1f}%" if risk_reduction is not None else "unavailable (near-zero baseline)"

        return {
            "headline": f"Retrospective Candidate Breakdown: {def_team} Defender #{jersey}",
            "executive_summary": (
                f"At {mins:02d}:{secs:04.1f} ({lead_time:.2f}s before the shot), retrospective search flagged "
                f"{def_team} Defender #{jersey}. Under the fixed-context illustrative anchor hold (unreactive attackers/teammates), "
                f"shot-zone attacking PPCF changes from {ppcf_act:.3f} to {ppcf_cf:.3f} (delta {delta_ppcf:+.3f}, {pct_str}) "
                f"and adjacent backline 2D gap shifts from {gap_str}."
            ),
            "actual_reality": {
                "label": "Observed Tracking Snapshot",
                "trigger": f"Candidate inflection flagged at {mins:02d}:{secs:04.1f} during {att_team} attack.",
                "error_mechanism": error_desc,
                "tactical_cost": (
                    f"Observed adjacent backline 2D gap: {f'{actual_gap:.1f}m' if actual_gap is not None else 'unavailable'}. "
                    f"Observed shot-zone PPCF: {ppcf_act:.3f}."
                )
            },
            "counterfactual_simulation": {
                "label": "Fixed-Context Illustrative Perturbation",
                "action": f"{def_team} Defender #{jersey} held at backline median depth (unreactive context).",
                "channel_denial": f"Max adjacent backline 2D gap: {gap_str}.",
                "offside_trap": "Not evaluated (no pass-release offside classifier in Phase 01).",
                "pitch_control_impact": f"Shot-zone attacking PPCF: {ppcf_act:.3f} -> {ppcf_cf:.3f} (delta {delta_ppcf:+.3f}, {pct_str})."
            },
            "coaching_directives": {
                "player_instruction": f"Review {def_team} #{jersey} depth alignment relative to backline partners at {mins:02d}:{secs:04.1f}.",
                "unit_coordination": "Evaluate lateral spacing and line discipline on video before tactical intervention.",
                "training_drill": "Backline depth synchronization & transition spacing review (illustrative)."
            },
            "source": "tempo-rule-engine",
            "model": "SCM Candidate Detector v1.1 (Fixed-Context Illustrative)"
        }
