"""Viewer directives and receipts for a query response, derived only from what the geometry engine returned.

Nothing here measures or infers anything: groups are built from result ids, relation evidence, seating groups and
ambiguities already in the response; edges are copied from measured `RelationEvidence`; the evidence block restates
the executed plan and the recorded geometry method per relation. The frontend draws these and never recomputes them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .models import (
    ClearAction,
    EvidenceStep,
    FocusAction,
    HighlightGroup,
    Measurement,
    QueryResponse,
    QueryStep,
    SceneObject,
    SpatialEdge,
    SpatialEvidence,
)

# Shared palette (see the demo-experience steering): violet = selected / primary reference, cyan = query matches,
# amber = ambiguity, emerald = objects resting on a surface.
GROUP_STYLES: dict[str, tuple[str, str]] = {
    "reference": ("Reference", "#a78bfa"),
    "surface": ("On the surface", "#34d399"),
    "associated": ("Associated", "#22d3ee"),
    "matches": ("Matches", "#22d3ee"),
    "ambiguous": ("Ambiguous", "#fbbf24"),
}
_GROUP_ORDER = ("reference", "surface", "associated", "matches", "ambiguous")
_SURFACE_PREDICATES = {"on_surface", "on_top_of"}
_ASSOCIATED_PREDICATES = {"seated_at", "around"}
# The badge shows metres only where the distance is the point of the relation; for "seated_at", "on_surface" and the
# like the measured gap is contact-level noise, so the badge names the relation (the value stays in `distance_m`).
_DISTANCE_BADGE_PREDICATES = {"near", "nearest", "distance"}

# Viewer actions include the requested focus target. The frontend performs
# the camera transition only when it receives a valid FOCUS action.
AUTO_FOCUS = True

MAX_EDGES = 60
MAX_MEASUREMENTS = 40


def attach_viewer_payload(response: QueryResponse, by_id: Mapping[str, SceneObject]) -> QueryResponse:
    """Fill `highlight_groups`, `spatial_edges`, `focus_ids`, `clear_previous` and `spatial_evidence` in place."""
    known = set(by_id)
    evidence = response.evidence or {}
    relations = [item for item in (evidence.get("relations") or []) if isinstance(item, dict)]

    if not AUTO_FOCUS:
        response.actions = [action for action in response.actions if not isinstance(action, FocusAction)]
    response.spatial_evidence = _build_evidence(response, relations)
    response.focus_ids = [
        action.object_id for action in response.actions if isinstance(action, FocusAction) and action.object_id in known
    ]
    response.clear_previous = True
    if any(isinstance(action, ClearAction) for action in response.actions) or response.status == "invalid":
        return response

    response.highlight_groups = _build_groups(response, relations, known)
    response.spatial_edges = _build_edges(relations, known)
    return response


# -- groups ---------------------------------------------------------------------------------------------------


def _ids(values: Any) -> list[str]:
    return [value for value in values if isinstance(value, str)] if isinstance(values, (list, tuple)) else []


def _build_groups(response: QueryResponse, relations: list[dict], known: set[str]) -> list[HighlightGroup]:
    evidence = response.evidence or {}
    plan = response.plan
    buckets: dict[str, list[str]] = {name: [] for name in _GROUP_ORDER}

    # Reference objects: composed winners, seating tables, and the references the relations were measured from.
    buckets["reference"] += _ids(evidence.get("winner_ids"))
    for entry in evidence.get("seating") or []:
        if isinstance(entry, dict) and isinstance(entry.get("table_id"), str):
            buckets["reference"].append(entry["table_id"])
    buckets["reference"] += _ids(evidence.get("reference_ids")) + _ids(evidence.get("reference_b_ids"))
    if isinstance(evidence.get("reference_id"), str):
        buckets["reference"].append(evidence["reference_id"])
    if plan is not None and plan.reference_id:
        buckets["reference"].append(plan.reference_id)

    for relation in relations:
        reference = relation.get("reference_id")
        if isinstance(reference, str):
            buckets["reference"].append(reference)
        second = relation.get("reference_b_id")
        if isinstance(second, str):
            buckets["reference"].append(second)
        subject = relation.get("subject_id")
        if not isinstance(subject, str) or not relation.get("matched", True):
            continue
        predicate = relation.get("predicate")
        if predicate in _SURFACE_PREDICATES:
            buckets["surface"].append(subject)
        elif predicate in _ASSOCIATED_PREDICATES:
            buckets["associated"].append(subject)

    for entry in evidence.get("seating") or []:
        if isinstance(entry, dict):
            buckets["associated"] += _ids(entry.get("chair_ids")) + _ids(entry.get("sofa_ids"))

    buckets["matches"] += [result.object_id for result in response.results]

    ambiguities = evidence.get("ambiguities")
    if isinstance(ambiguities, dict):
        buckets["ambiguous"] += [key for key in ambiguities if isinstance(key, str)]
    clarification = response.clarification
    if isinstance(clarification, dict):
        for option in clarification.get("options") or []:
            if isinstance(option, dict) and isinstance(option.get("object_id"), str):
                buckets["ambiguous"].append(option["object_id"])

    groups: list[HighlightGroup] = []
    claimed: set[str] = set()
    for name in _GROUP_ORDER:  # an object belongs to the first role that claims it
        ordered: list[str] = []
        for object_id in buckets[name]:
            if object_id in known and object_id not in claimed:
                claimed.add(object_id)
                ordered.append(object_id)
        if ordered:
            label, color = GROUP_STYLES[name]
            groups.append(HighlightGroup(group_id=name, label=label, color=color, object_ids=ordered))  # type: ignore[arg-type]
    return groups


# -- edges ----------------------------------------------------------------------------------------------------


def _distance(relation: dict) -> float | None:
    value = relation.get("distance")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _build_edges(relations: list[dict], known: set[str]) -> list[SpatialEdge]:
    """One edge per matched, measured relation (reference -> subject), closest first, capped for readability."""
    edges: dict[tuple[str, str, str], SpatialEdge] = {}
    for relation in relations:
        subject = relation.get("subject_id")
        predicate = relation.get("predicate")
        if not isinstance(subject, str) or not isinstance(predicate, str) or not relation.get("matched", True):
            continue
        distance = _distance(relation)
        for key in ("reference_id", "reference_b_id"):
            reference = relation.get(key)
            if not isinstance(reference, str) or reference == subject or reference not in known or subject not in known:
                continue
            edges.setdefault(
                (reference, subject, predicate),
                SpatialEdge(
                    source_id=reference,
                    target_id=subject,
                    predicate=predicate,
                    distance_m=None if distance is None else round(distance, 3),
                    label=f"{distance:.2f} m" if distance is not None and predicate in _DISTANCE_BADGE_PREDICATES else predicate,
                ),
            )
    ordered = sorted(
        edges.values(),
        key=lambda edge: (edge.distance_m is None, edge.distance_m or 0.0, edge.source_id, edge.target_id),
    )
    return ordered[:MAX_EDGES]


# -- evidence -------------------------------------------------------------------------------------------------


def _step_detail(step: QueryStep) -> str:
    if step.op == "select":
        return f"select {step.label if step.label is not None else 'by id'}"
    if step.op == "relate":
        return f"relate {step.predicate}" + (f" (direction {step.direction})" if step.direction else "")
    if step.op == "aggregate":
        return f"aggregate {step.agg}"
    condition = step.condition
    return f"filter {condition.field} {condition.op} {condition.value}" if condition else "filter"


def _build_evidence(response: QueryResponse, relations: list[dict]) -> SpatialEvidence:
    evidence = response.evidence or {}
    plan = response.plan
    logged = {entry.get("id"): entry for entry in evidence.get("steps") or [] if isinstance(entry, dict)}

    steps: list[EvidenceStep] = []
    if plan is not None and plan.steps:
        for step in plan.steps:
            executed = logged.get(step.id, {})
            steps.append(
                EvidenceStep(
                    id=step.id, op=step.op, detail=_step_detail(step),
                    type=executed.get("type"), count=executed.get("count"),  # None when the step never ran
                )
            )
    elif plan is not None:
        subject = plan.target_label or "objects"
        reference = plan.reference_label or plan.reference_id
        detail = f"{plan.intent}: {subject}" + (f" relative to {reference}" if reference else "")
        steps.append(EvidenceStep(id="plan", op=plan.intent, detail=detail, count=len(response.results)))

    measurements = [
        Measurement(
            subject_id=str(item.get("subject_id")),
            reference_id=item.get("reference_id"),
            predicate=str(item.get("predicate")),
            matched=bool(item.get("matched", True)),
            distance_m=_distance(item),
            distance_metric=item.get("distance_metric"),
            # The receipt groups polygon clipping under the supporting box's
            # measured geometry so the viewer contract stays compact. The raw
            # QueryResponse evidence retains `polygon_clip_xz` in measurements.
            geometry_method=(
                "obb_upright" if item.get("geometry_method") == "polygon_clip_xz" and not item.get("fallback")
                else "aabb" if item.get("geometry_method") == "polygon_clip_xz"
                else str(item.get("geometry_method") or "unknown")
            ),
            threshold=item.get("threshold"),
            tolerance=item.get("tolerance"),
            fallback=item.get("fallback"),
        )
        for item in relations[:MAX_MEASUREMENTS]
    ]
    ambiguities = evidence.get("ambiguities")
    return SpatialEvidence(
        intent=plan.intent if plan is not None else None,
        plan_steps=steps,
        measurements=measurements,
        measurements_total=len(relations),
        geometry_methods=sorted({
            (
                "obb_upright" if item.get("geometry_method") == "polygon_clip_xz" and not item.get("fallback")
                else "aabb" if item.get("geometry_method") == "polygon_clip_xz"
                else str(item.get("geometry_method"))
            )
            for item in relations
            if item.get("geometry_method")
        }),
        fallbacks=[str(item) for item in (evidence.get("fallbacks") or [])],
        ambiguities=ambiguities if isinstance(ambiguities, dict) else {},
        stopped_at=evidence.get("stopped_at") if isinstance(evidence.get("stopped_at"), str) else None,
    )