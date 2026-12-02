"""Follow-up references and the "nearby" search radius."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.models import QueryPlan
from app.query import surface_followup_plan
from fixtures_geometry import make_box


def table(object_id: str, x: float):
    return make_box(object_id, "table", (x, 0.375, 0.0), (1.6, 0.75, 0.9))


def cup(object_id: str, x: float):
    return make_box(object_id, "cup", (x, 0.82, 0.0), (0.2, 0.12, 0.2))


def curtain(object_id: str, x: float, z: float = 3.0):
    return make_box(object_id, "curtain", (x, 1.2, z), (1.0, 2.4, 0.1))


@pytest.fixture
def ask(monkeypatch):
    from app import main

    def use(objects):
        monkeypatch.setattr(main, "OBJECTS", objects)
        monkeypatch.setattr(main, "BY_ID", {item.object_id: item for item in objects})
        monkeypatch.setattr(main, "parse_with_llm", lambda question, labels, history=None: None)
        monkeypatch.setattr(main, "answer_with_llm", lambda *args, **kwargs: None)
        client = TestClient(main.app)

        def post(**body):
            response = client.post("/api/query", json=body)
            assert response.status_code == 200
            return response.json()

        return post

    return use


SURFACE_SCENE = lambda: [table("t1", 0.0), cup("a", 0.0), cup("b", 0.3), table("t2", 10.0), cup("c", 10.0)]  # noqa: E731


# --- "that table" -------------------------------------------------------------------------------------------------


def test_any_objects_is_not_read_as_any_table(ask):
    post = ask(SURFACE_SCENE())
    body = post(question="are there any objects on the surface of that table?", context={"selected_object_id": "t1"})
    assert body["status"] == "success"
    assert body["plan"]["reference_id"] == "t1"
    assert [r["object_id"] for r in body["results"]] == ["a", "b"]


def test_that_table_means_the_previous_answers_table_not_the_selected_object(ask):
    post = ask(SURFACE_SCENE())
    body = post(
        question="are there any objects on the surface of that table?",
        context={"selected_object_id": "a", "previous_object_id": "t2"},
    )
    assert body["plan"]["reference_id"] == "t2"
    assert [r["object_id"] for r in body["results"]] == ["c"]


def test_it_means_the_previous_answer_not_a_stale_selection(ask):
    # Precedence: the immediately preceding result (3) comes before the selected object (4).
    post = ask(SURFACE_SCENE())
    body = post(question="what is on it?", context={"selected_object_id": "t1", "previous_object_id": "t2"})
    assert body["plan"]["reference_id"] == "t2"


def test_it_means_the_selection_when_there_is_no_previous_answer(ask):
    post = ask(SURFACE_SCENE())
    body = post(question="what is on it?", context={"selected_object_id": "t1"})
    assert body["plan"]["reference_id"] == "t1"


def test_previous_answer_only_counts_when_its_label_matches_the_noun(ask):
    post = ask(SURFACE_SCENE())
    # "that cup" does not point at the previous answer (a table), so the selection stays in charge.
    body = post(question="what is near that cup?", context={"selected_object_id": "a", "previous_object_id": "t2"})
    assert body["plan"]["reference_id"] == "a"


def test_plural_groups_are_not_replaced_by_the_selection_or_previous_answer(ask):
    post = ask(SURFACE_SCENE())
    body = post(
        question="what objects are on all the tables?",
        plan={"intent": "on_surface", "reference_label": "table"},
        context={"selected_object_id": "t1", "previous_object_id": "t2"},
    )
    assert body["status"] == "success"  # the group is evaluated; it does not ask "which table?"
    assert body["plan"]["reference_id"] is None and body["plan"]["reference_group"] is True
    assert {r["object_id"] for r in body["results"]} == {"a", "b", "c"}


def test_a_bare_table_with_several_tables_still_asks_which_one(ask):
    body = ask(SURFACE_SCENE())(question="what objects are on the table", plan={"intent": "on_surface", "reference_label": "table"})
    assert body["status"] == "ambiguous"


def test_surface_followup_rule_only_claims_deictic_questions():
    plan = surface_followup_plan("are there any objects on the surface of that table?")
    assert plan is not None and plan.intent == "on_surface" and plan.reference_label == "table"
    assert surface_followup_plan("what is on it?").reference_label is None
    assert surface_followup_plan("what is on the table") is None
    assert surface_followup_plan("how many chairs are near the window") is None


# --- nearby ----------------------------------------------------------------------------------------------------


def near(ask_post, selected: str, **plan):
    return ask_post(plan={"intent": "near", "target_label": "curtain", **plan}, context={"selected_object_id": selected})


def test_nearby_widens_when_nothing_is_within_the_default_radius(ask):
    post = ask([table("t1", 0.0), curtain("far", 0.0, z=5.0)])  # 4.5 m of surface distance away
    body = near(post, "t1")
    assert body["status"] == "success"
    assert [r["object_id"] for r in body["results"]] == ["far"]
    assert body["evidence"]["radius_source"] == "expanded" and body["evidence"]["radius"] > 2.0
    assert "Nothing within 2 m, so I widened the search" in body["answer"]
    assert body["results"][0]["distance"] == pytest.approx(body["spatial_edges"][0]["distance_m"], abs=1e-3)


def test_a_close_curtain_does_not_trigger_widening(ask):
    post = ask([table("t1", 0.0), curtain("near_one", 1.0, z=1.2), curtain("far", 6.0, z=9.0)])
    body = near(post, "t1")
    assert [r["object_id"] for r in body["results"]] == ["near_one"]
    assert body["evidence"]["radius_source"] == "default"


def test_an_explicit_distance_is_never_widened(ask):
    post = ask([table("t1", 0.0), curtain("far", 0.0, z=5.0)])
    body = near(post, "t1", radius=1.0)
    assert body["status"] == "not_found" and body["results"] == []
    assert body["evidence"]["radius_source"] == "explicit"


def test_nothing_in_the_scene_reports_the_widest_search(ask):
    post = ask([table("t1", 0.0), curtain("very_far", 500.0)])
    body = near(post, "t1")
    assert body["status"] == "not_found"
    assert "within 32 m" in body["answer"]


def test_query_plan_defaults_unchanged():
    assert QueryPlan(intent="near").radius is None

# --- "nearby" is a measured proximity question --------------------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "see if there is a curtain nearby",
        "is there any curtain nearby?",
        "is there a curtain near by",
        "find a curtain close by",
    ],
)
def test_nearby_wording_measures_distance_from_the_selected_object(ask, question):
    post = ask([table("t1", 0.0), curtain("c1", 1.0, z=1.2)])
    body = post(question=question, context={"selected_object_id": "t1"})
    assert body["status"] == "success"
    assert body["plan"]["intent"] == "near"
    assert body["plan"]["reference_id"] == "t1"
    assert [r["object_id"] for r in body["results"]] == ["c1"]
    assert body["results"][0]["distance"] is not None
    edge = body["spatial_edges"][0]
    assert {edge["source_id"], edge["target_id"]} == {"c1", "t1"}
    assert edge["distance_m"] == pytest.approx(body["results"][0]["distance"], abs=1e-3)


def test_a_search_plan_for_a_nearby_question_is_promoted_to_near(ask):
    # A model that answers "nearby" with a plain search would return objects with no distance.
    post = ask([table("t1", 0.0), curtain("c1", 1.0, z=1.2)])
    body = post(
        question="see if there is a curtain nearby",
        plan={"intent": "search", "target_label": "curtain"},
        context={"selected_object_id": "t1"},
    )
    assert body["plan"]["intent"] == "near" and body["plan"]["reference_id"] == "t1"
    assert body["results"][0]["distance"] is not None


def test_a_plain_search_without_proximity_wording_is_left_alone(ask):
    post = ask([table("t1", 0.0), curtain("c1", 1.0, z=1.2)])
    body = post(question="find a curtain", plan={"intent": "search", "target_label": "curtain"}, context={"selected_object_id": "t1"})
    assert body["plan"]["intent"] == "search"


def test_nearby_without_any_reference_reports_it_instead_of_searching(ask):
    post = ask([table("t1", 0.0), curtain("c1", 1.0, z=1.2)])
    body = post(question="see if there is a curtain nearby")
    assert body["status"] != "success" or body["results"] == []
    assert "distance" not in body["answer"].lower() or "no reference" in body["answer"].lower()
