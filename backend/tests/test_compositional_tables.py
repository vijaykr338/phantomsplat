"""Composed table queries: rank tables by what is on them, and follow a seating ranking with an on_surface step.

Synthetic geometry keeps the unit tests deterministic; the Milano-catalog tests derive their expected values from the
spatial engine itself (never from hardcoded ids or counts) and skip when the catalog is unavailable.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import spatial
from app.models import QueryResponse
from app.planner import execute_steps, parse_steps
from app.query import parse_question
from app.scene_graph import SceneGraph
from fixtures_geometry import load_real_catalog, make_box, make_table_with_chairs

MOST_OBJECTS = "Find the table with the most objects on it."
MOST_CHAIRS_THEN_OBJECTS = "Find the table with the most chairs, then identify objects on it."


# --- helpers --------------------------------------------------------------------------------------------------


def table(table_id: str, x: float):
    return make_box(table_id, "table", (x, 0.375, 0.0), (1.6, 0.75, 0.9))


def thing(object_id: str, x: float, dx: float = 0.0, label: str = "cup"):
    """A small object resting on a table top (its floor is 0.01 m above the surface)."""
    return make_box(object_id, label, (x + dx, 0.82, 0.0), (0.2, 0.12, 0.2))


def graph_of(objects) -> SceneGraph:
    return SceneGraph(scene_id="test", catalog_hash="h", nodes={item.object_id: item for item in objects})


def run(question: str, objects):
    plan = parse_question(question)
    assert plan.intent == "composed", f"{question!r} should plan as a composed query, got {plan.intent}"
    return execute_steps(parse_steps(plan.steps), objects, graph_of(objects))


def ids(outcome) -> list[str]:
    return [row.object_id for row in outcome.results]


def tables_with_objects():
    """t1: 3 objects, t2: 1 object, t3: none, plus a floor object that belongs to no table."""
    return [
        table("t1", 0.0), thing("a1", 0.0, -0.4), thing("a2", 0.0), thing("a3", 0.0, 0.4),
        table("t2", 10.0), thing("b1", 10.0),
        table("t3", 20.0),
        make_box("rug", "rug", (30.0, 0.01, 0.0), (2.0, 0.02, 2.0)),
    ]


def seating_scene_with_objects():
    """t1 has 4 chairs and 2 objects; t2 has 2 chairs but MORE objects (3), so the two rankings disagree."""
    four = [(-0.4, 0.8), (0.4, 0.8), (-0.4, -0.8), (0.4, -0.8)]
    return [
        *make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.6, 0.75, 0.9), four),
        thing("o1", 0.0, -0.3), thing("o2", 0.0, 0.3),
        *make_table_with_chairs("t2", (10.0, 0.375, 0.0), (1.6, 0.75, 0.9), [(0.0, 0.8), (0.0, -0.8)]),
        thing("p1", 10.0, -0.5), thing("p2", 10.0), thing("p3", 10.0, 0.5),
    ]


# --- 1. rank tables by objects on their surfaces ---------------------------------------------------------------


def test_ranks_tables_by_objects_on_surface_and_returns_the_winner_with_its_objects():
    outcome = run(MOST_OBJECTS, tables_with_objects())
    assert outcome.status == "success"
    assert outcome.evidence["winner_ids"] == ["t1"]
    assert outcome.evidence["ranking"] == [{"reference_id": "t1", "count": 3}]
    assert ids(outcome) == ["t1", "a1", "a2", "a3"]  # the table first, then what is on it
    assert [row.reference_id for row in outcome.results] == [None, "t1", "t1", "t1"]
    assert outcome.answer == "Table #t1 has the most objects on it, with 3."


def test_counts_come_from_geometry_not_from_the_plan():
    objects = tables_with_objects()
    by_id = {item.object_id: item for item in objects}
    outcome = run(MOST_OBJECTS, objects)
    for reference_id, count in outcome.evidence["reference_counts"].items():
        expected = sum(
            1 for item in objects if item.object_id != reference_id and spatial.on_surface(item, by_id[reference_id])
        )
        assert count == expected


# --- table with zero objects ------------------------------------------------------------------------------------


def test_table_with_no_objects_is_counted_as_zero_and_never_wins():
    outcome = run(MOST_OBJECTS, tables_with_objects())
    assert outcome.evidence["reference_counts"] == {"t1": 3, "t2": 1, "t3": 0}
    assert "t3" not in outcome.evidence["winner_ids"]
    assert "t3" not in ids(outcome)


def test_count_by_reference_ranks_every_table_with_zero_kept_in_the_counts():
    objects = tables_with_objects()
    steps = [
        {"id": "tables", "op": "select", "label": "table"},
        {"id": "everything", "op": "select", "label": "*"},
        {"id": "onit", "op": "relate", "input": "everything", "reference": "tables", "predicate": "on_surface"},
        {"id": "counts", "op": "aggregate", "input": "onit", "agg": "count_by_reference"},
    ]
    outcome = execute_steps(parse_steps(steps), objects, graph_of(objects))
    assert outcome.evidence["ranking"] == [
        {"reference_id": "t1", "count": 3},
        {"reference_id": "t2", "count": 1},
    ]
    assert outcome.evidence["intermediate"]["counts"]["counts"] == {"t1": 3, "t2": 1}


def test_when_no_table_has_anything_on_it_the_plan_stops_and_says_which_step():
    outcome = run(MOST_OBJECTS, [table("t1", 0.0), table("t2", 10.0)])
    assert outcome.status == "not_found"
    assert outcome.results == []
    assert outcome.evidence["stopped_at"] == "onit"
    assert outcome.evidence["stopped_position"] == {"step": 3, "of": 5}
    assert "has the most" not in outcome.answer
    assert "step 3 of 5" in outcome.answer and "'onit'" in outcome.answer and "incomplete" in outcome.answer


# --- ties --------------------------------------------------------------------------------------------------------


def test_tied_tables_are_all_returned_in_a_stable_order():
    objects = [
        table("t2", 10.0), thing("b1", 10.0, -0.3), thing("b2", 10.0, 0.3),
        table("t1", 0.0), thing("a1", 0.0, -0.3), thing("a2", 0.0, 0.3),
        table("t3", 20.0), thing("c1", 20.0),
    ]
    outcome = run(MOST_OBJECTS, objects)
    assert outcome.evidence["winner_ids"] == ["t1", "t2"]
    assert outcome.evidence["ranking"] == [{"reference_id": "t1", "count": 2}, {"reference_id": "t2", "count": 2}]
    assert ids(outcome) == ["t1", "t2", "a1", "a2", "b1", "b2"]
    assert outcome.answer == "2 tables tie for the most objects on it, with 2 each: #t1, #t2."
    assert "t3" not in ids(outcome)


# --- 2. seating, then objects on the winning table ---------------------------------------------------------------


def test_most_chairs_then_objects_on_the_winning_table_only():
    objects = seating_scene_with_objects()
    outcome = run(MOST_CHAIRS_THEN_OBJECTS, objects)
    group = next(g for g in spatial.analyse_seating(objects) if g.table_id == "t1")
    assert outcome.status == "success"
    assert outcome.evidence["winner_ids"] == ["t1"]
    assert ids(outcome) == ["t1", "o1", "o2"]  # t2 has more objects, but fewer chairs
    assert outcome.evidence["seating"][0]["chair_count"] == 4 == group.chair_count
    assert outcome.evidence["seating"][0]["pattern"] == group.pattern
    assert outcome.answer == (
        f"Table #t1 has the most chairs, with 4. Its seating pattern is {group.pattern.replace('_', ' ')}. "
        "I also found 2 objects resting on it."
    )


# --- 3. intermediate results are passed on and kept --------------------------------------------------------------


def test_intermediate_ids_flow_between_steps_and_stay_in_the_evidence():
    objects = seating_scene_with_objects()
    outcome = run(MOST_CHAIRS_THEN_OBJECTS, objects)
    intermediate = outcome.evidence["intermediate"]
    assert intermediate["tables"]["object_ids"] == ["t1", "t2"]
    assert intermediate["top"]["object_ids"] == ["t1"]  # the ranking exposes the winning table id
    assert intermediate["best"]["object_ids"] == ["t1"]
    assert intermediate["onit"]["reference_ids"] == ["t1"]  # the relation used the winner, not every table
    assert intermediate["onit"]["object_ids"] == ["o1", "o2"]  # and not a generic list of all objects
    assert intermediate["everything"]["count"] == len(objects)
    assert outcome.evidence["ranking_members"]["t1"] == [f"t1_c{i}" for i in range(4)]
    relations = outcome.evidence["relations"]
    assert {edge.predicate for edge in relations} == {"seated_at", "on_surface"}  # evidence from both operations
    assert {edge.reference_id for edge in relations} == {"t1"}
    assert outcome.evidence["associated_objects"] == {"t1": ["o1", "o2"]}


# --- 4. an incomplete plan is never reported as a success ---------------------------------------------------------


def test_follow_up_step_with_nothing_found_is_reported_as_incomplete():
    four = [(-0.4, 0.8), (0.4, 0.8), (-0.4, -0.8), (0.4, -0.8)]
    objects = [
        *make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.6, 0.75, 0.9), four),
        *make_table_with_chairs("t2", (10.0, 0.375, 0.0), (1.6, 0.75, 0.9), [(0.0, 0.8)]),
        thing("p1", 10.0),
    ]
    outcome = run(MOST_CHAIRS_THEN_OBJECTS, objects)
    assert outcome.status == "not_found"
    assert outcome.evidence["stopped_at"] == "onit"
    assert outcome.answer.startswith("Table #t1 has the most chairs, with 4.")  # what did complete
    assert "incomplete" in outcome.answer and "step 7 of 7" in outcome.answer and "'onit'" in outcome.answer
    assert "I also found" not in outcome.answer
    assert outcome.results == []


# --- API: routing, focus, and LLM answer handling ----------------------------------------------------------------


@pytest.fixture
def api(monkeypatch):
    from app import main

    calls: list[str] = []

    def use(objects, llm_answer=None):
        monkeypatch.setattr(main, "OBJECTS", objects)
        monkeypatch.setattr(main, "BY_ID", {item.object_id: item for item in objects})
        monkeypatch.setattr(main, "parse_with_llm", lambda question, labels, history=None: None)

        def answer(question, response, context=None, history=None):
            calls.append(question)
            return llm_answer

        monkeypatch.setattr(main, "answer_with_llm", answer)
        return TestClient(main.app), calls

    return use


def ask(client, question: str) -> dict:
    response = client.post("/api/query", json={"question": question, "context": {}})
    assert response.status_code == 200
    return response.json()


def test_api_answers_both_questions_with_results_focus_and_grounded_text(api):
    client, _ = api(seating_scene_with_objects())
    body = ask(client, MOST_CHAIRS_THEN_OBJECTS)
    assert body["status"] == "success" and body["plan"]["intent"] == "composed"
    assert [r["object_id"] for r in body["results"]] == ["t1", "o1", "o2"]
    assert {"type": "FOCUS", "object_id": "t1"} in body["actions"]
    assert "I also found 2 objects resting on it." in body["answer"]
    body = ask(client, MOST_OBJECTS)
    assert [r["object_id"] for r in body["results"]][0] == "t2"  # 3 objects beats 2
    assert body["answer"] == "Table #t2 has the most objects on it, with 3."


def test_api_never_lets_the_llm_rewrite_an_unfinished_plan(api):
    four = [(-0.4, 0.8), (0.4, 0.8), (-0.4, -0.8), (0.4, -0.8)]
    objects = [*make_table_with_chairs("t1", (0.0, 0.375, 0.0), (1.6, 0.75, 0.9), four)]
    client, calls = api(objects, llm_answer="Table t1 has four chairs and 7 objects on it. All done!")
    body = ask(client, MOST_CHAIRS_THEN_OBJECTS)
    assert body["status"] == "not_found"
    assert calls == []  # the LLM was not even asked
    assert "incomplete" in body["answer"] and "7 objects" not in body["answer"]


def test_api_rejects_an_llm_answer_with_numbers_the_execution_did_not_produce(api):
    client, calls = api(tables_with_objects(), llm_answer="Table t1 has 99 objects on it.")
    body = ask(client, MOST_OBJECTS)
    assert calls == [MOST_OBJECTS]
    assert body["answer"] == "Table #t1 has the most objects on it, with 3."  # template kept


def test_api_accepts_an_llm_answer_that_only_uses_executed_numbers(api):
    client, _ = api(tables_with_objects(), llm_answer="Table 1 (t1) holds 3 objects, more than any other table.")
    assert ask(client, MOST_OBJECTS)["answer"].startswith("Table 1 (t1) holds 3 objects")


def test_api_accepts_a_count_that_is_derived_from_the_result(api):
    # t1 and its 4 chairs are highlighted: "5 objects" appears nowhere in the JSON, but it is 1 + 4 and the facts say so.
    client, _ = api(
        seating_scene_with_objects(),
        llm_answer="Table t1 has 4 chairs; with the table that is 5 highlighted objects.",
    )
    body = ask(client, "Find the table with the most chairs")
    assert body["answer"].startswith("Table t1 has 4 chairs; with the table that is 5 highlighted objects")


def test_api_still_rejects_a_number_that_is_not_in_or_derivable_from_the_result(api):
    client, _ = api(seating_scene_with_objects(), llm_answer="Table t1 has 4 chairs, and 6 highlighted objects.")
    body = ask(client, "Find the table with the most chairs")
    assert not body["answer"].startswith("Table t1 has 4 chairs, and 6")  # 6 is neither listed nor a list length

# --- natural-language routing regressions -----------------------------------------------------------------------


def test_single_step_seating_questions_are_not_rerouted():
    assert parse_question("Find the table with the most chairs").intent == "seating"
    assert parse_question("Find the table with the most chairs around it").intent == "seating"
    assert parse_question("how many objects are on this table").intent == "on_surface"


def test_rule_plans_only_use_existing_ops():
    plan = parse_question(MOST_CHAIRS_THEN_OBJECTS)
    assert [(s.id, s.op, s.predicate or s.agg or s.label) for s in plan.steps] == [
        ("tables", "select", "table"),
        ("chairs", "select", "chair"),
        ("seated", "relate", "seated_at"),
        ("top", "aggregate", "max_by_count"),
        ("best", "aggregate", "winners"),
        ("everything", "select", "*"),
        ("onit", "relate", "on_surface"),
    ]


# --- Milano catalog (skipped when unavailable); expected values come from the spatial engine --------------------


def _real_tables_and_objects():
    objects, _, _ = load_real_catalog()
    tables = [item for item in objects if item.label == "table"]
    if not tables:
        pytest.skip("the real catalog has no tables")
    return objects, tables


def test_real_catalog_table_with_most_objects_matches_the_spatial_engine():
    objects, tables = _real_tables_and_objects()
    on = {
        t.object_id: sorted(o.object_id for o in objects if o.object_id != t.object_id and spatial.on_surface(o, t))
        for t in tables
    }
    top = max(len(v) for v in on.values())
    if top == 0:
        pytest.skip("no object rests on any table in the real catalog")
    expected = sorted(t for t, v in on.items() if len(v) == top)
    outcome = run(MOST_OBJECTS, objects)
    assert outcome.status == "success"
    assert outcome.evidence["winner_ids"] == expected
    assert outcome.evidence["reference_counts"] == {t: len(v) for t, v in sorted(on.items())}
    assert sorted(outcome.evidence["associated_objects"]) == expected
    for winner in expected:
        assert outcome.evidence["associated_objects"][winner] == on[winner]


def test_real_catalog_most_chairs_then_objects_matches_seating_analysis_and_on_surface():
    objects, tables = _real_tables_and_objects()
    groups = spatial.analyse_seating(objects)
    if not groups:
        pytest.skip("the real catalog has no seating groups")
    most = max(g.chair_count for g in groups)
    winners = sorted(g.table_id for g in groups if g.chair_count == most)
    by_id = {item.object_id: item for item in objects}
    resting = sorted(
        {o.object_id for w in winners for o in objects if o.object_id != w and spatial.on_surface(o, by_id[w])}
    )
    outcome = run(MOST_CHAIRS_THEN_OBJECTS, objects)
    if not resting:
        assert outcome.status == "not_found" and outcome.evidence["stopped_at"] == "onit"
        return
    assert outcome.status == "success"
    assert outcome.evidence["winner_ids"] == winners
    assert [r.object_id for r in outcome.results[: len(winners)]] == winners
    assert sorted(r.object_id for r in outcome.results[len(winners):]) == resting
    assert f"with {most}." in outcome.answer
    assert f"I also found {len(resting)} " in outcome.answer
    pattern = next(g.pattern for g in groups if g.table_id == winners[0]).replace("_", " ")
    if len(winners) == 1:
        assert f"Its seating pattern is {pattern}." in outcome.answer


def test_response_model_round_trips_the_new_evidence():
    outcome = run(MOST_OBJECTS, tables_with_objects())
    response = QueryResponse(status=outcome.status, answer=outcome.answer, results=outcome.results, evidence={
        key: value for key, value in outcome.evidence.items() if key != "relations"
    })
    assert response.evidence["winner_ids"] == ["t1"]


def test_most_amount_of_objects_wording_ranks_tables_by_objects_on_surface():
    # "find tables which have most amount of objects" used to fall through to a plain search of every table.
    objects = tables_with_objects()
    for question in (
        "Find tables which have most amount of objects.",
        "find the tables with the most number of objects",
        "which table has the most objects",
    ):
        outcome = run(question, objects)
        assert ids(outcome) and set(ids(outcome)) <= {"t1", "a1", "a2", "a3"}, question
        assert "t3" not in ids(outcome) and "t2" not in ids(outcome), question


def test_find_all_tables_stays_a_plain_search():
    assert parse_question("Find all tables present in the scene.").intent == "search"
