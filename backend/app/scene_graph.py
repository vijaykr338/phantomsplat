"""Lightweight scene graph: an on-demand cache of pairwise relations. Plain dicts and dataclasses only."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import spatial
from .models import QueryResponse, RelationEvidence, SceneObject

EdgeKey = tuple[str, str, str, str | None, str]  # (predicate, subject_id, reference_id, reference_b_id, params_key)

DEFAULT_MAX_EDGES = 50_000
MAX_GRAPHS = 4

# Parameters that affect each cacheable predicate's result, with their defaults. Defaults are filled in
# before the key is built so an omitted parameter and an explicit default share one edge.
_PREDICATE_PARAMS: dict[str, dict[str, Any]] = {
    "near": {"radius": spatial.NEAR_DEFAULT_RADIUS, "metric": "bbox_surface"},
    "distance": {"metric": "bbox_surface"},
    "overlap": {},
    "inside": {"tolerance": spatial.VERTICAL_RELATION_TOLERANCE},
    "touching": {},
    "above_below": {},
    "on_surface": {},
    "on_top_of": {},
    "directional": {"direction": None, "frame": "world", "dead_zone": spatial.DIRECTION_DEAD_ZONE},
    "between": {"use_extents": False, "tolerance": spatial.BETWEEN_LATERAL_TOLERANCE},
}
_METRICS = ("bbox_surface", "center")


def compute_catalog_hash(labels_bytes: bytes, structure_bytes: bytes) -> str:
    """sha256 over labels.json bytes followed by structure.json bytes."""
    digest = hashlib.sha256()
    digest.update(labels_bytes)
    digest.update(structure_bytes)
    return digest.hexdigest()


def catalog_hash_from_files(labels_path: Path, structure_path: Path) -> str:
    return compute_catalog_hash(Path(labels_path).read_bytes(), Path(structure_path).read_bytes())


def make_params_key(predicate: str, params: Mapping[str, Any]) -> str:
    """Canonical JSON of the parameters that affect `predicate`, defaults filled in."""
    if predicate not in _PREDICATE_PARAMS:
        raise ValueError(f"unknown predicate: {predicate}")
    allowed = _PREDICATE_PARAMS[predicate]
    unknown = set(params) - set(allowed)
    if unknown:
        raise ValueError(f"unknown parameters for {predicate}: {sorted(unknown)}")
    merged = {**allowed, **params}
    if predicate == "directional" and merged["direction"] is None:
        raise ValueError("directional requires a direction")
    if "metric" in merged and merged["metric"] not in _METRICS:
        raise ValueError(f"unknown metric: {merged['metric']}")
    return json.dumps(merged, sort_keys=True, separators=(",", ":"))


def _distance(subject: SceneObject, reference: SceneObject, metric: str) -> tuple[float, str, str | None]:
    if metric == "center":
        return spatial.center_distance(subject, reference), "center", None
    distance, method = spatial.surface_distance_with_method(subject, reference)
    return distance, method, None if method == "obb_upright" else "obb_unavailable→aabb"


@dataclass
class SceneGraph:
    scene_id: str
    catalog_hash: str  # sha256 of labels.json + structure.json bytes
    nodes: dict[str, SceneObject]  # existing annotated objects, keyed by object_id
    edges: dict[EdgeKey, RelationEvidence] = field(default_factory=dict)  # computed relationships
    max_edges: int = DEFAULT_MAX_EDGES
    hits: int = 0
    misses: int = 0
    clears: int = 0
    # Raw classification (e.g. "touching", "above") for predicates whose evidence is boolean; same keys as edges.
    _labels: dict[EdgeKey, str] = field(default_factory=dict, repr=False)

    def _node(self, ref: SceneObject | str) -> SceneObject:
        object_id = ref if isinstance(ref, str) else ref.object_id
        try:
            return self.nodes[object_id]
        except KeyError:
            raise KeyError(f"object {object_id!r} is not in scene {self.scene_id!r}") from None

    def relate(
        self,
        predicate: str,
        subject: SceneObject | str,
        reference: SceneObject | str,
        reference_b: SceneObject | str | None = None,
        **params: Any,
    ) -> RelationEvidence:
        """Return the cached edge or compute, store and return it. Pairwise predicates only."""
        return self.relate_with_label(predicate, subject, reference, reference_b, **params)[1]

    def relate_with_label(
        self,
        predicate: str,
        subject: SceneObject | str,
        reference: SceneObject | str,
        reference_b: SceneObject | str | None = None,
        **params: Any,
    ) -> tuple[str | None, RelationEvidence]:
        """Like `relate`, also returning the classification for touching ("touching"/"intersecting"/"separate")
        and above_below ("above"/"below"/"vertically_overlapping"); None for other predicates."""
        params_key = make_params_key(predicate, params)
        if (predicate == "between") != (reference_b is not None):
            raise ValueError("reference_b is required for between and not allowed for other predicates")
        subject_obj, reference_obj = self._node(subject), self._node(reference)
        reference_b_obj = self._node(reference_b) if reference_b is not None else None
        key: EdgeKey = (
            predicate,
            subject_obj.object_id,
            reference_obj.object_id,
            reference_b_obj.object_id if reference_b_obj else None,
            params_key,
        )
        cached = self.edges.get(key)
        if cached is not None:
            self.hits += 1
            return self._labels.get(key), cached.model_copy(deep=True)
        self.misses += 1
        label, evidence = self._compute(predicate, subject_obj, reference_obj, reference_b_obj, json.loads(params_key))
        if len(self.edges) >= self.max_edges:
            self.edges.clear()
            self._labels.clear()
            self.clears += 1
        self.edges[key] = evidence
        if label is not None:
            self._labels[key] = label
        return label, evidence.model_copy(deep=True)

    @staticmethod
    def _compute(
        predicate: str,
        subject: SceneObject,
        reference: SceneObject,
        reference_b: SceneObject | None,
        p: dict[str, Any],
    ) -> tuple[str | None, RelationEvidence]:
        if predicate in ("near", "distance"):
            distance, method, fallback = _distance(subject, reference, p["metric"])
            same = subject.object_id == reference.object_id
            radius = p.get("radius")
            matched = predicate == "distance" or (not same and distance <= radius + 1e-9)
            return None, RelationEvidence(
                subject_id=subject.object_id,
                predicate=predicate,
                reference_id=reference.object_id,
                matched=matched,
                distance=distance,
                distance_metric=p["metric"],
                threshold=radius,
                geometry_method=method,
                fallback="same_object" if same and predicate == "near" else fallback,
            )
        if predicate == "overlap":
            matched = subject.object_id != reference.object_id and spatial.overlaps(subject, reference)
            return None, RelationEvidence(
                subject_id=subject.object_id,
                predicate="overlap",
                reference_id=reference.object_id,
                matched=matched,
                geometry_method="aabb",
            )
        if predicate == "inside":
            return None, spatial.inside_evidence(subject, reference, p["tolerance"])[1]
        if predicate == "touching":
            return spatial.touching_evidence(subject, reference)
        if predicate == "above_below":
            return spatial.above_below_evidence(subject, reference)
        if predicate == "on_top_of":
            return None, spatial.on_top_of_evidence(subject, reference)[1]
        if predicate == "on_surface":
            return None, RelationEvidence(
                subject_id=subject.object_id,
                predicate="on_surface",
                reference_id=reference.object_id,
                matched=spatial.on_surface(subject, reference),
                tolerance=spatial.ON_SURFACE_VERTICAL_TOLERANCE,
                geometry_method="aabb",
            )
        if predicate == "directional":
            return None, spatial.directional_evidence(
                subject, reference, p["direction"], p["frame"], p["dead_zone"]
            )[1]
        assert predicate == "between" and reference_b is not None
        return None, spatial.between_evidence(subject, reference, reference_b, p["use_extents"], p["tolerance"])[1]


class SceneGraphRegistry:
    """One graph per (scene_id, catalog_hash); the 4 most recently used graphs are kept."""

    def __init__(self, max_graphs: int = MAX_GRAPHS, max_edges: int = DEFAULT_MAX_EDGES) -> None:
        self.max_graphs = max_graphs
        self.max_edges = max_edges
        self._graphs: OrderedDict[tuple[str, str], SceneGraph] = OrderedDict()
        self._lock = threading.Lock()

    def get_or_create(self, scene_id: str, catalog_hash: str, objects: list[SceneObject]) -> SceneGraph:
        key = (scene_id, catalog_hash)
        with self._lock:
            graph = self._graphs.get(key)
            if graph is not None:
                self._graphs.move_to_end(key)
                return graph
            graph = SceneGraph(
                scene_id=scene_id,
                catalog_hash=catalog_hash,
                nodes={item.object_id: item for item in objects},
                max_edges=self.max_edges,
            )
            self._graphs[key] = graph
            while len(self._graphs) > self.max_graphs:
                self._graphs.popitem(last=False)
            return graph

    def __len__(self) -> int:
        return len(self._graphs)

    def __contains__(self, key: tuple[str, str]) -> bool:
        return key in self._graphs


GRAPH_REGISTRY = SceneGraphRegistry()


def scene_mismatch_response(context: Mapping[str, str | None] | None, loaded_scene_id: str) -> QueryResponse | None:
    """An invalid QueryResponse when context.scene_id is present and differs from the loaded scene, else None."""
    requested = (context or {}).get("scene_id")
    if not requested or requested == loaded_scene_id:
        return None
    return QueryResponse(
        status="invalid",
        answer=f"Scene '{requested}' is not loaded; the loaded scene is '{loaded_scene_id}'.",
        evidence={"requested_scene_id": requested, "loaded_scene_id": loaded_scene_id},
    )
