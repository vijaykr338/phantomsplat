"""The four demo questions: planned by rule (no LLM planner round trip) and answered from the loaded scene."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import spatial
from fixtures_geometry import load_real_catalog, make_box, make_table_with_chairs

SEATING = "Identify the seating arrangements."
ON_TABLE = "How many objects are on this table?"
NEAR_WINDOWS = "How many and what kind of chairs are near the windows?"
MOST_CHAIRS = "Find the table with the most chairs around it."


def scene():
    four = [(-0.4, 0.8), (0.4, 0.8), (-0.4, -0.8), (0.4, -0.8)]
    return [
        *make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.6, 0.75, 0.9), four),
        make_box("cup1", "cup", (0.0, 0.82, 0.0), (0.2, 0.12, 0.2)),
        make_box("cup2", "cup", (0.3, 0.82, 0.0), (0.2, 0.12, 0.2)),
        *make_table_with_chairs("t2", (10.0, 0.375, 0.0), (1.6, 0.75, 0.9), [(0.0, 0.8)]),
        make_box("w1", "window", (0.0, 1.5, 2.0), (1.0, 1.0, 0.1)),
        make_box("w2", "window", (10.0, 1.5, 2.0), (1.0, 1.0, 0.1)),
    ]


@pytest.fixture
def demo(monkeypatch):
    from app import main

    objects = scene()
    monkeypatch.setattr(main, "OBJECTS", objects)
    monkeypatch.setattr(main, "BY_ID", {item.object_id: item for item in objects})

    def planner_must_not_run(*args, **kwargs):
        raise AssertionError("a demo question went to the LLM planner")

    monkeypatch.setattr(main, "parse_with_llm", planner_must_not_run)
    monkeypatch.setattr(main, "answer_with_llm", lambda *a, **k: None)
    client = TestClient(main.app)

    def ask(question, **context):
        response = client.post("/api/query", json={"question": question, "context": context})
        assert response.status_code == 200
        return response.json()

    return ask


def test_seating_arrangements(demo):
    body = demo(SEATING)
    assert body["status"] == "success" and body["plan"]["intent"] == "seating"
    assert {r["object_id"] for r in body["results"]} == {"t1", "t2"}
    assert {g["group_id"] for g in body["highlight_groups"]} >= {"reference", "associated"}


def test_objects_on_the_selected_table_use_the_selection(demo):
    body = demo(ON_TABLE, selected_object_id="t1")
    assert body["plan"]["reference_id"] == "t1"
    assert sorted(r["object_id"] for r in body["results"]) == ["cup1", "cup2"]
    assert body["focus_ids"] == ["t1"]


def test_objects_on_a_table_never_come_from_another_selected_table(demo):
    assert demo(ON_TABLE, selected_object_id="t2")["results"] == []


def test_chairs_near_the_windows(demo):
    body = demo(NEAR_WINDOWS)
    assert body["plan"]["intent"] == "near" and body["plan"]["target_label"] == "chair"
    assert body["results"] and {r["label"] for r in body["results"]} == {"chair"}
    assert all(r["distance"] is not None and r["distance_metric"] for r in body["results"])


def test_table_with_the_most_chairs_around_it(demo):
    body = demo(MOST_CHAIRS)
    assert [r["object_id"] for r in body["results"]] == ["t1"]
    assert body["spatial_evidence"]["intent"] == "seating"
    assert "t1" in body["answer"] and "4" in body["answer"]


def test_no_stale_selection_leaks_into_a_group_question(demo):
    # t2 is still selected from earlier, but the seating question is about every table.
    body = demo(SEATING, selected_object_id="t2")
    assert {r["object_id"] for r in body["results"]} == {"t1", "t2"}


# --- the real Milano scene (skipped when its files are not on disk) --------------------------------------------------


def test_demo_questions_on_the_milano_scene_match_the_geometry_engine(monkeypatch):
    objects, _, _ = load_real_catalog()
    from app import main

    monkeypatch.setattr(main, "OBJECTS", objects)
    monkeypatch.setattr(main, "BY_ID", {item.object_id: item for item in objects})
    monkeypatch.setattr(main, "parse_with_llm", lambda *a, **k: (_ for _ in ()).throw(AssertionError("planner used")))
    monkeypatch.setattr(main, "answer_with_llm", lambda *a, **k: None)
    client = TestClient(main.app)

    def ask(question, **context):
        return client.post("/api/query", json={"question": question, "context": context}).json()

    groups = spatial.analyse_seating(objects)
    assert groups, "the Milano scene has seating"
    body = ask(SEATING)
    assert body["status"] == "success" and {r["object_id"] for r in body["results"]} == {g.table_id for g in groups}

    best = max(g.chair_count for g in groups)
    winners = sorted(g.table_id for g in groups if g.chair_count == best)
    body = ask(MOST_CHAIRS)
    assert sorted(r["object_id"] for r in body["results"]) == winners

    by_id = {item.object_id: item for item in objects}
    table_id = winners[0]
    resting = sorted(o.object_id for o in objects if o.object_id != table_id and spatial.on_surface(o, by_id[table_id]))
    body = ask(ON_TABLE, selected_object_id=table_id)
    assert sorted(r["object_id"] for r in body["results"]) == resting

    body = ask(NEAR_WINDOWS)
    assert body["status"] in {"success", "not_found"}
    assert all(r["label"] == "chair" for r in body["results"])