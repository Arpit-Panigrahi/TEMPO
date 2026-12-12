"""
TEMPO Security: Defense-in-Depth ASGI Middleware.
Enforces OWASP security headers, input sanitization, rate limiting, and real-time audit logging.
"""

import time
import re
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from tempo.security.audit import audit_logger, SecretMasker
from tempo.security.rate_limiter import rate_limiter
from tempo.security.auth import admin_auth


class SecurityHardeningMiddleware(BaseHTTPMiddleware):
    """Comprehensive security middleware for the TEMPO Tactical Studio."""

    # Path traversal and injection rejection pattern
    TRAVERSAL_PATTERN = re.compile(r'(\.\./|\.\.\|%2e%2e|/etc/|/proc/|<script|javascript:|select.+from)', re.IGNORECASE)

    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        client_ip = self._get_client_ip(request)
        path = request.url.path
        method = request.method

        # 1. Path Sanitization & Injection Prevention
        if self.TRAVERSAL_PATTERN.search(path) or self.TRAVERSAL_PATTERN.search(str(request.query_params)):
            duration_ms = (time.time() - start_time) * 1000.0
            audit_logger.record(
                client_ip=client_ip,
                method=method,
                path=path,
                status_code=403,
                duration_ms=duration_ms,
                severity="SECURITY_ALERT",
                message=f"Blocked path traversal or injection attempt in URL: {path}"
            )
            return JSONResponse(
                status_code=403,
                content={"error": "Forbidden: Request contains disallowed traversal or injection patterns."}
            )

        # 2. Rate Limiting Check
        category = "global"
        if "/generate_ai_dossier" in path:
            category = "llm"
        elif "/api/admin/auth" in path:
            category = "admin"

        allowed, current_count, retry_after = rate_limiter.check(client_ip, category)
        if not allowed:
            duration_ms = (time.time() - start_time) * 1000.0
            audit_logger.record(
                client_ip=client_ip,
                method=method,
                path=path,
                status_code=429,
                duration_ms=duration_ms,
                severity="SECURITY_ALERT",
                message=f"Rate limit exceeded for category [{category}] ({current_count} reqs). Retry after {retry_after}s."
            )
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(retry_after)},
                content={"error": f"Too Many Requests. Rate limit exceeded. Retry in {retry_after} seconds."}
            )

        # 3. Process Request
        severity = "INFO"
        status_code = 500
        response = None
        try:
            response = await call_next(request)
            status_code = response.status_code
            if status_code >= 400:
                severity = "WARNING"
        except Exception as exc:
            duration_ms = (time.time() - start_time) * 1000.0
            sanitized_exc = SecretMasker.mask(str(exc))
            audit_logger.record(
                client_ip=client_ip,
                method=method,
                path=path,
                status_code=500,
                duration_ms=duration_ms,
                severity="SECURITY_ALERT",
                message=f"Unhandled server exception: {sanitized_exc}"
            )
            raise exc

        duration_ms = (time.time() - start_time) * 1000.0

        # Flag unauthorized admin access as SECURITY_ALERT
        if path.startswith("/api/admin/") and status_code in (401, 403):
            severity = "SECURITY_ALERT"

        # 4. Audit Log Entry
        audit_logger.record(
            client_ip=client_ip,
            method=method,
            path=path,
            status_code=status_code,
            duration_ms=duration_ms,
            severity=severity,
            message=f"{method} {path} -> {status_code} ({duration_ms:.1f}ms)"
        )

        # 5. Inject OWASP Security Headers
        self._apply_security_headers(response)
        return response

    def _get_client_ip(self, request: Request) -> str:
        """Safely extracts client IP address."""
        if request.client:
            return request.client.host
        # Fallback to forwarded header if direct host unavailable
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return "127.0.0.1"

    def _apply_security_headers(self, response: Response):
        """Applies standard OWASP defense-in-depth headers."""
        headers = response.headers
        headers["X-Content-Type-Options"] = "nosniff"
        headers["X-Frame-Options"] = "DENY"
        headers["X-XSS-Protection"] = "1; mode=block"
        headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none';"
        )
        headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        headers["Pragma"] = "no-cache"
        headers["Expires"] = "0"
