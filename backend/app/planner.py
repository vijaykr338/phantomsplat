"""Composable query plans: validation and sequential in-memory execution of `QueryStep` lists.

The LLM may only emit the JSON step schema in `models.QueryStep`. Nothing here evaluates generated code or
expressions: every step is dispatched through a fixed table to the spatial predicates in `spatial.py`.

Typed values flowing between steps (design.md "Composable query execution"):

    ObjectSet    list of scene objects            (select; filter/list of an ObjectSet)
    RelationSet  list of matched RelationEvidence (relate; filter/list of a RelationSet)
    Scalar       an integer                       (aggregate count)
    Ranking      [(reference_id, count)]          (aggregate count_by_reference / max_by_count)

Usage from the API layer: `run_composed_plan(plan.steps, OBJECTS, by_id=BY_ID, vocabulary=labels, graph=graph)`
returns a `QueryResponse`. `validate_steps` raises `PlannerError`; `invalid_response` converts it to a
`QueryResponse(status="invalid")`. `execute_steps` validates first, so an invalid plan never evaluates a predicate.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from . import spatial
from .labels import canonical_key
from .models import (
    ComparisonSpec,
    QueryResponse,
    QueryResult,
    QueryStep,
    RelationEvidence,
    SceneObject,
    StepCondition,
)
from .scene_graph import SceneGraph

MAX_STEPS = 8
MAX_RELATE_PAIRS = 20_000
ALL_OBJECTS_LABEL = "*"  # a `select` label meaning every object in the scene
_EPS = 1e-9

StepType = Literal["ObjectSet", "RelationSet", "Scalar", "Ranking"]

_OBJECT_FIELDS = ("label", "height", "width", "depth", "volume", "footprint_area")
_NUMERIC_OBJECT_FIELDS = ("height", "width", "depth", "volume", "footprint_area")
_RADIUS_PREDICATES = ("near", "nearest", "around")
_TOLERANCE_PREDICATES = ("inside", "between")
_NEAR_METRICS = ("bbox_surface", "center")

# Fields each op may carry besides `id` and `op`. Everything else must be unset.
_ALLOWED_FIELDS: dict[str, frozenset[str]] = {
    "select": frozenset({"label", "object_ids"}),
    "filter": frozenset({"input", "condition"}),
    "relate": frozenset(
        {"input", "reference", "reference_b", "predicate", "direction", "radius", "tolerance"}
    ),
    "aggregate": frozenset({"input", "agg"}),
}
_OPTIONAL_FIELDS = ("label", "object_ids", "input", "reference", "reference_b", "predicate", "direction",
                    "radius", "tolerance", "condition", "agg")


class PlannerError(ValueError):
    """A composed plan failed validation. `code` is machine readable; `step_id` names the offending step."""

    def __init__(self, message: str, code: str = "invalid_plan", step_id: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.step_id = step_id


def invalid_response(error: PlannerError) -> QueryResponse:
    """The `status="invalid"` response for a rejected plan, with the reason in evidence."""
    evidence: dict[str, object] = {"reason": error.message, "code": error.code}
    if error.step_id is not None:
        evidence["step_id"] = error.step_id
    return QueryResponse(status="invalid", answer=f"Invalid composed plan: {error.message}", evidence=evidence)


def parse_steps(raw_steps: Sequence[QueryStep | Mapping[str, Any]]) -> list[QueryStep]:
    """Turn raw JSON steps into `QueryStep`s. An unknown op/predicate or out-of-range number raises PlannerError."""
    if len(raw_steps) > MAX_STEPS:
        raise PlannerError(f"a composed plan has at most {MAX_STEPS} steps, got {len(raw_steps)}", "too_many_steps")
    steps: list[QueryStep] = []
    for index, raw in enumerate(raw_steps):
        if isinstance(raw, QueryStep):
            steps.append(raw)
            continue
        try:
            steps.append(QueryStep.model_validate(raw))
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first["loc"]) or "step"
            step_id = raw.get("id") if isinstance(raw, Mapping) and isinstance(raw.get("id"), str) else None
            raise PlannerError(f"step {index} ({location}): {first['msg']}", "invalid_step", step_id) from exc
    return steps


def _normalise(label: str) -> str:
    """Canonical label key: case, underscores and plural forms never decide whether a label matches."""
    return canonical_key(label)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _check_numbers(step: QueryStep) -> None:
    if step.radius is not None and not (math.isfinite(step.radius) and 0 < step.radius <= 20):
        raise PlannerError(f"step '{step.id}': radius must be in (0, 20]", "out_of_range", step.id)
    if step.tolerance is not None and not (math.isfinite(step.tolerance) and 0 <= step.tolerance <= 1.0):
        raise PlannerError(f"step '{step.id}': tolerance must be in [0, 1]", "out_of_range", step.id)
    if not 1 <= step.limit <= 100:
        raise PlannerError(f"step '{step.id}': limit must be in [1, 100]", "out_of_range", step.id)


def _check_fields(step: QueryStep) -> None:
    allowed = _ALLOWED_FIELDS[step.op]
    for name in _OPTIONAL_FIELDS:
        if name not in allowed and getattr(step, name) is not None:
            raise PlannerError(f"step '{step.id}': field '{name}' is not allowed for op '{step.op}'", "bad_field", step.id)


def _require(step: QueryStep, *names: str) -> None:
    for name in names:
        if getattr(step, name) is None:
            raise PlannerError(f"step '{step.id}': op '{step.op}' requires '{name}'", "missing_field", step.id)


def _earlier(step: QueryStep, name: str, field_name: str, kinds: Mapping[str, str], all_ids: set[str]) -> str:
    """The type of the earlier step `name`; PlannerError for an unknown, self or later reference."""
    if name in kinds:
        return kinds[name]
    if name in all_ids:
        raise PlannerError(
            f"step '{step.id}': '{field_name}' refers to '{name}', which is not an earlier step", "forward_reference", step.id
        )
    raise PlannerError(f"step '{step.id}': '{field_name}' refers to unknown step '{name}'", "unknown_reference", step.id)


def _expect(step: QueryStep, field_name: str, actual: str, *allowed: str) -> None:
    if actual not in allowed:
        raise PlannerError(
            f"step '{step.id}': '{field_name}' is a {actual} but op '{step.op}'"
            f"{' / ' + step.agg if step.agg else ''}{' / ' + step.predicate if step.predicate else ''} needs "
            f"{' or '.join(allowed)}",
            "type_mismatch",
            step.id,
        )


def _check_condition(step: QueryStep, condition: StepCondition, input_type: str, vocabulary: set[str]) -> None:
    value = condition.value
    if input_type == "ObjectSet":
        if condition.field == "label":
            if condition.op != "==" or not isinstance(value, str):
                raise PlannerError(f"step '{step.id}': a label condition needs op '==' and a string", "bad_condition", step.id)
            if _normalise(value) not in vocabulary:
                raise PlannerError(f"step '{step.id}': unknown label '{value}'", "unknown_label", step.id)
        elif condition.field in _NUMERIC_OBJECT_FIELDS:
            if not _is_number(value):
                raise PlannerError(f"step '{step.id}': '{condition.field}' needs a finite number", "bad_condition", step.id)
        else:
            raise PlannerError(
                f"step '{step.id}': field '{condition.field}' cannot filter an ObjectSet "
                f"(allowed: {', '.join(_OBJECT_FIELDS)})",
                "type_mismatch",
                step.id,
            )
    else:  # RelationSet
        if condition.field == "distance":
            if not _is_number(value):
                raise PlannerError(f"step '{step.id}': 'distance' needs a finite number", "bad_condition", step.id)
        elif condition.field == "matched":
            if condition.op != "==" or not isinstance(value, bool):
                raise PlannerError(f"step '{step.id}': a matched condition needs op '==' and true/false", "bad_condition", step.id)
        else:
            raise PlannerError(
                f"step '{step.id}': field '{condition.field}' cannot filter a RelationSet (allowed: distance, matched)",
                "type_mismatch",
                step.id,
            )


def validate_steps(
    steps: Sequence[QueryStep],
    by_id: Mapping[str, SceneObject],
    vocabulary: Iterable[str],
) -> dict[str, StepType]:
    """Check a plan without evaluating any predicate. Returns each step's output type; raises PlannerError.

    Rejects: more than 8 or zero steps, duplicate ids, references to unknown/self/later steps, fields that do not
    belong to the op, type-incompatible inputs, labels outside `vocabulary`, ids outside `by_id`, out-of-range
    numbers, and a `relate` whose subject x reference sets could exceed 20,000 pairs.
    """
    if not steps:
        raise PlannerError("a composed plan needs at least one step", "no_steps")
    if len(steps) > MAX_STEPS:
        raise PlannerError(f"a composed plan has at most {MAX_STEPS} steps, got {len(steps)}", "too_many_steps")
    vocab = {_normalise(label) for label in vocabulary}
    label_counts = Counter(_normalise(item.label) for item in by_id.values())
    all_ids = {step.id for step in steps}
    kinds: dict[str, StepType] = {}
    bounds: dict[str, int] = {}  # upper bound on the size of each ObjectSet, from the catalog
    ref_bounds: dict[str, int] = {}  # RelationSet -> upper bound on its distinct reference objects

    for step in steps:
        if step.id in kinds:
            raise PlannerError(f"duplicate step id '{step.id}'", "duplicate_id", step.id)
        _check_numbers(step)
        _check_fields(step)
        kind: StepType
        bound = 0

        if step.op == "select":
            if (step.label is None) == (step.object_ids is None):
                raise PlannerError(f"step '{step.id}': select needs exactly one of 'label' or 'object_ids'", "missing_field", step.id)
            if step.label == ALL_OBJECTS_LABEL:
                bound = len(by_id)
            elif step.label is not None:
                label = _normalise(step.label)
                if label not in vocab:
                    raise PlannerError(f"step '{step.id}': unknown label '{step.label}'", "unknown_label", step.id)
                bound = label_counts.get(label, 0)
            else:
                assert step.object_ids is not None
                if not step.object_ids:
                    raise PlannerError(f"step '{step.id}': 'object_ids' is empty", "missing_field", step.id)
                for object_id in step.object_ids:
                    if object_id not in by_id:
                        raise PlannerError(f"step '{step.id}': unknown object id '{object_id}'", "unknown_object", step.id)
                bound = len(set(step.object_ids))
            kind = "ObjectSet"

        elif step.op == "filter":
            _require(step, "input", "condition")
            assert step.input is not None and step.condition is not None
            input_type = _earlier(step, step.input, "input", kinds, all_ids)
            _expect(step, "input", input_type, "ObjectSet", "RelationSet")
            _check_condition(step, step.condition, input_type, vocab)
            kind = input_type  # type: ignore[assignment]
            bound = bounds.get(step.input, 0)

        elif step.op == "relate":
            _require(step, "input", "reference", "predicate")
            assert step.input is not None and step.reference is not None and step.predicate is not None
            _expect(step, "input", _earlier(step, step.input, "input", kinds, all_ids), "ObjectSet")
            _expect(step, "reference", _earlier(step, step.reference, "reference", kinds, all_ids), "ObjectSet")
            if (step.predicate == "between") != (step.reference_b is not None):
                raise PlannerError(
                    f"step '{step.id}': 'reference_b' is required for 'between' and not allowed otherwise",
                    "missing_field" if step.predicate == "between" else "bad_field",
                    step.id,
                )
            if step.reference_b is not None:
                _expect(step, "reference_b", _earlier(step, step.reference_b, "reference_b", kinds, all_ids), "ObjectSet")
            if (step.predicate == "directional") != (step.direction is not None):
                raise PlannerError(
                    f"step '{step.id}': 'direction' is required for 'directional' and not allowed otherwise",
                    "missing_field" if step.predicate == "directional" else "bad_field",
                    step.id,
                )
            if step.radius is not None and step.predicate not in _RADIUS_PREDICATES:
                raise PlannerError(f"step '{step.id}': 'radius' is not used by '{step.predicate}'", "bad_field", step.id)
            if step.tolerance is not None and step.predicate not in _TOLERANCE_PREDICATES:
                raise PlannerError(f"step '{step.id}': 'tolerance' is not used by '{step.predicate}'", "bad_field", step.id)
            if step.predicate in ("near", "nearest") and step.distance_metric not in _NEAR_METRICS:
                raise PlannerError(
                    f"step '{step.id}': distance_metric for '{step.predicate}' must be one of {', '.join(_NEAR_METRICS)}",
                    "bad_field",
                    step.id,
                )
            if step.predicate == "around" and step.distance_metric != "bbox_surface":
                raise PlannerError(f"step '{step.id}': 'around' only supports distance_metric 'bbox_surface'", "bad_field", step.id)
            pairs = bounds[step.input] * bounds[step.reference]
            if pairs > MAX_RELATE_PAIRS:
                raise PlannerError(
                    f"step '{step.id}': up to {pairs} subject x reference pairs exceeds the limit of {MAX_RELATE_PAIRS}",
                    "too_many_pairs",
                    step.id,
                )
            if step.reference_b is not None and bounds[step.reference] * bounds[step.reference_b] > spatial.BETWEEN_MAX_PAIRS:
                raise PlannerError(
                    f"step '{step.id}': between reference sets exceed {spatial.BETWEEN_MAX_PAIRS} pairs", "too_many_pairs", step.id
                )
            kind = "RelationSet"
            ref_bounds[step.id] = bounds[step.reference]

        else:  # aggregate
            _require(step, "input", "agg")
            assert step.input is not None and step.agg is not None
            input_type = _earlier(step, step.input, "input", kinds, all_ids)
            if step.agg == "count":
                _expect(step, "input", input_type, "ObjectSet", "RelationSet")
                kind = "Scalar"
            elif step.agg in ("count_by_reference", "max_by_count"):
                _expect(step, "input", input_type, "RelationSet")
                kind = "Ranking"
                bound = ref_bounds.get(step.input, step.limit)  # at most one entry per reference object
            elif step.agg == "winners":
                _expect(step, "input", input_type, "Ranking")
                kind = "ObjectSet"  # the ranked reference objects, usable as a subject or reference downstream
                bound = min(step.limit, bounds.get(step.input, step.limit))
            else:  # list
                kind = input_type  # type: ignore[assignment]
                bound = bounds.get(step.input, 0)
                if step.input in ref_bounds:
                    ref_bounds[step.id] = ref_bounds[step.input]

        kinds[step.id] = kind
        bounds[step.id] = bound
        if kind == "RelationSet" and step.op == "filter" and step.input in ref_bounds:
            ref_bounds[step.id] = ref_bounds[step.input]
    return kinds


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


@dataclass
class _Value:
    kind: StepType
    objects: list[SceneObject] = field(default_factory=list)  # ObjectSet
    edges: list[RelationEvidence] = field(default_factory=list)  # RelationSet, or the source edges of a Scalar/Ranking
    scalar: int | None = None
    ranking: list[tuple[str, int]] = field(default_factory=list)
    predicate: str | None = None  # the relate predicate that produced `edges`
    aggregate: str | None = None
    references: list[str] = field(default_factory=list)  # every reference object id the producing relate used
    reference_counts: dict[str, int] = field(default_factory=dict)  # Ranking: matches per reference, zeros included

    def count(self) -> int:
        if self.kind == "ObjectSet":
            return len(self.objects)
        if self.kind == "RelationSet":
            return len(self.edges)
        if self.kind == "Scalar":
            return self.scalar or 0
        return len(self.ranking)


@dataclass
class ComposedOutcome:
    """Everything the API layer needs to build a `QueryResponse` for a composed plan."""

    status: Literal["success", "not_found"]
    answer: str
    results: list[QueryResult]
    evidence: dict[str, object]

    def to_response(self) -> QueryResponse:
        return QueryResponse(status=self.status, answer=self.answer, results=self.results, evidence=self.evidence)


def _edge_order(edge: RelationEvidence) -> tuple[str, str, str]:
    return (edge.subject_id, edge.reference_id or "", edge.reference_b_id or "")


def _compare(actual: float, op: str, expected: float, field_name: str) -> bool:
    if op == "==":
        return spatial._values_equal(actual, expected, field_name)
    if op == "<=":
        return actual <= expected + _EPS
    if op == ">=":
        return actual >= expected - _EPS
    if op == "<":
        return actual < expected - _EPS
    return actual > expected + _EPS


class _Executor:
    def __init__(self, objects: Sequence[SceneObject], graph: SceneGraph | None) -> None:
        self.by_id: dict[str, SceneObject] = {}
        for item in objects:
            self.by_id.setdefault(item.object_id, item)
        self.objects = list(self.by_id.values())
        if graph is None or any(object_id not in graph.nodes for object_id in self.by_id):
            graph = SceneGraph(scene_id="", catalog_hash="", nodes=dict(self.by_id))
        self.graph = graph
        self.ambiguities: list[dict[str, object]] = []
        self._seating: list[RelationEvidence] | None = None
        self.seating_groups: list[Any] = []  # SeatingResult per table, filled when a seated_at step runs

    # -- steps -----------------------------------------------------------------------------------------------

    def select(self, step: QueryStep) -> _Value:
        if step.label == ALL_OBJECTS_LABEL:
            found = list(self.objects)
        elif step.label is not None:
            label = _normalise(step.label)
            found = [item for item in self.objects if _normalise(item.label) == label]
        else:
            assert step.object_ids is not None
            found = [self.by_id[object_id] for object_id in set(step.object_ids)]
        return _Value("ObjectSet", objects=sorted(found, key=lambda item: item.object_id))

    def filter(self, step: QueryStep, source: _Value) -> _Value:
        condition = step.condition
        assert condition is not None
        if source.kind == "ObjectSet":
            kept = [item for item in source.objects if self._object_matches(item, condition)]
            return _Value("ObjectSet", objects=kept)
        edges = [edge for edge in source.edges if self._edge_matches(edge, condition)]
        return _Value("RelationSet", edges=edges, predicate=source.predicate, references=source.references)

    def _object_matches(self, item: SceneObject, condition: StepCondition) -> bool:
        if condition.field == "label":
            return _normalise(item.label) == _normalise(str(condition.value))
        spec = ComparisonSpec(attribute=condition.field, op="max")  # type: ignore[arg-type]
        actual, _ = spatial._attribute_value(item, spec, self.by_id)
        return _compare(actual, condition.op, float(condition.value), condition.field)  # type: ignore[arg-type]

    @staticmethod
    def _edge_matches(edge: RelationEvidence, condition: StepCondition) -> bool:
        if condition.field == "matched":
            return edge.matched == condition.value
        if edge.distance is None:
            return False
        return _compare(edge.distance, condition.op, float(condition.value), "distance")  # type: ignore[arg-type]

    def relate(self, step: QueryStep, subjects: list[SceneObject], references: list[SceneObject],
               references_b: list[SceneObject]) -> _Value:
        predicate = step.predicate
        assert predicate is not None
        if predicate == "seated_at":
            edges = self._seated_at(subjects, references)
        elif predicate == "around":
            edges = self._around(step, subjects, references)
        elif predicate == "nearest":
            edges = self._nearest(step, subjects, references)
        elif predicate == "between":
            edges = self._between(step, subjects, references, references_b)
        elif predicate in ("on_surface", "on_top_of"):
            edges = self._carried(predicate, subjects, references)
        else:
            edges = self._pairwise(step, subjects, references)
        edges.sort(key=_edge_order)
        return _Value(
            "RelationSet", edges=edges, predicate=predicate, references=sorted({item.object_id for item in references})
        )

    def _pairwise(self, step: QueryStep, subjects: list[SceneObject], references: list[SceneObject]) -> list[RelationEvidence]:
        predicate = step.predicate
        edges: list[RelationEvidence] = []
        for subject in subjects:
            for reference in references:
                if subject.object_id == reference.object_id:
                    continue
                if predicate == "near":
                    radius = step.radius if step.radius is not None else spatial.NEAR_DEFAULT_RADIUS
                    evidence = self.graph.relate("near", subject, reference, radius=radius, metric=step.distance_metric)
                elif predicate == "overlap":
                    evidence = self.graph.relate("overlap", subject, reference)
                elif predicate == "inside":
                    params = {} if step.tolerance is None else {"tolerance": step.tolerance}
                    evidence = self.graph.relate("inside", subject, reference, **params)
                elif predicate == "touching":
                    evidence = self.graph.relate("touching", subject, reference)
                elif predicate in ("above", "below"):
                    label, evidence = self.graph.relate_with_label("above_below", subject, reference)
                    evidence = evidence.model_copy(update={"predicate": predicate, "matched": label == predicate})
                elif predicate == "on_surface":
                    evidence = self.graph.relate("on_surface", subject, reference)
                elif predicate == "on_top_of":
                    evidence = self.graph.relate("on_top_of", subject, reference)
                else:  # directional
                    evidence = self.graph.relate(
                        "directional", subject, reference, direction=step.direction, frame=step.direction_frame
                    )
                if evidence.matched:
                    edges.append(evidence)
        return edges

    def _carried(self, predicate: str, subjects: list[SceneObject], references: list[SceneObject]) -> list[RelationEvidence]:
        """Evaluate the explicit pairwise surface predicate for each subject/reference pair.

        Nested stack expansion belongs to the API's scene-level surface query. A
        planner ``relate`` step is typed as a pairwise relation and must match the
        direct predicate semantics used by the graph and direct spatial tests.
        """
        edges: list[RelationEvidence] = []
        for reference in references:
            for subject in subjects:
                if subject.object_id == reference.object_id:
                    continue
                if predicate == "on_surface":
                    matched, evidence = spatial.on_surface_evidence(subject, reference)
                else:
                    matched, evidence = spatial.on_top_of_evidence(subject, reference)
                if matched:
                    edges.append(evidence)
        return edges

    def _nearest(self, step: QueryStep, subjects: list[SceneObject], references: list[SceneObject]) -> list[RelationEvidence]:
        """For each subject, the single nearest reference (ties by reference id), within `radius` when given."""
        edges: list[RelationEvidence] = []
        for subject in subjects:
            best: RelationEvidence | None = None
            for reference in references:
                if reference.object_id == subject.object_id:
                    continue
                evidence = self.graph.relate("distance", subject, reference, metric=step.distance_metric)
                assert evidence.distance is not None and evidence.reference_id is not None
                if best is None or (evidence.distance, evidence.reference_id) < (best.distance, best.reference_id):  # type: ignore[operator]
                    best = evidence
            if best is None or (step.radius is not None and (best.distance or 0.0) > step.radius + _EPS):
                continue
            edges.append(best.model_copy(update={"predicate": "nearest", "matched": True, "threshold": step.radius}))
        return edges

    def _between(self, step: QueryStep, subjects: list[SceneObject], references: list[SceneObject],
                 references_b: list[SceneObject]) -> list[RelationEvidence]:
        """Any-pair matching like `spatial.between_sets`: per subject, the matching pair with the smallest d_perp."""
        params = {} if step.tolerance is None else {"tolerance": step.tolerance}
        edges: list[RelationEvidence] = []
        for subject in subjects:
            best: tuple[float, str, str, RelationEvidence] | None = None
            for first in references:
                for second in references_b:
                    if first.object_id == second.object_id:
                        continue
                    evidence = self.graph.relate("between", subject, first, second, **params)
                    if not evidence.matched:
                        continue
                    key = (evidence.measurements.get("perpendicular_distance", math.inf), first.object_id, second.object_id)
                    if best is None or key < best[:3]:
                        best = (*key, evidence)
            if best is not None:
                edges.append(best[3])
        return edges

    def _around(self, step: QueryStep, subjects: list[SceneObject], references: list[SceneObject]) -> list[RelationEvidence]:
        radius = step.radius if step.radius is not None else spatial.AROUND_DEFAULT_RADIUS
        edges: list[RelationEvidence] = []
        for reference in references:
            detail = spatial.around_evidence(subjects, reference, radius)
            if detail["classification"] != "around":
                continue
            for entry in detail["candidates"]:
                edges.append(
                    RelationEvidence(
                        subject_id=entry["object_id"],
                        predicate="around",
                        reference_id=reference.object_id,
                        matched=True,
                        distance=entry["distance"],
                        distance_metric="bbox_surface",
                        threshold=radius,
                        geometry_method="angular_xz",
                        measurements={
                            "angle_deg": entry["angle_deg"],
                            "angular_coverage_deg": detail["angular_coverage"],
                            "largest_gap_deg": detail["largest_gap_deg"],
                        },
                    )
                )
        return edges

    def _seated_at(self, subjects: list[SceneObject], references: list[SceneObject]) -> list[RelationEvidence]:
        """Confirmed seat -> table pairs from the scene-wide `analyse_seating` assignment (computed once)."""
        if self._seating is None:
            self._seating = []
            self.seating_groups = spatial.analyse_seating(self.objects, self._seating)
        subject_ids = {item.object_id for item in subjects}
        reference_ids = {item.object_id for item in references}
        edges: list[RelationEvidence] = []
        tied: dict[str, set[str]] = {}
        for evidence in self._seating:
            if evidence.subject_id not in subject_ids or evidence.reference_id not in reference_ids:
                continue
            if evidence.matched:
                edges.append(evidence)
            else:
                tied.setdefault(evidence.subject_id, set()).add(evidence.reference_id)  # type: ignore[arg-type]
        for seat_id in sorted(tied):
            entry = {"seat_id": seat_id, "table_ids": sorted(tied[seat_id])}
            if entry not in self.ambiguities:
                self.ambiguities.append(entry)
        return edges

    def aggregate(self, step: QueryStep, source: _Value) -> _Value:
        agg = step.agg
        if agg == "list":
            if source.kind == "ObjectSet":
                return _Value("ObjectSet", objects=source.objects[: step.limit])
            if source.kind == "RelationSet":
                return _Value(
                    "RelationSet", edges=source.edges[: step.limit], predicate=source.predicate, references=source.references
                )
            return source
        if agg == "winners":
            winners = [self.by_id[reference_id] for reference_id, _ in source.ranking[: step.limit] if reference_id in self.by_id]
            return _Value("ObjectSet", objects=sorted(winners, key=lambda item: item.object_id))
        if agg == "count":
            size = len(source.objects) if source.kind == "ObjectSet" else len(source.edges)
            return _Value("Scalar", edges=source.edges, scalar=size, predicate=source.predicate, aggregate="count")
        counts = Counter(edge.reference_id for edge in source.edges if edge.reference_id is not None)
        # Every reference object keeps a count, so one with nothing related to it shows up as 0 and never wins.
        reference_counts = {reference_id: counts.get(reference_id, 0) for reference_id in source.references}
        reference_counts.update(counts)
        ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        if agg == "max_by_count" and ranked:
            top = ranked[0][1]
            ranked = [pair for pair in ranked if pair[1] == top]
        return _Value(
            "Ranking",
            edges=source.edges,
            ranking=ranked[: step.limit],
            predicate=source.predicate,
            aggregate=agg,
            references=source.references,
            reference_counts=dict(sorted(reference_counts.items())),
        )


def _merge_distance(edge: RelationEvidence) -> tuple[float | None, str | None]:
    """Distance and metric are reported together or not at all."""
    if edge.distance is None or edge.distance_metric is None:
        return None, None
    return edge.distance, edge.distance_metric


def _to_results(value: _Value, by_id: Mapping[str, SceneObject], limit: int) -> list[QueryResult]:
    rows: list[QueryResult] = []
    if value.kind == "ObjectSet":
        for item in value.objects[:limit]:
            rows.append(QueryResult(object_id=item.object_id, label=item.label, room_id=item.room_id))
    elif value.kind == "RelationSet":
        best: dict[str, RelationEvidence] = {}
        for edge in value.edges:
            current = best.get(edge.subject_id)
            key = (edge.distance if edge.distance is not None else math.inf, edge.reference_id or "")
            if current is None or key < (current.distance if current.distance is not None else math.inf, current.reference_id or ""):
                best[edge.subject_id] = edge
        for subject_id, edge in sorted(
            best.items(), key=lambda pair: (pair[1].distance if pair[1].distance is not None else math.inf, pair[0])
        )[:limit]:
            distance, metric = _merge_distance(edge)
            item = by_id[subject_id]
            rows.append(
                QueryResult(
                    object_id=subject_id,
                    label=item.label,
                    distance=distance,
                    distance_metric=metric,  # type: ignore[arg-type]
                    reference_id=edge.reference_id if distance is not None else None,
                    room_id=item.room_id,
                )
            )
    elif value.kind == "Ranking":
        for reference_id, _ in value.ranking[:limit]:
            item = by_id[reference_id]
            rows.append(QueryResult(object_id=reference_id, label=item.label, room_id=item.room_id))
    return rows


def _describe(value: _Value) -> str:
    if value.kind == "Scalar":
        return f"Count: {value.scalar}."
    if value.kind == "Ranking":
        if not value.ranking:
            return "No ranking."
        head = ", ".join(f"{reference_id} ({count})" for reference_id, count in value.ranking[:5])
        label = "Top by count" if value.aggregate == "max_by_count" else "Counts by reference"
        return f"{label}: {head}."
    noun = "relation(s)" if value.kind == "RelationSet" else "object(s)"
    return f"Found {value.count()} {noun}."


_PREDICATE_PHRASES = {
    "seated_at": "",  # "has the most chairs", the seating is implied
    "on_surface": "on it",
    "on_top_of": "on top of it",
    "near": "near it",
    "nearest": "nearest to it",
    "inside": "inside it",
    "touching": "touching it",
    "overlap": "overlapping it",
    "above": "above it",
    "below": "below it",
    "around": "around it",
    "between": "between them",
    "directional": "beside it",
}
_FOLLOW_UP_PHRASES = {**_PREDICATE_PHRASES, "seated_at": "seated at it", "on_surface": "resting on it"}
_INTERMEDIATE_ID_CAP = 50


def _plural(noun: str) -> str:
    return noun if noun.endswith("s") else f"{noun}s"


def _summarise_value(value: _Value) -> dict[str, object]:
    """What a step produced, in ids: lets a later step's input be traced to the earlier step's output."""
    if value.kind == "Scalar":
        return {"type": value.kind, "value": value.scalar}
    if value.kind == "ObjectSet":
        ids = [item.object_id for item in value.objects]
        summary: dict[str, object] = {"type": value.kind, "count": len(ids)}
    elif value.kind == "RelationSet":
        ids = sorted({edge.subject_id for edge in value.edges})
        summary = {
            "type": value.kind,
            "count": len(value.edges),
            "reference_ids": sorted({edge.reference_id for edge in value.edges if edge.reference_id}),
        }
    else:  # Ranking
        ids = [reference_id for reference_id, _ in value.ranking]
        summary = {"type": value.kind, "count": len(ids), "counts": dict(value.ranking)}
    summary["object_ids"] = ids[:_INTERMEDIATE_ID_CAP]
    summary["truncated"] = len(ids) > _INTERMEDIATE_ID_CAP
    return summary


def _failure_answer(steps: Sequence[QueryStep], stopped: QueryStep, position: int, story: _Story | None) -> str:
    """Name the step that produced nothing, and what completed before it. Never reads as a success."""
    parts = [part for part in (stopped.predicate, stopped.agg) if part]
    detail = f"step {position} of {len(steps)} ('{stopped.id}': {stopped.op}{' ' + ' '.join(parts) if parts else ''})"
    later = len(steps) - position
    if later:
        tail = f"The query is incomplete: {detail} produced no results, so the {later} later step(s) did not run."
    elif story is not None:
        tail = f"The query is incomplete: {detail} produced no results."
    else:
        tail = f"{detail[0].upper()}{detail[1:]} produced no results."
    return f"{story.headline()} {tail}" if story is not None else f"No results. {tail}"


@dataclass
class _Story:
    """The completed "rank, pick the winner(s), optionally follow up on them" shape of a composed plan.

    Everything it states is read from the executed step values, so the narrative cannot claim more than ran."""

    steps: list[QueryStep]
    values: dict[str, _Value]
    executor: _Executor
    win_step: QueryStep
    ranking_step: QueryStep
    relate_step: QueryStep

    @classmethod
    def build(cls, steps: Sequence[QueryStep], values: dict[str, _Value], executor: _Executor) -> _Story | None:
        by_step = {step.id: step for step in steps}
        win = next((s for s in reversed(steps) if s.op == "aggregate" and s.agg == "winners" and s.id in values), None)
        if win is None or win.input is None or win.input not in values or not values[win.id].objects:
            return None
        ranking_step = by_step[win.input]
        current = ranking_step
        while current.op in ("filter", "aggregate") and current.input is not None:
            current = by_step[current.input]
        if current.op != "relate":
            return None
        return cls(list(steps), values, executor, win, ranking_step, current)

    # -- facts ----------------------------------------------------------------------------------------------

    def _by_step(self) -> dict[str, QueryStep]:
        return {step.id: step for step in self.steps}

    def winners(self) -> list[SceneObject]:
        return self.values[self.win_step.id].objects

    def winner_edges(self) -> list[RelationEvidence]:
        ids = {item.object_id for item in self.winners()}
        return [edge for edge in self.values[self.ranking_step.id].edges if edge.reference_id in ids]

    def follow_up(self) -> QueryStep | None:
        """The last relate step that uses the winners as its reference and actually ran."""
        return next(
            (s for s in reversed(self.steps) if s.op == "relate" and s.reference == self.win_step.id and s.id in self.values),
            None,
        )

    def _noun(self, step_id: str | None) -> str:
        by_step = self._by_step()
        current = by_step.get(step_id) if step_id else None
        while current is not None and current.op != "select" and current.input is not None:
            current = by_step.get(current.input)
        if current is None or current.label is None or current.label == ALL_OBJECTS_LABEL:
            return "objects"
        return _plural(current.label.strip().lower())

    def associated(self) -> dict[str, list[str]]:
        """Objects tied to each winner by the follow-up step, or by the ranking relation when there is none."""
        follow = self.follow_up()
        edges = self.values[follow.id].edges if follow is not None else self.winner_edges()
        grouped: dict[str, set[str]] = {}
        for edge in edges:
            if edge.reference_id is not None:
                grouped.setdefault(edge.reference_id, set()).add(edge.subject_id)
        return {reference_id: sorted(ids) for reference_id, ids in sorted(grouped.items())}

    # -- output ---------------------------------------------------------------------------------------------

    def headline(self) -> str:
        winners = self.winners()
        ranking = self.values[self.ranking_step.id]
        count = dict(ranking.ranking).get(winners[0].object_id, 0)
        noun = self._noun(self.relate_step.input)
        phrase = _PREDICATE_PHRASES.get(self.relate_step.predicate or "", self.relate_step.predicate or "")
        tail = f" {phrase}" if phrase else ""
        label = winners[0].label
        if len(winners) == 1:
            text = f"{label.capitalize()} #{winners[0].object_id} has the most {noun}{tail}, with {count}."
            group = next((g for g in self.executor.seating_groups if g.table_id == winners[0].object_id), None)
            if self.relate_step.predicate == "seated_at" and group is not None:
                text += f" Its seating pattern is {str(group.pattern).replace('_', ' ')}."
            return text
        ids = ", ".join(f"#{item.object_id}" for item in winners)
        return f"{len(winners)} {_plural(label)} tie for the most {noun}{tail}, with {count} each: {ids}."

    def answer(self) -> str:
        text = self.headline()
        follow = self.follow_up()
        if follow is None:
            return text + self._split_note(self.winner_edges())
        found = {edge.subject_id for edge in self.values[follow.id].edges}
        noun = self._noun(follow.input)
        if noun == "objects" and len(found) == 1:
            noun = "object"
        phrase = _FOLLOW_UP_PHRASES.get(follow.predicate or "", follow.predicate or "")
        if len(self.winners()) > 1:
            phrase = phrase.replace(" it", " them")
        text = f"{text} I also found {len(found)} {noun} {phrase}.".replace("  ", " ")
        return text + self._split_note(self.values[follow.id].edges)

    @staticmethod
    def _split_note(edges: list[RelationEvidence]) -> str:
        if not edges or any("stack_level" not in edge.measurements for edge in edges):
            return ""
        direct, stacked = spatial.stack_split(edges)
        return f" Directly on the surface: {direct}; stacked on or inside another object: {stacked}." if stacked else ""

    def evidence(self) -> dict[str, object]:
        ranking = self.values[self.ranking_step.id]
        winner_ids = {item.object_id for item in self.winners()}
        data: dict[str, object] = {
            "ranking": [{"reference_id": reference_id, "count": count} for reference_id, count in ranking.ranking],
            "reference_counts": ranking.reference_counts,
            "winner_ids": [item.object_id for item in self.winners()],
            "associated_objects": self.associated(),
        }
        members: dict[str, set[str]] = {}
        for edge in ranking.edges:
            if edge.reference_id is not None:
                members.setdefault(edge.reference_id, set()).add(edge.subject_id)
        data["ranking_members"] = {reference_id: sorted(ids) for reference_id, ids in sorted(members.items())}
        groups = [group.model_dump() for group in self.executor.seating_groups if group.table_id in winner_ids]
        if groups:
            data["seating"] = groups
        return data

    def results(self, final_step: QueryStep) -> list[QueryResult]:
        """The winner(s) first, then the objects associated with them. Falls back to the plain last-step rows."""
        if final_step.id == self.win_step.id:
            edges = self.winner_edges()
        elif final_step.op == "relate" and final_step.reference == self.win_step.id:
            edges = self.values[final_step.id].edges
        else:
            return _to_results(self.values[final_step.id], self.executor.by_id, final_step.limit)
        winners = self.winners()
        rows = [QueryResult(object_id=item.object_id, label=item.label, room_id=item.room_id) for item in winners]
        seen = {item.object_id for item in winners}
        owner: dict[str, str] = {}
        for edge in edges:
            if edge.subject_id not in seen and edge.reference_id is not None:
                owner.setdefault(edge.subject_id, edge.reference_id)
        for subject_id, reference_id in sorted(owner.items(), key=lambda pair: (pair[1], pair[0]))[: final_step.limit]:
            item = self.executor.by_id[subject_id]
            rows.append(
                QueryResult(object_id=subject_id, label=item.label, room_id=item.room_id, reference_id=reference_id)
            )
        return rows


def execute_steps(
    steps: Sequence[QueryStep],
    objects: Sequence[SceneObject],
    graph: SceneGraph | None = None,
    *,
    by_id: Mapping[str, SceneObject] | None = None,
    vocabulary: Iterable[str] | None = None,
) -> ComposedOutcome:
    """Validate then run `steps` in order over in-memory sets. Raises PlannerError before evaluating anything if invalid.

    `graph` caches pairwise predicate edges; None computes everything directly. Execution stops at the first
    step whose output is empty and returns status="not_found". The last step's output becomes `results`.
    """
    executor = _Executor(objects, graph)
    catalog = by_id if by_id is not None else executor.by_id
    labels = vocabulary if vocabulary is not None else {item.label for item in executor.objects}
    validate_steps(steps, catalog, labels)

    values: dict[str, _Value] = {}
    log: list[dict[str, object]] = []
    stopped: QueryStep | None = None
    for step in steps:
        if step.op == "select":
            value = executor.select(step)
        elif step.op == "filter":
            assert step.input is not None
            value = executor.filter(step, values[step.input])
        elif step.op == "relate":
            assert step.input is not None and step.reference is not None
            value = executor.relate(
                step,
                values[step.input].objects,
                values[step.reference].objects,
                values[step.reference_b].objects if step.reference_b is not None else [],
            )
        else:
            assert step.input is not None
            value = executor.aggregate(step, values[step.input])
        values[step.id] = value
        log.append({"id": step.id, "op": step.op, "type": value.kind, "count": value.count()})
        if value.count() == 0:
            stopped = step
            break

    final = values[steps[-1].id] if stopped is None else values[stopped.id]
    story = _Story.build(steps, values, executor)
    winners_edges = story.winner_edges() if story is not None else []
    relations = [] if stopped is not None else [*winners_edges, *final.edges]
    fallbacks = sorted({edge.fallback for edge in relations if edge.fallback})
    evidence: dict[str, object] = {
        "coordinate_space": "viewer_world",
        "relations": relations,
        "fallbacks": fallbacks,
        "ambiguities": executor.ambiguities,
        "steps": log,
        "output_type": final.kind,
        # Typed result of every step that ran, so a later step's input can be traced back to an earlier one.
        "intermediate": {step_id: _summarise_value(value) for step_id, value in values.items()},
    }
    if story is not None:
        evidence.update(story.evidence())
    elif stopped is None and final.kind == "Ranking":
        evidence["ranking"] = [{"reference_id": reference_id, "count": count} for reference_id, count in final.ranking]
    if stopped is not None:
        evidence["stopped_at"] = stopped.id
        position = next(index for index, step in enumerate(steps, 1) if step.id == stopped.id)
        evidence["stopped_position"] = {"step": position, "of": len(steps)}
        return ComposedOutcome("not_found", _failure_answer(steps, stopped, position, story), [], evidence)
    if final.kind == "Scalar":
        evidence["aggregate"] = {"agg": final.aggregate, "value": final.scalar}
    elif final.kind == "Ranking" and story is None:
        evidence["ranking"] = [{"reference_id": reference_id, "count": count} for reference_id, count in final.ranking]
    if story is not None:
        results = story.results(steps[-1])
        return ComposedOutcome("success", story.answer(), results, evidence)
    results = _to_results(final, executor.by_id, steps[-1].limit)
    return ComposedOutcome("success", _describe(final), results, evidence)


def run_composed_plan(
    steps: Sequence[QueryStep | Mapping[str, Any]],
    objects: Sequence[SceneObject],
    graph: SceneGraph | None = None,
    *,
    by_id: Mapping[str, SceneObject] | None = None,
    vocabulary: Iterable[str] | None = None,
) -> QueryResponse:
    """Parse, validate and execute a composed plan; any PlannerError becomes a `status="invalid"` response."""
    try:
        outcome = execute_steps(parse_steps(steps), objects, graph, by_id=by_id, vocabulary=vocabulary)
    except PlannerError as error:
        return invalid_response(error)
    return outcome.to_response()
