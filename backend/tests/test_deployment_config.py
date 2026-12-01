"""Configuration validation: production must fail fast with a clear message, development must stay easy."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.config import ConfigError, load_settings

BACKEND = Path(__file__).resolve().parents[1]

GOOD_PROD = {
    "APP_ENV": "production",
    "B2_KEY_ID": "key-id",
    "B2_APPLICATION_KEY": "super-secret-application-key",
    "CORS_ORIGINS": "https://phantomsplat.vercel.app",
    "LLM_API_KEY": "llm-secret",
}


def test_development_needs_nothing_and_defaults_to_local_storage_and_local_origins():
    settings = load_settings({})
    assert settings.errors == ()
    assert settings.storage_backend == "local" and not settings.is_production
    assert "http://localhost:5173" in settings.cors_origins
    assert settings.validate() is settings


def test_a_complete_production_environment_is_valid_and_uses_the_documented_b2_defaults():
    settings = load_settings(GOOD_PROD)
    assert settings.errors == ()
    assert settings.storage_backend == "b2"
    assert settings.b2_endpoint == "https://s3.us-east-005.backblazeb2.com"
    assert settings.b2_bucket == "phantomsplat-scenes" and settings.b2_prefix == "assets/"
    assert settings.cors_origins == ("https://phantomsplat.vercel.app",)
    assert settings.presign_expiry_seconds == 3600


def test_production_reports_every_missing_variable_at_once():
    with pytest.raises(ConfigError) as caught:
        load_settings({"APP_ENV": "production"}).validate()
    message = str(caught.value)
    for name in ("B2_KEY_ID", "B2_APPLICATION_KEY", "CORS_ORIGINS", "LLM_API_KEY"):
        assert name in message


def test_error_messages_never_contain_secret_values():
    env = {**GOOD_PROD, "B2_ENDPOINT_URL": "http://insecure.example", "PRESIGN_EXPIRY_SECONDS": "banana"}
    message = " ".join(load_settings(env).errors)
    assert "super-secret-application-key" not in message and "llm-secret" not in message
    assert "B2_ENDPOINT_URL" in message and "PRESIGN_EXPIRY_SECONDS" in message


@pytest.mark.parametrize("origins", ["*", "https://ok.example,*", "https://ok.example/app", "not-a-url", "ftp://x.example"])
def test_cors_origins_must_be_explicit_origins(origins):
    assert load_settings({**GOOD_PROD, "CORS_ORIGINS": origins}).errors


def test_cors_origins_are_trimmed_and_trailing_slashes_removed():
    settings = load_settings({**GOOD_PROD, "CORS_ORIGINS": " https://a.example/ , https://b.example:8443 "})
    assert settings.errors == ()
    assert settings.cors_origins == ("https://a.example", "https://b.example:8443")


def test_production_refuses_local_storage_and_bad_environment_names():
    assert any("STORAGE_BACKEND" in e for e in load_settings({**GOOD_PROD, "STORAGE_BACKEND": "local"}).errors)
    assert any("APP_ENV" in e for e in load_settings({"APP_ENV": "staging"}).errors)


def test_b2_in_development_still_requires_credentials():
    errors = load_settings({"STORAGE_BACKEND": "b2"}).errors
    assert any("B2_KEY_ID" in e for e in errors) and any("B2_APPLICATION_KEY" in e for e in errors)


@pytest.mark.parametrize(
    "name,value",
    [("PRESIGN_EXPIRY_SECONDS", "10"), ("PRESIGN_EXPIRY_SECONDS", "99999999"), ("LLM_PLAN_TIMEOUT_SECONDS", "0"),
     ("LLM_ANSWER_TIMEOUT_SECONDS", "abc")],
)
def test_numeric_settings_are_range_checked(name, value):
    assert any(name in e for e in load_settings({**GOOD_PROD, name: value}).errors)


def test_invalid_origin_regex_is_reported():
    assert any("CORS_ORIGIN_REGEX" in e for e in load_settings({**GOOD_PROD, "CORS_ORIGIN_REGEX": "("}).errors)


def test_the_llm_key_may_come_from_the_openrouter_name():
    env = {k: v for k, v in GOOD_PROD.items() if k != "LLM_API_KEY"}
    assert load_settings({**env, "OPENROUTER_API_KEY": "or-key"}).llm_api_key == "or-key"


def _run_import(env: dict[str, str]) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("B2_", "LLM_", "CORS_", "APP_", "STORAGE_"))}
    return subprocess.run(
        [sys.executable, "-c", "import app.main as m; print('STORAGE', m.STORAGE.kind, 'SCENE', repr(m.SCENE_ID))"],
        cwd=BACKEND, env={**clean, **env}, capture_output=True, text=True, timeout=120,
    )


def test_importing_the_app_in_production_without_variables_fails_with_a_clear_message():
    result = _run_import({"APP_ENV": "production"})
    assert result.returncode != 0
    assert "ConfigError" in result.stderr and "B2_KEY_ID" in result.stderr and "CORS_ORIGINS" in result.stderr


def test_importing_the_app_in_production_needs_no_scene_files_and_no_network():
    # No local scene files, no B2 reachable: startup must still succeed and load nothing.
    result = _run_import({**GOOD_PROD, "SPATIAL_RAG_ROOT": str(BACKEND / "no-such-folder")})
    assert result.returncode == 0, result.stderr
    assert "STORAGE b2" in result.stdout and "SCENE ''" in result.stdout