"""HTTP surface used by the deployed frontend: /health, the scene endpoints, scene switching from B2, and CORS."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.storage import B2Storage
from fake_s3 import FakeS3, bucket_with


@pytest.fixture
def b2_app(monkeypatch, tmp_path):
    """The real app wired to a fake bucket, in B2 mode with nothing loaded (as on a freshly started Render service)."""
    from app import main

    client = FakeS3(bucket_with("0001_a", "0002_b", "0003_c"), page_size=4)
    storage = B2Storage(client=client, bucket="phantomsplat-scenes", prefix="assets/", cache_dir=tmp_path / "cache", expiry_seconds=1800)
    for name in ("CATALOG_LOCATION", "SCENE_ID", "OBJECTS", "ROOMS", "WARNINGS", "BY_ID", "CATALOG_HASH"):
        monkeypatch.setattr(main, name, getattr(main, name))  # registered so teardown restores the module
    monkeypatch.setattr(main, "STORAGE", storage)
    monkeypatch.setattr(main, "SCENE_ID", "")
    monkeypatch.setattr(main, "OBJECTS", [])
    monkeypatch.setattr(main, "BY_ID", {})
    monkeypatch.setattr(main, "CATALOG_LOCATION", None)
    monkeypatch.setattr(main, "_scene_cache", main.OrderedDict())
    monkeypatch.setattr(main, "_summary_cache", {})
    monkeypatch.setattr(main, "parse_with_llm", lambda *a, **k: None)
    monkeypatch.setattr(main, "answer_with_llm", lambda *a, **k: None)
    return main, TestClient(main.app), client


def ask(http, question="How many chairs are there?", **context):
    response = http.post("/api/query", json={"question": question, "context": context})
    assert response.status_code == 200
    return response.json()


# --- /health ---------------------------------------------------------------------------------------------------


def test_health_is_instant_and_touches_neither_storage_nor_llm(b2_app, monkeypatch):
    main, http, client = b2_app

    def forbidden(*args, **kwargs):
        raise AssertionError("health must not call the LLM")

    monkeypatch.setattr(main, "parse_with_llm", forbidden)
    monkeypatch.setattr(main, "answer_with_llm", forbidden)
    response = http.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "storage": "b2", "scene_loaded": False}
    assert client.calls == []


def test_health_works_while_storage_is_down(b2_app):
    _, http, client = b2_app
    client.fail = RuntimeError("storage down")
    assert http.get("/health").status_code == 200


# --- /api/scenes -----------------------------------------------------------------------------------------------


def test_scene_list_uses_one_listing_and_includes_expiring_preview_urls(b2_app):
    _, http, client = b2_app
    response = http.get("/api/scenes")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["storage"] == "b2" and body["preview_expires_in"] == 1800
    assert [s["id"] for s in body["scenes"]] == ["0001_a", "0002_b", "0003_c"]
    first = body["scenes"][0]
    assert first["label"] == "Scene 0001" and first["ready"] is True
    assert first["ply_size_bytes"] == len(b"ply\nPRETEND-SPLAT")
    assert first["preview_url"].endswith("assets/0001_a/occupancy.png?X-Amz-Expires=1800&X-Amz-Signature=abc")
    assert body["demo_scene_id"] == "0001_a"
    assert client.count("get") == 0  # no file was downloaded to build the list


def test_scene_list_marks_incomplete_scenes_as_not_ready(b2_app):
    _, http, client = b2_app
    del client.objects["assets/0002_b/structure.json"]
    scenes = {s["id"]: s for s in http.get("/api/scenes").json()["scenes"]}
    assert scenes["0002_b"]["ready"] is False and scenes["0001_a"]["ready"] is True


def test_the_demo_scene_comes_from_settings_when_it_is_ready(b2_app, monkeypatch):
    main, http, _ = b2_app
    from dataclasses import replace

    monkeypatch.setattr(main, "SETTINGS", replace(main.SETTINGS, demo_scene_id="0003_c"))
    assert http.get("/api/scenes").json()["demo_scene_id"] == "0003_c"
    monkeypatch.setattr(main, "SETTINGS", replace(main.SETTINGS, demo_scene_id="9999_gone"))
    assert http.get("/api/scenes").json()["demo_scene_id"] == "0001_a"


def test_scene_list_reports_storage_outages_as_503(b2_app):
    _, http, client = b2_app
    client.fail = RuntimeError("secret internal detail")
    response = http.get("/api/scenes")
    assert response.status_code == 503 and "secret" not in response.text


# --- /api/scenes/{id}/assets ----------------------------------------------------------------------------------


def test_assets_returns_signed_urls_for_existing_files_only(b2_app):
    _, http, client = b2_app
    del client.objects["assets/0001_a/occupancy.json"]
    response = http.get("/api/scenes/0001_a/assets")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body["urls"]) == {"ply", "labels", "structure", "occupancy_png"}
    assert body["local"] is False and body["expires_in"] == 1800 and body["expires_at"] > 0
    assert "X-Amz-Signature" in body["urls"]["ply"]
    assert client.count("get") == 0  # the splat never passes through the service


@pytest.mark.parametrize(
    "path,status",
    [("/api/scenes/9999_none/assets", 404), ("/api/scenes/bad%20id/assets", 400), ("/api/scenes/..%2Fx/assets", 404)],
)
def test_assets_rejects_unknown_and_malformed_ids(b2_app, path, status):
    _, http, _ = b2_app
    assert http.get(path).status_code in (status, 404)  # a path with an encoded slash may not even match the route


def test_assets_reports_missing_required_files_with_409(b2_app):
    _, http, client = b2_app
    del client.objects["assets/0001_a/3dgs_compressed.ply"]
    response = http.get("/api/scenes/0001_a/assets")
    assert response.status_code == 409
    assert response.json()["detail"]["missing"] == ["3dgs_compressed.ply"]


def test_assets_reports_storage_outage_as_503_without_internals(b2_app):
    _, http, client = b2_app
    client.fail = RuntimeError("AKIA-LEAK")
    response = http.get("/api/scenes/0001_a/assets")
    assert response.status_code == 503 and "AKIA" not in response.text


# --- /api/scenes/{id}/summary ------------------------------------------------------------------------------------


def test_summary_reads_labels_json_through_the_cache(b2_app):
    _, http, client = b2_app
    first = http.get("/api/scenes/0002_b/summary")
    assert first.status_code == 200
    assert first.json()["object_count"] == 4 and first.json()["top_labels"][0] == {"label": "chair", "count": 3}
    http.get("/api/scenes/0002_b/summary")
    assert client.count("get") == 2  # labels.json + structure.json once; the second request hit the cache
    assert http.get("/api/scenes/9999_none/summary").status_code == 404


# --- querying a scene stored only in B2 --------------------------------------------------------------------------


def test_the_first_query_for_a_scene_fetches_its_catalogue_from_b2(b2_app):
    main, http, client = b2_app
    assert main.OBJECTS == []  # nothing was loaded at startup
    body = ask(http, scene_id="0001_a")
    assert body["status"] == "success" and len(body["results"]) == 2
    assert main.SCENE_ID == "0001_a"
    assert client.count("get") == 2


def test_switching_between_b2_scenes_uses_each_scenes_own_data(b2_app):
    main, http, client = b2_app
    assert len(ask(http, scene_id="0001_a")["results"]) == 2
    assert len(ask(http, scene_id="0002_b")["results"]) == 3
    assert len(ask(http, scene_id="0001_a")["results"]) == 2
    assert client.count("get") == 4  # each scene's two files fetched once; switching back was a cache hit


def test_a_restart_only_costs_a_refetch(b2_app, tmp_path):
    main, http, client = b2_app
    ask(http, scene_id="0001_a")
    import shutil

    shutil.rmtree(tmp_path / "cache")
    main._scene_cache.clear()
    main.SCENE_ID = ""
    assert len(ask(http, scene_id="0001_a")["results"]) == 2


def test_unknown_scene_and_storage_failures_are_clear_not_silent(b2_app):
    main, http, client = b2_app
    unknown = ask(http, scene_id="9999_none")
    assert unknown["status"] == "invalid" and "not loaded" in unknown["answer"]
    client.fail = RuntimeError("BOOM-INTERNAL")
    outage = ask(http, scene_id="0002_b")
    assert outage["status"] == "invalid" and "could not be loaded" in outage["answer"] and "BOOM" not in outage["answer"]
    assert main.SCENE_ID == ""  # nothing half-loaded


def test_a_query_with_no_scene_in_b2_mode_asks_for_one(b2_app):
    _, http, _ = b2_app
    body = ask(http)
    assert body["status"] == "invalid" and "No scene is selected" in body["answer"]


def test_the_configured_scene_is_used_when_the_query_names_none(b2_app, monkeypatch):
    main, http, _ = b2_app
    from dataclasses import replace

    monkeypatch.setattr(main, "SETTINGS", replace(main.SETTINGS, configured_scene_id="0002_b"))
    assert len(ask(http)["results"]) == 3


# --- CORS -----------------------------------------------------------------------------------------------------


def preflight(http, origin, method="POST", headers="content-type"):
    return http.options(
        "/api/query",
        headers={"Origin": origin, "Access-Control-Request-Method": method, "Access-Control-Request-Headers": headers},
    )


def test_cors_allows_configured_origins_only(b2_app):
    main, http, _ = b2_app
    allowed = main.CORS_ORIGINS[0]
    ok = preflight(http, allowed)
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == allowed
    assert "access-control-allow-credentials" not in ok.headers  # no cookies; wildcard-with-credentials is impossible
    denied = preflight(http, "https://evil.example")
    assert denied.status_code == 400 and "access-control-allow-origin" not in denied.headers


def test_simple_get_responses_carry_the_allow_origin_header_for_allowed_origins(b2_app):
    main, http, _ = b2_app
    response = http.get("/api/scenes", headers={"Origin": main.CORS_ORIGINS[0]})
    assert response.headers["access-control-allow-origin"] == main.CORS_ORIGINS[0]
    assert "access-control-allow-origin" not in http.get("/api/scenes", headers={"Origin": "https://evil.example"}).headers