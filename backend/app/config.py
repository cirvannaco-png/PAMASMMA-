"""PAMASMMA v4.3.0 — Configuration
Provider-neutral intelligence with explicit durable/ephemeral persistence modes.
"""
from functools import lru_cache
from secrets import token_urlsafe

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        case_sensitive=False,
        protected_namespaces=("settings_",),
    )

    app_name: str = "PAMASMMA"
    app_version: str = "4.3.0"
    app_env: str = "production"
    debug: bool = False

    secret_key: str | None = Field(default=None, min_length=32)
    # Existing Render secret: direct founder sign-in credential.
    bootstrap_token: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="PAMASMMA_BOOTSTRAP_TOKEN",
    )
    # Read the historical name independently so two deployed aliases may
    # coexist during migration without one silently shadowing the other.
    legacy_bootstrap_token: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices(
            "founder_bootstrap_token",
            "FOUNDER_BOOTSTRAP_TOKEN",
        ),
    )
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7
    allowed_origins: list[str] = ["http://localhost:3000"]

    founder_user_id: str = "kelson-mwangi-cirvanna"
    founder_username: str = "kelson@cirvanna.co"

    persistence_mode: str = "postgres"
    database_url: str | None = None
    # Keep the free-tier connection footprint small while reusing pooled
    # connections across requests; tune through env vars when concurrency grows.
    database_pool_size: int = 3
    database_max_overflow: int = 2
    database_pool_timeout: int = 30
    redis_url: str | None = None
    redis_session_ttl_seconds: int = 1800
    redis_cache_ttl_seconds: int = 300

    # Cloudflare R2 S3-compatible object storage. Credentials remain server-side.
    r2_account_id: str | None = None
    r2_bucket_name: str | None = None
    r2_access_key_id: SecretStr | None = None
    r2_secret_access_key: SecretStr | None = None
    r2_endpoint_url: str | None = None

    model_provider: str = "kernel"
    model_name: str = "llama3.2:3b"
    model_max_tokens: int = 2048
    model_api_base_url: str | None = None
    model_api_key: SecretStr | None = None
    model_timeout_seconds: int = 60
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_seconds: int = 60
    gemini_max_output_tokens: int = Field(default=8192, ge=1024, le=8192)
    gemini_thinking_budget_routine: int = Field(default=512, ge=0, le=24576)
    gemini_thinking_budget_moderate: int = Field(default=1024, ge=0, le=24576)
    gemini_thinking_budget_complex: int = Field(default=3072, ge=0, le=24576)
    gemini_thinking_budget_strategic: int = Field(default=6144, ge=0, le=24576)
    gemini_thinking_level: str = "high"
    gemini_image_api_key: SecretStr | None = None
    gemini_image_model: str = "gemini-3.1-flash-lite-image"
    gemini_image_timeout_seconds: int = 180

    # Optional Cloudflare Workers AI fallback. Disabled unless explicitly enabled.
    cloudflare_ai_account_id: str | None = None
    cloudflare_ai_api_token: SecretStr | None = None
    cloudflare_ai_model: str = "@cf/zai-org/glm-4.7-flash"
    cloudflare_ai_gateway_id: str = "pamasmma"
    cloudflare_ai_timeout_seconds: int = Field(default=25, ge=5, le=60)
    cloudflare_ai_max_output_tokens: int = Field(default=1536, ge=128, le=4096)
    cloudflare_ai_fallback_enabled: bool = False
    # Task-aware fast paths are enabled by default. Sensitive requests remain
    # pinned to the local kernel; Cloudflare failures fall back to Gemini.
    cloudflare_ai_routine_enabled: bool = True
    cloudflare_ai_moderate_enabled: bool = True

    # Isolated Cloudflare Browser Run and Workers AI edge gateway.
    browser_worker_url: str | None = None
    browser_worker_token: SecretStr | None = None
    browser_timeout_seconds: int = Field(default=45, ge=10, le=60)

    # Optional Cloudflare media queue gateway; direct Fal submission remains the fallback.
    media_gateway_url: str | None = None
    media_gateway_token: SecretStr | None = None
    media_executor_token: SecretStr | None = None
    json2video_api_key: SecretStr | None = None
    shotstack_api_key: SecretStr | None = None
    shotstack_environment: str = Field(default="stage", pattern="^(stage|v1)$")
    creatomate_api_key: SecretStr | None = None

    # Optional external public-web search provider; never exposed to clients.
    tavily_api_key: SecretStr | None = None

    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-4-6"
    anthropic_max_tokens: int = 2048
    anthropic_timeout_seconds: int = 60

    embedding_provider: str = "local"
    openai_api_key: str | None = None
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    vector_similarity_threshold: float = 0.78

    knowledge_max_upload_mb: int = 100
    knowledge_max_archive_extract_mb: int = 250
    knowledge_max_archive_files: int = 2000
    knowledge_max_chunks_per_source: int = 10000
    knowledge_memory_source_limit: int = 25
    knowledge_memory_chunk_limit: int = 1000
    knowledge_chunk_size: int = 420
    knowledge_chunk_overlap: int = 60
    knowledge_similarity_threshold: float = 0.68
    knowledge_transcription_provider: str = "openai"
    knowledge_transcription_model: str = "gpt-4o-mini-transcribe"
    knowledge_media_timeout_seconds: int = 900

    @property
    def knowledge_max_upload_bytes(self) -> int:
        return self.knowledge_max_upload_mb * 1024 * 1024

    @property
    def knowledge_max_archive_extract_bytes(self) -> int:
        return self.knowledge_max_archive_extract_mb * 1024 * 1024

    intelligence_memory_limit: int = 5
    intelligence_max_specialists: int = 4
    intelligence_revision_enabled: bool = True
    intelligence_cloud_for_sensitive: bool = False

    webauthn_rp_id: str = "pamasmma.app"
    webauthn_rp_name: str = "PAMASMMA"
    webauthn_origin: str = "https://pamasmma.app"

    totp_issuer: str = "PAMASMMA"
    totp_digits: int = 6
    totp_interval: int = 30

    scheduler_timezone: str = "Africa/Nairobi"
    scheduler_enabled: bool = False
    qstash_scheduler_enabled: bool = False
    qstash_scheduler_base_url: str | None = None
    qstash_current_signing_key: SecretStr | None = None
    qstash_next_signing_key: SecretStr | None = None

    rate_limit_auth_per_minute: int = 5
    rate_limit_api_per_minute: int = 60
    rate_limit_cognitive_per_minute: int = 20

    personality_assertiveness: float = 0.84
    personality_verbosity: float = 0.72
    personality_formality: float = 0.61
    personality_strategic_depth: float = 0.91

    # Google Workspace OAuth. Secrets are injected at deployment time.
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str | None = None
    # Separate OpenID Connect callback for PAMASMMA account sign-in.
    google_auth_redirect_uri: str = "https://pamasmma-api-free.onrender.com/api/v1/auth/google/callback"
    ordinary_user_enrollment_code: SecretStr = Field(
        default=SecretStr("5"),
        validation_alias="PAMASMMA_USER_ENROLLMENT_CODE",
    )
    # MCP egress allowlist: exact hostnames approved for outbound tool execution.
    mcp_allowed_hosts: list[str] = []
    mcp_oauth_redirect_uri: str = "http://localhost:8000/api/v1/integrations/mcp/oauth/cimd/callback"
    # Optional public HTTPS OAuth Client ID Metadata Document URL. When a provider
    # advertises CIMD support, the MCP SDK uses this instead of dynamic registration.
    mcp_oauth_client_metadata_url: str | None = None
    mcp_oauth_flow_timeout_seconds: int = 300

    # Social Growth / Platform OAuth. Secrets are injected at deployment time.
    social_meta_client_id: str | None = None
    social_meta_client_secret: str | None = None
    social_meta_redirect_uri: str | None = None
    social_meta_graph_version: str = "v23.0"
    social_meta_scopes: str = "pages_show_list,pages_manage_posts,pages_read_engagement,instagram_basic,instagram_content_publish,instagram_manage_comments"
    social_tiktok_client_key: str | None = None
    social_tiktok_client_secret: str | None = None
    social_tiktok_redirect_uri: str | None = None
    social_tiktok_scopes: str = "user.info.basic,video.publish"
    social_youtube_client_id: str | None = None
    social_youtube_client_secret: str | None = None
    social_youtube_redirect_uri: str | None = None
    social_youtube_scopes: str = "https://www.googleapis.com/auth/youtube.readonly https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl https://www.googleapis.com/auth/yt-analytics.readonly"
    social_linkedin_client_id: str | None = None
    social_linkedin_client_secret: str | None = None
    social_linkedin_redirect_uri: str | None = None
    social_linkedin_scopes: str = "openid profile w_member_social rw_ads"
    social_linkedin_version: str = "202609"
    social_x_client_id: str | None = None
    social_x_client_secret: str | None = None
    social_x_redirect_uri: str | None = None
    social_x_scopes: str = "tweet.read tweet.write users.read offline.access"
    social_threads_client_id: str | None = None
    social_threads_client_secret: str | None = None
    social_threads_redirect_uri: str | None = None
    social_threads_scopes: str = "threads_basic,threads_content_publish,threads_manage_replies"
    social_pinterest_app_id: str | None = None
    social_pinterest_app_secret: str | None = None
    social_pinterest_redirect_uri: str | None = None
    social_pinterest_scopes: str = "user_accounts:read,boards:read,boards:write,pins:read,pins:write,ads:read,ads:write"
    social_reddit_client_id: str | None = None
    social_reddit_client_secret: str | None = None
    social_reddit_redirect_uri: str | None = None
    social_reddit_scopes: str = "identity,submit,read,comment"
    social_telegram_bot_token: str | None = None
    social_whatsapp_access_token: str | None = None
    social_whatsapp_phone_number_id: str | None = None
    social_whatsapp_founder_wa_id: str | None = None
    social_whatsapp_authorized_users: dict[str, str] = Field(default_factory=dict)
    social_whatsapp_customer_context: str = ""
    social_whatsapp_app_secret: SecretStr | None = None
    social_whatsapp_webhook_verify_token: SecretStr | None = None
    social_autopilot_enabled: bool = False
    social_ads_autonomous_enabled: bool = False
    social_sync_batch_size: int = 100
    social_delivery_max_attempts: int = 5
    social_delivery_retry_base_seconds: int = 30
    social_delivery_lease_seconds: int = 300

    # Postiz workspace API integration. Keep the key server-side only.
    postiz_api_key: SecretStr | None = None
    postiz_api_url: str = "https://api.postiz.com"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def is_persistent(self) -> bool:
        return self.persistence_mode.lower() == "postgres"

    @model_validator(mode="after")
    def validate_security(self) -> "Settings":
        r2_values = (self.r2_account_id, self.r2_bucket_name, self.r2_access_key_id, self.r2_secret_access_key)
        if any(r2_values) and not all(r2_values):
            raise ValueError("R2_ACCOUNT_ID, R2_BUCKET_NAME, R2_ACCESS_KEY_ID, and R2_SECRET_ACCESS_KEY must be configured together.")
        if self.persistence_mode not in {"postgres", "memory"}:
            raise ValueError("PERSISTENCE_MODE must be 'postgres' or 'memory'.")
        if not self.secret_key:
            if self.is_production:
                raise ValueError("SECRET_KEY must be configured in production.")
            self.secret_key = token_urlsafe(48)
        if self.is_persistent and not self.database_url:
            raise ValueError("DATABASE_URL is required when PERSISTENCE_MODE=postgres.")
        if self.social_delivery_max_attempts < 1:
            raise ValueError("SOCIAL_DELIVERY_MAX_ATTEMPTS must be at least 1.")
        if self.social_delivery_retry_base_seconds < 1:
            raise ValueError("SOCIAL_DELIVERY_RETRY_BASE_SECONDS must be at least 1.")
        if self.social_delivery_lease_seconds < 30:
            raise ValueError("SOCIAL_DELIVERY_LEASE_SECONDS must be at least 30.")
        if self.knowledge_max_upload_mb < 1:
            raise ValueError("KNOWLEDGE_MAX_UPLOAD_MB must be at least 1.")
        if (
            self.knowledge_chunk_overlap < 0
            or self.knowledge_chunk_overlap >= self.knowledge_chunk_size
        ):
            raise ValueError("Knowledge chunk overlap must be non-negative and smaller than chunk size.")
        if self.knowledge_max_archive_extract_mb < 1:
            raise ValueError("KNOWLEDGE_MAX_ARCHIVE_EXTRACT_MB must be at least 1.")
        if self.knowledge_max_archive_files < 1:
            raise ValueError("KNOWLEDGE_MAX_ARCHIVE_FILES must be at least 1.")
        if self.knowledge_max_chunks_per_source < 1:
            raise ValueError("KNOWLEDGE_MAX_CHUNKS_PER_SOURCE must be at least 1.")
        if self.knowledge_memory_source_limit < 1:
            raise ValueError("KNOWLEDGE_MEMORY_SOURCE_LIMIT must be at least 1.")
        if self.knowledge_memory_chunk_limit < 1:
            raise ValueError("KNOWLEDGE_MEMORY_CHUNK_LIMIT must be at least 1.")
        if self.embedding_provider == "openai" and not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when EMBEDDING_PROVIDER=openai.")
        if self.model_provider == "anthropic" and not self.anthropic_api_key:
            raise ValueError("ANTHROPIC_API_KEY is required when MODEL_PROVIDER=anthropic.")
        if self.model_provider == "gemini" and not self.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required when MODEL_PROVIDER=gemini.")
        cloudflare_ai_values = (self.cloudflare_ai_account_id, self.cloudflare_ai_api_token)
        if any(cloudflare_ai_values) and not all(cloudflare_ai_values):
            raise ValueError("CLOUDFLARE_AI_ACCOUNT_ID and CLOUDFLARE_AI_API_TOKEN must be configured together.")
        browser_values = (self.browser_worker_url, self.browser_worker_token)
        if any(browser_values) and not all(browser_values):
            raise ValueError("BROWSER_WORKER_URL and BROWSER_WORKER_TOKEN must be configured together.")
        if self.browser_worker_url and not self.browser_worker_url.startswith("https://"):
            raise ValueError("BROWSER_WORKER_URL must use HTTPS.")
        media_gateway_values = (
            self.media_gateway_url,
            self.media_gateway_token,
            self.media_executor_token,
        )
        if any(media_gateway_values) and not all(media_gateway_values):
            raise ValueError(
                "MEDIA_GATEWAY_URL, MEDIA_GATEWAY_TOKEN, and MEDIA_EXECUTOR_TOKEN must be configured together."
            )
        if self.media_gateway_url and not self.media_gateway_url.startswith("https://"):
            raise ValueError("MEDIA_GATEWAY_URL must use HTTPS.")
        cloudflare_routing_enabled = (
            self.cloudflare_ai_fallback_enabled
            or self.cloudflare_ai_routine_enabled
            or self.cloudflare_ai_moderate_enabled
        )
        cloudflare_credentials_configured = all(cloudflare_ai_values) or all(browser_values)
        if (
            self.app_env in {"production", "staging"}
            and cloudflare_routing_enabled
            and not cloudflare_credentials_configured
        ):
            raise ValueError(
                "Cloudflare AI routing requires the authenticated edge worker or direct Workers AI credentials."
            )
        if self.gemini_thinking_level not in {"low", "medium", "high"}:
            raise ValueError("GEMINI_THINKING_LEVEL must be low, medium, or high.")
        if any(
            budget > self.gemini_max_output_tokens
            for budget in (
                self.gemini_thinking_budget_routine,
                self.gemini_thinking_budget_moderate,
                self.gemini_thinking_budget_complex,
                self.gemini_thinking_budget_strategic,
            )
        ):
            raise ValueError("Gemini thinking budgets must not exceed GEMINI_MAX_OUTPUT_TOKENS.")
        if self.model_provider == "openai-compatible" and not self.model_api_base_url:
            raise ValueError("MODEL_API_BASE_URL is required for openai-compatible provider.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
