from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .models import (
    ComparisonSpec,
    FocusAction,
    HighlightAction,
    QueryAction,
    QueryPlan,
    QueryRequest,
    QueryResponse,
    QueryResult,
    RelationEvidence,
    SceneObject,
    SceneAssetsResponse,
    SceneListItem,
    SceneListResponse,
    SceneSummaryResponse,
    SeatingResult,
)
from .config import CONFIGURED_SCENE_ID, PROJECT_ROOT, SETTINGS
from .config import SCENE_ID as CONFIG_SCENE_ID
from .labels import canonical_key
from .query import parse_question, set_vocabulary, surface_followup_plan
from .llm import answer_with_llm, grounding_summary, parse_with_llm
from .planner import run_composed_plan
from .storage import (
    AssetsIncomplete,
    InvalidSceneId,
    SceneNotFound,
    StorageError,
    build_storage,
    summarise_labels,
    validate_scene_id,
)
from .viewer_payload import attach_viewer_payload
from .scene_graph import GRAPH_REGISTRY, SceneGraph, catalog_hash_from_files, scene_mismatch_response
from .spatial import (
    AROUND_DEFAULT_RADIUS,
    BETWEEN_LATERAL_TOLERANCE,
    BETWEEN_MAX_PAIRS,
    NEAR_DEFAULT_RADIUS,
    VERTICAL_RELATION_TOLERANCE,
    aabb_surface_distance,
    above_below_evidence,
    analyse_seating,
    around,
    around_evidence,
    between_sets_evidence,
    carried_evidence,
    stack_split,
    bbox_surface_distance,
    center_distance,
    compare_evidence,
    directional_evidence,
    inside_evidence,
    load_catalog,
    obb_surface_distance,
    on_surface_evidence,
    on_top_of_evidence,
    overlaps,
    penetration_depth,
    resolve_catalog,
    surface_distance_with_method,
    surface_stack_details,
    touching_evidence,
)

SETTINGS.validate()  # a misconfigured production service stops here, with every problem listed at once
ROOT = PROJECT_ROOT
STORAGE = build_storage(SETTINGS)  # creating the B2 client makes no network call

# The module globals below hold the ACTIVE scene. `SCENE_ID` is the scene folder name the frontend sends as
# context.scene_id; `activate_scene` swaps them when a query names another scene.
CATALOG_LOCATION = None
SCENE_ID = ""
OBJECTS: list[SceneObject] = []
ROOMS: list = []
WARNINGS: list[str] = []
BY_ID: dict[str, SceneObject] = {}
# Identifies the catalog files the objects were loaded from; one SceneGraph is kept per (SCENE_ID, CATALOG_HASH).
CATALOG_HASH = ""

if STORAGE.kind == "local":
    # Development: load the configured (or only) scene up front, as before. With no local files the service still
    # starts and loads scenes on demand.
    try:
        # Scene-aware lookup: <root>/public/assets/<scene id>/ first, then the flat layout, else auto-detection.
        CATALOG_LOCATION = resolve_catalog(ROOT, CONFIGURED_SCENE_ID, flat_scene_id=CONFIG_SCENE_ID)
        SCENE_ID = CATALOG_LOCATION.scene_id
        OBJECTS, ROOMS, WARNINGS = load_catalog(CATALOG_LOCATION)
        BY_ID = {item.object_id: item for item in OBJECTS}
        # The regex fallback parser recognises every label in the loaded catalog, not just a hardcoded few.
        set_vocabulary(item.label for item in OBJECTS)
        CATALOG_HASH = catalog_hash_from_files(CATALOG_LOCATION.labels_path, CATALOG_LOCATION.structure_path)
    except (OSError, ValueError) as _startup_error:
        logging.getLogger("app.main").warning("No local scene loaded at startup: %s", _startup_error)
# Production (B2): nothing is read at startup. Render has no persistent scene files and a health check must not
# download anything, so a scene's JSON is fetched from B2 on the first query that names it.

logger = logging.getLogger("app.main")

# --- Serving more than one scene --------------------------------------------------------------------------------
# The module globals above hold the active scene. A query whose `context.scene_id` names another scene folder under
# <root>/public/assets switches them (catalogues are cached), so the frontend's scene picker works without a restart.
# Switching and answering happen under one lock because every route reads those globals.
_scene_lock = threading.RLock()
_SCENE_CACHE_SIZE = 4
_scene_cache: OrderedDict[str, tuple] = OrderedDict()


_activation_error: str | None = None


def _catalog_root(scene_id: str) -> Path:
    """The directory holding `public/assets/<scene_id>/labels.json` and `structure.json`. For B2 this downloads
    them into the cache first (a no-op when the cache is current)."""
    if STORAGE.kind == "local":
        return ROOT
    return STORAGE.catalog_root(scene_id)


def activate_scene(scene_id: str) -> bool:
    """Make `scene_id` the served scene. False (nothing changes) when it has no scene folder with a catalogue,
    or when storage could not be reached; `_activation_error` then says why."""
    global CATALOG_LOCATION, SCENE_ID, OBJECTS, ROOMS, WARNINGS, BY_ID, CATALOG_HASH, _activation_error
    with _scene_lock:
        _activation_error = None
        if scene_id == SCENE_ID:
            return True
        try:
            location = resolve_catalog(_catalog_root(scene_id), scene_id, flat_scene_id=scene_id)
        except StorageError as exc:
            _activation_error = str(exc)
            return False
        except (OSError, ValueError, LookupError):
            return False
        if location.layout != "scene":  # the flat layout holds one scene; it must not answer to arbitrary ids
            return False
        cached = _scene_cache.pop(scene_id, None)
        if cached is None:
            loaded = load_catalog(location)
            digest = catalog_hash_from_files(location.labels_path, location.structure_path)
            cached = (location, *loaded, digest)
        _scene_cache[scene_id] = cached
        while len(_scene_cache) > _SCENE_CACHE_SIZE:
            _scene_cache.popitem(last=False)
        CATALOG_LOCATION, OBJECTS, ROOMS, WARNINGS, CATALOG_HASH = (
            cached[0], cached[1], cached[2], cached[3], cached[4],
        )
        SCENE_ID = location.scene_id
        BY_ID = {item.object_id: item for item in OBJECTS}
        set_vocabulary(item.label for item in OBJECTS)
        logger.info("serving scene %s (%d objects)", SCENE_ID, len(OBJECTS))
        return True
app = FastAPI(title="Spatial RAG API", version="0.1.0")

# Explicit origins only (validated in config.py: no "*", no paths). No cookies or credentials are used, so
# `allow_credentials` stays off. CORS_ORIGIN_REGEX optionally covers Vercel preview URLs.
CORS_ORIGINS = list(SETTINGS.cors_origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=SETTINGS.cors_origin_regex,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
    max_age=600,
)


@app.get("/health")
def health() -> dict[str, object]:
    """Liveness for Render. It reads no scene files, calls no LLM and makes no storage request."""
    return {"status": "ok", "storage": STORAGE.kind, "scene_loaded": bool(SCENE_ID)}


def _label_for(scene_id: str) -> str:
    head = scene_id.split("_")[0]
    return f"Scene {head}" if head.isdigit() else scene_id


def _storage_http_error(exc: Exception) -> HTTPException:
    """Map storage failures to HTTP errors. Detail text is safe to show to users; internals are only logged."""
    if isinstance(exc, InvalidSceneId):
        return HTTPException(status_code=400, detail="Invalid scene id")
    if isinstance(exc, SceneNotFound):
        return HTTPException(status_code=404, detail=f"Unknown scene: {exc}")
    if isinstance(exc, AssetsIncomplete):
        return HTTPException(status_code=409, detail={"message": str(exc), "missing": exc.missing})
    return HTTPException(status_code=503, detail="Scene storage is unavailable. Try again in a moment.")


@app.get("/api/scenes", response_model=SceneListResponse)
def list_scenes(response: Response) -> SceneListResponse:
    """Every scene in storage with its file sizes and a preview image URL. One listing request, no file downloads."""
    response.headers["Cache-Control"] = "no-store"  # preview URLs expire
    try:
        scenes = STORAGE.list_scenes()
        previews = STORAGE.preview_urls() if STORAGE.kind == "b2" else {
            sid: f"/assets/{sid}/occupancy.png" for sid, files in scenes.items() if "occupancy_png" in files
        }
    except StorageError as exc:
        raise _storage_http_error(exc) from exc
    items = [
        SceneListItem(
            id=scene_id,
            label=_label_for(scene_id),
            ready=all(key in files for key in ("ply", "labels", "structure")),
            files=files,
            ply_size_bytes=files.get("ply"),
            preview_url=previews.get(scene_id),
        )
        for scene_id, files in scenes.items()
    ]
    ready_ids = [item.id for item in items if item.ready]
    demo = SETTINGS.demo_scene_id if SETTINGS.demo_scene_id in ready_ids else (ready_ids[0] if ready_ids else None)
    return SceneListResponse(
        storage=STORAGE.kind,  # type: ignore[arg-type]
        demo_scene_id=demo,
        scenes=items,
        preview_expires_in=getattr(STORAGE, "expiry_seconds", None),
    )


@app.get("/api/scenes/{scene_id}/assets", response_model=SceneAssetsResponse)
def scene_assets(scene_id: str, response: Response) -> SceneAssetsResponse:
    """Expiring download URLs for one scene, only for files that exist. The browser then fetches the splat from
    storage directly; it never goes through this service."""
    response.headers["Cache-Control"] = "no-store"
    try:
        bundle = STORAGE.asset_bundle(scene_id)
    except (InvalidSceneId, SceneNotFound, AssetsIncomplete, StorageError) as exc:
        raise _storage_http_error(exc) from exc
    return SceneAssetsResponse(
        scene_id=bundle.scene_id, local=bundle.local, urls=bundle.urls, sizes=bundle.sizes,
        expires_at=bundle.expires_at, expires_in=bundle.expires_in,
    )


_summary_cache: dict[tuple[str, int], SceneSummaryResponse] = {}


@app.get("/api/scenes/{scene_id}/summary", response_model=SceneSummaryResponse)
def scene_summary(scene_id: str) -> SceneSummaryResponse:
    """Object count and most common labels, read from the scene's labels.json (cached on the server)."""
    try:
        validate_scene_id(scene_id)
        root = STORAGE.catalog_root(scene_id)
        labels = root / "public" / "assets" / scene_id / "labels.json"
        key = (scene_id, labels.stat().st_mtime_ns)
        cached = _summary_cache.get(key)
        if cached is None:
            cached = SceneSummaryResponse(scene_id=scene_id, **summarise_labels(labels))
            if len(_summary_cache) > 64:
                _summary_cache.clear()
            _summary_cache[key] = cached
        return cached
    except (InvalidSceneId, SceneNotFound, AssetsIncomplete, StorageError) as exc:
        raise _storage_http_error(exc) from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Scene metadata could not be read") from exc


def result(
    item,
    distance: float | None = None,
    reference_id: str | None = None,
    distance_metric: str | None = None,
) -> QueryResult:
    return QueryResult(
        object_id=item.object_id,
        label=item.label,
        distance=distance,
        room_id=item.room_id,
        distance_metric=distance_metric if distance is not None else None,
        reference_id=reference_id,
    )


def resolve(label: str | None, object_id: str | None = None):
    if object_id:
        return [BY_ID[object_id]] if object_id in BY_ID else []
    if not label:
        return []
    key = canonical_key(label)
    exact = [item for item in OBJECTS if canonical_key(item.label) == key]
    if exact or not key:
        return exact
    # No exact label: accept labels whose head noun is the requested word ("sofa" -> "multi person sofa").
    return [item for item in OBJECTS if canonical_key(item.label).endswith(f" {key}")]


def _scene_graph() -> SceneGraph:
    """The shared graph for (SCENE_ID, CATALOG_HASH), or a throw-away one when OBJECTS no longer match it."""
    graph = GRAPH_REGISTRY.get_or_create(SCENE_ID, CATALOG_HASH, OBJECTS)
    ids = {item.object_id for item in OBJECTS}
    if len(graph.nodes) == len(ids) and all(graph.nodes.get(item.object_id) is item for item in OBJECTS):
        return graph
    return SceneGraph(scene_id=SCENE_ID, catalog_hash=CATALOG_HASH, nodes={item.object_id: item for item in OBJECTS})


def _evidence(
    relations: list[RelationEvidence] | None = None,
    ambiguities: dict[str, object] | None = None,
    steps: list[dict[str, object]] | None = None,
    **extra: object,
) -> dict[str, object]:
    """Evidence skeleton shared by every response (design.md "Evidence"). `extra` keeps intent-specific keys."""
    relation_list = list(relations or [])
    fallbacks = sorted({part for item in relation_list if item.fallback for part in item.fallback.split("; ")})
    return {
        **extra,
        "coordinate_space": "viewer_world",
        "relations": [item.model_dump() for item in relation_list],
        "fallbacks": fallbacks,
        "ambiguities": ambiguities or {},
        "steps": steps or [],
    }


def _not_found(plan: QueryPlan, answer: str, **extra: object) -> QueryResponse:
    return QueryResponse(status="not_found", answer=answer, results=[], plan=plan, evidence=_evidence(**extra))


@app.get("/api/scene/objects", response_model=list[QueryResult])
def list_objects(
    label: str | None = None,
    room: str | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
):
    with _scene_lock:
        label_key = canonical_key(label) if label else None
        items = [
            item for item in OBJECTS
            if (not label_key or canonical_key(item.label) == label_key) and (not room or item.room_id == room)
        ]
        return [result(item) for item in items[:limit]]


@app.get("/api/scene/objects/{object_id}", response_model=dict)
def get_object(object_id: str):
    with _scene_lock:
        item = BY_ID.get(object_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Unknown object ID: {object_id}")
        return item.model_dump()


@app.get("/api/scene/objects/{object_id}/neighbors", response_model=list[QueryResult])
def neighbors(object_id: str, radius: float = Query(default=1.0, gt=0)):
    with _scene_lock:
        reference = BY_ID.get(object_id)
        if reference is None:
            raise HTTPException(status_code=404, detail=f"Unknown object ID: {object_id}")
        found = [
            result(item, bbox_surface_distance(reference, item))
            for item in OBJECTS
            if item.object_id != object_id and bbox_surface_distance(reference, item) <= radius
        ]
        return sorted(found, key=lambda item: item.distance or 0)


@app.get("/api/scene/rooms", response_model=list[dict])
def list_rooms():
    with _scene_lock:
        return [room.model_dump() for room in ROOMS]


@app.get("/api/scene/seating", response_model=list[SeatingResult])
def scene_seating():
    with _scene_lock:
        return analyse_seating(OBJECTS)


_HISTORY_LIMIT = 10  # prior conversation turns passed to the LLM
_ROUTED_INTENTS = {
    "search", "count", "nearest", "near", "directional", "overlap",
    "room_query", "wall_query", "opening_query", "seating", "on_surface",
    "inside", "touching", "above_below", "on_top_of", "between", "compare", "around", "composed",
}
# Intents that measure against one resolved reference object; a selected object fills `reference_id`.
_CONTEXT_REFERENCE_INTENTS = {
    "near", "nearest", "directional", "overlap", "on_surface",
    "inside", "touching", "above_below", "on_top_of", "around",
}
# Intents that cannot run without a reference object.
_REFERENCE_REQUIRED_INTENTS = {
    "near", "nearest", "directional", "overlap",
    "inside", "touching", "above_below", "on_top_of", "around",
}


@app.post("/api/query", response_model=QueryResponse)
def query(request: QueryRequest):
    with _scene_lock:
        requested = (request.context or {}).get("scene_id")
        if requested and requested != SCENE_ID:
            activated = activate_scene(requested)  # unknown scenes fall through to the mismatch response below
            if not activated and _activation_error:
                return QueryResponse(
                    status="invalid",
                    answer=f"Scene '{requested}' could not be loaded: {_activation_error}",
                    evidence=_evidence(requested_scene_id=requested),
                )
        elif not requested and not SCENE_ID and SETTINGS.configured_scene_id:
            activate_scene(SETTINGS.configured_scene_id)
        if not requested and not SCENE_ID:
            return QueryResponse(
                status="invalid",
                answer="No scene is selected. Open a scene first, then ask your question.",
                evidence=_evidence(),
            )
        mismatch = scene_mismatch_response(request.context, SCENE_ID)
        if mismatch is not None:
            mismatch.evidence = _evidence(**mismatch.evidence)
            return mismatch
        question = request.question or ""
        history = (request.history or [])[-_HISTORY_LIMIT:]
        response = _route_query(request, question, history)
        attach_viewer_payload(response, BY_ID)  # colour groups, laser-line edges and receipts, from the geometry
        return _with_llm_answer(response, question, request.context, history)


def _with_llm_answer(
    response: QueryResponse, question: str, context: dict[str, str | None], history: list[dict[str, str]]
) -> QueryResponse:
    """Replace the template answer with the LLM prose when it is a non-empty string; otherwise (None, empty,
    non-string or any exception) keep the template answer. Results, actions and evidence are never touched.

    A composed plan that did not finish keeps its template answer: that text names the step that failed, and
    free-form prose must not smooth it into a success."""
    if response.evidence.get("stopped_at") or (
        response.plan is not None and response.plan.intent == "composed" and response.status != "success"
    ):
        return response
    try:
        payload = response.model_dump()
        text = answer_with_llm(question, payload, context, history)
    except Exception:  # the template answer is always a valid fallback
        return response
    if isinstance(text, str) and text.strip():
        unsupported = _unsupported_numbers(text, payload, context)
        if unsupported:
            logger.warning(
                "LLM answer rejected: numbers %s are not in the query result; keeping the template answer. Rejected text: %.300s",
                unsupported, text,
            )
            return response
        response.answer = text.strip()
    return response


def _numbers_in(text: str) -> set[str]:
    return set(re.findall(r"(?<![\d.])\d+(?![\d.])", text))


def _list_lengths(value: object) -> set[str]:
    """The length of every list in the payload: the counts a reader can read off it (8 chairs, 9 highlighted)."""
    found: set[str] = set()
    if isinstance(value, dict):
        for item in value.values():
            found |= _list_lengths(item)
    elif isinstance(value, list):
        found.add(str(len(value)))
        for item in value:
            found |= _list_lengths(item)
    return found


def _unsupported_numbers(text: str, payload: dict[str, object], context: dict[str, str | None] | None) -> list[str]:
    """Whole numbers in the LLM answer that the query result does not contain, a cheap hallucination guard.

    A number is supported when it appears in the result or the facts given to the LLM, when it is the length of a
    list in the result (a count a reader can verify), or when it appears in the request context."""
    allowed = _numbers_in(json.dumps(payload, default=str))
    allowed |= _numbers_in(json.dumps(grounding_summary(payload), default=str))
    allowed |= _list_lengths(payload)
    allowed |= _numbers_in(json.dumps(context or {}, default=str))
    return sorted(_numbers_in(text) - allowed, key=int)

def _rule_plan(question: str) -> QueryPlan | None:
    """Questions with an unambiguous shape are planned by rule, so a weak or slow model cannot misread them and the
    planner round trip (up to LLM_PLAN_TIMEOUT_SECONDS) is skipped: the composed table questions, seating questions,
    a deictic surface follow-up such as "what is on that table", and "how many X are near the Y" when both labels exist
    in the loaded scene. The geometry still runs on the real catalogue; only the interpretation is by rule."""
    plan = parse_question(question)
    if plan.intent == "composed" or plan.intent == "seating":
        return plan  # seating questions: "seating arrangements", "most chairs", "chairs on all four sides"
    followup = surface_followup_plan(question)
    if followup is not None:
        return followup
    if (
        plan.intent == "near"
        and plan.radius is None
        and plan.target_label
        and plan.reference_label
        and re.match(r"\s*(how many|count)\b", question, re.IGNORECASE)
        and resolve(plan.target_label)
        and resolve(plan.reference_label)
    ):
        return plan  # "how many chairs are near the windows": both labels exist in this scene's catalogue
    return None

_PROXIMITY_WORDS = re.compile(r"\b(?:near\s?by|close\s?by|near(?:\s+to)?|close\s+to|next\s+to)\b")


def _promote_proximity(plan: QueryPlan, question: str) -> QueryPlan:
    """A proximity question must be measured. A plain `search` plan ("see if there is a painting nearby") returns
    objects with no distance, so when the wording asks for nearness the plan becomes `near`; the reference then comes
    from the question or the selection, and a missing reference is reported rather than silently dropped."""
    if plan.intent != "search" or plan.reference_id is not None:
        return plan
    if not _PROXIMITY_WORDS.search(question.lower()):
        return plan
    return plan.model_copy(update={"intent": "near"})


def _route_query(request: QueryRequest, question: str, history: list[dict[str, str]]) -> QueryResponse:
    plan = (
        request.plan
        or _rule_plan(question)
        or parse_with_llm(question, sorted({item.label for item in OBJECTS}), history)
        or parse_question(question)
    )
    plan = _promote_proximity(plan, question)
    plan = _resolve_context(plan, request.context, BY_ID, question)
    if plan.intent not in _ROUTED_INTENTS:
        return QueryResponse(status="invalid", answer="Unsupported query intent.", evidence=_evidence())
    if plan.intent == "count":
        matches = resolve(plan.target_label)
        label = plan.target_label or "objects"
        return QueryResponse(
            status="success",
            answer=f"Found {len(matches)} {label}.",
            results=[result(item) for item in matches],
            plan=plan,
            evidence=_evidence(count=len(matches), label=label),
        )
    if plan.intent == "seating":
        return _route_seating(plan)
    if plan.intent == "composed":
        return _route_composed(plan)
    if plan.intent == "between":
        return _route_between(plan)
    if plan.intent == "compare":
        return _route_compare(plan)
    return _route_reference(plan)


def _measure(first: SceneObject, second: SceneObject, metric: str) -> tuple[float, str, str | None]:
    """(distance, geometry_method, fallback) under `metric`. `obb_surface` raises ValueError without upright boxes."""
    if metric == "center":
        return center_distance(first, second), "center", None
    if metric == "aabb_surface":
        return aabb_surface_distance(first, second), "aabb", None
    if metric == "obb_surface":
        return obb_surface_distance(first, second), "obb_upright", None
    distance, method = surface_distance_with_method(first, second)
    return distance, method, None if method == "obb_upright" else "obb_unavailable→aabb"


def _distance_relation(
    predicate: str, item: SceneObject, reference: SceneObject, metric: str, threshold: float | None
) -> tuple[float, RelationEvidence]:
    distance, method, fallback = _measure(item, reference, metric)
    return distance, RelationEvidence(
        subject_id=item.object_id,
        predicate=predicate,
        reference_id=reference.object_id,
        matched=True,
        distance=distance,
        distance_metric=metric,  # type: ignore[arg-type]
        threshold=threshold,
        geometry_method=method,
        fallback=fallback,
    )


def _overlap_evidence(item: SceneObject, reference: SceneObject) -> tuple[bool, RelationEvidence]:
    matched = overlaps(item, reference)
    return matched, RelationEvidence(
        subject_id=item.object_id,
        predicate="overlap",
        reference_id=reference.object_id,
        matched=matched,
        geometry_method="aabb",
        measurements={"penetration": penetration_depth(item, reference)},
    )


def _on_surface_evidence(item: SceneObject, reference: SceneObject) -> tuple[bool, RelationEvidence]:
    return on_surface_evidence(item, reference)


def _evaluate_predicate(plan: QueryPlan, item: SceneObject, reference: SceneObject) -> tuple[bool, RelationEvidence]:
    """One candidate against the reference for the boolean-predicate intents."""
    intent = plan.intent
    if intent == "directional":
        return directional_evidence(item, reference, plan.direction or "behind", plan.direction_frame)
    if intent == "overlap":
        return _overlap_evidence(item, reference)
    if intent == "on_surface":
        return _on_surface_evidence(item, reference)
    if intent == "inside":
        tolerance = plan.tolerance if plan.tolerance is not None else VERTICAL_RELATION_TOLERANCE
        return inside_evidence(item, reference, tolerance)
    if intent == "touching":
        label, evidence = touching_evidence(item, reference)
        return label == "touching", evidence
    if intent == "above_below":
        label, evidence = above_below_evidence(item, reference)
        matched = label == plan.direction if plan.direction else label != "vertically_overlapping"
        return matched, evidence.model_copy(update={"matched": matched})
    assert intent == "on_top_of"
    return on_top_of_evidence(item, reference)


# Tried in order when a "near" question gives no distance and nothing is within NEAR_DEFAULT_RADIUS.
NEAR_WIDENED_RADII = (4.0, 8.0, 16.0, 32.0)

_PREDICATE_INTENTS = {"directional", "overlap", "inside", "touching", "above_below"}
_SURFACE_INTENTS = {"on_surface", "on_top_of"}


def _route_reference(plan: QueryPlan) -> QueryResponse:
    """search/near/nearest/directional/overlap/on_surface/inside/touching/above_below/on_top_of/around and the
    structural pass-through intents (room_query, wall_query, opening_query)."""
    references = resolve(plan.reference_label, plan.reference_id)
    if plan.intent == "on_surface" and not references:
        return _not_found(plan, "No reference object found for this query.")
    if plan.intent in _REFERENCE_REQUIRED_INTENTS and not references:
        return _not_found(plan, "No reference object matched.")
    if len(references) > 1 and not plan.reference_id and plan.intent != "near" and not plan.reference_group:
        return QueryResponse(
            status="ambiguous",
            answer=f"Multiple {plan.reference_label} objects matched.",
            clarification={
                "question": "Which instance should I use?",
                "options": [{"object_id": item.object_id, "label": item.label} for item in references[:20]],
            },
            plan=plan,
            evidence=_evidence(ambiguities={"reference": [item.object_id for item in references[:20]]}),
        )
    reference = references[0] if references else None
    reference_ids = {item.object_id for item in references}
    candidates = resolve(plan.target_label) if plan.target_label else OBJECTS
    candidates = [item for item in candidates if item.object_id not in reference_ids]
    nearest_reference: dict[str, str] = {}
    relations: list[RelationEvidence] = []
    matches: list[tuple[SceneObject, float | None]] = []
    effective_radius: float | None = None
    radius_source: str | None = None
    metric = plan.distance_metric
    measured = plan.intent in {"near", "nearest", "around"}
    extra: dict[str, object] = {}
    focus_id: str | None = None
    near_answer: str | None = None
    try:
        if plan.intent == "near":
            # NEAR_DEFAULT_RADIUS applies only when the client supplied no radius; an explicit 1.0 is preserved.
            effective_radius = plan.radius if plan.radius is not None else NEAR_DEFAULT_RADIUS
            radius_source = "explicit" if plan.radius is not None else "default"
            measured_all = [(item, *_nearest_reference(item, references, metric)) for item in candidates]
            for item, distance, ref in measured_all:
                if distance <= effective_radius:
                    matches.append((item, distance))
                    nearest_reference[item.object_id] = ref.object_id
            if not matches and plan.radius is None and measured_all:
                # "Is there a curtain nearby?" with no distance given: nothing within the default radius is not
                # "none in the room". Widen step by step, and say so in the answer and the evidence.
                for wider in NEAR_WIDENED_RADII:
                    found = [(item, distance, ref) for item, distance, ref in measured_all if distance <= wider]
                    if found:
                        effective_radius, radius_source = wider, "expanded"
                        for item, distance, ref in found:
                            matches.append((item, distance))
                            nearest_reference[item.object_id] = ref.object_id
                        break
                else:
                    widest = NEAR_WIDENED_RADII[-1]
                    extra["radius_searched"] = widest
                    near_answer = f"Nothing matching was found within {widest:g} m of the reference."
            if radius_source == "expanded" and matches:
                near_answer = (
                    f"Nothing within {NEAR_DEFAULT_RADIUS:g} m, so I widened the search to {effective_radius:g} m: "
                    f"found {len(matches)} matching object(s). Closest distance: {min(d for _, d in matches):.2f} m."
                )
            matches.sort(key=lambda pair: (pair[1], pair[0].object_id))
            for item, _ in matches:
                relations.append(
                    _distance_relation("near", item, BY_ID[nearest_reference[item.object_id]], metric, effective_radius)[1]
                )
        elif plan.intent == "nearest":
            assert reference is not None
            ranked = sorted(
                [(item, _measure(reference, item, metric)[0]) for item in candidates],
                key=lambda pair: (pair[1], pair[0].object_id),
            )[:plan.limit]
            matches = list(ranked)
            nearest_reference = {item.object_id: reference.object_id for item, _ in matches}
            for rank, (item, _) in enumerate(matches, 1):
                evidence = _distance_relation("nearest", item, reference, metric, None)[1]
                evidence.measurements = {"distance": evidence.distance or 0.0, "rank": float(rank)}
                relations.append(evidence)
        elif plan.intent == "around":
            assert reference is not None
            measured = True
            metric = "bbox_surface"  # around is defined on bbox_surface distances only
            effective_radius = plan.radius if plan.radius is not None else AROUND_DEFAULT_RADIUS
            radius_source = "explicit" if plan.radius is not None else "default"
            found = around(candidates, reference, effective_radius)
            detail = around_evidence(candidates, reference, effective_radius)
            found_ids = {item.object_id for item in found}
            by_candidate = {entry["object_id"]: entry for entry in detail["candidates"]}
            for item in found:
                entry = by_candidate[item.object_id]
                matches.append((item, entry["distance"]))
                nearest_reference[item.object_id] = reference.object_id
            matches.sort(key=lambda pair: (pair[1], pair[0].object_id))
            for object_id, entry in by_candidate.items():
                relations.append(
                    RelationEvidence(
                        subject_id=object_id,
                        predicate="around",
                        reference_id=reference.object_id,
                        matched=object_id in found_ids,
                        distance=entry["distance"],
                        distance_metric="bbox_surface",
                        threshold=effective_radius,
                        geometry_method="angular_xz",
                        measurements={
                            "angle_deg": entry["angle_deg"],
                            "angular_coverage_deg": detail["angular_coverage"],
                            "largest_gap_deg": detail["largest_gap_deg"],
                        },
                    )
                )
            extra["around"] = {
                "classification": detail["classification"],
                "angular_coverage_deg": detail["angular_coverage"],
                "largest_gap_deg": detail["largest_gap_deg"],
                "radius": effective_radius,
            }
        elif plan.intent in _SURFACE_INTENTS:
            assert reference is not None
            # Computed over the whole scene: the bowl holding a fruit may not be one of the requested targets.
            carried = [(member, surface_stack_details(member, OBJECTS)) for member in references]
            for item in candidates:
                for member, details in carried:
                    detail = details.get(item.object_id)
                    if detail is not None:
                        level, supporter = detail
                        matches.append((item, None))
                        relations.append(carried_evidence(plan.intent, item, member, level, supporter))
                        nearest_reference[item.object_id] = member.object_id
                        break
            if len(references) == 1:
                focus_id = reference.object_id
        elif plan.intent in _PREDICATE_INTENTS:
            assert reference is not None
            for item in candidates:
                for member in references:  # a group reference ("all the tables") matches when any member does
                    matched, evidence = _evaluate_predicate(plan, item, member)
                    if matched:
                        matches.append((item, None))
                        relations.append(evidence)
                        nearest_reference[item.object_id] = member.object_id
                        break
        else:
            matches = [(item, None) for item in candidates]
    except ValueError as exc:  # e.g. distance_metric="obb_surface" for an object without an upright box
        return QueryResponse(
            status="invalid",
            answer=str(exc),
            plan=plan,
            evidence=_evidence(distance_metric=metric),
        )
    distances = {item.object_id: distance for item, distance in matches if distance is not None}
    answer: str | None = near_answer
    if plan.intent in _SURFACE_INTENTS and matches:
        direct, stacked = stack_split(relations)
        extra.update(direct_count=direct, stacked_count=stacked)
        answer = (
            f"Found {len(matches)} matching object(s): {direct} directly on the surface, "
            f"{stacked} stacked on or inside another object."
        )
    if plan.intent == "around" and not matches and reference is not None:
        classification = extra["around"]["classification"]  # type: ignore[index]
        answer = f"Nothing is around {reference.object_id} within {effective_radius} m ({classification})."
    return _respond(
        plan,
        matches,
        relations,
        reference_of={
            item.object_id: nearest_reference.get(item.object_id, reference.object_id if reference else None)
            for item, _ in matches
        },
        metric=metric if measured else None,
        focus_id=focus_id,
        answer=answer,
        evidence_extra={
            "reference_id": references[0].object_id if len(references) == 1 else None,
            "reference_ids": sorted(reference_ids),
            "distance_metric": metric if measured else plan.distance_metric,
            "radius": effective_radius,
            "radius_source": radius_source,
            "distances": distances,
            "nearest_reference_id": nearest_reference,
            **extra,
        },
    )


def _respond(
    plan: QueryPlan,
    matches: list[tuple[SceneObject, float | None]],
    relations: list[RelationEvidence],
    *,
    reference_of: dict[str, str | None],
    metric: str | None,
    evidence_extra: dict[str, object],
    focus_id: str | None = None,
    answer: str | None = None,
    ambiguities: dict[str, object] | None = None,
) -> QueryResponse:
    """Success / not_found response for a list of (object, distance) matches. Every distance carries
    `distance_metric`, `reference_id` and (by default) `coordinate_space`."""
    results = [
        result(item, distance, reference_id=reference_of.get(item.object_id), distance_metric=metric)
        for item, distance in matches
    ]
    distance_text = ""
    if results and results[0].distance is not None:
        distance_text = f" Closest distance: {results[0].distance:.2f} m."
    actions: list[QueryAction] = []
    if matches:
        actions.append(HighlightAction(object_ids=[item.object_id for item, _ in matches]))
        actions.append(FocusAction(object_id=focus_id or matches[0][0].object_id))
    return QueryResponse(
        status="success" if results else "not_found",
        answer=answer or f"Found {len(results)} matching object(s).{distance_text}",
        results=results,
        actions=actions,
        plan=plan,
        evidence=_evidence(relations, ambiguities, **evidence_extra),
    )


def _route_between(plan: QueryPlan) -> QueryResponse:
    """Targets lying between reference set A and reference set B; a target matches when any (a, b) pair does."""
    set_a = resolve(plan.reference_label, plan.reference_id)
    set_b = resolve(plan.reference_b_label)
    if not set_a or not set_b:
        return _not_found(plan, "No reference objects matched for 'between'.")
    if len(set_a) * len(set_b) > BETWEEN_MAX_PAIRS:
        return QueryResponse(
            status="invalid",
            answer=f"Too many reference pairs for 'between' ({len(set_a)} x {len(set_b)}; at most {BETWEEN_MAX_PAIRS}).",
            plan=plan,
            evidence=_evidence(reason="between_pair_cap", max_pairs=BETWEEN_MAX_PAIRS),
        )
    reference_ids = {item.object_id for item in set_a} | {item.object_id for item in set_b}
    candidates = resolve(plan.target_label) if plan.target_label else OBJECTS
    candidates = [item for item in candidates if item.object_id not in reference_ids]
    tolerance = plan.tolerance if plan.tolerance is not None else BETWEEN_LATERAL_TOLERANCE
    found: list[tuple[float, SceneObject, RelationEvidence]] = []
    for item in candidates:
        matched, evidence = between_sets_evidence(item, set_a, set_b, False, tolerance)
        if matched:
            found.append((evidence.measurements.get("perpendicular_distance", 0.0), item, evidence))
    found.sort(key=lambda entry: (entry[0], entry[1].object_id))
    total_matches = len(found)
    # Any-pair matching over several references is permissive, so show the closest to the A-B line first.
    answer = None
    if total_matches > plan.limit:
        found = found[: plan.limit]
        answer = f"Found {total_matches} matching object(s) between them; showing the {plan.limit} closest to the line."
    return _respond(
        plan,
        [(item, None) for _, item, _ in found],
        [evidence for _, _, evidence in found],
        reference_of={},
        metric=None,
        answer=answer,
        evidence_extra={
            "reference_ids": sorted(item.object_id for item in set_a),
            "reference_b_ids": sorted(item.object_id for item in set_b),
            "tolerance": tolerance,
            "total_matches": total_matches,
        },
    )


def _route_compare(plan: QueryPlan) -> QueryResponse:
    """Rank or filter the targets on one attribute (volume, footprint_area, height, width, depth, distance)."""
    spec = plan.comparison
    if spec is None:
        return QueryResponse(
            status="invalid", answer="A compare query needs a comparison.", plan=plan, evidence=_evidence()
        )
    needs_reference = spec.op in ("greater", "less") or (spec.attribute == "distance" and spec.distance_to_id is None)
    references = resolve(plan.reference_label, spec.reference_id or plan.reference_id) if needs_reference else []
    if needs_reference:
        if not references:
            return _not_found(plan, "No reference object matched.")
        if len(references) > 1 and not (spec.reference_id or plan.reference_id):
            return QueryResponse(
                status="ambiguous",
                answer=f"Multiple {plan.reference_label} objects matched.",
                clarification={
                    "question": "Which instance should I use?",
                    "options": [{"object_id": item.object_id, "label": item.label} for item in references[:20]],
                },
                plan=plan,
                evidence=_evidence(ambiguities={"reference": [item.object_id for item in references[:20]]}),
            )
        update: dict[str, object] = {}
        if spec.op in ("greater", "less"):
            update["reference_id"] = references[0].object_id
        if spec.attribute == "distance" and spec.distance_to_id is None:
            update["distance_to_id"] = references[0].object_id
        spec = spec.model_copy(update=update)
    excluded = {item.object_id for item in references}
    candidates = resolve(plan.target_label) if plan.target_label else OBJECTS
    candidates = [item for item in candidates if item.object_id not in excluded]
    try:
        ranked, evidences = compare_evidence(candidates, spec, BY_ID)
    except ValueError as exc:
        return QueryResponse(status="invalid", answer=str(exc), plan=plan, evidence=_evidence())
    is_distance = spec.attribute == "distance"
    matched_ids = {item.object_id for item, _ in ranked}
    return _respond(
        plan,
        [(item, value if is_distance else None) for item, value in ranked],
        [evidence for evidence in evidences if evidence.subject_id in matched_ids],
        reference_of={item.object_id: spec.distance_to_id for item, _ in ranked} if is_distance else {},
        metric=spec.distance_metric if is_distance else None,
        evidence_extra={
            "reference_id": spec.reference_id,
            "reference_ids": sorted(excluded),
            "distance_metric": spec.distance_metric,
            "comparison": {
                "attribute": spec.attribute,
                "op": spec.op,
                "reference_id": spec.reference_id,
                "distance_to_id": spec.distance_to_id,
                "values": {item.object_id: value for item, value in ranked},
            },
        },
    )


def _route_composed(plan: QueryPlan) -> QueryResponse:
    """Run `plan.steps` through the planner (validate first, then execute) against the shared SceneGraph."""
    outcome = run_composed_plan(
        plan.steps or [],
        OBJECTS,
        _scene_graph(),
        by_id=BY_ID,
        vocabulary=sorted({item.label for item in OBJECTS}),
    )
    evidence: dict[str, Any] = dict(outcome.evidence)
    relations = [item.model_dump() if isinstance(item, BaseModel) else item for item in evidence.get("relations", [])]
    ambiguities = evidence.get("ambiguities") or {}
    if isinstance(ambiguities, list):  # planner records [{"seat_id", "table_ids"}]; the API reports {seat_id: table_ids}
        ambiguities = {entry["seat_id"]: entry["table_ids"] for entry in ambiguities}
    evidence.update(
        {
            "coordinate_space": "viewer_world",
            "relations": relations,
            "fallbacks": evidence.get("fallbacks") or [],
            "ambiguities": ambiguities,
            "steps": evidence.get("steps") or [],
        }
    )
    actions: list[QueryAction] = []
    if outcome.results:
        actions.append(HighlightAction(object_ids=[item.object_id for item in outcome.results]))
        winner_ids = evidence.get("winner_ids")
        if isinstance(winner_ids, list) and len(winner_ids) == 1:
            actions.append(FocusAction(object_id=winner_ids[0]))  # the camera goes to the winning table
    return QueryResponse(
        status=outcome.status,
        answer=outcome.answer,
        results=outcome.results,
        actions=actions,
        plan=plan,
        evidence=evidence,
    )


_DEICTIC_PATTERN = re.compile(r"\b(?:this|it|its|selected|current|highlighted)\b")
_UNIVERSAL_PATTERN = re.compile(r"\b(?:all|every|each|any)\b")


def _asks_about_many(question: str | None, label: str | None) -> bool:
    """True when the question speaks about the whole group the plan is about ("all the tables", "every table",
    "tables"), so the selected object must not be substituted for it. A deictic word ("this table", "it") always
    means the selection. A quantifier only counts when it is attached to that group: the "any" in "are there any
    objects on that table" says nothing about tables."""
    if not question:
        return False
    text = question.lower().replace("_", " ")
    if _DEICTIC_PATTERN.search(text):
        return False
    stem = canonical_key(label) if label else ""
    if not stem:
        return _UNIVERSAL_PATTERN.search(text) is not None
    quantified = rf"\b(?:all|every|each|any|both)\s+(?:of\s+)?(?:the\s+)?(?:[a-z]+\s+)?{re.escape(stem)}(?:e?s)?\b"
    plural = rf"\b{re.escape(stem)}(?:e?s)\b"
    return re.search(quantified, text) is not None or re.search(plural, text) is not None

def _resolve_context(
    plan: QueryPlan,
    context: dict[str, str | None] | None,
    by_id: dict[str, SceneObject],
    question: str | None = None,
) -> QueryPlan:
    """Fill `plan.reference_id` from `context["selected_object_id"]` (mutates and returns `plan`).

    The selection resolves implicit references ("near it", "this table"); it never overrides a reference the
    question states explicitly. Ignored when the id is empty or unknown, when the plan already has a
    reference_id, or when the question speaks about a whole group ("all the tables"). For `seating`
    the selection only applies when the selected object is a table and the plan is not a `limit == 1` ranking; for `compare` only when the comparison
    needs a reference object ("larger than this") and names none.
    """
    selected = (context or {}).get("selected_object_id")
    previous = (context or {}).get("previous_object_id")
    previous_is_referent = (
        isinstance(previous, str)
        and previous in by_id
        and bool(question)
        and _refers_to_previous(question, by_id[previous])
    )

    # A pronoun such as "it" refers to the immediately preceding answer, not an older object
    # that happens to remain selected in the viewer. Apply this before the plan.reference_id
    # guard because a language model may have filled that field with a stale or guessed ID.
    if previous_is_referent and plan.intent in _CONTEXT_REFERENCE_INTENTS:
        previous_object = by_id[previous]
        if not _names_other_object(plan.reference_label, previous_object):
            plan.reference_id = previous
            return plan

    # Explicitly named reference labels (for example, "near the windows") take precedence over
    # the viewer selection. Otherwise the current selection supplies an implicit reference.
    referent = selected
    if previous_is_referent:
        referent = previous
    if not isinstance(referent, str) or not referent or referent not in by_id or plan.reference_id is not None:
        return plan
    # "Is there any painting nearby?": the quantifier belongs to the painting (the target), not to a reference that
    # was never named, so the selected object is still the thing "nearby" is measured from.
    unnamed_near = plan.intent == "near" and not plan.reference_label
    if not unnamed_near and _asks_about_many(question, plan.reference_label or ("table" if plan.intent == "seating" else None)):
        if plan.reference_label and plan.intent in _CONTEXT_REFERENCE_INTENTS:
            plan.reference_group = True
        return plan
    if plan.intent in _CONTEXT_REFERENCE_INTENTS:
        if _names_other_object(plan.reference_label, by_id[referent]):
            return plan  # "near the windows" while a table is selected: the named label is the reference
        plan.reference_id = referent
    elif (
        plan.intent == "seating"
        and plan.limit != 1
        and by_id[referent].label.strip().lower().startswith("table")
        # "Identify the seating arrangements" is about the whole scene even if a table is still selected;
        # only "this table" / "it" / "that table" narrows it to one table.
        and (not question or _DEICTIC_PATTERN.search(question.lower()) or previous_is_referent)
    ):
        # limit == 1 asks for the winning table of the whole scene ("the table with the most chairs"); a table
        # left selected by an earlier question must not narrow that ranking to itself.
        plan.reference_id = referent
    elif plan.intent == "compare" and _compare_needs_reference(plan.comparison):
        plan.reference_id = referent
    return plan


_PREVIOUS_REFERENCE_PATTERN = re.compile(r"\b(?:that|the same|same|those|the previous|the above)\s+((?:[a-z]+\s+){0,2}[a-z]+)")
_PREVIOUS_PRONOUN_PATTERN = re.compile(r"\b(?:it|its|itself)\b")


def _refers_to_previous(question: str, previous: SceneObject) -> bool:
    """Recognise explicit references ("that table") and anaphoric pronouns ("on top of it")."""
    text = question.lower().replace("_", " ")
    if _PREVIOUS_PRONOUN_PATTERN.search(text):
        return True
    label_words = set(canonical_key(previous.label).split())
    return any(
        canonical_key(word) in label_words
        for match in _PREVIOUS_REFERENCE_PATTERN.finditer(text)
        for word in match.group(1).split()
    )


def _names_other_object(reference_label: str | None, selected: SceneObject) -> bool:
    """True when the plan names a reference label that cannot describe the selected object."""
    named = (reference_label or "").strip().lower()
    if not named:
        return False
    label = selected.label.strip().lower()
    forms = {named, named.rstrip("s"), named[:-2] if named.endswith("es") else named}  # plural -> singular
    return not any(form in label for form in forms) and label not in named


def _compare_needs_reference(spec: ComparisonSpec | None) -> bool:
    if spec is None or spec.reference_id is not None:
        return False
    return spec.op in ("greater", "less") or (spec.attribute == "distance" and spec.distance_to_id is None)


def _nearest_reference(
    item: SceneObject, references: list[SceneObject], metric: str = "bbox_surface"
) -> tuple[float, SceneObject]:
    """Minimum distance under `metric` from `item` to any reference, with that reference (ties by object_id)."""
    return min(
        ((_measure(item, ref, metric)[0], ref) for ref in references),
        key=lambda pair: (pair[0], pair[1].object_id),
    )


def _occupied_sides(group: SeatingResult) -> int:
    """How many of the table's four sides (+u, -u, +v, -v) have at least one confirmed chair or sofa."""
    return sum(1 for side in ("+u", "-u", "+v", "-v") if group.side_counts.get(side, 0) >= 1)


def _route_seating(plan: QueryPlan) -> QueryResponse:
    pair_evidence: list[RelationEvidence] = []
    groups = analyse_seating(OBJECTS, pair_evidence)
    filtered = False
    if plan.reference_id:
        groups = [group for group in groups if group.table_id == plan.reference_id]
        filtered = True
    elif plan.target_label and plan.target_label.strip():
        target = plan.target_label.strip()
        if target in BY_ID:
            groups = [group for group in groups if group.table_id == target]
            filtered = True
        elif target.lower().startswith("table"):
            groups = [group for group in groups if group.table_label.lower() == target.lower()]
            filtered = True
    if plan.min_sides:
        groups = [group for group in groups if _occupied_sides(group) >= plan.min_sides]
        filtered = True
    groups = sorted(groups, key=lambda group: (-group.chair_count, group.table_id))
    if not groups:
        if plan.min_sides:
            answer = f"No table has chairs on {'all four' if plan.min_sides == 4 else f'at least {plan.min_sides}'} sides."
        else:
            answer = "No table found for the seating query." if filtered else "No tables found in the scene."
        return QueryResponse(
            status="not_found",
            answer=answer,
            plan=plan,
            evidence=_evidence(seating=[]),
        )
    if plan.limit == 1:  # explicit "the table with the most chairs"
        groups = groups[:1]
    results = [
        result(BY_ID[group.table_id], distance_metric=None)
        for group in groups
        if group.table_id in BY_ID
    ]
    actions: list[QueryAction] = []
    if len(groups) == 1:
        actions.append(FocusAction(object_id=groups[0].table_id))
    for group in groups:
        actions.append(HighlightAction(object_ids=[group.table_id, *group.chair_ids, *group.sofa_ids]))
    best = groups[0]
    total = sum(group.chair_count for group in groups)
    answer = (
        f"Found {len(groups)} table(s) with {total} chair(s) in total. "
        f"{best.table_id} has the most seating: {best.chair_count} chair(s), pattern {best.pattern}."
    )
    if plan.min_sides:
        ids = ", ".join(group.table_id for group in groups[:10])
        answer = (
            f"{len(groups)} table(s) have chairs on {'all four' if plan.min_sides == 4 else f'at least {plan.min_sides}'} "
            f"side(s): {ids}. {best.table_id} has the most seating ({best.chair_count} chair(s), pattern {best.pattern})."
        )
    shown_tables = {group.table_id for group in groups}
    ambiguities: dict[str, object] = {}
    for group in groups:
        for seat_id, options in group.ambiguous_seat_ids.items():
            ambiguities[seat_id] = [option.model_dump() for option in options]
    return QueryResponse(
        status="success",
        answer=answer,
        results=results,
        actions=actions,
        plan=plan,
        evidence=_evidence(
            [item for item in pair_evidence if item.reference_id in shown_tables],
            ambiguities,
            seating=[group.model_dump() for group in groups],
            **({"min_sides": plan.min_sides} if plan.min_sides else {}),
        ),
    )
