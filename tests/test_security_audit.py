"""
TEMPO Enterprise Security, Route Integrity & API Contract Validation Suite.
Isolated from the repository's real .env file using a temporary directory.
"""

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

# Add src and root to python path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient
from tempo.security.audit import SecretMasker
from tempo.security.auth import AdminAuthManager, admin_auth
from tempo.security.rate_limiter import RateLimiter
from app.server import app, narrator, catalog


def test_secret_masker():
    raw_key = "AIzaSyD-738493028472910482910482910482"
    text = f"Error connecting to https://generativelanguage.googleapis.com?key={raw_key} with Bearer token_secret_123456"
    masked = SecretMasker.mask(text)

    assert raw_key not in masked, f"Security Breach: Raw API key leaked in masked output: {masked}"
    assert "token_secret_123456" not in masked, f"Security Breach: Bearer token leaked in masked output: {masked}"
    assert "[REDACTED_API_KEY]" in masked or "[REDACTED]" in masked


def test_admin_auth_timing_safe():
    auth = AdminAuthManager(admin_key="tempo_super_secure_vault_key_2026")

    assert auth.verify_direct_key("tempo_super_secure_vault_key_2026", "192.168.1.100") is True
    assert auth.verify_direct_key("wrong_key_attempt", "192.168.1.100") is False

    token = auth.create_session_token()
    assert auth.validate_session_token(token) is True
    assert auth.validate_session_token(token + "_tampered") is False

    attacker_ip = "10.0.0.99"
    for _ in range(AdminAuthManager.MAX_FAILED_ATTEMPTS):
        auth.verify_direct_key("bad_pass", attacker_ip)

    locked, rem = auth.is_ip_locked(attacker_ip)
    assert locked is True
    assert rem > 0
    assert auth.verify_direct_key("tempo_super_secure_vault_key_2026", attacker_ip) is False


def test_rate_limiter():
    limiter = RateLimiter(limits={"test_cat": (5, 2)})
    ip = "172.16.0.5"

    for i in range(5):
        allowed, count, retry = limiter.check(ip, "test_cat")
        assert allowed is True, f"Request {i+1} should be allowed"

    allowed, count, retry = limiter.check(ip, "test_cat")
    assert allowed is False
    assert retry > 0


def test_fastapi_security_endpoints():
    client = TestClient(app)

    # 1. Zero Key Leakage on public status
    res = client.get("/api/llm_status")
    assert res.status_code == 200
    data = res.json()
    assert "has_api_key" in data
    assert "api_key" not in data
    assert "key" not in data

    # 2. OWASP Security Headers
    headers = res.headers
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert headers.get("X-Frame-Options") == "DENY"
    assert headers.get("X-XSS-Protection") == "1; mode=block"
    assert "Content-Security-Policy" in headers

    # 3. Path Traversal & Injection Defense
    res_traversal = client.get("/api/episode/../../etc/passwd")
    assert res_traversal.status_code in (400, 403, 404)

    # 4. Unauthorized Admin Access Blocked
    assert client.get("/api/admin/metrics").status_code in (401, 403)
    assert client.get("/api/admin/audit_logs").status_code in (401, 403)

    # 5. Unauthorized Gemini Configuration & Clear Mutations Blocked (State Unchanged)
    with tempfile.TemporaryDirectory() as tmpdir:
        temp_env = Path(tmpdir) / ".env.test"
        temp_env.write_text('GEMINI_API_KEY="AIzaSyD-PreExistingProtectedKey123456"\n', encoding="utf-8")
        orig_env_var = os.environ.get("TEMPO_ENV_FILE")
        orig_key = narrator._api_key
        os.environ["TEMPO_ENV_FILE"] = str(temp_env)
        narrator._api_key = "AIzaSyD-PreExistingProtectedKey123456"

        try:
            res_unauth_cfg = client.post(
                "/api/configure_gemini",
                json={"api_key": "AIzaSyD-UnauthorizedAttemptKey12345678"}
            )
            assert res_unauth_cfg.status_code == 401
            assert narrator._api_key == "AIzaSyD-PreExistingProtectedKey123456"
            assert "AIzaSyD-PreExistingProtectedKey123456" in temp_env.read_text(encoding="utf-8")

            res_unauth_clear = client.post("/api/clear_gemini")
            assert res_unauth_clear.status_code == 401
            assert narrator._api_key == "AIzaSyD-PreExistingProtectedKey123456"
            assert "AIzaSyD-PreExistingProtectedKey123456" in temp_env.read_text(encoding="utf-8")

            # Authenticated admin access works and isolates writes to temp_env
            valid_token = admin_auth.create_session_token()

            res_admin_auth = client.get(
                "/api/admin/metrics",
                headers={"Authorization": f"Bearer {valid_token}"}
            )
            assert res_admin_auth.status_code == 200
            metrics = res_admin_auth.json()
            assert "uptime_seconds" in metrics
            assert "total_requests" in metrics

            res_audit = client.get(
                "/api/admin/audit_logs?limit=10",
                headers={"Authorization": f"Bearer {valid_token}"}
            )
            assert res_audit.status_code == 200
            assert "events" in res_audit.json()

            with patch.object(narrator, "validate_api_key", return_value=(False, "Provider rejected API key (HTTP 400).")):
                res_invalid = client.post(
                    "/api/admin/config/gemini",
                    headers={"Authorization": f"Bearer {valid_token}"},
                    json={"gemini_key": "AIzaSyD-InvalidTestKey"}
                )
                assert res_invalid.status_code == 400
                assert "AIzaSyD" not in res_invalid.text

            with patch.object(narrator, "validate_api_key", return_value=(True, "gemini-flash-lite-latest")):
                res_vault = client.post(
                    "/api/admin/config/gemini",
                    headers={"Authorization": f"Bearer {valid_token}"},
                    json={"gemini_key": "AIzaSyD-SecureTestKeyDoNotLeak1234567890"}
                )
                assert res_vault.status_code == 200
                vault_resp = res_vault.json()
                assert vault_resp["status"] == "success"
                assert "AIzaSyD" not in str(vault_resp)

                res_client_cfg = client.post(
                    "/api/configure_gemini",
                    headers={"Authorization": f"Bearer {valid_token}"},
                    json={"api_key": "AIzaSyD-SecureClientKeyDoNotLeak0987654321"}
                )
                assert res_client_cfg.status_code == 200
                client_resp = res_client_cfg.json()
                assert client_resp["status"] == "success"
                assert "AIzaSyD" not in str(client_resp)

                res_clear_auth = client.post(
                    "/api/clear_gemini",
                    headers={"Authorization": f"Bearer {valid_token}"}
                )
                assert res_clear_auth.status_code == 200
                assert narrator.has_api_key() is False
                assert "GEMINI_API_KEY=" not in temp_env.read_text(encoding="utf-8")
        finally:
            if orig_env_var is None:
                os.environ.pop("TEMPO_ENV_FILE", None)
            else:
                os.environ["TEMPO_ENV_FILE"] = orig_env_var
            narrator._api_key = orig_key
            narrator._cache.clear()


def test_get_episode_never_triggers_external_llm_and_404_unknown():
    client = TestClient(app)
    orig_key = narrator._api_key
    narrator._api_key = "AIzaSyD-FakeKeyForGetGuardTest123456789"
    try:
        manifest = catalog.get_manifest()
        assert len(manifest) > 0
        first_id = manifest[0]["id"]
        catalog._cache.pop(first_id, None)

        with patch.object(narrator, "generate_dossier", side_effect=AssertionError("GET must not call narrator")):
            res = client.get(f"/api/episode/{first_id}")
            assert res.status_code == 200
            payload = res.json()
            assert payload["episode_id"] == first_id
            assert payload["meta"]["id"] == first_id

        # Unknown episode returns 404 and does not pollute cache
        bad_id = "ep_99_does_not_exist"
        res_bad = client.get(f"/api/episode/{bad_id}")
        assert res_bad.status_code == 404
        assert bad_id not in catalog._cache

        # Explicit narration when key missing returns 503 truthfully
        narrator._api_key = None
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_API_KEY", None)
            os.environ.pop("GOOGLE_API_KEY", None)
            res_nar = client.post(f"/api/generate_ai_dossier/{first_id}")
            assert res_nar.status_code == 503
    finally:
        narrator._api_key = orig_key
        narrator._cache.clear()


def test_coach_ai_and_sportscode_integrity():
    client = TestClient(app)

    # Unknown episode in Coach AI must return 404 (no silent fallback to manifest[0])
    res_bad_coach = client.post(
        "/api/coach_ai/query",
        json={"query": "Why did we concede?", "episode_id": "ep_99_nonexistent"}
    )
    assert res_bad_coach.status_code == 404

    manifest = catalog.get_manifest()
    target_id = manifest[0]["id"]
    res_ok = client.post(
        "/api/coach_ai/query",
        json={"query": "Summarize candidate", "episode_id": target_id, "frame_idx": 10}
    )
    assert res_ok.status_code == 200
    body = res_ok.json()
    assert body["episode_id"] == target_id
    assert body["frame_idx"] == 10
    assert isinstance(body["answer"], str) and len(body["answer"]) > 10
    assert "0.74" not in body["answer"]
    assert "3 / 5 methods" not in str(body)

    # Sportscode export returns 404 on unknown and matches episode identity on valid ID
    assert client.get("/api/export/sportscode/ep_99_nonexistent").status_code == 404
    res_xml = client.get(f"/api/export/sportscode/{target_id}")
    assert res_xml.status_code == 200
    assert target_id in res_xml.text
    assert "HIGH (3/5 methods)" not in res_xml.text


def test_loopback_default_and_admin_safe_dom():
    run_studio_src = (ROOT_DIR / "run_studio.py").read_text(encoding="utf-8")
    assert 'os.getenv("TEMPO_HOST", "127.0.0.1")' in run_studio_src
    assert 'host="0.0.0.0"' not in run_studio_src

    admin_html = (ROOT_DIR / "app" / "static" / "admin.html").read_text(encoding="utf-8")
    assert "tdRoute.appendChild(document.createTextNode" in admin_html
    assert "auditTableBody.innerHTML = events.map" not in admin_html


def test_env_sentinel_blocks_real_env_and_offline_guard(monkeypatch):
    import conftest
    from app.server import _get_env_file
    env_path = _get_env_file()
    assert env_path.resolve() != (ROOT_DIR / ".env").resolve()
    assert env_path.resolve() == conftest.TEST_ENV_FILE.resolve()

    with conftest.allow_expected_env_sentinel():
        with pytest.raises(AssertionError, match="real .env"):
            (ROOT_DIR / ".env").read_text(encoding="utf-8")
        with pytest.raises(AssertionError, match="real .env"):
            open(ROOT_DIR / ".env", "r", encoding="utf-8")

    with conftest.allow_expected_network_block():
        with pytest.raises(conftest.OutboundNetworkBlockedError, match="blocked in pytest"):
            import urllib.request
            urllib.request.urlopen("https://example.com", timeout=1)


def test_swallowed_network_attempt_cannot_false_pass():
    """Verifies conftest detects unmocked outbound calls even if caught internally."""
    import conftest

    narrator._api_key = "AIzaSyD-UnmockedSwallowRegressionKey123"
    # generate_dossier catches Exception internally and builds fallback,
    # so without conftest tracking this would silently pass offline.
    res = narrator.generate_dossier({"meta": {"id": "ep_swallow_test"}})
    assert res["source"] == "tempo-rule-engine"
    assert len(conftest.UNMOCKED_NETWORK_ATTEMPTS) >= 1
    assert conftest.UNMOCKED_NETWORK_ATTEMPTS[0].startswith("urlopen:")
    # Acknowledge recorded attempts so fixture teardown validates this explicit assertion cleanly.
    conftest.UNMOCKED_NETWORK_ATTEMPTS.clear()


def test_isolated_routes_catalog_reset_and_zero_credential_output(capsys):
    """
    Isolated FastAPI route & legacy-asset smoke test (runs strictly under conftest guards).
    Verifies catalog cache starts clean across tests and no ephemeral admin secret is emitted.
    """
    import conftest
    assert len(catalog._cache) == 0
    assert catalog._manifest is None
    assert admin_auth._admin_key == conftest.TEST_ADMIN_KEY

    client = TestClient(app)
    for route in (
        "/",
        "/matches",
        "/structure",
        "/warroom",
        "/analytics",
        "/coach",
        "/admin",
        "/static/matches.js",
        "/api/status",
        "/api/episodes",
    ):
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} returned {resp.status_code}"
        _assert_no_secret_tokens(resp.text, conftest.TEST_ADMIN_KEY)

    assert client.get("/404").status_code == 404
    for legacy_path in (
        "/static/studio.js",
        "/static/Episode07Pitch.tsx",
        "/static/data/episode_07_frames.json",
    ):
        assert client.get(legacy_path).status_code == 404

    captured = capsys.readouterr()
    combined_io = captured.out + captured.err
    assert "Generated Ephemeral Admin Secret" not in combined_io
    assert conftest.TEST_ADMIN_KEY not in combined_io


def _assert_no_secret_tokens(text: str, forbidden_admin_key: str) -> None:
    import re
    assert forbidden_admin_key not in text
    assert not re.search(r"AIza[0-9A-Za-z\-_]{20,}", text)
    assert "Generated Ephemeral Admin Secret" not in text


def test_provider_rejection_vs_unavailable_and_secret_safety():
    import urllib.error
    import io
    client = TestClient(app)
    valid_token = admin_auth.create_session_token()

    # Provider 401/400 rejection -> HTTP 400 without secret leakage
    http_401 = urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models?key=AIzaSyD-SecretKeyShouldNeverLeak12345",
        code=401,
        msg="Unauthorized",
        hdrs=None,
        fp=io.BytesIO(b'{"error":{"message":"API key AIzaSyD-SecretKeyShouldNeverLeak12345 invalid"}}'),
    )
    with patch("urllib.request.urlopen", side_effect=http_401):
        res_rej = client.post(
            "/api/configure_gemini",
            headers={"Authorization": f"Bearer {valid_token}"},
            json={"api_key": "AIzaSyD-SecretKeyShouldNeverLeak12345"},
        )
        assert res_rej.status_code == 400
        assert "AIzaSyD" not in res_rej.text
        assert "invalid" not in res_rej.text.lower()

    # Upstream network failure / URLError -> HTTP 503 (distinct from key rejection)
    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("DNS lookup failed")):
        res_down = client.post(
            "/api/configure_gemini",
            headers={"Authorization": f"Bearer {valid_token}"},
            json={"api_key": "AIzaSyD-SecretKeyShouldNeverLeak12345"},
        )
        assert res_down.status_code == 503
        assert "AIzaSyD" not in res_down.text

    # Upstream 503 HTTPError on admin config endpoint -> HTTP 503
    http_503 = urllib.error.HTTPError(
        url="https://generativelanguage.googleapis.com/v1beta/models",
        code=503,
        msg="Service Unavailable",
        hdrs=None,
        fp=io.BytesIO(b"backend overload"),
    )
    with patch("urllib.request.urlopen", side_effect=http_503):
        res_admin_down = client.post(
            "/api/admin/config/gemini",
            headers={"Authorization": f"Bearer {valid_token}"},
            json={"gemini_key": "AIzaSyD-SecretKeyShouldNeverLeak12345"},
        )
        assert res_admin_down.status_code == 503


def test_narration_cache_isolation_and_legacy_asset_guard():
    import app.server as srv
    client = TestClient(app)
    valid_token = admin_auth.create_session_token()
    manifest = catalog.get_manifest()
    assert len(manifest) >= 2
    ep1_id = manifest[0]["id"]
    ep2_id = manifest[1]["id"]

    # Ensure baseline catalog entries exist and start deterministic
    res_base = client.get(f"/api/episode/{ep1_id}")
    assert res_base.status_code == 200
    assert catalog._cache[ep1_id]["cf_dossier"]["source"] == "tempo-rule-engine"

    with patch.object(narrator, "validate_api_key", return_value=(True, "gemini-flash-lite-latest")):
        cfg = client.post(
            "/api/configure_gemini",
            headers={"Authorization": f"Bearer {valid_token}"},
            json={"api_key": "AIzaSyD-ValidNarrationIsolationKey12345"},
        )
        assert cfg.status_code == 200

    ai_payload = {
        "headline": "AI TEST HEADLINE",
        "executive_summary": "Separate store test summary.",
        "source": "gemini-ai",
        "model": "gemini-flash-lite-latest",
    }
    with patch.object(narrator, "generate_dossier", return_value=ai_payload):
        gen = client.post(f"/api/generate_ai_dossier/{ep1_id}")
        assert gen.status_code == 200
        assert gen.json()["dossier"]["headline"] == "AI TEST HEADLINE"

    # catalog._cache must NOT be mutated; other episodes must not be contaminated
    assert catalog._cache[ep1_id]["cf_dossier"]["source"] == "tempo-rule-engine"
    assert catalog._cache[ep1_id]["cf_dossier"]["headline"] != "AI TEST HEADLINE"
    assert ep1_id in srv._narration_store

    res_ep1 = client.get(f"/api/episode/{ep1_id}")
    assert res_ep1.json()["cf_dossier"]["headline"] == "AI TEST HEADLINE"
    res_ep2 = client.get(f"/api/episode/{ep2_id}")
    assert res_ep2.json()["cf_dossier"]["source"] == "tempo-rule-engine"

    # Error/fallback generation must invalidate stored AI narration without poisoning catalog
    fallback_payload = {
        "headline": "Fallback",
        "executive_summary": "Fallback summary",
        "source": "tempo-rule-engine",
    }
    with patch.object(narrator, "generate_dossier", return_value=fallback_payload):
        gen_fail = client.post(f"/api/generate_ai_dossier/{ep1_id}")
        assert gen_fail.status_code == 502
        assert ep1_id not in srv._narration_store

    res_after_fail = client.get(f"/api/episode/{ep1_id}")
    assert res_after_fail.json()["cf_dossier"]["source"] == "tempo-rule-engine"

    # Re-store then clear key -> narration store invalidated cleanly
    with patch.object(narrator, "generate_dossier", return_value=ai_payload):
        assert client.post(f"/api/generate_ai_dossier/{ep1_id}").status_code == 200
        assert ep1_id in srv._narration_store

    clr = client.post("/api/clear_gemini", headers={"Authorization": f"Bearer {valid_token}"})
    assert clr.status_code == 200
    assert ep1_id not in srv._narration_store
    assert client.get(f"/api/episode/{ep1_id}").json()["cf_dossier"]["source"] == "tempo-rule-engine"

    # Legacy static illustrative assets must not be served
    for legacy_path in ("/static/data/episode_07_frames.json", "/static/studio.js", "/static/Episode07Pitch.tsx"):
        assert client.get(legacy_path).status_code == 404

