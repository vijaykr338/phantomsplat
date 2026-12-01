"""Runtime configuration, read once from the environment and validated up front.

Every variable is documented in backend/.env.example. `load_settings` is pure (it takes a mapping), so the validation
rules can be tested without touching the real environment. In production a missing or malformed variable stops the
service at startup with one message listing every problem, instead of failing on the first request.
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from .spatial import LEGACY_FLAT_SCENE_ID

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

DEFAULT_B2_ENDPOINT = "https://s3.us-east-005.backblazeb2.com"
DEFAULT_B2_REGION = "us-east-005"
DEFAULT_B2_BUCKET = "phantomsplat-scenes"
DEFAULT_B2_PREFIX = "assets/"
DEFAULT_LOCAL_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")
_ORIGIN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")


class ConfigError(RuntimeError):
    """Raised at startup when the environment cannot run the service. The message lists every problem."""


@dataclass(frozen=True)
class Settings:
    app_env: str
    storage_backend: str  # "local" (files under SPATIAL_RAG_ROOT/public/assets) or "b2" (Backblaze B2)
    project_root: Path
    configured_scene_id: str | None
    demo_scene_id: str | None
    llm_api_key: str | None
    llm_base_url: str
    llm_model: str
    llm_plan_timeout: float
    llm_answer_timeout: float
    cors_origins: tuple[str, ...]
    cors_origin_regex: str | None
    b2_endpoint: str
    b2_region: str
    b2_bucket: str
    b2_prefix: str
    b2_key_id: str | None
    b2_application_key: str | None
    presign_expiry_seconds: int
    cache_dir: Path
    errors: tuple[str, ...]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    def validate(self) -> "Settings":
        """Return self when valid; otherwise raise one ConfigError naming every problem."""
        if self.errors:
            listing = "\n".join(f"  - {problem}" for problem in self.errors)
            raise ConfigError(f"Invalid configuration ({self.app_env} mode):\n{listing}\nSee backend/.env.example.")
        return self


def _clean(env: Mapping[str, str], name: str) -> str | None:
    value = (env.get(name) or "").strip()
    return value or None


def _number(env: Mapping[str, str], name: str, default: float, low: float, high: float, errors: list[str]) -> float:
    raw = _clean(env, name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        errors.append(f"{name} must be a number, got {raw!r}")
        return default
    if not low <= value <= high:
        errors.append(f"{name} must be between {low:g} and {high:g}, got {value:g}")
        return default
    return value


def load_settings(env: Mapping[str, str]) -> Settings:
    """Build Settings from a mapping (normally os.environ). Problems are collected in `errors`, never raised here."""
    errors: list[str] = []
    app_env = (_clean(env, "APP_ENV") or "development").lower()
    if app_env not in {"development", "production", "test"}:
        errors.append(f"APP_ENV must be development, production or test, got {app_env!r}")
    production = app_env == "production"

    storage = (_clean(env, "STORAGE_BACKEND") or ("b2" if production else "local")).lower()
    if storage not in {"local", "b2"}:
        errors.append(f"STORAGE_BACKEND must be 'local' or 'b2', got {storage!r}")
    if production and storage != "b2":
        errors.append("STORAGE_BACKEND must be 'b2' in production (the service has no persistent local scene files)")

    raw_origins = _clean(env, "CORS_ORIGINS")
    origins = tuple(item.strip().rstrip("/") for item in (raw_origins or "").split(",") if item.strip())
    if not origins:
        if production:
            errors.append("CORS_ORIGINS is required in production (comma-separated, e.g. https://your-app.vercel.app)")
        origins = DEFAULT_LOCAL_ORIGINS
    for origin in origins:
        if origin == "*":
            errors.append("CORS_ORIGINS must list explicit origins; '*' is not allowed")
        elif not _ORIGIN.match(origin):
            errors.append(f"CORS_ORIGINS entry {origin!r} must look like https://host[:port] with no path")
    origin_regex = _clean(env, "CORS_ORIGIN_REGEX")
    if origin_regex:
        try:
            re.compile(origin_regex)
        except re.error as exc:
            errors.append(f"CORS_ORIGIN_REGEX is not a valid regular expression: {exc}")

    llm_key = _clean(env, "LLM_API_KEY") or _clean(env, "OPENROUTER_API_KEY")
    if production and not llm_key:
        errors.append("LLM_API_KEY is required in production")

    b2_key_id = _clean(env, "B2_KEY_ID")
    b2_secret = _clean(env, "B2_APPLICATION_KEY")
    bucket = _clean(env, "B2_BUCKET") or DEFAULT_B2_BUCKET
    endpoint = (_clean(env, "B2_ENDPOINT_URL") or DEFAULT_B2_ENDPOINT).rstrip("/")
    prefix = (_clean(env, "B2_ASSET_PREFIX") or DEFAULT_B2_PREFIX).strip("/")
    prefix = f"{prefix}/" if prefix else ""
    if storage == "b2":
        if not b2_key_id:
            errors.append("B2_KEY_ID is required when STORAGE_BACKEND=b2")
        if not b2_secret:
            errors.append("B2_APPLICATION_KEY is required when STORAGE_BACKEND=b2")
        if not endpoint.startswith("https://"):
            errors.append(f"B2_ENDPOINT_URL must be an https URL, got {endpoint!r}")

    expiry = int(_number(env, "PRESIGN_EXPIRY_SECONDS", 3600, 60, 604800, errors))
    plan_timeout = _number(env, "LLM_PLAN_TIMEOUT_SECONDS", 30, 1, 120, errors)
    answer_timeout = _number(env, "LLM_ANSWER_TIMEOUT_SECONDS", 45, 1, 120, errors)

    configured_scene = _clean(env, "SPATIAL_RAG_SCENE_ID")
    root = Path(_clean(env, "SPATIAL_RAG_ROOT") or REPO_ROOT / "frontend").resolve()
    cache = Path(_clean(env, "CACHE_DIR") or Path(tempfile.gettempdir()) / "phantomsplat-cache").resolve()

    return Settings(
        app_env=app_env,
        storage_backend=storage,
        project_root=root,
        configured_scene_id=configured_scene,
        demo_scene_id=_clean(env, "DEMO_SCENE_ID") or configured_scene,
        llm_api_key=llm_key,
        llm_base_url=(_clean(env, "LLM_BASE_URL") or "https://openrouter.ai/api/v1").rstrip("/"),
        llm_model=_clean(env, "LLM_MODEL") or "openai/gpt-4o-mini",
        llm_plan_timeout=plan_timeout,
        llm_answer_timeout=answer_timeout,
        cors_origins=origins,
        cors_origin_regex=origin_regex,
        b2_endpoint=endpoint,
        b2_region=_clean(env, "B2_REGION") or DEFAULT_B2_REGION,
        b2_bucket=bucket,
        b2_prefix=prefix,
        b2_key_id=b2_key_id,
        b2_application_key=b2_secret,
        presign_expiry_seconds=expiry,
        cache_dir=cache,
        errors=tuple(errors),
    )


# A local .env is a development convenience. In production the platform's environment is the only source, so a stray
# file can never supply or override a value; in development the file wins over stale shell variables, as before.
if os.environ.get("APP_ENV", "").strip().lower() != "production":
    load_dotenv(BACKEND_ROOT / ".env", override=True)

SETTINGS = load_settings(os.environ)

# Names the rest of the app already imports.
PROJECT_ROOT = SETTINGS.project_root
CONFIGURED_SCENE_ID: str | None = SETTINGS.configured_scene_id
SCENE_ID: str = CONFIGURED_SCENE_ID or LEGACY_FLAT_SCENE_ID
LLM_API_KEY = SETTINGS.llm_api_key
LLM_BASE_URL = SETTINGS.llm_base_url
LLM_MODEL = SETTINGS.llm_model
LLM_PLAN_TIMEOUT = SETTINGS.llm_plan_timeout
LLM_ANSWER_TIMEOUT = SETTINGS.llm_answer_timeout