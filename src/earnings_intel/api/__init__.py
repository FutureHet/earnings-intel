"""FastAPI application exposing metrics, retrieval debugging, reports, and healthz."""

from earnings_intel.api.app import app, create_app

__all__ = ["app", "create_app"]
