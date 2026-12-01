"""Composable query plans (task 3.16): validation, execution, Property 19 and evidence consistency."""

from __future__ import annotations

import itertools
import random

import pytest
from pydantic import ValidationError

from app import planner, spatial
from app.models import QueryPlan, QueryStep, SceneObject
from app.planner import PlannerError, execute_steps, parse_steps, run_composed_plan, validate_steps
from app.scene_graph import SceneGraph
from fixtures_geometry import make_box, make_table_with_chairs


def step(**kwargs) -> QueryStep:
    return QueryStep(**kwargs)


def catalog_of(objects: list[SceneObject]) -> tuple[dict[str, SceneObject], set[str]]:
    return {item.object_id: item for item in objects}, {item.label for item in objects}


def make_graph(objects: list[SceneObject]) -> SceneGraph:
    return SceneGraph(scene_id="test", catalog_hash="h", nodes={item.object_id: item for item in objects})


def window_scene() -> list[SceneObject]:
    """c1 sits between w1 and w3; c2 is near w2 only; c3 is far from everything."""
    window_size = (0.2, 1.0, 1.0)
    return [
        make_box("c1", "chair", (0.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("c2", "chair", (4.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("c3", "chair", (20.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("w1", "window", (1.0, 1.5, 0.0), window_size),
        make_box("w2", "window", (6.0, 1.5, 0.0), window_size),
        make_box("w3", "window", (-1.0, 1.5, 0.0), window_size),
    ]


NEAR_WINDOWS = [
    {"id": "chairs", "op": "select", "label": "chair"},
    {"id": "windows", "op": "select", "label": "window"},
    {"id": "rel", "op": "relate", "input": "chairs", "reference": "windows", "predicate": "near", "radius": 2.0},
    {"id": "close", "op": "filter", "input": "rel", "condition": {"field": "distance", "op": "<=", "value": 1.0}},
    {"id": "n", "op": "aggregate", "input": "close", "agg": "count"},
]


def seating_scene() -> list[SceneObject]:
    four = [(-0.4, 0.8), (0.4, 0.8), (-0.4, -0.8), (0.4, -0.8)]
    return (
        make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.6, 0.75, 0.9), four)
        + make_table_with_chairs("t2", (10.0, 0.375, 0.0), (1.6, 0.75, 0.9), [(0.0, 0.8), (0.0, -0.8)])
    )


SEATED_BEST = [
    {"id": "tables", "op": "select", "label": "table"},
    {"id": "chairs", "op": "select", "label": "chair"},
    {"id": "seats", "op": "relate", "input": "chairs", "reference": "tables", "predicate": "seated_at"},
    {"id": "best", "op": "aggregate", "input": "seats", "agg": "max_by_count"},
]


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


def test_query_plan_requires_steps_iff_composed():
    steps = parse_steps(NEAR_WINDOWS)
    assert QueryPlan(intent="composed", steps=steps).steps == steps
    with pytest.raises(ValidationError):
        QueryPlan(intent="composed")
    with pytest.raises(ValidationError):
        QueryPlan(intent="count", steps=steps)


def test_query_plan_rejects_more_than_eight_steps():
    nine = [{"id": f"s{i}", "op": "select", "label": "chair"} for i in range(9)]
    with pytest.raises(ValidationError):
        QueryPlan(intent="composed", steps=[QueryStep(**raw) for raw in nine])


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def test_filter_then_relationship_then_distance_filter_then_count():
    objects = window_scene()
    by_id = {item.object_id: item for item in objects}
    outcome = execute_steps(parse_steps(NEAR_WINDOWS), objects, make_graph(objects))

    d_c1_w1 = spatial.bbox_surface_distance(by_id["c1"], by_id["w1"])
    d_c1_w3 = spatial.bbox_surface_distance(by_id["c1"], by_id["w3"])
    d_c2_w2 = spatial.bbox_surface_distance(by_id["c2"], by_id["w2"])
    assert max(d_c1_w1, d_c1_w3) <= 1.0 < d_c2_w2 <= 2.0  # scene sanity: only c1's two edges survive the filter

    assert outcome.status == "success"
    assert outcome.evidence["aggregate"] == {"agg": "count", "value": 2}
    assert [(s["id"], s["op"], s["count"]) for s in outcome.evidence["steps"]] == [
        ("chairs", "select", 3),
        ("windows", "select", 3),
        ("rel", "relate", 3),
        ("close", "filter", 2),
        ("n", "aggregate", 2),
    ]


def test_multiple_reference_objects_keep_every_edge():
    objects = window_scene()
    steps = parse_steps(NEAR_WINDOWS[:3])
    outcome = execute_steps(steps, objects, None)
    pairs = {(r.subject_id, r.reference_id) for r in outcome.evidence["relations"]}
    assert pairs == {("c1", "w1"), ("c1", "w3"), ("c2", "w2")}
    assert [r.object_id for r in outcome.results] == ["c1", "c2"]  # one row per subject, nearest reference first
    assert {r.reference_id for r in outcome.results} <= {"w1", "w2", "w3"}


def test_count_by_reference_ranks_reference_objects():
    objects = window_scene()
    steps = parse_steps(
        [
            {"id": "windows", "op": "select", "label": "window"},
            {"id": "chairs", "op": "select", "label": "chair"},
            {"id": "rel", "op": "relate", "input": "windows", "reference": "chairs", "predicate": "near", "radius": 2.0},
            {"id": "rank", "op": "aggregate", "input": "rel", "agg": "count_by_reference"},
        ]
    )
    outcome = execute_steps(steps, objects)
    assert outcome.evidence["ranking"] == [{"reference_id": "c1", "count": 2}, {"reference_id": "c2", "count": 1}]
    assert [r.object_id for r in outcome.results] == ["c1", "c2"]


def test_seated_at_then_max_by_count():
    objects = seating_scene()
    outcome = execute_steps(parse_steps(SEATED_BEST), objects, make_graph(objects))
    assert outcome.status == "success"
    assert outcome.evidence["ranking"] == [{"reference_id": "t1", "count": 4}]
    assert [r.object_id for r in outcome.results] == ["t1"]
    assert len(outcome.evidence["relations"]) == 6  # every confirmed seat -> table edge stays as evidence
    assert all(r.predicate == "seated_at" and r.matched for r in outcome.evidence["relations"])


def test_seated_at_matches_analyse_seating_and_skips_ambiguous_seats():
    objects = [
        make_box("ta", "table", (0.0, 0.375, 0.0), (1.0, 0.75, 1.0)),
        make_box("tb", "table", (2.4, 0.375, 0.0), (1.0, 0.75, 1.0)),
        make_box("mid", "chair", (1.2, 0.45, 0.0), (0.5, 0.9, 0.5)),  # equidistant from both tables
        make_box("ca", "chair", (0.0, 0.45, 0.8), (0.5, 0.9, 0.5)),
    ]
    steps = parse_steps(SEATED_BEST[:3])
    outcome = execute_steps(steps, objects)
    confirmed = {(c, s.table_id) for s in spatial.analyse_seating(objects) for c in s.chair_ids}
    assert {(r.subject_id, r.reference_id) for r in outcome.evidence["relations"]} == confirmed == {("ca", "ta")}
    assert outcome.evidence["ambiguities"] == [{"seat_id": "mid", "table_ids": ["ta", "tb"]}]


def test_empty_intermediate_stops_with_not_found_and_records_step():
    objects = window_scene()
    raw = [dict(s) for s in NEAR_WINDOWS]
    raw[2]["radius"] = 0.1  # nothing is that close
    outcome = execute_steps(parse_steps(raw), objects)
    assert outcome.status == "not_found"
    assert outcome.results == []
    assert [s["id"] for s in outcome.evidence["steps"]] == ["chairs", "windows", "rel"]
    assert outcome.evidence["steps"][-1] == {"id": "rel", "op": "relate", "type": "RelationSet", "count": 0}
    assert outcome.evidence["stopped_at"] == "rel"
    assert outcome.evidence["coordinate_space"] == "viewer_world"


def test_empty_select_not_found():
    outcome = execute_steps(
        parse_steps([{"id": "s", "op": "select", "label": "chair"}]), window_scene()[3:], vocabulary={"chair", "window"}
    )
    assert outcome.status == "not_found"
    assert outcome.evidence["steps"] == [{"id": "s", "op": "select", "type": "ObjectSet", "count": 0}]


def test_attribute_and_label_filters_on_object_sets():
    objects = window_scene() + [make_box("big", "chair", (30.0, 0.9, 0.0), (0.6, 1.8, 0.6))]
    steps = parse_steps(
        [
            {"id": "all", "op": "select", "object_ids": ["c1", "big", "w1"]},
            {"id": "chairs", "op": "filter", "input": "all", "condition": {"field": "label", "op": "==", "value": "chair"}},
            {"id": "tall", "op": "filter", "input": "chairs", "condition": {"field": "height", "op": ">", "value": 1.0}},
        ]
    )
    outcome = execute_steps(steps, objects)
    assert [r.object_id for r in outcome.results] == ["big"]
    assert outcome.evidence["relations"] == []


def test_list_aggregate_applies_limit():
    objects = window_scene()
    steps = parse_steps(
        [
            {"id": "chairs", "op": "select", "label": "chair"},
            {"id": "few", "op": "aggregate", "input": "chairs", "agg": "list", "limit": 2},
        ]
    )
    assert [r.object_id for r in execute_steps(steps, objects).results] == ["c1", "c2"]


def _random_scene(seed: int) -> list[SceneObject]:
    rng = random.Random(seed)
    objects = []
    for index in range(6):
        center = (rng.uniform(0, 3), rng.uniform(0.2, 1.5), rng.uniform(0, 3))
        size = (rng.uniform(0.3, 1.2), rng.uniform(0.2, 1.0), rng.uniform(0.3, 1.2))
        objects.append(make_box(f"i{index}", "item", center, size, rng.choice([0.0, 30.0, 70.0])))
    for index in range(4):
        center = (rng.uniform(0, 3), rng.uniform(0.2, 1.0), rng.uniform(0, 3))
        size = (rng.uniform(0.6, 2.0), rng.uniform(0.2, 1.0), rng.uniform(0.6, 2.0))
        objects.append(make_box(f"b{index}", "base", center, size, rng.choice([0.0, 45.0])))
    return objects


def _direct(predicate: str, subject: SceneObject, reference: SceneObject) -> bool:
    if subject.object_id == reference.object_id:
        return False
    return {
        "near": lambda: spatial.bbox_surface_distance(subject, reference) <= 1.0 + 1e-9,
        "overlap": lambda: spatial.overlaps(subject, reference),
        "inside": lambda: spatial.inside(subject, reference),
        "touching": lambda: spatial.touching(subject, reference) == "touching",
        "above": lambda: spatial.above_below(subject, reference) == "above",
        "below": lambda: spatial.above_below(subject, reference) == "below",
        "on_surface": lambda: spatial.on_surface(subject, reference),
        "on_top_of": lambda: spatial.on_top_of(subject, reference),
        "directional": lambda: spatial.directional(subject, reference, "left"),
    }[predicate]()


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
@pytest.mark.parametrize(
    "predicate", ["near", "overlap", "inside", "touching", "above", "below", "on_surface", "on_top_of", "directional"]
)
def test_relate_matches_direct_predicates_with_and_without_graph(predicate, seed):
    objects = _random_scene(seed)
    subjects = [o for o in objects if o.label == "item"]
    references = [o for o in objects if o.label == "base"]
    expected = {
        (s.object_id, r.object_id) for s, r in itertools.product(subjects, references) if _direct(predicate, s, r)
    }
    extra = {"radius": 1.0} if predicate == "near" else {"direction": "left"} if predicate == "directional" else {}
    steps = parse_steps(
        [
            {"id": "a", "op": "select", "label": "item"},
            {"id": "b", "op": "select", "label": "base"},
            {"id": "rel", "op": "relate", "input": "a", "reference": "b", "predicate": predicate, **extra},
        ]
    )
    for graph in (None, make_graph(objects)):
        outcome = execute_steps(steps, objects, graph)
        got = {(r.subject_id, r.reference_id) for r in outcome.evidence["relations"]}
        assert got == expected
        assert outcome.status == ("success" if expected else "not_found")


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_between_and_nearest_and_around_match_spatial(seed):
    objects = _random_scene(seed)
    subjects = [o for o in objects if o.label == "item"]
    bases = [o for o in objects if o.label == "base"]
    first, second = bases[:2], bases[2:]
    select = [
        {"id": "a", "op": "select", "label": "item"},
        {"id": "b", "op": "select", "object_ids": [o.object_id for o in first]},
        {"id": "c", "op": "select", "object_ids": [o.object_id for o in second]},
    ]

    between = execute_steps(
        parse_steps(select + [{"id": "r", "op": "relate", "input": "a", "reference": "b", "reference_b": "c", "predicate": "between"}]),
        objects,
    )
    expected = {s.object_id for s in subjects if spatial.between_sets(s, first, second)}
    assert {r.subject_id for r in between.evidence["relations"]} == expected

    nearest = execute_steps(
        parse_steps(select[:2] + [{"id": "r", "op": "relate", "input": "a", "reference": "b", "predicate": "nearest"}]), objects
    )
    for edge in nearest.evidence["relations"]:
        subject = next(s for s in subjects if s.object_id == edge.subject_id)
        best = min(first, key=lambda r: (spatial.bbox_surface_distance(subject, r), r.object_id))
        assert edge.reference_id == best.object_id
    assert len(nearest.evidence["relations"]) == len(subjects)

    around = execute_steps(
        parse_steps(select[:2] + [{"id": "r", "op": "relate", "input": "a", "reference": "b", "predicate": "around", "radius": 3.0}]),
        objects,
    )
    expected_around = {
        (c.object_id, ref.object_id) for ref in first for c in spatial.around(subjects, ref, 3.0)
    }
    assert {(r.subject_id, r.reference_id) for r in around.evidence["relations"]} == expected_around


def test_inside_and_on_top_of_on_a_stacked_scene():
    objects = [
        make_box("shelf", "shelf", (0.0, 0.5, 0.0), (2.0, 1.0, 1.0)),
        make_box("box", "box", (0.0, 0.5, 0.0), (0.4, 0.4, 0.4)),
        make_box("lamp", "lamp", (0.0, 1.15, 0.0), (0.3, 0.3, 0.3)),
        make_box("far", "box", (9.0, 0.5, 0.0), (0.4, 0.4, 0.4)),
    ]
    by_id = {item.object_id: item for item in objects}
    for predicate, subject_label, reference, expected in [
        ("inside", "box", "shelf", {("box", "shelf")}),
        ("on_top_of", "lamp", "shelf", {("lamp", "shelf")}),
    ]:
        assert _direct(predicate, next(o for o in objects if o.label == subject_label), by_id[reference])
        steps = parse_steps(
            [
                {"id": "a", "op": "select", "label": subject_label},
                {"id": "b", "op": "select", "object_ids": [reference]},
                {"id": "rel", "op": "relate", "input": "a", "reference": "b", "predicate": predicate},
            ]
        )
        outcome = execute_steps(steps, objects, make_graph(objects))
        assert {(r.subject_id, r.reference_id) for r in outcome.evidence["relations"]} == expected


def test_graph_is_used_and_cached():
    objects = window_scene()
    graph = make_graph(objects)
    steps = parse_steps(NEAR_WINDOWS)
    first = execute_steps(steps, objects, graph)
    misses = graph.misses
    assert misses > 0
    second = execute_steps(steps, objects, graph)
    assert graph.misses == misses and graph.hits > 0
    assert first.evidence["aggregate"] == second.evidence["aggregate"]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def validate_raw(raw, objects=None) -> None:
    objects = objects if objects is not None else window_scene()
    by_id, vocabulary = catalog_of(objects)
    validate_steps(parse_steps(raw), by_id, vocabulary)


def assert_rejected(raw, code: str, objects=None):
    with pytest.raises(PlannerError) as caught:
        validate_raw(raw, objects)
    assert caught.value.code == code, caught.value.message
    response = run_composed_plan(raw, objects if objects is not None else window_scene())
    assert response.status == "invalid"
    assert response.evidence["code"] == code
    assert response.evidence["reason"]


def test_valid_plan_returns_output_types():
    by_id, vocabulary = catalog_of(window_scene())
    kinds = validate_steps(parse_steps(NEAR_WINDOWS), by_id, vocabulary)
    assert kinds == {"chairs": "ObjectSet", "windows": "ObjectSet", "rel": "RelationSet", "close": "RelationSet", "n": "Scalar"}


def test_nine_steps_invalid():
    raw = [{"id": f"s{i}", "op": "select", "label": "chair"} for i in range(9)]
    assert_rejected(raw, "too_many_steps")
    by_id, vocabulary = catalog_of(window_scene())
    with pytest.raises(PlannerError) as caught:
        validate_steps([QueryStep(**r) for r in raw], by_id, vocabulary)
    assert caught.value.code == "too_many_steps"


def test_zero_steps_invalid():
    by_id, vocabulary = catalog_of(window_scene())
    with pytest.raises(PlannerError):
        validate_steps([], by_id, vocabulary)


def test_unknown_op_and_predicate_invalid():
    assert_rejected([{"id": "a", "op": "eval", "label": "chair"}], "invalid_step")
    bad = [dict(s) for s in NEAR_WINDOWS[:3]]
    bad[2]["predicate"] = "teleports_to"
    assert_rejected(bad, "invalid_step")
    bad[2]["predicate"] = "near; __import__('os')"
    assert_rejected(bad, "invalid_step")


def test_bad_step_id_and_out_of_range_numbers_invalid():
    assert_rejected([{"id": "Bad Id", "op": "select", "label": "chair"}], "invalid_step")
    bad = [dict(s) for s in NEAR_WINDOWS[:3]]
    bad[2]["radius"] = 25
    assert_rejected(bad, "invalid_step")
    bad[2]["radius"] = -1
    assert_rejected(bad, "invalid_step")


def test_forward_self_and_unknown_references_invalid():
    forward = [NEAR_WINDOWS[2], NEAR_WINDOWS[0], NEAR_WINDOWS[1]]
    assert_rejected(forward, "forward_reference")
    own = [{"id": "x", "op": "filter", "input": "x", "condition": {"field": "height", "op": ">", "value": 1}}]
    assert_rejected(own, "forward_reference")
    unknown = [NEAR_WINDOWS[0], {**NEAR_WINDOWS[2], "reference": "nope"}]
    assert_rejected(unknown, "unknown_reference")


def test_duplicate_ids_invalid():
    assert_rejected([NEAR_WINDOWS[0], {**NEAR_WINDOWS[1], "id": "chairs"}], "duplicate_id")


def test_incompatible_input_types_invalid():
    rel = NEAR_WINDOWS[:3]
    assert_rejected(rel + [{"id": "f", "op": "filter", "input": "rel", "condition": {"field": "label", "op": "==", "value": "chair"}}], "type_mismatch")
    assert_rejected(NEAR_WINDOWS[:2] + [{"id": "f", "op": "filter", "input": "chairs", "condition": {"field": "distance", "op": "<", "value": 1}}], "type_mismatch")
    assert_rejected(NEAR_WINDOWS[:2] + [{"id": "a", "op": "aggregate", "input": "chairs", "agg": "count_by_reference"}], "type_mismatch")
    assert_rejected(rel + [{"id": "r2", "op": "relate", "input": "rel", "reference": "windows", "predicate": "near"}], "type_mismatch")
    count = NEAR_WINDOWS + [{"id": "f", "op": "filter", "input": "n", "condition": {"field": "distance", "op": "<", "value": 1}}]
    assert_rejected(count, "type_mismatch")


def test_unknown_label_and_object_id_invalid():
    assert_rejected([{"id": "a", "op": "select", "label": "dragon"}], "unknown_label")
    assert_rejected([{"id": "a", "op": "select", "object_ids": ["c1", "ghost"]}], "unknown_object")
    bad = NEAR_WINDOWS[:2] + [{"id": "f", "op": "filter", "input": "chairs", "condition": {"field": "label", "op": "==", "value": "dragon"}}]
    assert_rejected(bad, "unknown_label")


@pytest.mark.parametrize(
    "raw,code",
    [
        ({"id": "a", "op": "select"}, "missing_field"),
        ({"id": "a", "op": "select", "label": "chair", "object_ids": ["c1"]}, "missing_field"),
        ({"id": "a", "op": "select", "label": "chair", "radius": 1}, "bad_field"),
        ({"id": "a", "op": "select", "object_ids": []}, "missing_field"),
    ],
)
def test_select_required_fields(raw, code):
    assert_rejected([raw], code)


def test_required_fields_for_filter_relate_aggregate():
    base = NEAR_WINDOWS[:2]
    assert_rejected(base + [{"id": "f", "op": "filter", "input": "chairs"}], "missing_field")
    assert_rejected(base + [{"id": "r", "op": "relate", "input": "chairs", "reference": "windows"}], "missing_field")
    assert_rejected(base + [{"id": "r", "op": "relate", "input": "chairs", "predicate": "near"}], "missing_field")
    assert_rejected(base + [{"id": "r", "op": "relate", "input": "chairs", "reference": "windows", "predicate": "between"}], "missing_field")
    assert_rejected(
        base + [{"id": "r", "op": "relate", "input": "chairs", "reference": "windows", "reference_b": "windows", "predicate": "near"}],
        "bad_field",
    )
    assert_rejected(base + [{"id": "r", "op": "relate", "input": "chairs", "reference": "windows", "predicate": "directional"}], "missing_field")
    assert_rejected(base + [{"id": "r", "op": "relate", "input": "chairs", "reference": "windows", "predicate": "touching", "radius": 1}], "bad_field")
    assert_rejected(base + [{"id": "a", "op": "aggregate", "input": "chairs"}], "missing_field")
    assert_rejected(base + [{"id": "a", "op": "aggregate", "input": "chairs", "agg": "count", "label": "chair"}], "bad_field")


def test_condition_value_types_checked():
    base = NEAR_WINDOWS[:3]
    bad_matched = base + [{"id": "f", "op": "filter", "input": "rel", "condition": {"field": "matched", "op": "<", "value": True}}]
    assert_rejected(bad_matched, "bad_condition")
    bad_distance = base + [{"id": "f", "op": "filter", "input": "rel", "condition": {"field": "distance", "op": "<", "value": "far"}}]
    assert_rejected(bad_distance, "bad_condition")
    bad_inf = base + [{"id": "f", "op": "filter", "input": "rel", "condition": {"field": "distance", "op": "<", "value": float("inf")}}]
    assert_rejected(bad_inf, "bad_condition")


def test_pair_limit_per_relate():
    many = [make_box(f"c{i}", "chair", (i, 0.45, 0.0), (0.2, 0.9, 0.2)) for i in range(150)]
    many += [make_box(f"w{i}", "window", (i, 1.5, 5.0), (0.2, 1.0, 0.2)) for i in range(150)]  # 22,500 pairs
    raw = NEAR_WINDOWS[:3]
    assert_rejected(raw, "too_many_pairs", many)
    ok = many[:140] + many[150:290]  # 19,600 pairs
    validate_raw(raw, ok)


# ---------------------------------------------------------------------------
# Property 19: composed plan safety
# ---------------------------------------------------------------------------


def _spy_graph(objects: list[SceneObject], monkeypatch) -> SceneGraph:
    def boom(*args, **kwargs):
        raise AssertionError("a predicate was evaluated for an invalid plan")

    for name in ("analyse_seating", "bbox_surface_distance", "around_evidence", "directional_evidence", "inside_evidence",
                 "touching_evidence", "above_below_evidence", "on_top_of_evidence", "between_evidence", "overlaps",
                 "surface_distance_with_method", "center_distance", "on_surface"):
        monkeypatch.setattr(spatial, name, boom)
    return make_graph(objects)


def _invalid_plan(rng: random.Random) -> list[dict]:
    plan = [dict(s) for s in NEAR_WINDOWS]
    kind = rng.choice(["forward", "unknown_ref", "unknown_op", "unknown_predicate", "too_many", "self"])
    if kind == "forward":
        plan[2], plan[0] = plan[0], plan[2]
    elif kind == "unknown_ref":
        index, key = rng.choice([(2, "input"), (2, "reference"), (3, "input"), (4, "input")])
        plan[index][key] = f"ghost_{rng.randint(0, 99)}"
    elif kind == "unknown_op":
        plan[rng.randrange(len(plan))]["op"] = rng.choice(["eval", "exec", "join", "SELECT", ""])
    elif kind == "unknown_predicate":
        plan[2]["predicate"] = rng.choice(["fly", "near()", "__import__", "close_to", ""])
    elif kind == "too_many":
        plan += [{"id": f"x{i}", "op": "aggregate", "input": "close", "agg": "count"} for i in range(rng.randint(4, 9))]
    else:
        plan[3]["input"] = "close"
    return plan


@pytest.mark.parametrize("seed", range(40))
def test_property_19_invalid_plans_evaluate_nothing(seed, monkeypatch):
    """Validates: Design "Composable query execution" (Property 19)."""
    rng = random.Random(seed)
    objects = window_scene() + seating_scene()
    graph = _spy_graph(objects, monkeypatch)
    plan = _invalid_plan(rng)
    response = run_composed_plan(plan, objects, graph)
    assert response.status == "invalid"
    assert response.results == []
    assert graph.misses == 0 and graph.hits == 0 and not graph.edges


def test_property_19_executor_refuses_invalid_steps_directly(monkeypatch):
    objects = window_scene()
    graph = _spy_graph(objects, monkeypatch)
    steps = [QueryStep(**NEAR_WINDOWS[2]), *[QueryStep(**s) for s in NEAR_WINDOWS[:2]]]
    with pytest.raises(PlannerError):
        execute_steps(steps, objects, graph)
    assert graph.misses == 0


@pytest.mark.parametrize("raw", [NEAR_WINDOWS, SEATED_BEST, NEAR_WINDOWS[:3]])
def test_valid_plans_are_deterministic_and_use_only_catalog_ids(raw):
    objects = window_scene() + seating_scene()
    by_id = {item.object_id: item for item in objects}
    steps = parse_steps(raw)
    outcomes = [execute_steps(steps, objects, g) for g in (None, make_graph(objects), make_graph(objects), None)]
    first = outcomes[0].to_response().model_dump(mode="json")
    for outcome in outcomes[1:]:
        assert outcome.to_response().model_dump(mode="json") == first
    for outcome in outcomes:
        for row in outcome.results:
            assert row.object_id in by_id
        for relation in outcome.evidence["relations"]:
            assert relation.subject_id in by_id and relation.reference_id in by_id


# ---------------------------------------------------------------------------
# Evidence consistency
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,objects_factory",
    [
        (NEAR_WINDOWS[:3], window_scene),
        (NEAR_WINDOWS[:4], window_scene),
        (SEATED_BEST[:3], seating_scene),
        (SEATED_BEST, seating_scene),
    ],
)
def test_every_result_id_is_in_relations_and_catalog(raw, objects_factory):
    objects = objects_factory()
    by_id = {item.object_id: item for item in objects}
    response = run_composed_plan(raw, objects, make_graph(objects), by_id=by_id)
    assert response.status == "success"
    assert response.evidence["coordinate_space"] == "viewer_world"
    relations = response.evidence["relations"]
    related = {r.subject_id for r in relations} | {r.reference_id for r in relations}
    assert response.results
    for row in response.results:
        assert row.object_id in by_id
        assert row.object_id in related
        assert row.coordinate_space == "viewer_world"
        if row.distance is not None:
            assert row.distance_metric is not None
            assert row.reference_id in by_id
    for relation in relations:
        assert relation.geometry_method and relation.coordinate_space == "viewer_world"
    assert response.evidence["fallbacks"] == sorted({r.fallback for r in relations if r.fallback})
    assert [s["id"] for s in response.evidence["steps"]] == [s["id"] for s in raw]


def test_result_distance_matches_relation_evidence():
    objects = window_scene()
    response = run_composed_plan(NEAR_WINDOWS[:3], objects)
    by_pair = {(r.subject_id, r.reference_id): r for r in response.evidence["relations"]}
    for row in response.results:
        edge = by_pair[(row.object_id, row.reference_id)]
        assert row.distance == edge.distance and row.distance_metric == edge.distance_metric
