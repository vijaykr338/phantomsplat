from __future__ import annotations

import atexit
import json
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.config as _config
from app.models import QueryPlan
from app.query import parse_question
from fixtures_geometry import make_box, make_table_with_chairs

# app.main loads the catalog at import time. Point it at a small synthetic catalog in a temp directory so
# these tests never depend on real scene data or on where it lives in a checkout.
_CHAIR_OFFSETS = [(-1.0, 0.0), (1.0, 0.0), (0.0, 1.0)]
_DEFAULT_SCENE = [
    *make_table_with_chairs("table_a", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2), _CHAIR_OFFSETS),
    *make_table_with_chairs("table_b", (10.0, 0.375, 0.0), (1.2, 0.75, 1.2), [(1.0, 0.0)]),
]
_TMP_ROOT = Path(tempfile.mkdtemp(prefix="phantom_api_test_"))
atexit.register(shutil.rmtree, _TMP_ROOT, ignore_errors=True)
(_TMP_ROOT / "public" / "assets").mkdir(parents=True)
(_TMP_ROOT / "public" / "assets" / "labels.json").write_text(
    json.dumps([{"ins_id": o.object_id, "label": o.label, "bounding_box": o.source_corners} for o in _DEFAULT_SCENE]),
    encoding="utf-8",
)
(_TMP_ROOT / "public" / "assets" / "structure.json").write_text(json.dumps({"rooms": []}), encoding="utf-8")
_real_root = _config.PROJECT_ROOT
_config.PROJECT_ROOT = _TMP_ROOT
try:
    from app import main
finally:
    _config.PROJECT_ROOT = _real_root


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setattr(main, "parse_with_llm", lambda question, labels, history=None: None)
    monkeypatch.setattr(main, "answer_with_llm", lambda question, response, context=None, history=None: None)


@pytest.fixture
def use_scene(monkeypatch):
    def _use(objects):
        monkeypatch.setattr(main, "OBJECTS", objects)
        monkeypatch.setattr(main, "BY_ID", {item.object_id: item for item in objects})
        return TestClient(main.app)

    return _use


def _query(client, plan: dict, context: dict | None = None) -> dict:
    response = client.post("/api/query", json={"plan": plan, "context": context or {}})
    assert response.status_code == 200
    return response.json()


def test_objects_and_query_endpoints():
    client = TestClient(main.app)
    response = client.get("/api/scene/objects", params={"label": "chair", "limit": 3})
    assert response.status_code == 200
    assert len(response.json()) == 3

    response = client.post("/api/query", json={"plan": {"intent": "count", "target_label": "chair"}})
    assert response.status_code == 200
    assert response.json()["status"] == "success"


def test_nearest_query_returns_ambiguity_for_label_reference():
    client = TestClient(main.app)
    response = client.post(
        "/api/query",
        json={"question": "Find the three chairs closest to the table"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ambiguous"


# --- radius is optional -------------------------------------------------------------------------------


def test_regex_parser_leaves_radius_none_unless_distance_is_stated():
    assert parse_question("what is near the table").radius is None
    assert parse_question("objects within 3 metres of the table").radius == 3.0
    assert QueryPlan(intent="near").radius is None


# --- _resolve_context ---------------------------------------------------------------------------------


def test_resolve_context_sets_reference_id_for_valid_selection(use_scene):
    use_scene(_DEFAULT_SCENE)
    for intent in ("near", "nearest", "directional", "overlap", "on_surface"):
        plan = main._resolve_context(QueryPlan(intent=intent), {"selected_object_id": "table_a"}, main.BY_ID)
        assert plan.reference_id == "table_a"


def test_resolve_context_ignores_unknown_empty_and_existing_reference(use_scene):
    use_scene(_DEFAULT_SCENE)
    by_id = main.BY_ID
    assert main._resolve_context(QueryPlan(intent="near"), {"selected_object_id": "nope"}, by_id).reference_id is None
    assert main._resolve_context(QueryPlan(intent="near"), {"selected_object_id": ""}, by_id).reference_id is None
    assert main._resolve_context(QueryPlan(intent="near"), {"selected_object_id": None}, by_id).reference_id is None
    assert main._resolve_context(QueryPlan(intent="near"), {}, by_id).reference_id is None
    kept = main._resolve_context(
        QueryPlan(intent="near", reference_id="table_b"), {"selected_object_id": "table_a"}, by_id
    )
    assert kept.reference_id == "table_b"
    assert main._resolve_context(QueryPlan(intent="count"), {"selected_object_id": "table_a"}, by_id).reference_id is None


def test_resolve_context_seating_only_applies_to_tables(use_scene):
    use_scene(_DEFAULT_SCENE)
    by_id = main.BY_ID
    table = main._resolve_context(QueryPlan(intent="seating"), {"selected_object_id": "table_a"}, by_id)
    chair = main._resolve_context(QueryPlan(intent="seating"), {"selected_object_id": "table_a_c0"}, by_id)
    assert table.reference_id == "table_a"
    assert chair.reference_id is None


# --- near: default vs explicit radius, multiple references -------------------------------------------


def _near_scene():
    # Table spans x in [-0.6, 0.6]; chair spans x in [2.1, 2.6], so the surface gap is exactly 1.5 m.
    return [
        make_box("t1", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2)),
        make_box("c1", "chair", (2.35, 0.45, 0.0), (0.5, 0.9, 0.5)),
    ]


def test_near_applies_default_radius_only_when_radius_is_none(use_scene):
    client = use_scene(_near_scene())
    default = _query(client, {"intent": "near", "reference_id": "t1", "target_label": "chair"})
    assert [r["object_id"] for r in default["results"]] == ["c1"]  # 1.5 <= NEAR_DEFAULT_RADIUS (2.0)
    assert default["evidence"]["radius"] == 2.0
    assert default["evidence"]["radius_source"] == "default"
    assert default["plan"]["radius"] is None


def test_near_preserves_explicit_radius_of_one(use_scene):
    client = use_scene(_near_scene())
    explicit = _query(client, {"intent": "near", "reference_id": "t1", "target_label": "chair", "radius": 1.0})
    assert explicit["status"] == "not_found"
    assert explicit["results"] == []
    assert explicit["evidence"]["radius"] == 1.0
    assert explicit["evidence"]["radius_source"] == "explicit"

    wider = _query(client, {"intent": "near", "reference_id": "t1", "target_label": "chair", "radius": 1.5})
    assert [r["object_id"] for r in wider["results"]] == ["c1"]
    assert wider["results"][0]["distance"] == pytest.approx(1.5)


def test_near_with_multiple_references_uses_minimum_distance_and_records_nearest(use_scene):
    objects = [
        make_box("w1", "window", (-4.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
        make_box("w2", "window", (4.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
        make_box("c_east", "chair", (3.0, 0.45, 0.0), (0.5, 0.9, 0.5)),  # ~0.66 m from w2
        make_box("c_west", "chair", (-2.8, 0.45, 0.0), (0.5, 0.9, 0.5)),  # ~0.85 m from w1
        make_box("c_mid", "chair", (0.0, 0.45, 0.0), (0.5, 0.9, 0.5)),  # 3.65 m from both
    ]
    client = use_scene(objects)
    body = _query(client, {"intent": "near", "reference_label": "window", "target_label": "chair"})
    assert body["status"] == "success"
    assert [r["object_id"] for r in body["results"]] == ["c_east", "c_west"]
    assert [r["reference_id"] for r in body["results"]] == ["w2", "w1"]
    assert body["results"][0]["distance"] == pytest.approx((0.65**2 + 0.1**2) ** 0.5)  # 0.1 m vertical gap too
    assert body["results"][0]["distance_metric"] == "bbox_surface"
    assert body["results"][0]["coordinate_space"] == "viewer_world"
    assert body["evidence"]["nearest_reference_id"] == {"c_east": "w2", "c_west": "w1"}
    assert body["actions"][0] == {"type": "HIGHLIGHT", "object_ids": ["c_east", "c_west"]}


# --- on_surface -------------------------------------------------------------------------------------


def _surface_scene():
    return [
        make_box("t1", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2)),
        make_box("lamp", "lamp", (0.0, 0.9, 0.0), (0.3, 0.3, 0.3)),  # bottom at 0.75
        make_box("floor_chair", "chair", (3.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
    ]


def test_on_surface_returns_supported_objects_and_uses_new_action_format(use_scene):
    client = use_scene(_surface_scene())
    body = _query(client, {"intent": "on_surface", "reference_id": "t1"})
    assert body["status"] == "success"
    assert [r["object_id"] for r in body["results"]] == ["lamp"]
    assert body["actions"] == [
        {"type": "HIGHLIGHT", "object_ids": ["lamp"]},
        {"type": "FOCUS", "object_id": "t1"},
    ]


def test_on_surface_uses_selected_object_from_context(use_scene):
    client = use_scene(_surface_scene())
    body = _query(client, {"intent": "on_surface"}, {"selected_object_id": "t1"})
    assert [r["object_id"] for r in body["results"]] == ["lamp"]
    assert body["plan"]["reference_id"] == "t1"


def test_on_surface_without_resolvable_reference_is_not_found(use_scene):
    client = use_scene(_surface_scene())
    for plan, context in (
        ({"intent": "on_surface"}, {}),
        ({"intent": "on_surface", "reference_id": "missing"}, {}),
        ({"intent": "on_surface"}, {"selected_object_id": "missing"}),
    ):
        body = _query(client, plan, context)
        assert body["status"] == "not_found"
        assert body["answer"] == "No reference object found for this query."
        assert body["results"] == []


# --- seating ----------------------------------------------------------------------------------------


def _seating_scene():
    return [
        *make_table_with_chairs("tb", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2), [(1.0, 0.0)]),
        *make_table_with_chairs("tc", (10.0, 0.375, 0.0), (1.2, 0.75, 1.2), _CHAIR_OFFSETS),
        *make_table_with_chairs("ta", (20.0, 0.375, 0.0), (1.2, 0.75, 1.2), _CHAIR_OFFSETS),
    ]


def test_seating_sorts_by_chair_count_then_table_id_with_highlight_per_group(use_scene):
    client = use_scene(_seating_scene())
    body = _query(client, {"intent": "seating"})
    assert body["status"] == "success"
    assert [r["object_id"] for r in body["results"]] == ["ta", "tc", "tb"]
    seating = body["evidence"]["seating"]
    assert [(s["table_id"], s["chair_count"]) for s in seating] == [("ta", 3), ("tc", 3), ("tb", 1)]
    assert body["actions"] == [
        {"type": "HIGHLIGHT", "object_ids": ["ta", "ta_c0", "ta_c1", "ta_c2"]},
        {"type": "HIGHLIGHT", "object_ids": ["tc", "tc_c0", "tc_c1", "tc_c2"]},
        {"type": "HIGHLIGHT", "object_ids": ["tb", "tb_c0"]},
    ]


def test_seating_filters_to_one_table_by_reference_id_and_focuses_it(use_scene):
    client = use_scene(_seating_scene())
    body = _query(client, {"intent": "seating", "reference_id": "tb"})
    assert [r["object_id"] for r in body["results"]] == ["tb"]
    assert [s["table_id"] for s in body["evidence"]["seating"]] == ["tb"]
    assert body["actions"] == [
        {"type": "FOCUS", "object_id": "tb"},
        {"type": "HIGHLIGHT", "object_ids": ["tb", "tb_c0"]},
    ]
    assert _query(client, {"intent": "seating", "target_label": "tc"})["results"][0]["object_id"] == "tc"
    assert _query(client, {"intent": "seating", "reference_id": "tb_c0"})["status"] == "not_found"


def test_seating_uses_selected_table_but_ignores_selected_non_table(use_scene):
    client = use_scene(_seating_scene())
    selected_table = _query(client, {"intent": "seating"}, {"selected_object_id": "tb"})
    assert [r["object_id"] for r in selected_table["results"]] == ["tb"]
    selected_chair = _query(client, {"intent": "seating"}, {"selected_object_id": "tb_c0"})
    assert [r["object_id"] for r in selected_chair["results"]] == ["ta", "tc", "tb"]


def test_seating_limit_one_returns_only_the_winning_table_with_focus(use_scene):
    client = use_scene(_seating_scene())
    body = _query(client, {"intent": "seating", "limit": 1})
    assert [r["object_id"] for r in body["results"]] == ["ta"]
    assert body["actions"][0] == {"type": "FOCUS", "object_id": "ta"}


# --- unknown intent ---------------------------------------------------------------------------------


def test_unknown_intent_returns_invalid_with_http_200(use_scene, monkeypatch):
    client = use_scene(_near_scene())
    monkeypatch.setattr(main, "parse_question", lambda question: QueryPlan.model_construct(intent="teleport"))
    response = client.post("/api/query", json={"question": "teleport me"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "invalid"
    assert body["answer"] == "Unsupported query intent."
    assert body["results"] == []


# --- task 3.18: new intents, evidence, schema parity, composed plans, scene mismatch, regex fallback -------


def _assert_geometry_evidence(body: dict, predicate: str | None = None) -> list[dict]:
    """Every response carries the evidence skeleton; each relation names its space and geometry method."""
    evidence = body["evidence"]
    assert evidence["coordinate_space"] == "viewer_world"
    assert {"relations", "fallbacks", "ambiguities", "steps"} <= set(evidence)
    relations = evidence["relations"]
    assert relations, "expected at least one RelationEvidence"
    for relation in relations:
        assert relation["coordinate_space"] == "viewer_world"
        assert relation["geometry_method"]
        assert relation["confidence"] is None
        if predicate is not None:
            assert relation["predicate"] == predicate
    return relations


def _ids(body: dict) -> list[str]:
    return [r["object_id"] for r in body["results"]]


def test_inside_returns_contained_objects_with_evidence(use_scene):
    client = use_scene(
        [
            make_box("cab", "cabinet", (5.0, 1.0, 0.0), (2.0, 2.0, 2.0)),
            make_box("book", "book", (5.0, 1.0, 0.0), (0.3, 0.3, 0.3)),
            make_box("far_book", "book", (9.0, 1.0, 0.0), (0.3, 0.3, 0.3)),
        ]
    )
    body = _query(client, {"intent": "inside", "reference_id": "cab"})
    assert _ids(body) == ["book"]
    relations = _assert_geometry_evidence(body, "inside")
    assert relations[0]["measurements"]["corners_inside"] == 8
    assert body["actions"][0] == {"type": "HIGHLIGHT", "object_ids": ["book"]}


def test_touching_returns_only_objects_in_contact(use_scene):
    client = use_scene(
        [
            make_box("t1", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2)),
            make_box("lamp", "lamp", (0.75, 0.375, 0.0), (0.3, 0.75, 0.3)),  # face-to-face with the table at x = 0.6
            make_box("chair", "chair", (4.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        ]
    )
    body = _query(client, {"intent": "touching", "reference_id": "t1"})
    assert _ids(body) == ["lamp"]
    _assert_geometry_evidence(body, "touching")


def test_above_below_honours_direction(use_scene):
    client = use_scene(
        [
            make_box("t1", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2)),
            make_box("light", "lamp", (0.0, 2.5, 0.0), (0.3, 0.3, 0.3)),
            make_box("rug", "rug", (0.0, -0.5, 0.0), (1.0, 0.1, 1.0)),
            make_box("cup", "cup", (0.0, 0.5, 0.0), (0.2, 0.3, 0.2)),  # vertically overlaps the table
        ]
    )
    above = _query(client, {"intent": "above_below", "reference_id": "t1", "direction": "above"})
    below = _query(client, {"intent": "above_below", "reference_id": "t1", "direction": "below"})
    either = _query(client, {"intent": "above_below", "reference_id": "t1"})
    assert _ids(above) == ["light"]
    assert _ids(below) == ["rug"]
    assert sorted(_ids(either)) == ["light", "rug"]
    _assert_geometry_evidence(above, "above_below")


def test_on_top_of_requires_support(use_scene):
    client = use_scene(
        [
            make_box("t1", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2)),
            make_box("cup", "cup", (0.0, 0.9, 0.0), (0.2, 0.3, 0.2)),
            make_box("hover", "lamp", (0.0, 2.0, 0.0), (0.2, 0.3, 0.2)),  # far above: not supported
            make_box("beside", "chair", (3.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        ]
    )
    body = _query(client, {"intent": "on_top_of", "reference_id": "t1"})
    assert _ids(body) == ["cup"]
    _assert_geometry_evidence(body, "on_top_of")


def test_between_matches_any_reference_pair(use_scene):
    client = use_scene(
        [
            make_box("w_near", "window", (-4.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
            make_box("w_far", "window", (-20.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
            make_box("d1", "door", (4.0, 1.0, 0.0), (0.2, 2.0, 1.0)),
            make_box("c_mid", "chair", (0.0, 0.45, 0.1), (0.5, 0.9, 0.5)),  # between w_near and d1
            make_box("c_far", "chair", (-12.0, 0.45, 0.0), (0.5, 0.9, 0.5)),  # between w_far and d1 only
            make_box("c_off", "chair", (0.0, 0.45, 3.0), (0.5, 0.9, 0.5)),  # 3 m off the segment
            make_box("c_out", "chair", (8.0, 0.45, 0.0), (0.5, 0.9, 0.5)),  # beyond the door
        ]
    )
    body = _query(
        client,
        {"intent": "between", "target_label": "chair", "reference_label": "window", "reference_b_label": "door"},
    )
    assert body["status"] == "success"
    assert sorted(_ids(body)) == ["c_far", "c_mid"]
    relations = _assert_geometry_evidence(body, "between")
    assert {r["subject_id"]: (r["reference_id"], r["reference_b_id"]) for r in relations} == {
        "c_mid": ("w_near", "d1"),
        "c_far": ("w_far", "d1"),
    }
    assert relations[0]["geometry_method"] == "segment_projection_xz"
    missing = _query(client, {"intent": "between", "target_label": "chair", "reference_label": "window"})
    assert missing["status"] == "not_found"


def test_compare_greater_less_and_extremes(use_scene):
    client = use_scene(
        [
            make_box("big", "table", (0.0, 0.5, 0.0), (2.0, 1.0, 1.0)),
            make_box("mid", "table", (5.0, 0.5, 0.0), (1.0, 1.0, 1.0)),
            make_box("small", "table", (10.0, 0.25, 0.0), (0.5, 0.5, 0.5)),
        ]
    )
    spec = {"attribute": "volume", "op": "greater", "reference_id": "mid"}
    greater = _query(client, {"intent": "compare", "target_label": "table", "comparison": spec})
    assert _ids(greater) == ["big"]
    _assert_geometry_evidence(greater, "compare")
    less = _query(client, {"intent": "compare", "target_label": "table", "comparison": {**spec, "op": "less"}})
    assert _ids(less) == ["small"]
    largest = _query(
        client, {"intent": "compare", "target_label": "table", "comparison": {"attribute": "volume", "op": "max"}}
    )
    assert _ids(largest) == ["big"]
    assert largest["evidence"]["comparison"]["values"]["big"] == pytest.approx(2.0)
    # greater/less without any reference object resolves nothing
    assert _query(client, {"intent": "compare", "comparison": {"attribute": "height", "op": "greater"}})["status"] == "not_found"
    assert _query(client, {"intent": "compare"})["status"] == "invalid"


def test_compare_by_distance_reports_metric_and_reference(use_scene):
    client = use_scene(
        [
            make_box("t1", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2)),
            make_box("c_near", "chair", (2.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
            make_box("c_far", "chair", (6.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        ]
    )
    plan = {
        "intent": "compare",
        "target_label": "chair",
        "comparison": {"attribute": "distance", "op": "min", "distance_to_id": "t1"},
    }
    body = _query(client, plan)
    assert _ids(body) == ["c_near"]
    assert body["results"][0]["distance_metric"] == "bbox_surface"
    assert body["results"][0]["reference_id"] == "t1"
    assert body["results"][0]["distance"] == pytest.approx(1.15)


def test_selected_object_supplies_compare_reference(use_scene):
    client = use_scene(
        [
            make_box("big", "table", (0.0, 0.5, 0.0), (2.0, 1.0, 1.0)),
            make_box("small", "table", (5.0, 0.25, 0.0), (0.5, 0.5, 0.5)),
        ]
    )
    plan = {"intent": "compare", "comparison": {"attribute": "volume", "op": "greater"}}
    body = _query(client, plan, {"selected_object_id": "small"})
    assert _ids(body) == ["big"]
    assert body["plan"]["reference_id"] == "small"


def test_around_requires_wide_angular_coverage(use_scene):
    around_scene = make_table_with_chairs(
        "t1", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2), [(1.1, 0.0), (-1.1, 0.0), (0.0, 1.1), (0.0, -1.1)]
    )
    client = use_scene(around_scene)
    body = _query(client, {"intent": "around", "reference_id": "t1", "target_label": "chair"})
    assert body["status"] == "success"
    assert len(body["results"]) == 4
    assert body["results"][0]["distance_metric"] == "bbox_surface"
    assert body["results"][0]["reference_id"] == "t1"
    assert body["evidence"]["around"]["classification"] == "around"
    relations = _assert_geometry_evidence(body, "around")
    assert relations[0]["geometry_method"] == "angular_xz"

    one_side = use_scene(make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2), [(1.1, 0.0), (1.1, 0.4)]))
    near_only = _query(one_side, {"intent": "around", "reference_id": "t1", "target_label": "chair"})
    assert near_only["status"] == "not_found"
    assert near_only["evidence"]["around"]["classification"] == "near_one_side"
    assert near_only["evidence"]["relations"]  # the within-radius candidates are reported, unmatched
    assert not any(r["matched"] for r in near_only["evidence"]["relations"])


@pytest.mark.parametrize(
    "intent", ["inside", "touching", "above_below", "on_top_of", "around"]
)
def test_new_single_reference_intents_use_selected_object(use_scene, intent):
    client = use_scene(_surface_scene())
    plan = main._resolve_context(QueryPlan(intent=intent), {"selected_object_id": "t1"}, main.BY_ID)
    assert plan.reference_id == "t1"
    body = _query(client, {"intent": intent}, {"selected_object_id": "t1"})
    assert body["plan"]["reference_id"] == "t1"
    assert body["status"] in {"success", "not_found"}
    assert body["evidence"]["coordinate_space"] == "viewer_world"


def test_obb_surface_metric_without_boxes_is_invalid(use_scene):
    objects = _near_scene()
    objects[1] = objects[1].model_copy(update={"obb": None})
    client = use_scene(objects)
    body = _query(
        client, {"intent": "near", "reference_id": "t1", "target_label": "chair", "distance_metric": "obb_surface"}
    )
    assert body["status"] == "invalid"
    ok = _query(
        client,
        {"intent": "near", "reference_id": "t1", "target_label": "chair", "distance_metric": "center", "radius": 3.0},
    )
    assert ok["results"][0]["distance_metric"] == "center"
    assert ok["results"][0]["distance"] == pytest.approx((2.35**2 + 0.075**2) ** 0.5)  # chair centre is 0.075 m above the table centre
    assert ok["evidence"]["relations"][0]["geometry_method"] == "center"


def test_near_and_nearest_results_carry_metric_reference_and_space(use_scene):
    client = use_scene(_near_scene())
    for intent in ("near", "nearest"):
        body = _query(client, {"intent": intent, "reference_id": "t1", "target_label": "chair"})
        row = body["results"][0]
        assert (row["distance_metric"], row["reference_id"], row["coordinate_space"]) == ("bbox_surface", "t1", "viewer_world")
        _assert_geometry_evidence(body, intent)
        assert body["evidence"]["relations"][0]["geometry_method"] == "obb_upright"


# --- composed plans -----------------------------------------------------------------------------------


def _composed_scene():
    return [
        make_box("w1", "window", (0.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
        make_box("c_in", "chair", (1.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("c_out", "chair", (10.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
    ]


_NEAR_WINDOW_STEPS = [
    {"id": "chairs", "op": "select", "label": "chair"},
    {"id": "windows", "op": "select", "label": "window"},
    {"id": "rel", "op": "relate", "input": "chairs", "reference": "windows", "predicate": "near", "radius": 2.0},
    {"id": "close", "op": "filter", "input": "rel", "condition": {"field": "distance", "op": "<=", "value": 2.0}},
    {"id": "n", "op": "aggregate", "input": "close", "agg": "count"},
]


def test_composed_plan_runs_end_to_end(use_scene):
    client = use_scene(_composed_scene())
    body = _query(client, {"intent": "composed", "steps": _NEAR_WINDOW_STEPS})
    assert body["status"] == "success"
    assert body["evidence"]["aggregate"] == {"agg": "count", "value": 1}
    assert [s["id"] for s in body["evidence"]["steps"]] == ["chairs", "windows", "rel", "close", "n"]
    assert [r["subject_id"] for r in body["evidence"]["relations"]] == ["c_in"]
    _assert_geometry_evidence(body, "near")
    assert body["plan"]["intent"] == "composed"


def test_composed_plan_ranks_tables_by_confirmed_chairs(use_scene):
    client = use_scene(_seating_scene())
    steps = [
        {"id": "tables", "op": "select", "label": "table"},
        {"id": "chairs", "op": "select", "label": "chair"},
        {"id": "seats", "op": "relate", "input": "chairs", "reference": "tables", "predicate": "seated_at"},
        {"id": "best", "op": "aggregate", "input": "seats", "agg": "max_by_count"},
    ]
    body = _query(client, {"intent": "composed", "steps": steps})
    assert body["status"] == "success"
    assert _ids(body) == ["ta", "tc"]  # tied at 3 chairs each
    assert body["actions"] == [{"type": "HIGHLIGHT", "object_ids": ["ta", "tc"]}]
    assert body["evidence"]["ranking"][0] == {"reference_id": "ta", "count": 3}
    _assert_geometry_evidence(body, "seated_at")


def test_composed_plan_invalid_and_empty_cases(use_scene):
    client = use_scene(_composed_scene())
    bad_label = [{"id": "x", "op": "select", "label": "dragon"}]
    invalid = _query(client, {"intent": "composed", "steps": bad_label})
    assert invalid["status"] == "invalid"
    assert invalid["evidence"]["coordinate_space"] == "viewer_world"
    assert invalid["evidence"]["code"] == "unknown_label"
    forward = [{"id": "a", "op": "aggregate", "input": "b", "agg": "count"}, {"id": "b", "op": "select", "label": "chair"}]
    assert _query(client, {"intent": "composed", "steps": forward})["status"] == "invalid"
    empty = [{"id": "x", "op": "select", "label": "chair"}, {"id": "y", "op": "filter", "input": "x",
             "condition": {"field": "height", "op": ">", "value": 50}}]
    not_found = _query(client, {"intent": "composed", "steps": empty})
    assert not_found["status"] == "not_found"
    assert [s["id"] for s in not_found["evidence"]["steps"]] == ["x", "y"]


def test_composed_intent_without_steps_is_rejected_by_the_model():
    with pytest.raises(ValueError):
        QueryPlan(intent="composed")
    with pytest.raises(ValueError):
        QueryPlan(intent="near", steps=[{"id": "a", "op": "select", "label": "chair"}])


# --- scene mismatch -----------------------------------------------------------------------------------


def test_scene_id_mismatch_is_invalid_and_matching_scene_is_served(use_scene):
    client = use_scene(_near_scene())
    plan = {"intent": "count", "target_label": "chair"}
    mismatch = _query(client, plan, {"scene_id": "some_other_scene"})
    assert mismatch["status"] == "invalid"
    assert mismatch["evidence"]["requested_scene_id"] == "some_other_scene"
    assert mismatch["evidence"]["coordinate_space"] == "viewer_world"
    assert mismatch["results"] == []
    assert _query(client, plan, {"scene_id": main.SCENE_ID})["status"] == "success"
    assert _query(client, plan, {})["status"] == "success"


def test_scene_graph_is_registered_per_scene_and_catalog_hash(monkeypatch):
    from app.scene_graph import SceneGraphRegistry

    monkeypatch.setattr(main, "GRAPH_REGISTRY", SceneGraphRegistry())  # isolate from graphs left by other tests
    graph = main._scene_graph()
    assert (main.SCENE_ID, main.CATALOG_HASH) in main.GRAPH_REGISTRY
    assert graph.scene_id == main.SCENE_ID and graph.catalog_hash == main.CATALOG_HASH
    assert main._scene_graph() is graph


# --- schema / contract parity -------------------------------------------------------------------------


def test_llm_schema_enums_match_models():
    from typing import get_args

    from app import llm
    from app.models import ComparisonSpec, DistanceMetric, Intent, QueryPlan as Plan, QueryStep

    props = llm._QUERY_PLAN_SCHEMA["properties"]
    assert set(props["intent"]["enum"]) == set(get_args(Intent))
    assert len(props["intent"]["enum"]) == len(set(props["intent"]["enum"]))
    assert set(props["distance_metric"]["enum"]) == set(get_args(DistanceMetric))
    assert set(props["direction_frame"]["enum"]) == {"world", "object"}
    assert set(props) <= set(Plan.model_fields)
    assert {"reference_b_label", "direction_frame", "comparison", "steps", "tolerance"} <= set(props)
    assert set(props["comparison"]["properties"]) <= set(ComparisonSpec.model_fields)
    step_props = props["steps"]["items"]["properties"]
    assert set(step_props) <= set(QueryStep.model_fields)
    assert "object_ids" not in step_props  # the LLM never supplies object ids
    prompt = llm._prompt("anything", ["chair"])
    for intent in get_args(Intent):
        assert intent in prompt
    for metric in get_args(DistanceMetric):
        assert metric in prompt
    for name in ("reference_b_label", "direction_frame", "comparison", "steps"):
        assert name in prompt


def test_contract_field_names_match_design():
    from app.models import QueryResult, RelationEvidence, SeatingResult, UprightBox, SceneObject

    assert {"distance_metric", "coordinate_space", "reference_id"} <= set(QueryResult.model_fields)
    assert {
        "subject_id", "predicate", "reference_id", "reference_b_id", "matched", "distance", "distance_metric",
        "threshold", "tolerance", "coordinate_space", "geometry_method", "fallback", "measurements", "confidence",
    } == set(RelationEvidence.model_fields)
    assert "ambiguous_seat_ids" in SeatingResult.model_fields
    assert not any("ambiguous_chair" in name for name in SeatingResult.model_fields)
    assert {"obb", "facing"} <= set(SceneObject.model_fields)
    assert {"center", "half_extents", "yaw_rad", "footprint"} == set(UprightBox.model_fields)


def test_ambiguous_chair_ids_appears_nowhere_in_the_code_base():
    backend = Path(__file__).resolve().parents[1]
    roots = [backend / "app", backend / "tests", backend.parent / "frontend" / "src"]
    offenders = [
        str(path)
        for root in roots
        if root.exists()
        for path in root.rglob("*")
        if path.is_file() and path.suffix in {".py", ".ts", ".tsx"} and path != Path(__file__).resolve()
        and "ambiguous_chair_ids" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == []


# --- demo query flows (design.md "Demo Query Flows") --------------------------------------------------


def test_demo_query_flows_keep_intents_actions_and_result_shapes(use_scene):
    scene = [
        *make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2), _CHAIR_OFFSETS),
        make_box("cup", "cup", (0.0, 0.9, 0.0), (0.2, 0.3, 0.2)),
        make_box("win", "window", (3.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
    ]
    client = use_scene(scene)

    # 1. "Identify the seating arrangements"
    one = _query(client, {"intent": "seating"})
    assert one["status"] == "success"
    assert one["plan"]["intent"] == "seating"
    assert one["actions"] == [
        {"type": "FOCUS", "object_id": "t1"},  # a single table is focused as well as highlighted
        {"type": "HIGHLIGHT", "object_ids": ["t1", "t1_c0", "t1_c1", "t1_c2"]},
    ]
    assert one["results"][0]["object_id"] == "t1" and one["results"][0]["distance"] is None
    assert one["evidence"]["seating"][0]["table_id"] == "t1"
    assert one["evidence"]["seating"][0]["chair_count"] == 3
    assert "ambiguous_seat_ids" in one["evidence"]["seating"][0]
    _assert_geometry_evidence(one, "seated_at")

    # 2. "How many objects are on this table?" with a selected table
    two = _query(client, {"intent": "on_surface"}, {"selected_object_id": "t1"})
    assert two["plan"]["intent"] == "on_surface" and two["plan"]["reference_id"] == "t1"
    assert _ids(two) == ["cup"]
    assert two["actions"] == [
        {"type": "HIGHLIGHT", "object_ids": ["cup"]},
        {"type": "FOCUS", "object_id": "t1"},
    ]
    _assert_geometry_evidence(two, "on_surface")

    # 3. "How many chairs are near the windows?"
    three = _query(client, {"intent": "near", "reference_label": "window", "target_label": "chair", "radius": 2.0})
    assert three["plan"]["intent"] == "near"
    assert _ids(three) == ["t1_c1"]
    assert three["actions"][0] == {"type": "HIGHLIGHT", "object_ids": ["t1_c1"]}
    assert three["evidence"]["nearest_reference_id"] == {"t1_c1": "win"}
    assert three["results"][0]["reference_id"] == "win"

    # 4. "Find the table with the most chairs around it"
    four = _query(client, {"intent": "seating", "limit": 1})
    assert [r["object_id"] for r in four["results"]] == ["t1"]
    assert four["actions"] == [
        {"type": "FOCUS", "object_id": "t1"},
        {"type": "HIGHLIGHT", "object_ids": ["t1", "t1_c0", "t1_c1", "t1_c2"]},
    ]
    assert [s["table_id"] for s in four["evidence"]["seating"]] == ["t1"]


# --- regex fallback ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "intent", "target", "reference"),
    [
        ("what is inside the cabinet", "inside", None, "cabinet"),
        ("which chairs are touching the table", "touching", "chair", "table"),
        ("what is on top of the table", "on_top_of", None, "table"),
        ("how many chairs are around the table", "around", "chair", "table"),
        ("what is on the table", "on_surface", None, "table"),
        ("what is on this table?", "on_surface", None, "table"),
        ("what is on this", "on_surface", None, None),
    ],
)
def test_regex_fallback_relation_patterns(question, intent, target, reference):
    plan = parse_question(question)
    assert (plan.intent, plan.target_label, plan.reference_label) == (intent, target, reference)


def test_regex_fallback_vertical_between_and_compare_patterns():
    above = parse_question("what is above the table")
    assert (above.intent, above.direction, above.reference_label) == ("above_below", "above", "table")
    below = parse_question("chairs below the window")
    assert (below.intent, below.direction, below.target_label, below.reference_label) == (
        "above_below", "below", "chair", "window"
    )
    between = parse_question("which chairs are between the tables and the windows")
    assert (between.intent, between.target_label, between.reference_label, between.reference_b_label) == (
        "between", "chair", "table", "window"
    )
    for question, attribute, op in [
        ("which table is larger than the sofa", "volume", "greater"),
        ("which chairs are smaller than the sofa", "volume", "less"),
        ("what is taller than the cabinet", "height", "greater"),
        ("what is wider than the table", "width", "greater"),
    ]:
        plan = parse_question(question)
        assert plan.intent == "compare"
        assert plan.comparison is not None and (plan.comparison.attribute, plan.comparison.op) == (attribute, op)
    assert parse_question("which table is larger than the sofa").target_label == "table"
    assert parse_question("which table is larger than the sofa").reference_label == "sofa"
    assert parse_question("objects around the table within 3 metres").radius == 3.0


def test_regex_fallback_keeps_existing_patterns():
    assert parse_question("Identify the seating arrangements").intent == "seating"
    assert parse_question("how many chairs").intent == "count"
    assert parse_question("find the three chairs closest to the table").intent == "nearest"
    assert parse_question("what is near the window").intent == "near"


def test_regex_on_surface_plan_resolves_reference_without_selection(use_scene):
    client = use_scene(_surface_scene())
    response = client.post("/api/query", json={"question": "what is on the table", "context": {}})
    body = response.json()
    assert body["plan"]["intent"] == "on_surface"
    assert body["plan"]["reference_label"] == "table"
    assert body["status"] == "success"
    assert _ids(body) == ["lamp"]
    # "on this ..." with a selected object still uses the selection
    selected = client.post(
        "/api/query", json={"question": "what is on this table", "context": {"selected_object_id": "t1"}}
    ).json()
    assert selected["plan"]["reference_id"] == "t1"
    assert _ids(selected) == ["lamp"]


# --- answer_with_llm integration (Requirements 12.5, 12.6, 13.3) -------------------------------------------------


_ANSWER_PLAN = {"intent": "on_surface", "reference_id": "t1"}


def _post_answer(client, **extra) -> dict:
    response = client.post("/api/query", json={"plan": _ANSWER_PLAN, "context": {}, **extra})
    assert response.status_code == 200
    return response.json()


def test_non_empty_llm_answer_replaces_template_without_touching_other_fields(use_scene, monkeypatch):
    client = use_scene(_surface_scene())
    template = _post_answer(client)
    monkeypatch.setattr(main, "answer_with_llm", lambda *args, **kwargs: "The lamp rests on the table.")
    body = _post_answer(client)
    assert body["answer"] == "The lamp rests on the table."
    assert template["answer"] != body["answer"]
    for key in ("status", "results", "actions", "evidence", "plan"):
        assert body[key] == template[key]


@pytest.mark.parametrize("llm_answer", [None, "", "   "])
def test_missing_or_empty_llm_answer_keeps_template(use_scene, monkeypatch, llm_answer):
    client = use_scene(_surface_scene())
    template = _post_answer(client)
    monkeypatch.setattr(main, "answer_with_llm", lambda *args, **kwargs: llm_answer)
    assert _post_answer(client) == template


def test_exception_in_answer_with_llm_still_yields_valid_response(use_scene, monkeypatch):
    client = use_scene(_surface_scene())
    template = _post_answer(client)

    def boom(*args, **kwargs):
        raise RuntimeError("llm exploded")

    monkeypatch.setattr(main, "answer_with_llm", boom)
    assert _post_answer(client) == template


def test_answer_with_llm_receives_question_response_context_and_history(use_scene, monkeypatch):
    client = use_scene(_surface_scene())
    captured: dict = {}

    def spy(question, response_dict, context=None, history=None):
        captured.update(question=question, response=response_dict, context=context, history=history)
        return None

    monkeypatch.setattr(main, "answer_with_llm", spy)
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    body = _post_answer(client, question="what is on the table", context={"selected_object_id": "t1"}, history=history)
    assert captured["question"] == "what is on the table"
    assert captured["context"] == {"selected_object_id": "t1"}
    assert captured["history"] == history
    assert captured["response"] == body


def test_history_is_capped_at_ten_for_answer_and_parser(use_scene, monkeypatch):
    client = use_scene(_surface_scene())
    seen: dict = {}
    monkeypatch.setattr(
        main, "answer_with_llm", lambda q, r, context=None, history=None: seen.setdefault("answer", history)
    )

    def parser(question, labels, history=None):
        seen["parse"] = history
        return None

    monkeypatch.setattr(main, "parse_with_llm", parser)
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(15)]
    response = client.post("/api/query", json={"question": "what is on the table", "history": history})
    assert response.status_code == 200
    assert seen["answer"] == history[-10:]
    assert seen["parse"] == history[-10:]


def test_llm_answer_applies_to_non_success_statuses_and_absent_history_is_empty(use_scene, monkeypatch):
    client = use_scene(_surface_scene())
    seen: dict = {}

    def spy(question, response_dict, context=None, history=None):
        seen["history"] = history
        return "Nothing matched."

    monkeypatch.setattr(main, "answer_with_llm", spy)
    body = _query(client, {"intent": "on_surface", "reference_id": "does_not_exist"})
    assert body["status"] == "not_found"
    assert body["answer"] == "Nothing matched."
    assert seen["history"] == []


# --- demo query flows, end to end from the question text (task 5.4) ----------------------------------------
# parse_with_llm and answer_with_llm are stubbed by the autouse `no_llm` fixture, so every question below goes
# through the regex parser in app.query.


def _demo_scene():
    """t0 and t1 tie on 3 chairs (t0 wins by table_id), t2 has 1. Windows sit beside t1_c1 and t2_c0."""
    return [
        *make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2), _CHAIR_OFFSETS),
        *make_table_with_chairs("t2", (10.0, 0.375, 0.0), (1.2, 0.75, 1.2), [(1.0, 0.0)]),
        *make_table_with_chairs("t0", (20.0, 0.375, 0.0), (1.2, 0.75, 1.2), _CHAIR_OFFSETS),
        make_box("cup", "cup", (0.0, 0.9, 0.0), (0.2, 0.3, 0.2)),  # on t1
        make_box("bowl", "bowl", (10.0, 0.9, 0.0), (0.2, 0.3, 0.2)),  # on t2
        make_box("w1", "window", (3.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
        make_box("w2", "window", (13.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
    ]


def _ask(client, question: str, context: dict | None = None) -> dict:
    response = client.post("/api/query", json={"question": question, "context": context or {}})
    assert response.status_code == 200
    return response.json()


def _all_result_ids_in_catalog(body: dict) -> None:
    assert all(item["object_id"] in main.BY_ID for item in body["results"])


def test_demo1_seating_arrangements_lists_every_table_with_one_highlight_per_group(use_scene):
    client = use_scene(_demo_scene())
    body = _ask(client, "Identify the seating arrangements")
    assert body["status"] == "success"
    assert body["plan"]["intent"] == "seating"
    assert _ids(body) == ["t0", "t1", "t2"]  # one result per table, chair_count desc then table_id
    assert [s["table_id"] for s in body["evidence"]["seating"]] == ["t0", "t1", "t2"]
    assert all({"chair_ids", "chair_count", "pattern", "ambiguous_seat_ids"} <= set(s) for s in body["evidence"]["seating"])
    # several tables: one HIGHLIGHT per seating group and no FOCUS
    assert body["actions"] == [
        {"type": "HIGHLIGHT", "object_ids": ["t0", "t0_c0", "t0_c1", "t0_c2"]},
        {"type": "HIGHLIGHT", "object_ids": ["t1", "t1_c0", "t1_c1", "t1_c2"]},
        {"type": "HIGHLIGHT", "object_ids": ["t2", "t2_c0"]},
    ]
    assert all(action["type"] == "HIGHLIGHT" for action in body["actions"])
    highlighted = {oid for action in body["actions"] for oid in action["object_ids"]}
    expected = {s["table_id"] for s in body["evidence"]["seating"]} | {
        chair for s in body["evidence"]["seating"] for chair in s["chair_ids"]
    }
    assert highlighted == expected
    _all_result_ids_in_catalog(body)


def test_demo1_with_a_single_table_focuses_and_highlights_it(use_scene):
    client = use_scene(_seating_scene()[:2])  # tb only (table + one chair)
    body = _ask(client, "Identify the seating arrangements")
    assert _ids(body) == ["tb"]
    assert body["actions"] == [
        {"type": "FOCUS", "object_id": "tb"},
        {"type": "HIGHLIGHT", "object_ids": ["tb", "tb_c0"]},
    ]
    _all_result_ids_in_catalog(body)


def test_demo2_objects_on_this_table_uses_the_selected_table(use_scene):
    client = use_scene(_demo_scene())
    plan = parse_question("How many objects are on this table?")
    assert (plan.intent, plan.target_label, plan.reference_label) == ("on_surface", None, "table")
    body = _ask(client, "How many objects are on this table?", {"selected_object_id": "t1"})
    assert body["status"] == "success"
    assert body["plan"]["intent"] == "on_surface" and body["plan"]["reference_id"] == "t1"
    assert _ids(body) == ["cup"]
    assert body["actions"] == [
        {"type": "HIGHLIGHT", "object_ids": ["cup"]},
        {"type": "FOCUS", "object_id": "t1"},
    ]
    other = _ask(client, "How many objects are on this table?", {"selected_object_id": "t2"})
    assert _ids(other) == ["bowl"] and other["actions"][1] == {"type": "FOCUS", "object_id": "t2"}
    _all_result_ids_in_catalog(body)


@pytest.mark.parametrize(
    "question",
    [
        "How many objects are on this table?",
        "how many objects are on the table",
        "How many items are on that table?",
        "count the objects on this table",
    ],
)
def test_regex_maps_objects_on_a_table_to_on_surface(question):
    plan = parse_question(question)
    assert (plan.intent, plan.target_label, plan.reference_label) == ("on_surface", None, "table")


def test_regex_on_surface_in_counting_questions_keeps_a_target_label():
    plan = parse_question("how many chairs are on the shelf")
    assert (plan.intent, plan.target_label, plan.reference_label) == ("on_surface", "chair", "shelf")


def test_demo3_chairs_near_the_windows_uses_the_nearest_window_per_chair(use_scene):
    client = use_scene(_demo_scene())
    plan = parse_question("How many chairs are near the windows?")
    assert (plan.intent, plan.target_label, plan.reference_label, plan.radius) == ("near", "chair", "window", None)
    body = _ask(client, "How many chairs are near the windows?")
    assert body["status"] == "success"
    assert body["plan"]["intent"] == "near"
    assert _ids(body) == ["t1_c1", "t2_c0"]
    assert body["evidence"]["reference_ids"] == ["w1", "w2"]
    assert body["evidence"]["nearest_reference_id"] == {"t1_c1": "w1", "t2_c0": "w2"}
    radius = body["evidence"]["radius"]
    assert radius >= 2.0 and body["evidence"]["radius_source"] == "default"
    for item in body["results"]:
        windows = [main.BY_ID[w] for w in ("w1", "w2")]
        nearest = min(main.bbox_surface_distance(main.BY_ID[item["object_id"]], w) for w in windows)
        assert item["distance"] == pytest.approx(nearest) and item["distance"] <= radius
        assert item["label"] == "chair" and item["reference_id"] == body["evidence"]["nearest_reference_id"][item["object_id"]]
    assert body["actions"][0] == {"type": "HIGHLIGHT", "object_ids": ["t1_c1", "t2_c0"]}
    _all_result_ids_in_catalog(body)


def test_demo3_ignores_a_selected_object_that_is_not_a_window(use_scene):
    client = use_scene(_demo_scene())
    body = _ask(client, "How many chairs are near the windows?", {"selected_object_id": "t1"})
    assert body["plan"]["reference_id"] is None
    assert _ids(body) == ["t1_c1", "t2_c0"]


@pytest.mark.parametrize(
    ("question", "target", "reference", "radius"),
    [
        ("How many chairs are near the windows?", "chair", "window", None),
        ("how many chairs are near the window", "chair", "window", None),
        ("how many chairs are next to the windows", "chair", "window", None),
        ("how many chairs are within 3 metres of the window", "chair", "window", 3.0),
        ("how many objects are near the table", None, "table", None),
    ],
)
def test_regex_maps_how_many_near_questions_to_near(question, target, reference, radius):
    plan = parse_question(question)
    assert (plan.intent, plan.target_label, plan.reference_label, plan.radius) == ("near", target, reference, radius)


def test_demo4_table_with_the_most_chairs_returns_the_winner_with_focus_and_highlight(use_scene):
    client = use_scene(_demo_scene())
    plan = parse_question("Find the table with the most chairs around it")
    assert (plan.intent, plan.limit, plan.target_label, plan.reference_label) == ("seating", 1, None, None)
    body = _ask(client, "Find the table with the most chairs around it")
    assert body["status"] == "success"
    assert body["plan"]["intent"] == "seating"
    assert _ids(body) == ["t0"]  # t0 and t1 tie on 3 chairs; the lower table_id wins
    assert [s["table_id"] for s in body["evidence"]["seating"]] == ["t0"]
    assert body["actions"] == [
        {"type": "FOCUS", "object_id": "t0"},
        {"type": "HIGHLIGHT", "object_ids": ["t0", "t0_c0", "t0_c1", "t0_c2"]},
    ]
    _all_result_ids_in_catalog(body)


def test_demo4_ranking_is_not_narrowed_by_a_previously_selected_table(use_scene):
    client = use_scene(_demo_scene())
    body = _ask(client, "Find the table with the most chairs around it", {"selected_object_id": "t2"})
    assert _ids(body) == ["t0"]
    assert body["plan"]["reference_id"] is None


@pytest.mark.parametrize(
    "question",
    [
        "Find the table with the most chairs around it",
        "find the table with the most chairs",
        "which table has the most chairs",
        "which table has the most seating around it?",
    ],
)
def test_regex_maps_most_chairs_questions_to_a_single_seating_winner(question):
    plan = parse_question(question)
    assert (plan.intent, plan.limit) == ("seating", 1)


def test_regex_keeps_plain_counting_and_around_questions():
    for question in ("how many chairs are there", "How many chairs?", "count the tables", "how many objects are there"):
        assert parse_question(question).intent == "count", question
    assert parse_question("how many chairs are there").target_label == "chair"
    around_plan = parse_question("how many chairs are around the table")
    assert (around_plan.intent, around_plan.target_label, around_plan.reference_label) == ("around", "chair", "table")
    assert parse_question("Identify the seating arrangements").limit == 10
