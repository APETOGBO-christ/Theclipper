"""
HTTP caching middleware for SupoClip API.

Provides intelligent caching headers for static resources and API responses
to reduce server load and improve client performance.
"""

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp
import logging

logger = logging.getLogger(__name__)


class CacheControlMiddleware(BaseHTTPMiddleware):
    """
    Add cache headers to responses based on route patterns.

    Different caching strategies:
    - Static assets (clips, fonts, transitions): Long cache (1 year)
    - API responses: Short cache (1 minute) or no cache
    - Dynamic content: No cache
    """

    def __init__(self, app: ASGIApp):
        super().__init__(app)
        # Configure cache durations (in seconds)
        self.cache_rules = {
            "/clips/": 31536000,  # 1 year - clips are immutable
            "/fonts": 86400,  # 1 day - fonts rarely change
            "/transitions": 86400,  # 1 day
            "/caption-templates": 3600,  # 1 hour
            "/tasks/": 0,  # No cache - dynamic
            "/health": 10,  # 10 seconds
        }

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)

        # Determine cache duration based on path
        cache_duration = self._get_cache_duration(request.url.path)

        if cache_duration > 0:
            # Public cache allowed
            response.headers["Cache-Control"] = (
                f"public, max-age={cache_duration}, immutable"
                if cache_duration > 86400
                else f"public, max-age={cache_duration}"
            )
            # Add ETag for validation
            if "ETag" not in response.headers:
                # Simple ETag based on content length (better than nothing)
                content_length = response.headers.get("Content-Length", "0")
                response.headers["ETag"] = f'"{content_length}"'

        elif cache_duration == 0:
            # No cache
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        # Always add Vary header for CORS
        if "Vary" not in response.headers:
            response.headers["Vary"] = "Origin"

        return response

    def _get_cache_duration(self, path: str) -> int:
        """Get cache duration for a given path."""
        for pattern, duration in self.cache_rules.items():
            if pattern in path:
                return duration
        # Default: no cache for unknown routes
        return 0


def add_security_headers(response: Response) -> Response:
    """
    Add security headers to response.

    Headers added:
    - X-Content-Type-Options: Prevent MIME sniffing
    - X-Frame-Options: Prevent clickjacking
    - X-XSS-Protection: XSS protection (legacy browsers)
    - Referrer-Policy: Privacy protection
    """
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Note: CSP is intentionally not set here as it needs customization per deployment
    return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        return add_security_headers(response)
