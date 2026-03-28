from dotenv import load_dotenv
import os

load_dotenv()

_config_override = None


class Config:
    def __init__(self):
        self.openai_api_key = self._get_optional_env("OPENAI_API_KEY")
        self.openai_base_url = self._get_optional_env("OPENAI_BASE_URL")
        self.anthropic_api_key = self._get_optional_env("ANTHROPIC_API_KEY")
        self.google_api_key = self._get_optional_env("GOOGLE_API_KEY")
        self.youtube_data_api_key = self._get_optional_env("YOUTUBE_DATA_API_KEY")
        self.ollama_base_url = self._get_optional_env("OLLAMA_BASE_URL")
        self.ollama_api_key = self._get_optional_env("OLLAMA_API_KEY")

        self.whisper_model = os.getenv("WHISPER_MODEL", "base")
        self.llm = self._get_optional_env("LLM") or self._infer_default_llm()
        self.assembly_ai_api_key = os.getenv("ASSEMBLY_AI_API_KEY")
        default_analysis_timeout = (
            "90" if (self.llm or "").startswith("ollama:") else "180"
        )
        self.llm_analysis_timeout_seconds = int(
            os.getenv("LLM_ANALYSIS_TIMEOUT_SECONDS", default_analysis_timeout)
        )
        self.llm_analysis_enable_heuristic_fallback = self._get_bool_env(
            "LLM_ANALYSIS_ENABLE_HEURISTIC_FALLBACK", True
        )
        self.ollama_analysis_max_transcript_chars = int(
            os.getenv("OLLAMA_ANALYSIS_MAX_TRANSCRIPT_CHARS", "6000")
        )
        self.faster_whisper_fast_model = os.getenv(
            "FASTER_WHISPER_FAST_MODEL", "small"
        )
        self.faster_whisper_balanced_model = os.getenv(
            "FASTER_WHISPER_BALANCED_MODEL", "small"
        )
        self.faster_whisper_quality_model = os.getenv(
            "FASTER_WHISPER_QUALITY_MODEL", "medium"
        )
        self.faster_whisper_device = os.getenv("FASTER_WHISPER_DEVICE", "cpu")
        self.faster_whisper_compute_type = os.getenv(
            "FASTER_WHISPER_COMPUTE_TYPE", "int8"
        )
        self.faster_whisper_language = self._get_optional_env(
            "FASTER_WHISPER_LANGUAGE"
        )
        self.faster_whisper_vad_filter = self._get_bool_env(
            "FASTER_WHISPER_VAD_FILTER", True
        )
        self.faster_whisper_cpu_threads = int(
            os.getenv("FASTER_WHISPER_CPU_THREADS", "4")
        )
        self.faster_whisper_num_workers = int(
            os.getenv("FASTER_WHISPER_NUM_WORKERS", "1")
        )
        self.pexels_api_key = os.getenv("PEXELS_API_KEY")
        self.apify_api_token = self._get_optional_env("APIFY_API_TOKEN")
        self.youtube_metadata_provider = self._normalize_youtube_metadata_provider(
            os.getenv("YOUTUBE_METADATA_PROVIDER", "yt_dlp")
        )
        self.apify_youtube_default_quality = self._normalize_apify_quality(
            os.getenv("APIFY_YOUTUBE_DEFAULT_QUALITY", "1080")
        )

        self.max_video_duration = int(os.getenv("MAX_VIDEO_DURATION", "18000"))
        self.output_dir = os.getenv("OUTPUT_DIR", "outputs")

        self.max_clips = int(os.getenv("MAX_CLIPS", "10"))
        self.clip_duration = int(os.getenv("CLIP_DURATION", "30"))  # seconds

        self.temp_dir = os.getenv("TEMP_DIR", "temp")

        # Redis configuration
        self.redis_host = os.getenv("REDIS_HOST", "localhost")
        self.redis_port = int(os.getenv("REDIS_PORT", "6379"))
        self.redis_password = self._get_optional_env("REDIS_PASSWORD")
        self.worker_job_timeout_seconds = int(
            os.getenv("WORKER_JOB_TIMEOUT_SECONDS", "28800")
        )
        default_worker_max_jobs = "1" if (self.llm or "").startswith("ollama:") else "4"
        self.worker_max_jobs = int(
            os.getenv("WORKER_MAX_JOBS", default_worker_max_jobs)
        )

        # Fail-safe: queued tasks should not stay queued forever
        self.queued_task_timeout_seconds = int(
            os.getenv("QUEUED_TASK_TIMEOUT_SECONDS", "180")
        )

        self.self_host = self._get_bool_env("SELF_HOST", True)
        self.monetization_enabled = not self.self_host
        self.backend_auth_secret = self._get_optional_env("BACKEND_AUTH_SECRET")
        self.auth_signature_ttl_seconds = int(
            os.getenv("AUTH_SIGNATURE_TTL_SECONDS", "300")
        )
        self.free_plan_task_limit = int(os.getenv("FREE_PLAN_TASK_LIMIT", "10"))
        self.pro_plan_task_limit = int(os.getenv("PRO_PLAN_TASK_LIMIT", "0"))
        self.cors_origins = self._get_csv_env(
            "CORS_ORIGINS",
            [
                "http://localhost:3000",
                "http://sp.localhost:3000",
            ],
        )
        self.resend_api_key = self._get_optional_env("RESEND_API_KEY")
        self.resend_from_email = os.getenv(
            "RESEND_FROM_EMAIL", "SupoClip <onboarding@resend.dev>"
        )
        self.app_base_url = (
            self._get_optional_env("NEXT_PUBLIC_APP_URL") or "http://localhost:3000"
        ).rstrip("/")
        self.discord_feedback_webhook_url = self._get_optional_env("DISCORD_FEEDBACK_WEBHOOK_URL")
        self.discord_sales_webhook_url = self._get_optional_env("DISCORD_SALES_WEBHOOK_URL")
        self.default_processing_mode = os.getenv("DEFAULT_PROCESSING_MODE", "fast")
        self.fast_mode_max_clips = int(os.getenv("FAST_MODE_MAX_CLIPS", "4"))

        # Sentry configuration for error tracking
        self.sentry_dsn = self._get_optional_env("SENTRY_DSN")
        self.sentry_environment = os.getenv("SENTRY_ENVIRONMENT", "production")
        self.sentry_traces_sample_rate = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1"))
        self.otel_metrics_enabled = self._get_bool_env("OTEL_METRICS_ENABLED", True)
        self.otel_metrics_port = int(os.getenv("OTEL_METRICS_PORT", "9464"))
        self.otel_metrics_host = os.getenv("OTEL_METRICS_HOST", "0.0.0.0")
        self.otel_service_name = os.getenv("OTEL_SERVICE_NAME", "supoclip-backend")

    @staticmethod
    def _get_optional_env(name: str):
        value = os.getenv(name)
        if value is None:
            return None

        normalized = value.strip()
        return normalized or None

    @staticmethod
    def _get_bool_env(name: str, default: bool) -> bool:
        value = os.getenv(name)
        if value is None:
            return default
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        return default

    @staticmethod
    def _get_csv_env(name: str, default: list[str]) -> list[str]:
        value = os.getenv(name)
        if not value:
            return default
        return [item.strip() for item in value.split(",") if item.strip()]

    @staticmethod
    def _normalize_apify_quality(value: str | None) -> str:
        normalized = (value or "").strip()
        if normalized in {"360", "480", "720", "1080"}:
            return normalized
        return "1080"

    @staticmethod
    def _normalize_youtube_metadata_provider(value: str | None) -> str:
        normalized = (value or "").strip().lower()
        if normalized == "youtube_data_api":
            return "youtube_data_api"
        return "yt_dlp"

    def resolve_youtube_data_api_key(self) -> str | None:
        return self.youtube_data_api_key or self.google_api_key

    def _infer_default_llm(self) -> str:
        """
        Infer a usable default model based on whichever API key is present.
        Falls back to Google for backward compatibility.
        """
        if self.google_api_key:
            return "google-gla:gemini-3-flash-preview"
        if self.openai_api_key:
            return "openai:gpt-5.2"
        if self.anthropic_api_key:
            return "anthropic:claude-4-sonnet"
        return "google-gla:gemini-3-flash-preview"


def get_config() -> Config:
    override = _config_override
    if override is not None:
        return override
    return Config()


def set_config_override(config: Config | None) -> None:
    global _config_override
    _config_override = config
