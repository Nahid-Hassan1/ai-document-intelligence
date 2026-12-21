"""Central configuration, read from environment variables (never hard-coded secrets)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class ProcessingSettings:
    max_file_mb: int = field(default_factory=lambda: _env_int("MAX_FILE_MB", 100))
    max_pdf_pages: int = field(default_factory=lambda: _env_int("MAX_PDF_PAGES", 2000))
    # A PDF page with fewer real characters than this is treated as scanned and sent to OCR.
    min_text_chars_per_page: int = field(default_factory=lambda: _env_int("MIN_TEXT_CHARS", 25))
    ocr_dpi: int = field(default_factory=lambda: _env_int("OCR_DPI", 300))
    ocr_lang: str = field(default_factory=lambda: os.environ.get("OCR_LANG", "eng"))
    # Below this mean confidence, OCR retries with heavier image cleanup.
    ocr_retry_confidence: float = field(default_factory=lambda: _env_float("OCR_RETRY_CONFIDENCE", 70.0))
    ocr_workers: int = field(default_factory=lambda: _env_int("OCR_WORKERS", max(1, (os.cpu_count() or 2) - 1)))
    max_sheet_rows_as_text: int = field(default_factory=lambda: _env_int("MAX_SHEET_ROWS_TEXT", 5000))


@dataclass(frozen=True)
class LLMSettings:
    provider: str = field(default_factory=lambda: os.environ.get("LLM_PROVIDER", "gemini").lower())
    gemini_api_key: str | None = field(default_factory=lambda: os.environ.get("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    # Comma-separated backups used immediately when GEMINI_MODEL is overloaded (empty = none).
    gemini_fallback_models: list[str] = field(default_factory=lambda: [
        m.strip() for m in os.environ.get("GEMINI_FALLBACK_MODELS", "gemini-3.1-flash-lite").split(",") if m.strip()])
    anthropic_api_key: str | None = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5"))
    ollama_url: str = field(default_factory=lambda: os.environ.get("OLLAMA_URL", "http://localhost:11434"))
    ollama_model: str = field(default_factory=lambda: os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"))
    timeout_s: float = field(default_factory=lambda: _env_float("LLM_TIMEOUT_S", 60.0))
    # Gemini 3 models "think" at a high level by default, which makes a simple extraction take a
    # minute or more. Field extraction needs little reasoning, so default to "low". Leave empty to
    # use the model's own default (needed for older models without thinking levels).
    gemini_thinking_level: str = field(default_factory=lambda: os.getenv("GEMINI_THINKING_LEVEL", "low").strip())
    # Hard cap on the answer length. Constrained JSON output can occasionally loop (repeating the
    # same item) until it hits the model's limit, which looks like a timeout. The cap stops that early.
    max_output_tokens: int = field(default_factory=lambda: _env_int("LLM_MAX_OUTPUT_TOKENS", 8192))
    # true: Gemini enforces the JSON schema server-side. false: the schema goes in the prompt and
    # Gemini only guarantees valid JSON (our own validation still checks the shape).
    gemini_use_schema: bool = field(default_factory=lambda: os.environ.get("GEMINI_USE_SCHEMA", "true").lower() in ("1", "true", "yes"))
    max_retries: int = field(default_factory=lambda: _env_int("LLM_MAX_RETRIES", 5))
    # How to read numeric dates like 03/09/2026 when the document itself does not prove the order:
    # dmy (3 Sep; most of the world), mdy (9 Mar; US), or auto (keep the model's guess and send the
    # invoice to review). A date order proven by another date in the same document always wins.
    date_order: str = field(default_factory=lambda: os.environ.get("DATE_ORDER", "dmy").strip().lower())
    # Text longer than this is split into chunks before extraction (keeps 1000-page PDFs workable).
    max_chars_per_call: int = field(default_factory=lambda: _env_int("LLM_MAX_CHARS", 60000))
    # Send page images of scanned pages along with the OCR text, so the model can read what OCR garbled.
    vision: bool = field(default_factory=lambda: os.environ.get("LLM_VISION", "true").lower() in ("1", "true", "yes"))
    max_images_per_call: int = field(default_factory=lambda: _env_int("LLM_MAX_IMAGES", 8))


@dataclass(frozen=True)
class ValidationSettings:
    # Money comparisons tolerate rounding up to this absolute amount.
    amount_tolerance: float = field(default_factory=lambda: _env_float("AMOUNT_TOLERANCE", 0.02))
    # Fields with model confidence below this are flagged for review.
    min_field_confidence: float = field(default_factory=lambda: _env_float("MIN_FIELD_CONFIDENCE", 0.6))
    min_ocr_confidence: float = field(default_factory=lambda: _env_float("MIN_OCR_CONFIDENCE", 60.0))


processing_settings = ProcessingSettings()
validation_settings = ValidationSettings()


def llm_settings() -> LLMSettings:
    """Read lazily so tests and the API can change provider via env without re-importing."""
    return LLMSettings()


@dataclass(frozen=True)
class AppSettings:
    database_url: str = field(default_factory=lambda: os.environ.get(
        "DATABASE_URL", "postgresql+psycopg://docintel:docintel@localhost:5432/docintel"))
    redis_url: str = field(default_factory=lambda: os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    # "rq" = background worker via Redis (production). "sync" = run in-process (tests, quick demos).
    queue_mode: str = field(default_factory=lambda: os.environ.get("QUEUE_MODE", "rq"))
    storage_dir: str = field(default_factory=lambda: os.environ.get("STORAGE_DIR", "./storage"))
    # Empty API_KEY disables auth (local development only); always set it in production.
    api_key: str = field(default_factory=lambda: os.environ.get("API_KEY", ""))
    cors_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()))
    max_files_per_upload: int = field(default_factory=lambda: _env_int("MAX_FILES_PER_UPLOAD", 50))
    job_timeout_s: int = field(default_factory=lambda: _env_int("JOB_TIMEOUT_S", 3600))
    embedding_provider: str = field(default_factory=lambda: os.environ.get("EMBEDDING_PROVIDER", "gemini").lower())
    # Smart (hybrid) search: an invoice found only by meaning (not by the words) is shown only if its
    # similarity reaches this. Measured with Gemini embeddings on the demo set: "chair" scored
    # 0.589-0.593 on invoices with chairs and 0.569-0.586 on the rest, so whole-invoice similarity
    # alone is a weak signal for single words; it is used to rank, not to add loose matches.
    semantic_min_similarity: float = field(default_factory=lambda: _env_float("SEMANTIC_MIN_SIMILARITY", 0.65))
    gemini_embedding_model: str = field(default_factory=lambda: os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"))


EMBEDDING_DIM = 768


def app_settings() -> AppSettings:
    return AppSettings()
