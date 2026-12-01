"""Scene graph cache behaviour on synthetic objects (no real catalog)."""

from __future__ import annotations

import pytest
from fixtures_geometry import make_box

from app.scene_graph import (
    SceneGraph,
    SceneGraphRegistry,
    compute_catalog_hash,
    make_params_key,
    scene_mismatch_response,
)
from app.spatial import bbox_surface_distance, touching


def _objects():
    table = make_box("table_1", "table", (0.0, 0.4, 0.0), (1.0, 0.8, 1.0))
    chair = make_box("chair_1", "chair", (1.5, 0.4, 0.0), (0.5, 0.8, 0.5))  # 0.75 m gap from the table
    lamp = make_box("lamp_1", "lamp", (4.0, 0.4, 0.0), (0.4, 0.8, 0.4))
    return [table, chair, lamp]


def _graph(scene_id="scene_a", catalog_hash="h1", max_edges=50_000) -> SceneGraph:
    return SceneGraph(scene_id, catalog_hash, {o.object_id: o for o in _objects()}, max_edges=max_edges)


def test_second_identical_call_is_cache_hit():
    graph = _graph()
    first = graph.relate("near", "chair_1", "table_1", radius=1.0)
    second = graph.relate("near", "chair_1", "table_1", radius=1.0)
    assert (graph.hits, graph.misses, len(graph.edges)) == (1, 1, 1)
    assert first == second
    assert first.matched and first.distance == pytest.approx(bbox_surface_distance(graph.nodes["chair_1"], graph.nodes["table_1"]))


def test_omitted_default_shares_edge_with_explicit_default():
    graph = _graph()
    graph.relate("near", "chair_1", "table_1")
    graph.relate("near", "chair_1", "table_1", radius=2.0, metric="bbox_surface")
    assert (graph.hits, len(graph.edges)) == (1, 1)


def test_different_params_create_different_edge():
    graph = _graph()
    near = graph.relate("near", "chair_1", "table_1", radius=1.0)
    far = graph.relate("near", "chair_1", "table_1", radius=0.5)
    assert graph.misses == 2 and len(graph.edges) == 2
    assert near.matched and not far.matched
    graph.relate("distance", "chair_1", "table_1", metric="center")
    graph.relate("distance", "chair_1", "table_1", metric="bbox_surface")
    assert len(graph.edges) == 4


def test_between_and_label_predicates():
    graph = _graph()
    label, evidence = graph.relate_with_label("touching", "chair_1", "table_1")
    assert label == touching(graph.nodes["chair_1"], graph.nodes["table_1"]) == "separate"
    assert graph.relate_with_label("touching", "chair_1", "table_1")[0] == "separate"
    assert graph.hits == 1
    result = graph.relate("between", "table_1", "chair_1", "lamp_1")
    assert result.reference_b_id == "lamp_1"
    assert list(graph.edges)[-1][3] == "lamp_1"
    with pytest.raises(ValueError):
        graph.relate("near", "chair_1", "table_1", "lamp_1")
    with pytest.raises(ValueError):
        graph.relate("near", "chair_1", "table_1", bogus=1)
    with pytest.raises(KeyError):
        graph.relate("near", "chair_1", "missing")


def test_changed_catalog_hash_gives_fresh_graph():
    registry = SceneGraphRegistry()
    objects = _objects()
    hash_a = compute_catalog_hash(b"labels", b"structure")
    hash_b = compute_catalog_hash(b"labels2", b"structure")
    assert hash_a != hash_b and len(hash_a) == 64
    first = registry.get_or_create("scene_a", hash_a, objects)
    first.relate("near", "chair_1", "table_1")
    assert registry.get_or_create("scene_a", hash_a, objects) is first
    second = registry.get_or_create("scene_a", hash_b, objects)
    assert second is not first and not second.edges and len(first.edges) == 1


def test_edges_never_shared_across_scene_id():
    registry = SceneGraphRegistry()
    objects = _objects()
    a = registry.get_or_create("scene_a", "h", objects)
    b = registry.get_or_create("scene_b", "h", objects)
    a.relate("near", "chair_1", "table_1")
    assert a is not b and a.edges is not b.edges and not b.edges
    b.relate("near", "chair_1", "table_1")
    assert b.misses == 1 and b.hits == 0


def test_registry_keeps_four_most_recent_graphs():
    registry = SceneGraphRegistry()
    objects = _objects()
    for index in range(4):
        registry.get_or_create(f"s{index}", "h", objects)
    registry.get_or_create("s0", "h", objects)  # refresh s0
    registry.get_or_create("s4", "h", objects)  # evicts s1
    assert len(registry) == 4
    assert ("s0", "h") in registry and ("s1", "h") not in registry


def test_max_edges_clears_edge_cache():
    graph = _graph(max_edges=2)
    graph.relate("near", "chair_1", "table_1")
    graph.relate("near", "lamp_1", "table_1")
    assert len(graph.edges) == 2 and graph.clears == 0
    graph.relate("near", "lamp_1", "chair_1")
    assert graph.clears == 1 and len(graph.edges) == 1
    graph.relate("near", "chair_1", "table_1")  # evicted earlier, recomputed
    assert graph.misses == 4


def test_scene_mismatch_response():
    assert scene_mismatch_response({}, "scene_a") is None
    assert scene_mismatch_response({"scene_id": None}, "scene_a") is None
    assert scene_mismatch_response({"scene_id": "scene_a"}, "scene_a") is None
    response = scene_mismatch_response({"scene_id": "scene_b"}, "scene_a")
    assert response is not None and response.status == "invalid" and response.results == []


def test_params_key_is_canonical():
    assert make_params_key("near", {"radius": 1.0, "metric": "center"}) == make_params_key(
        "near", {"metric": "center", "radius": 1.0}
    )
    with pytest.raises(ValueError):
        make_params_key("directional", {})
    with pytest.raises(ValueError):
        make_params_key("seating", {})
