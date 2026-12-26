from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _clean_credential(value: str | None) -> str:
    return value.strip() if isinstance(value, str) else ""


def resolve_volcengine_asr_credentials(
    settings: Settings,
    *,
    api_key: str | None = None,
    app_id: str | None = None,
    access_key: str | None = None,
) -> tuple[str, str, str]:
    """Resolve Volcengine ASR auth with the same precedence as the adapter."""

    def resolve(*values: str | None) -> str:
        for value in values:
            cleaned = _clean_credential(value)
            if cleaned:
                return cleaned
        return ""

    return (
        resolve(api_key, settings.volcengine_asr_api_key, settings.volcengine_tts_api_key),
        resolve(app_id, settings.volcengine_asr_app_id, settings.volcengine_tts_app_id),
        resolve(access_key, settings.volcengine_asr_access_key, settings.volcengine_tts_access_key),
    )


def volcengine_asr_credentials_ready(
    *,
    api_key: str | None,
    app_id: str | None,
    access_key: str | None,
    resource_id: str | None,
    ws_url: str | None,
) -> bool:
    api_key = _clean_credential(api_key)
    app_id = _clean_credential(app_id)
    access_key = _clean_credential(access_key)
    return bool(
        (api_key or (app_id and access_key))
        and _clean_credential(resource_id)
        and _clean_credential(ws_url)
    )


class Settings(BaseSettings):
    app_name: str = Field(default="A5 Scenic Guide AI")
    scenic_name: str = Field(default="景区")
    site_id: str = Field(default="default", min_length=1, max_length=64)
    """景区名称：平台按景区自设置的核心配置，注入提示词与欢迎语（在 .env 中按景区配置）。"""
    app_env: str = Field(default="development")
    admin_demo_mode: bool = Field(default=False)
    admin_demo_instance_id: str = Field(default="")
    guide_loop_pilot_enabled: bool = Field(default=False)
    guide_loop_visitor_enabled: bool = Field(default=False)
    knowledge_understanding_enabled: bool = Field(default=False)
    knowledge_understanding_acceptance_enabled: bool = Field(default=False)
    app_host: str = Field(default="0.0.0.0")
    app_port: int = Field(default=8000)
    database_url: str = Field(default="postgresql+asyncpg://postgres:postgres@localhost:5432/a5_scenic_guide")
    """数据库连接URL。本地开发默认 PostgreSQL，部署时通过环境变量覆盖。"""
    processed_data_dir: str = Field(default="../data/processed")
    knowledge_entries_filename: str = Field(default="knowledge_entries.json")
    guide_sections_filename: str = Field(default="guide_sections.json")
    faq_data_path: str = Field(default="../data/processed/faq_entries.json")
    faq_entries_filename: str = Field(default="faq_entries.json")
    route_recommendations_filename: str = Field(default="route_recommendations.json")
    visitor_behavior_summary_filename: str = Field(default="visitor_behavior_summary.json")
    default_knowledge_source: str = Field(default="official_data_pack")
    chroma_persist_dir: str = Field(default="../kb/chroma_db")
    model_cache_dir: str = Field(default="../.cache/huggingface")
    rag_collection_name: str = Field(default="scenic_knowledge_chunks")
    embedding_model_name: str = Field(default="BAAI/bge-small-zh-v1.5")
    faq_semantic_threshold: float = Field(default=0.60, ge=0.0, le=1.0)
    guidematch_enabled: bool = False
    guidematch_model_dir: str = ""
    guidematch_device: str = Field(default="cuda", pattern="^(cuda|cpu)$")
    guidematch_reuse_threshold: float = Field(default=0.70, ge=0, le=1)
    guidematch_min_confidence: float = Field(default=0.40, ge=0, le=1)
    reranker_model_name: str = Field(default="BAAI/bge-reranker-base")
    reranker_batch_size: int = Field(default=8)
    reranker_max_length: int = Field(default=128)
    rag_index_batch_size: int = Field(default=32)
    rag_candidate_k: int = Field(default=5)
    rag_top_k: int = Field(default=5)
    guide_loop_enabled: bool = Field(default=False)
    guide_loop_mode: str = Field(default="assist", pattern="^(off|observe|shadow|assist)$")
    guide_match_reuse_threshold: float = Field(default=0.72, ge=0.0, le=1.0)
    guide_match_clarify_threshold: float = Field(default=0.56, ge=0.0, le=1.0)
    llm_prompt_cost_micros_per_million: int = Field(default=0, ge=0)
    llm_completion_cost_micros_per_million: int = Field(default=0, ge=0)
    llm_provider: str = Field(default="stub")
    llm_api_key: str = Field(default="")
    llm_base_url: str = Field(default="")
    llm_model: str = Field(default="")
    llm_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=512, ge=32, le=4096)
    llm_connect_timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)
    llm_first_token_timeout_seconds: float = Field(default=15.0, gt=0.0, le=120.0)
    llm_read_timeout_seconds: float = Field(default=20.0, gt=0.0, le=120.0)
    llm_total_timeout_seconds: float = Field(default=45.0, gt=0.0, le=300.0)
    llm_max_concurrency: int = Field(default=4, ge=1, le=32)
    llm_max_evidence_documents: int = Field(default=5, ge=1, le=10)
    llm_max_evidence_chars_per_document: int = Field(default=1800, ge=200, le=10000)
    vision_provider: str = Field(default="stub")
    vision_api_key: str = Field(default="")
    vision_base_url: str = Field(default="")
    vision_model: str = Field(default="")
    vision_max_tokens: int = Field(default=1024, ge=32, le=4096)
    vision_connect_timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)
    vision_read_timeout_seconds: float = Field(default=60.0, gt=0.0, le=120.0)
    vision_total_timeout_seconds: float = Field(default=90.0, gt=0.0, le=300.0)
    vision_max_image_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    vision_max_image_pixels: int = Field(default=25_000_000, ge=1, le=100_000_000)
    provider_budget_enabled: bool = Field(default=False)
    provider_budget_max_provider_calls: int = Field(default=20, ge=1, le=1000)
    provider_budget_max_llm_output_tokens: int = Field(default=4096, ge=32, le=100_000)
    provider_budget_max_vision_requests: int = Field(default=5, ge=1, le=1000)
    provider_budget_max_vision_output_tokens: int = Field(default=2048, ge=32, le=100_000)
    provider_budget_max_tts_chars: int = Field(default=10_000, ge=1, le=10_000_000)
    provider_budget_max_asr_seconds: float = Field(default=300.0, gt=0, le=86_400)
    cache_ttl_seconds: int = Field(default=7 * 24 * 60 * 60)
    enable_sample_data: bool = Field(default=True)
    auto_migrate_on_startup: bool = Field(default=True)
    bootstrap_on_startup: bool = Field(default=True)
    serve_frontend: bool = Field(default=True)
    default_avatar_voice: str = Field(default="female_warm")
    asr_provider: str = Field(default="stub")
    asr_api_key: str = Field(default="")
    asr_model: str = Field(default="fun-asr")
    asr_base_url: str = Field(default="https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription")
    asr_task_url: str = Field(default="https://dashscope.aliyuncs.com/api/v1/tasks")
    asr_vocabulary_id: str = Field(default="")
    asr_public_audio_base_url: str = Field(default="")
    asr_upload_dir: str = Field(default="../.uploads/asr")
    knowledge_upload_dir: str = Field(default="../.uploads/knowledge")
    knowledge_import_max_files: int = Field(default=20, ge=1, le=100)
    knowledge_import_max_file_bytes: int = Field(default=50 * 1024 * 1024, ge=1024, le=250 * 1024 * 1024)
    knowledge_import_min_free_bytes: int = Field(default=100 * 1024 * 1024, ge=0)
    knowledge_import_max_pages: int = Field(default=500, ge=1, le=5000)
    knowledge_import_parse_timeout_seconds: int = Field(default=120, ge=1, le=900)
    knowledge_understanding_model: str = Field(default="")
    knowledge_understanding_max_tokens: int = Field(default=1600, ge=256, le=8192)
    knowledge_understanding_timeout_seconds: float = Field(default=45.0, gt=0.0, le=300.0)
    knowledge_understanding_max_concurrency: int = Field(default=2, ge=1, le=16)
    knowledge_evidence_backfill_enabled: bool = Field(default=False)
    knowledge_ocr_enabled: bool = Field(default=False)
    knowledge_ocr_executable: str = Field(default="")
    knowledge_ocr_engine: str = Field(default="tesseract", pattern="^(tesseract|appleocr)$")
    knowledge_ocr_language: str = Field(default="chi_sim", pattern="^[a-zA-Z0-9_+]{1,40}$")
    knowledge_ocr_timeout_seconds: int = Field(default=90, ge=1, le=600)
    asr_timeout_seconds: float = Field(default=180.0, gt=0.0, le=180.0)
    asr_ffprobe_path: str = Field(default="ffprobe", min_length=1, max_length=500)
    asr_probe_timeout_seconds: float = Field(default=3.0, gt=0.0, le=15.0)
    asr_poll_interval_seconds: float = Field(default=0.8, gt=0.0, le=10.0)
    asr_max_audio_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    asr_max_audio_seconds: float = Field(default=180.0, gt=0, le=1800)
    asr_ffmpeg_path: str = Field(default="ffmpeg", min_length=1, max_length=500)
    asr_transcode_timeout_seconds: float = Field(default=20.0, gt=0.0, le=120.0)
    chat_max_active: int = Field(default=8, ge=1, le=1000)
    asr_max_active: int = Field(default=4, ge=1, le=1000)
    vision_max_active: int = Field(default=4, ge=1, le=1000)
    asr_local_model_dir: str = Field(default="D:/A5ScenicGuideModels/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17")
    asr_local_num_threads: int = Field(default=2, ge=1, le=16)
    asr_local_language: str = Field(default="zh")
    ui_asset_upload_dir: str = Field(default="../.uploads/ui-assets")
    ui_asset_manifest_path: str = Field(default="../.config/display_assets.json")
    ui_asset_max_image_bytes: int = Field(default=8 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    tts_provider: str = Field(default="bailian")
    tts_api_key: str = Field(default="")
    tts_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
    )
    tts_model: str = Field(default="cosyvoice-v3-flash")
    tts_voice: str = Field(default="longwan_v3")
    tts_timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    # 火山引擎豆包 TTS（v3 双向流式协议）；X-Api-Key 或 APP ID + Access Token 二选一
    volcengine_tts_app_id: str = Field(default="")
    volcengine_tts_access_key: str = Field(default="")
    volcengine_tts_api_key: str = Field(default="")
    volcengine_tts_resource_id: str = Field(default="seed-tts-2.0")
    volcengine_tts_voice: str = Field(default="zh_female_cancan_uranus_bigtts")
    volcengine_tts_format: str = Field(default="pcm")
    volcengine_tts_sample_rate: int = Field(default=24000, ge=8000, le=48000)
    # 火山豆包 ASR v3 WebSocket 流式输入；完整录音由后端分包发送。
    volcengine_asr_api_key: str = Field(default="")
    volcengine_asr_app_id: str = Field(default="")
    volcengine_asr_access_key: str = Field(default="")
    volcengine_asr_resource_id: str = Field(default="volc.seedasr.sauc.duration")
    volcengine_asr_ws_url: str = Field(
        default="wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_nostream"
    )
    volcengine_asr_language: str = Field(default="zh-CN")
    volcengine_asr_packet_interval_seconds: float = Field(default=0.1, ge=0.0, le=1.0)
    qweather_api_key: str = Field(default="")
    amap_web_service_key: str = Field(default="")
    """高德 Web 服务 Key，仅供服务端路线规划接口使用。"""
    """和风天气 API KEY，仅在服务端使用，前端不接触。留空时接口安全降级。"""
    qweather_api_host: str = Field(default="devapi.qweather.com")
    """和风天气 API Host（控制台分配的专属域名，如 abcxyz.qweatherapi.com）。"""
    qweather_lang: str = Field(default="zh")
    qweather_timeout_seconds: float = Field(default=8.0, gt=0.0, le=60.0)
    qweather_cache_ttl_seconds: int = Field(default=600, ge=0, le=3600)
    qweather_default_lat: float = Field(default=31.4285, ge=-90.0, le=90.0)
    qweather_default_lon: float = Field(default=120.0998, ge=-180.0, le=180.0)
    cass_enabled: bool = False
    cass_demo_enabled: bool = False
    competition_mode: bool = Field(default=False)
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://localhost:5175")
    admin_password: str = Field(default="admin123")
    admin_token_secret: str = Field(default="a5-scenic-admin-secret-key")
    admin_token_ttl_seconds: int = Field(default=8 * 60 * 60, ge=60, le=24 * 60 * 60)
    # No reviewer is enabled by default. Configure only through a private environment variable.
    claim_review_reviewer_key_sha256_json: str = Field(default="{}", repr=False)
    reviewed_locker_location_entry_ids: tuple[int, ...] = ()
    reviewed_activity_fact_entry_ids: dict[
        Literal["outdoor_activity_availability", "activity_minimum_age"], tuple[int, ...]
    ] = Field(default_factory=dict)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def production_security_failures(self) -> tuple[str, ...]:
        if self.app_env.strip().lower() not in {"production", "prod"}:
            return ()
        failures: list[str] = []
        if self.admin_demo_mode:
            failures.append("admin_demo_mode_enabled")
        if self.admin_password == "admin123":
            failures.append("default_admin_password")
        if len(self.admin_password) < 12:
            failures.append("weak_admin_password")
        if self.admin_token_secret == "a5-scenic-admin-secret-key":
            failures.append("default_admin_token_secret")
        if len(self.admin_token_secret) < 32:
            failures.append("weak_admin_token_secret")
        if self.embedding_model_name.strip() == "simple-dev-embedder":
            failures.append("synthetic_embedding_model")
        return tuple(failures)

    @property
    def backend_root(self) -> Path:
        return Path(__file__).resolve().parents[2]

    @property
    def project_root(self) -> Path:
        return self.backend_root.parent

    @property
    def processed_data_root(self) -> Path:
        return (self.backend_root / self.processed_data_dir).resolve()

    @property
    def faq_file(self) -> Path:
        if self.faq_data_path:
            return (self.backend_root / self.faq_data_path).resolve()
        return self.processed_data_root / self.faq_entries_filename

    @property
    def knowledge_entries_file(self) -> Path:
        return self.processed_data_root / self.knowledge_entries_filename

    @property
    def guide_sections_file(self) -> Path:
        return self.processed_data_root / self.guide_sections_filename

    @property
    def route_recommendations_file(self) -> Path:
        return self.processed_data_root / self.route_recommendations_filename

    @property
    def visitor_behavior_summary_file(self) -> Path:
        return self.processed_data_root / self.visitor_behavior_summary_filename

    @property
    def chroma_persist_root(self) -> Path:
        return (self.backend_root / self.chroma_persist_dir).resolve()

    @property
    def model_cache_root(self) -> Path:
        return (self.backend_root / self.model_cache_dir).resolve()

    @property
    def asr_upload_root(self) -> Path:
        return (self.backend_root / self.asr_upload_dir).resolve()

    @property
    def knowledge_upload_root(self) -> Path:
        return (self.backend_root / self.knowledge_upload_dir).resolve()

    @property
    def ui_asset_upload_root(self) -> Path:
        return (self.backend_root / self.ui_asset_upload_dir).resolve()

    @property
    def ui_asset_manifest_file(self) -> Path:
        return (self.backend_root / self.ui_asset_manifest_path).resolve()

    @property
    def volcengine_tts_ready(self) -> bool:
        """火山 TTS 凭据是否可用：X-Api-Key 单凭据，或 APP ID + Access Token 组合。"""
        return bool(self.volcengine_tts_api_key) or bool(
            self.volcengine_tts_app_id and self.volcengine_tts_access_key
        )

    @property
    def volcengine_asr_ready(self) -> bool:
        """火山 ASR 凭据/资源是否齐备；可显式配置 ASR auth，或复用已授权的 TTS auth。"""
        api_key, app_id, access_key = resolve_volcengine_asr_credentials(self)
        return volcengine_asr_credentials_ready(
            api_key=api_key,
            app_id=app_id,
            access_key=access_key,
            resource_id=self.volcengine_asr_resource_id,
            ws_url=self.volcengine_asr_ws_url,
        )

    @property
    def bailian_asr_ready(self) -> bool:
        """百炼 ASR 凭据、模型与提交/轮询地址是否齐备，与 BailianASRService 判定一致。"""
        return all(
            value.strip()
            for value in (
                self.asr_api_key,
                self.asr_model,
                self.asr_base_url,
                self.asr_task_url,
            )
        )

    @property
    def bailian_asr_app_ready(self) -> bool:
        """百炼 ASR 应用级就绪：浏览器录音还需要配置公开音频基础地址。"""
        return self.bailian_asr_ready and bool(self.asr_public_audio_base_url.strip())

    @property
    def tts_ready(self) -> bool:
        """按 tts_provider 判断对应凭据是否齐备，作为是否启用真实 TTS 的统一开关。"""
        if self.tts_provider == "volcengine":
            return self.volcengine_tts_ready
        if self.tts_provider == "bailian":
            return bool(self.tts_api_key)
        return False

    @property
    def processed_data_available(self) -> bool:
        required_files = (
            self.knowledge_entries_file,
            self.guide_sections_file,
            self.faq_file,
            self.route_recommendations_file,
            self.visitor_behavior_summary_file,
        )
        return all(path.exists() for path in required_files)

    @property
    def allowed_cors_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
