"""Request metrics and structured logs without logging scoring inputs."""

import json
import logging
import sys
from time import perf_counter

from fastapi import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

logger = logging.getLogger("credit.requests")
logger.setLevel(logging.INFO)
logger.propagate = False
if not logger.handlers:
    logger.addHandler(logging.StreamHandler(sys.stdout))
requests = Counter("credit_http_requests", "HTTP requests by route and status", ["method", "route", "status"])
duration = Histogram("credit_http_duration_seconds", "HTTP request latency", ["method", "route"])
predictions = Counter("credit_model_predictions", "Scored requests by model variant", ["variant"])


def install(app):
    @app.middleware("http")
    async def measure(request, call_next):
        started = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            if route not in ("/metrics", "/health", "/"):
                method = request.method if request.method in ("GET", "POST") else "OTHER"
                elapsed = perf_counter() - started
                requests.labels(method, route, str(status)).inc()
                duration.labels(method, route).observe(elapsed)
                logger.info(
                    json.dumps(
                        {"method": method, "route": route, "status": status, "duration_ms": round(elapsed * 1000, 3)}
                    )
                )

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})
