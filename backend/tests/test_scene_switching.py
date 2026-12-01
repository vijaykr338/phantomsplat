"""Scene switching: a query's context.scene_id selects which scene folder under public/assets answers it."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from fixtures_geometry import make_box


def write_scene(root, scene_id: str, chairs: int):
    objects = [make_box("t", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2))] + [
        make_box(f"c{i}", "chair", (3.0 + i, 0.45, 0.0), (0.5, 0.9, 0.5)) for i in range(chairs)
    ]
    folder = root / "public" / "assets" / scene_id
    folder.mkdir(parents=True)
    (folder / "labels.json").write_text(
        json.dumps([{"ins_id": o.object_id, "label": o.label, "bounding_box": o.source_corners} for o in objects]),
        encoding="utf-8",
    )
    (folder / "structure.json").write_text(json.dumps({"rooms": []}), encoding="utf-8")


@pytest.fixture
def multi_scene(monkeypatch, tmp_path):
    from app import main

    write_scene(tmp_path, "scene_a", chairs=2)
    write_scene(tmp_path, "scene_b", chairs=5)
    # Register every global the switch rewrites so the test leaves the module as it found it.
    for name in ("CATALOG_LOCATION", "SCENE_ID", "OBJECTS", "ROOMS", "WARNINGS", "BY_ID", "CATALOG_HASH"):
        monkeypatch.setattr(main, name, getattr(main, name))
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "_scene_cache", main.OrderedDict())
    monkeypatch.setattr(main, "SCENE_ID", "scene_a")
    assert main.activate_scene("scene_b") and main.activate_scene("scene_a")  # warm both, end on A
    monkeypatch.setattr(main, "parse_with_llm", lambda *a, **k: None)
    monkeypatch.setattr(main, "answer_with_llm", lambda *a, **k: None)
    return main, TestClient(main.app)


def count_chairs(client, scene_id: str | None) -> dict:
    context = {"scene_id": scene_id} if scene_id else {}
    response = client.post("/api/query", json={"question": "How many chairs are there?", "context": context})
    assert response.status_code == 200
    return response.json()


def test_each_scene_answers_from_its_own_catalogue(multi_scene):
    main, client = multi_scene
    assert len(count_chairs(client, "scene_b")["results"]) == 5
    assert main.SCENE_ID == "scene_b"
    assert len(count_chairs(client, "scene_a")["results"]) == 2
    assert main.SCENE_ID == "scene_a"


def test_a_query_without_scene_id_uses_the_scene_already_served(multi_scene):
    main, client = multi_scene
    count_chairs(client, "scene_b")
    assert len(count_chairs(client, None)["results"]) == 5


def test_switching_rebuilds_labels_ids_and_the_relation_cache(multi_scene):
    main, client = multi_scene
    count_chairs(client, "scene_b")
    assert set(main.BY_ID) == {"t", "c0", "c1", "c2", "c3", "c4"}
    assert main._scene_graph().scene_id == "scene_b"
    count_chairs(client, "scene_a")
    assert set(main.BY_ID) == {"t", "c0", "c1"}
    assert main._scene_graph().scene_id == "scene_a"


def test_unknown_or_unsafe_scene_ids_are_rejected_and_nothing_changes(multi_scene):
    main, client = multi_scene
    for bad in ("scene_missing", "..", "../scene_b", "scene_b/.."):
        body = count_chairs(client, bad)
        assert body["status"] == "invalid" and "not loaded" in body["answer"], bad
        assert main.SCENE_ID == "scene_a"


def test_scene_cache_is_bounded(multi_scene):
    main, _ = multi_scene
    assert len(main._scene_cache) <= main._SCENE_CACHE_SIZE