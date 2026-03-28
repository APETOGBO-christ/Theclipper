import json
import logging
import os
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


TRACE_HEADER = "x-trace-id"
_trace_id_ctx: ContextVar[str] = ContextVar("trace_id", default="-")


def get_trace_id() -> str:
    return _trace_id_ctx.get()


def set_trace_id(trace_id: str) -> None:
    _trace_id_ctx.set(trace_id)


def clear_trace_id() -> None:
    _trace_id_ctx.set("-")


def generate_trace_id() -> str:
    return uuid4().hex


class TraceIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = get_trace_id()
        return True


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": getattr(record, "trace_id", "-"),
        }

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=True)


def configure_logging() -> None:
    logs_dir = Path("logs")
    logs_dir.mkdir(parents=True, exist_ok=True)

    log_level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    log_level = getattr(logging, log_level_name, logging.INFO)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(log_level)

    formatter = JsonLogFormatter()
    trace_filter = TraceIdFilter()

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(log_level)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(trace_filter)

    app_file_handler = logging.FileHandler(logs_dir / "backend.log")
    app_file_handler.setLevel(log_level)
    app_file_handler.setFormatter(formatter)
    app_file_handler.addFilter(trace_filter)

    error_file_handler = logging.FileHandler(logs_dir / "backend-error.log")
    error_file_handler.setLevel(logging.ERROR)
    error_file_handler.setFormatter(formatter)
    error_file_handler.addFilter(trace_filter)

    root_logger.addHandler(stream_handler)
    root_logger.addHandler(app_file_handler)
    root_logger.addHandler(error_file_handler)


class _NoOpMetrics:
    def record_cache_lookup(self, *, layer: str, payload: str, hit: bool) -> None:
        return None

    def record_transcription_duration(
        self,
        seconds: float,
        *,
        source_type: str,
        processing_mode: str,
        cache_hit: bool,
    ) -> None:
        return None

    def record_analysis_duration(
        self,
        seconds: float,
        *,
        processing_mode: str,
        cache_hit: bool,
    ) -> None:
        return None

    def record_clip_duration(
        self,
        seconds: float,
        *,
        output_format: str,
        subtitles_enabled: bool,
    ) -> None:
        return None

    def record_clip_render_duration(
        self,
        seconds: float,
        *,
        output_format: str,
        subtitles_enabled: bool,
        renderer: str,
    ) -> None:
        return None

    def record_task_duration(
        self,
        seconds: float,
        *,
        processing_mode: str,
        status: str,
    ) -> None:
        return None


class AppMetrics:
    def __init__(self, meter) -> None:
        self.cache_requests = meter.create_counter(
            "supoclip_cache_requests_total",
            description="Cache lookup attempts for transcript and analysis payloads.",
        )
        self.transcription_duration = meter.create_histogram(
            "supoclip_transcription_duration_seconds",
            unit="s",
            description="Time spent generating or loading a transcript.",
        )
        self.analysis_duration = meter.create_histogram(
            "supoclip_analysis_duration_seconds",
            unit="s",
            description="Time spent generating or loading transcript analysis.",
        )
        self.clip_duration = meter.create_histogram(
            "supoclip_clip_duration_seconds",
            unit="s",
            description="Duration of clips selected for rendering.",
        )
        self.clip_render_duration = meter.create_histogram(
            "supoclip_clip_render_duration_seconds",
            unit="s",
            description="Time spent rendering a single clip.",
        )
        self.task_duration = meter.create_histogram(
            "supoclip_task_duration_seconds",
            unit="s",
            description="End-to-end task processing time.",
        )

    def record_cache_lookup(self, *, layer: str, payload: str, hit: bool) -> None:
        self.cache_requests.add(
            1,
            {
                "cache_layer": layer,
                "payload": payload,
                "result": "hit" if hit else "miss",
            },
        )

    def record_transcription_duration(
        self,
        seconds: float,
        *,
        source_type: str,
        processing_mode: str,
        cache_hit: bool,
    ) -> None:
        self.transcription_duration.record(
            max(seconds, 0.0),
            {
                "source_type": source_type,
                "processing_mode": processing_mode,
                "cache_hit": cache_hit,
            },
        )

    def record_analysis_duration(
        self,
        seconds: float,
        *,
        processing_mode: str,
        cache_hit: bool,
    ) -> None:
        self.analysis_duration.record(
            max(seconds, 0.0),
            {
                "processing_mode": processing_mode,
                "cache_hit": cache_hit,
            },
        )

    def record_clip_duration(
        self,
        seconds: float,
        *,
        output_format: str,
        subtitles_enabled: bool,
    ) -> None:
        self.clip_duration.record(
            max(seconds, 0.0),
            {
                "output_format": output_format,
                "subtitles_enabled": subtitles_enabled,
            },
        )

    def record_clip_render_duration(
        self,
        seconds: float,
        *,
        output_format: str,
        subtitles_enabled: bool,
        renderer: str,
    ) -> None:
        self.clip_render_duration.record(
            max(seconds, 0.0),
            {
                "output_format": output_format,
                "subtitles_enabled": subtitles_enabled,
                "renderer": renderer,
            },
        )

    def record_task_duration(
        self,
        seconds: float,
        *,
        processing_mode: str,
        status: str,
    ) -> None:
        self.task_duration.record(
            max(seconds, 0.0),
            {
                "processing_mode": processing_mode,
                "status": status,
            },
        )


_metrics_collector: AppMetrics | _NoOpMetrics = _NoOpMetrics()
_metrics_initialized = False


def get_metrics() -> AppMetrics | _NoOpMetrics:
    return _metrics_collector


def init_metrics(
    *,
    service_name: str = "supoclip-backend",
    enabled: bool = True,
    prometheus_port: int = 9464,
    prometheus_addr: str = "0.0.0.0",
) -> bool:
    global _metrics_collector, _metrics_initialized

    if not enabled:
        logger.info("OpenTelemetry metrics disabled")
        return False

    if _metrics_initialized:
        return True

    try:
        from prometheus_client import start_http_server
        from opentelemetry import metrics
        from opentelemetry.exporter.prometheus import PrometheusMetricReader
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.resources import SERVICE_NAME, Resource
    except ImportError:
        logger.warning(
            "OpenTelemetry metrics dependencies missing - install opentelemetry-sdk and opentelemetry-exporter-prometheus"
        )
        return False

    try:
        start_http_server(port=prometheus_port, addr=prometheus_addr)

        resource = Resource.create(attributes={SERVICE_NAME: service_name})
        reader = PrometheusMetricReader()
        provider = MeterProvider(resource=resource, metric_readers=[reader])
        metrics.set_meter_provider(provider)

        meter = metrics.get_meter(service_name)
        _metrics_collector = AppMetrics(meter)
        _metrics_initialized = True

        logger.info(
            "OpenTelemetry metrics initialized on %s:%s for %s",
            prometheus_addr,
            prometheus_port,
            service_name,
        )
        return True
    except OSError as exc:
        logger.warning(
            "Failed to start Prometheus metrics server on %s:%s: %s",
            prometheus_addr,
            prometheus_port,
            exc,
        )
        return False
    except Exception as exc:
        logger.error("Failed to initialize OpenTelemetry metrics: %s", exc)
        return False


# ============================================================================
# SENTRY INTEGRATION
# ============================================================================

logger = logging.getLogger(__name__)


def init_sentry(
    dsn: str | None = None,
    environment: str = "production",
    release: str | None = None,
    traces_sample_rate: float = 0.1,
    profiles_sample_rate: float = 0.1,
    enable_performance: bool = True,
) -> bool:
    """
    Initialize Sentry error tracking and performance monitoring.

    Args:
        dsn: Sentry Data Source Name. If not provided, reads from SENTRY_DSN env var.
        environment: Environment name (production, staging, development)
        release: Release version string (defaults to SENTRY_RELEASE or "unknown")
        traces_sample_rate: Fraction of transactions to sample for performance (0.0-1.0)
        profiles_sample_rate: Fraction of transactions to profile (0.0-1.0)
        enable_performance: Whether to enable performance monitoring

    Returns:
        bool: True if Sentry was initialized, False otherwise

    Example:
        >>> init_sentry(environment="production", traces_sample_rate=0.1)
        True

    Environment Variables:
        SENTRY_DSN: Required. Sentry project DSN
        SENTRY_ENVIRONMENT: Optional. Overrides environment parameter
        SENTRY_RELEASE: Optional. Release identifier (e.g., git SHA)
        SENTRY_TRACES_SAMPLE_RATE: Optional. Override traces_sample_rate
    """
    dsn = dsn or os.getenv("SENTRY_DSN")

    if not dsn:
        logger.info("Sentry DSN not configured - error tracking disabled")
        return False

    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
        from sentry_sdk.integrations.redis import RedisIntegration
        from sentry_sdk.integrations.logging import LoggingIntegration

        # Override from environment variables
        environment = os.getenv("SENTRY_ENVIRONMENT", environment)
        release = os.getenv("SENTRY_RELEASE", release or "unknown")
        traces_sample_rate = float(
            os.getenv("SENTRY_TRACES_SAMPLE_RATE", str(traces_sample_rate))
        )

        # Configure integrations
        integrations = [
            FastApiIntegration(
                transaction_style="endpoint",  # Group by endpoint, not URL
                failed_request_status_codes=[500, 599],  # Only track 5xx as errors
            ),
            SqlalchemyIntegration(),
            RedisIntegration(),
            LoggingIntegration(
                level=logging.INFO,  # Capture info and above
                event_level=logging.ERROR,  # Only send errors and critical as events
            ),
        ]

        sentry_sdk.init(
            dsn=dsn,
            environment=environment,
            release=release,
            integrations=integrations,
            traces_sample_rate=traces_sample_rate if enable_performance else 0.0,
            profiles_sample_rate=profiles_sample_rate if enable_performance else 0.0,
            # Performance
            enable_tracing=enable_performance,
            # Privacy
            send_default_pii=False,  # Don't send user IPs, cookies by default
            # Error filtering
            ignore_errors=[
                KeyboardInterrupt,
                "asyncio.CancelledError",
            ],
            # Tag all events
            before_send=_before_send_event,
        )

        logger.info(
            f"✅ Sentry initialized - environment={environment}, "
            f"traces_sample_rate={traces_sample_rate}"
        )
        return True

    except ImportError:
        logger.warning(
            "Sentry SDK not installed - run: uv add 'sentry-sdk[fastapi]'"
        )
        return False
    except Exception as e:
        logger.error(f"Failed to initialize Sentry: {e}")
        return False


def _before_send_event(event, hint):
    """
    Filter and enrich events before sending to Sentry.

    - Add trace ID from context
    - Filter sensitive data
    - Skip health check errors
    """
    # Add trace ID to all events
    trace_id = get_trace_id()
    if trace_id != "-":
        event.setdefault("tags", {})["trace_id"] = trace_id

    # Skip health check errors
    if "request" in event:
        url = event.get("request", {}).get("url", "")
        if "/health" in url or "/metrics" in url:
            return None  # Don't send to Sentry

    # Filter sensitive data from query strings
    if "request" in event and "query_string" in event["request"]:
        query = event["request"]["query_string"]
        for sensitive_param in ["api_key", "token", "secret", "password"]:
            if sensitive_param in query.lower():
                event["request"]["query_string"] = "[FILTERED]"
                break

    return event


def capture_exception(
    exception: Exception,
    context: dict[str, Any] | None = None,
    level: str = "error",
) -> None:
    """
    Manually capture an exception to Sentry with additional context.

    Args:
        exception: The exception to capture
        context: Additional context dict to attach
        level: Severity level (debug, info, warning, error, fatal)

    Example:
        >>> try:
        ...     process_video(url)
        ... except Exception as e:
        ...     capture_exception(e, {"video_url": url, "user_id": user_id})
    """
    try:
        import sentry_sdk

        with sentry_sdk.push_scope() as scope:
            # Add trace ID
            trace_id = get_trace_id()
            if trace_id != "-":
                scope.set_tag("trace_id", trace_id)

            if context:
                scope.set_context("custom_context", context)
            scope.level = level
            sentry_sdk.capture_exception(exception)
    except ImportError:
        logger.error(f"Cannot capture exception - Sentry not installed: {exception}")
    except Exception as e:
        logger.error(f"Error capturing exception to Sentry: {e}")


def capture_message(
    message: str,
    level: str = "info",
    context: dict[str, Any] | None = None,
) -> None:
    """
    Capture a message to Sentry (not an exception).

    Args:
        message: Message to send
        level: Severity level
        context: Additional context

    Example:
        >>> capture_message(
        ...     "Video processing took longer than expected",
        ...     level="warning",
        ...     context={"duration": 300, "video_id": video_id}
        ... )
    """
    try:
        import sentry_sdk

        with sentry_sdk.push_scope() as scope:
            # Add trace ID
            trace_id = get_trace_id()
            if trace_id != "-":
                scope.set_tag("trace_id", trace_id)

            if context:
                scope.set_context("custom_context", context)
            scope.level = level
            sentry_sdk.capture_message(message, level=level)
    except ImportError:
        logger.warning(f"Cannot capture message - Sentry not installed: {message}")
    except Exception as e:
        logger.error(f"Error capturing message to Sentry: {e}")


def set_user_context(user_id: str, email: str | None = None) -> None:
    """
    Set user context for all subsequent Sentry events.

    Args:
        user_id: User identifier
        email: User email (optional)

    Example:
        >>> set_user_context("user_123", "user@example.com")
    """
    try:
        import sentry_sdk

        sentry_sdk.set_user({"id": user_id, "email": email})
    except ImportError:
        pass
    except Exception as e:
        logger.error(f"Error setting Sentry user context: {e}")


def add_breadcrumb(
    message: str,
    category: str = "default",
    level: str = "info",
    data: dict[str, Any] | None = None,
) -> None:
    """
    Add a breadcrumb for debugging context.

    Breadcrumbs are a trail of events that happened before an error.

    Args:
        message: Breadcrumb message
        category: Category (e.g., "auth", "video.processing", "database")
        level: Severity level
        data: Additional data dict

    Example:
        >>> add_breadcrumb(
        ...     "Starting video download",
        ...     category="video.processing",
        ...     data={"video_url": url}
        ... )
    """
    try:
        import sentry_sdk

        sentry_sdk.add_breadcrumb(
            message=message,
            category=category,
            level=level,
            data=data or {},
        )
    except ImportError:
        pass
    except Exception as e:
        logger.error(f"Error adding Sentry breadcrumb: {e}")
