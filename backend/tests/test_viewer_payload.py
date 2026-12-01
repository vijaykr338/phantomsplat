"""The viewer payload (highlight groups, laser-line edges, focus ids, receipts) is copied from geometry results."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import spatial
from app.models import (
    ClearAction,
    FocusAction,
    HighlightAction,
    QueryPlan,
    QueryResponse,
    QueryResult,
    RelationEvidence,
)
from app.viewer_payload import GROUP_STYLES, MAX_EDGES, attach_viewer_payload
from fixtures_geometry import make_box, make_table_with_chairs

MOST_CHAIRS_THEN_OBJECTS = "Find the table with the most chairs, then identify objects on it."


def thing(object_id: str, x: float, dx: float = 0.0):
    return make_box(object_id, "cup", (x + dx, 0.82, 0.0), (0.2, 0.12, 0.2))


def scene():
    four = [(-0.4, 0.8), (0.4, 0.8), (-0.4, -0.8), (0.4, -0.8)]
    return [
        *make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.6, 0.75, 0.9), four),
        thing("o1", 0.0, -0.3), thing("o2", 0.0, 0.3),
        *make_table_with_chairs("t2", (10.0, 0.375, 0.0), (1.6, 0.75, 0.9), [(0.0, 0.8), (0.0, -0.8)]),
        thing("p1", 10.0),
    ]


@pytest.fixture
def api(monkeypatch):
    from app import main

    def use(objects):
        monkeypatch.setattr(main, "OBJECTS", objects)
        monkeypatch.setattr(main, "BY_ID", {item.object_id: item for item in objects})
        monkeypatch.setattr(main, "parse_with_llm", lambda question, labels, history=None: None)
        monkeypatch.setattr(main, "answer_with_llm", lambda *args, **kwargs: None)
        return TestClient(main.app)

    return use


def post(client, **body) -> dict:
    response = client.post("/api/query", json={"context": {}, **body})
    assert response.status_code == 200
    return response.json()


def groups_by_id(body: dict) -> dict[str, dict]:
    return {group["group_id"]: group for group in body["highlight_groups"]}


# --- groups ---------------------------------------------------------------------------------------------------


def test_seating_follow_up_groups_use_the_shared_palette(api):
    body = post(api(scene()), question=MOST_CHAIRS_THEN_OBJECTS)
    groups = groups_by_id(body)
    assert groups["reference"]["object_ids"] == ["t1"]
    assert groups["surface"]["object_ids"] == ["o1", "o2"]
    assert groups["associated"]["object_ids"] == [f"t1_c{i}" for i in range(4)]
    for name, group in groups.items():
        assert (group["label"], group["color"]) == GROUP_STYLES[name]
    members = [object_id for group in groups.values() for object_id in group["object_ids"]]
    assert len(members) == len(set(members))  # an object has exactly one role
    assert "t2" not in members and "p1" not in members  # the losing table and its objects are not highlighted
    assert body["focus_ids"] == ["t1"] and body["clear_previous"] is True


def test_every_group_and_edge_id_exists_in_the_scene(api):
    objects = scene()
    body = post(api(objects), question=MOST_CHAIRS_THEN_OBJECTS)
    known = {item.object_id for item in objects}
    assert {i for g in body["highlight_groups"] for i in g["object_ids"]} <= known
    assert {e["source_id"] for e in body["spatial_edges"]} | {e["target_id"] for e in body["spatial_edges"]} <= known


def test_plain_search_results_are_a_single_matches_group(api):
    body = post(api(scene()), plan={"intent": "search", "target_label": "cup"})
    assert [g["group_id"] for g in body["highlight_groups"]] == ["matches"]
    assert body["highlight_groups"][0]["object_ids"] == ["o1", "o2", "p1"]
    assert body["spatial_edges"] == []


def test_unknown_ids_are_dropped_not_forwarded():
    objects = {item.object_id: item for item in scene()}
    response = QueryResponse(
        status="success", answer="x",
        results=[QueryResult(object_id="ghost", label="cup"), QueryResult(object_id="o1", label="cup")],
        actions=[HighlightAction(object_ids=["ghost", "o1"]), FocusAction(object_id="ghost")],
        evidence={"winner_ids": ["phantom"], "relations": []},
    )
    attach_viewer_payload(response, objects)
    assert [g.object_ids for g in response.highlight_groups] == [["o1"]]
    assert response.focus_ids == []


def test_ambiguous_seats_get_their_own_group(api):
    objects = [
        make_box("ta", "table", (0.0, 0.375, 0.0), (1.0, 0.75, 1.0)),
        make_box("tb", "table", (2.4, 0.375, 0.0), (1.0, 0.75, 1.0)),
        make_box("mid", "chair", (1.2, 0.45, 0.0), (0.5, 0.9, 0.5)),  # equidistant from both tables
        make_box("ca", "chair", (0.0, 0.45, 0.8), (0.5, 0.9, 0.5)),
    ]
    body = post(api(objects), plan={"intent": "seating"})
    groups = groups_by_id(body)
    assert groups["ambiguous"]["object_ids"] == ["mid"]
    assert groups["ambiguous"]["color"] == GROUP_STYLES["ambiguous"][1]
    assert "mid" not in groups.get("associated", {"object_ids": []})["object_ids"]
    assert "mid" in body["spatial_evidence"]["ambiguities"]


# --- edges ------------------------------------------------------------------------------------------------------


def test_near_edges_carry_the_measured_distance(api):
    objects = [
        make_box("w1", "window", (0.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
        make_box("c1", "chair", (1.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("c2", "chair", (1.8, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("c3", "chair", (30.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
    ]
    by_id = {item.object_id: item for item in objects}
    body = post(api(objects), plan={"intent": "near", "reference_label": "window", "target_label": "chair", "radius": 2.0})
    edges = {e["target_id"]: e for e in body["spatial_edges"]}
    assert set(edges) == {"c1", "c2"}
    for chair_id, edge in edges.items():
        expected = spatial.bbox_surface_distance(by_id[chair_id], by_id["w1"])
        assert edge["source_id"] == "w1" and edge["predicate"] == "near"
        assert edge["distance_m"] == pytest.approx(expected, abs=1e-3)
        assert edge["label"] == f"{expected:.2f} m"
    assert [e["target_id"] for e in body["spatial_edges"]] == ["c1", "c2"]  # closest first


def test_containment_style_edges_are_labelled_with_the_predicate_not_a_meaningless_distance(api):
    body = post(api(scene()), question=MOST_CHAIRS_THEN_OBJECTS)
    labels = {(e["predicate"], e["label"]) for e in body["spatial_edges"]}
    assert labels == {("seated_at", "seated_at"), ("on_surface", "on_surface")}


def test_edges_are_capped():
    objects = {f"c{i}": make_box(f"c{i}", "chair", (i * 2.0, 0.45, 0.0), (0.5, 0.9, 0.5)) for i in range(MAX_EDGES + 25)}
    objects["w"] = make_box("w", "window", (0.0, 1.5, 0.0), (0.2, 1.0, 1.0))
    relations = [
        RelationEvidence(
            subject_id=f"c{i}", predicate="near", reference_id="w", matched=True, distance=float(i),
            distance_metric="bbox_surface", geometry_method="obb_upright",
        ).model_dump()
        for i in range(MAX_EDGES + 25)
    ]
    response = QueryResponse(status="success", answer="x", evidence={"relations": relations})
    attach_viewer_payload(response, objects)
    assert len(response.spatial_edges) == MAX_EDGES
    assert response.spatial_edges[0].target_id == "c0"
    assert response.spatial_evidence.measurements_total == MAX_EDGES + 25


# --- clearing, invalid and incomplete plans -----------------------------------------------------------------------


def test_clear_action_clears_without_groups_or_edges():
    objects = {item.object_id: item for item in scene()}
    response = QueryResponse(status="success", answer="cleared", actions=[ClearAction()], results=[
        QueryResult(object_id="o1", label="cup")
    ])
    attach_viewer_payload(response, objects)
    assert response.highlight_groups == [] and response.spatial_edges == [] and response.clear_previous is True


def test_invalid_plan_highlights_nothing_but_keeps_receipts(api):
    body = post(api(scene()), plan={"intent": "composed", "steps": [{"id": "x", "op": "select", "label": "dragon"}]})
    assert body["status"] == "invalid"
    assert body["highlight_groups"] == [] and body["spatial_edges"] == []
    assert body["spatial_evidence"]["plan_steps"][0]["detail"] == "select dragon"
    assert body["spatial_evidence"]["plan_steps"][0]["count"] is None  # it never ran


def test_incomplete_plan_reports_where_it_stopped(api):
    four = [(-0.4, 0.8), (0.4, 0.8), (-0.4, -0.8), (0.4, -0.8)]
    objects = [*make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.6, 0.75, 0.9), four)]
    body = post(api(objects), question=MOST_CHAIRS_THEN_OBJECTS)
    receipts = body["spatial_evidence"]
    assert body["status"] == "not_found" and receipts["stopped_at"] == "onit"
    assert [s["count"] for s in receipts["plan_steps"]][-1] == 0  # the failing step is shown with its empty count


# --- receipts ---------------------------------------------------------------------------------------------------


def test_receipts_list_the_executed_steps_and_geometry_methods(api):
    objects = scene()
    body = post(api(objects), question=MOST_CHAIRS_THEN_OBJECTS)
    receipts = body["spatial_evidence"]
    assert [s["detail"] for s in receipts["plan_steps"]] == [
        "select table", "select chair", "relate seated_at", "aggregate max_by_count",
        "aggregate winners", "select *", "relate on_surface",
    ]
    assert all(s["count"] is not None for s in receipts["plan_steps"])
    assert receipts["measurements_total"] == len(receipts["measurements"]) == 4 + 2
    assert set(receipts["geometry_methods"]) <= {"obb_upright", "aabb"}
    for measurement in receipts["measurements"]:
        assert measurement["geometry_method"] and measurement["predicate"] in {"seated_at", "on_surface"}
        assert measurement["reference_id"] == "t1"


def test_single_step_queries_get_one_interpretation_step(api):
    body = post(api(scene()), plan={"intent": "count", "target_label": "cup"})
    steps = body["spatial_evidence"]["plan_steps"]
    assert len(steps) == 1 and steps[0]["op"] == "count" and steps[0]["count"] == 3


def test_plan_model_still_validates():
    assert QueryPlan(intent="count").intent == "count"