from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

Vec3 = tuple[float, float, float]
# bbox_surface = OBB distance when both objects have a valid upright box, else AABB (the method actually used
# is recorded in RelationEvidence.geometry_method).
DistanceMetric = Literal["center", "bbox_surface", "aabb_surface", "obb_surface"]
Intent = Literal[
    "search",
    "count",
    "nearest",
    "near",
    "directional",
    "overlap",
    "room_query",
    "wall_query",
    "opening_query",
    "seating",
    "on_surface",
    "inside",
    "touching",
    "above_below",
    "on_top_of",
    "between",
    "compare",
    "around",
    "composed",
]

SeatingPattern = Literal[
    "one_sided",
    "two_sided",
    "three_sided",
    "four_sided",
    "surrounding",
    "irregular",
    "no_seating",
]


class SeatCandidate(BaseModel):
    object_id: str  # the TABLE the seat could belong to
    distance: float  # seat->table surface distance (m)


class SeatingResult(BaseModel):
    table_id: str
    table_label: str
    chair_ids: list[str]  # confirmed chairs only, sorted
    sofa_ids: list[str] = Field(default_factory=list)  # confirmed sofas, never counted as chairs
    ambiguous_seat_ids: dict[str, list[SeatCandidate]] = Field(default_factory=dict)  # seat_id -> every tied table
    chair_count: int  # == len(chair_ids)
    pattern: SeatingPattern
    distances: dict[str, float]  # confirmed chair/sofa id -> surface distance to this table
    distance_metric: DistanceMetric = "bbox_surface"
    angular_coverage_deg: float
    largest_gap_deg: float = 360.0
    side_counts: dict[str, int] = Field(default_factory=dict)  # keys "+u", "-u", "+v", "-v", "corner"


class UprightBox(BaseModel):
    """Yaw-only oriented box in viewer-world space, derived once from the transformed corners."""

    center: Vec3
    half_extents: Vec3  # (half along local u (long), half height along Y, half along local v (short))
    yaw_rad: float  # angle of local u axis from +X toward +Z
    footprint: list[tuple[float, float]]  # 4 XZ corners, counter-clockwise


class SceneObject(BaseModel):
    object_id: str
    label: str
    source_corners: list[dict[str, float]]
    min: Vec3
    max: Vec3
    center: Vec3
    dimensions: Vec3
    volume: float
    room_id: str | None
    obb: UprightBox | None = None
    # Viewer-world unit XZ vector; only from an explicit source, never derived from obb yaw.
    facing: tuple[float, float] | None = None


class ComparisonSpec(BaseModel):
    attribute: Literal["volume", "footprint_area", "height", "width", "depth", "distance"]
    op: Literal["greater", "less", "max", "min"]
    reference_id: str | None = None  # for greater/less against one object
    distance_to_id: str | None = None  # required when attribute == "distance"
    distance_metric: DistanceMetric = "bbox_surface"


class RelationEvidence(BaseModel):
    subject_id: str
    predicate: str  # e.g. "near", "on_top_of", "between"
    reference_id: str | None  # None for unary steps
    reference_b_id: str | None = None  # second reference for "between"
    matched: bool
    distance: float | None = None
    distance_metric: DistanceMetric | None = None
    threshold: float | None = None  # radius actually applied
    tolerance: float | None = None  # predicate tolerance actually applied
    coordinate_space: Literal["viewer_world"] = "viewer_world"
    # "obb_upright" | "aabb" | "center" | "segment_projection_xz" | "angular_xz" | "polygon_clip_xz"
    geometry_method: str
    fallback: str | None = None  # e.g. "obb_unavailable→aabb", "no_facing→world_frame", "ambiguous"
    measurements: dict[str, float] = Field(default_factory=dict)  # angles, gaps, t, overlap ratios…
    confidence: None = None  # always null in this version


StepOp = Literal["select", "filter", "relate", "aggregate"]
RelatePredicate = Literal[
    "near",
    "nearest",
    "overlap",
    "inside",
    "touching",
    "above",
    "below",
    "on_surface",
    "on_top_of",
    "between",
    "around",
    "directional",
    "seated_at",
]


class StepCondition(BaseModel):
    field: Literal["distance", "matched", "label", "height", "width", "depth", "volume", "footprint_area"]
    op: Literal["<=", "<", ">=", ">", "=="]
    value: float | str | bool


class QueryStep(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    op: StepOp
    input: str | None = None  # earlier step id (filter, relate subject, aggregate)
    reference: str | None = None  # earlier step id (relate)
    reference_b: str | None = None  # earlier step id (relate "between" only)
    label: str | None = None  # select: must exist in the catalog vocabulary
    object_ids: list[str] | None = None  # select: every id must exist in BY_ID
    predicate: RelatePredicate | None = None
    direction: Literal["left", "right", "above", "below", "front", "behind"] | None = None
    direction_frame: Literal["world", "object"] = "world"
    radius: float | None = Field(default=None, gt=0, le=20)
    tolerance: float | None = Field(default=None, ge=0, le=1.0)
    distance_metric: DistanceMetric = "bbox_surface"
    condition: StepCondition | None = None
    agg: Literal["count", "count_by_reference", "max_by_count", "list", "winners"] | None = None
    limit: int = Field(default=100, ge=1, le=100)


class SceneRoom(BaseModel):
    room_id: str
    polygon: list[tuple[float, float]]
    area: float


class QueryPlan(BaseModel):
    intent: Intent
    reference_label: str | None = None
    reference_id: str | None = None
    reference_b_label: str | None = None  # second reference set for "between"
    target_label: str | None = None
    target_category: str | None = None
    direction: Literal["left", "right", "above", "below", "front", "behind"] | None = None
    direction_frame: Literal["world", "object"] = "world"
    comparison: ComparisonSpec | None = None  # for "compare"
    radius: float | None = Field(default=None, gt=0)  # None = not supplied; each intent applies its own default
    tolerance: float | None = Field(default=None, ge=0, le=1.0)  # predicate tolerance override (m)
    limit: int = Field(default=10, ge=1, le=100)
    distance_metric: DistanceMetric = "bbox_surface"
    min_sides: int | None = Field(default=None, ge=1, le=4)  # seating: keep tables with chairs on >= N sides
    # Set by the API, not the LLM: the question asked about every `reference_label` object ("all the tables"), so
    # the group is evaluated instead of asking the user to pick one member.
    reference_group: bool = False
    steps: list[QueryStep] | None = Field(default=None, max_length=8)  # required iff intent == "composed"

    @model_validator(mode="after")
    def _steps_iff_composed(self) -> QueryPlan:
        if self.intent == "composed" and not self.steps:
            raise ValueError("intent 'composed' requires a non-empty 'steps' list")
        if self.intent != "composed" and self.steps is not None:
            raise ValueError("'steps' is only allowed when intent is 'composed'")
        return self


class QueryRequest(BaseModel):
    question: str | None = None
    plan: QueryPlan | None = None
    context: dict[str, str | None] = Field(default_factory=dict)
    history: list[dict[str, str]] | None = None


class QueryResult(BaseModel):
    object_id: str
    label: str
    distance: float | None = None
    room_id: str | None = None
    distance_metric: DistanceMetric | None = None
    coordinate_space: Literal["viewer_world"] = "viewer_world"
    reference_id: str | None = None


class HighlightAction(BaseModel):
    type: Literal["HIGHLIGHT"] = "HIGHLIGHT"
    object_ids: list[str]


class FocusAction(BaseModel):
    type: Literal["FOCUS"] = "FOCUS"
    object_id: str


class ClearAction(BaseModel):
    type: Literal["CLEAR"] = "CLEAR"


QueryAction = Annotated[HighlightAction | FocusAction | ClearAction, Field(discriminator="type")]


class HighlightGroup(BaseModel):
    """Objects that share a semantic role in an answer; the viewer draws each group in its own colour."""

    group_id: Literal["reference", "associated", "surface", "matches", "ambiguous"]
    label: str
    color: str  # "#rrggbb"
    object_ids: list[str]


class SpatialEdge(BaseModel):
    """One measured relation to draw as a laser line between two object centres."""

    source_id: str  # the reference object
    target_id: str  # the subject object
    predicate: str
    distance_m: float | None = None
    label: str  # text for the midpoint badge, e.g. "0.42 m" or "on_surface"


class EvidenceStep(BaseModel):
    id: str
    op: str
    detail: str  # e.g. "relate seated_at", "aggregate max_by_count", "select table"
    type: str | None = None  # ObjectSet | RelationSet | Ranking | Scalar
    count: int | None = None


class Measurement(BaseModel):
    subject_id: str
    reference_id: str | None = None
    predicate: str
    matched: bool
    distance_m: float | None = None
    distance_metric: str | None = None
    geometry_method: str  # obb_upright | aabb | center | angular_xz | ...
    threshold: float | None = None
    tolerance: float | None = None
    fallback: str | None = None


class SpatialEvidence(BaseModel):
    """The receipts for an answer: the executed plan, the geometry behind each relation, and any doubt."""

    intent: str | None = None
    plan_steps: list[EvidenceStep] = Field(default_factory=list)
    measurements: list[Measurement] = Field(default_factory=list)
    measurements_total: int = 0  # `measurements` is capped; this is the real number of relations
    geometry_methods: list[str] = Field(default_factory=list)
    fallbacks: list[str] = Field(default_factory=list)
    ambiguities: dict[str, object] = Field(default_factory=dict)
    stopped_at: str | None = None  # the composed-plan step that produced nothing, when the plan is incomplete

class QueryResponse(BaseModel):
    status: Literal["success", "not_found", "ambiguous", "invalid"]
    answer: str
    results: list[QueryResult] = Field(default_factory=list)
    actions: list[QueryAction] = Field(default_factory=list)
    clarification: dict[str, object] | None = None
    plan: QueryPlan | None = None
    evidence: dict[str, object] = Field(default_factory=dict)
    # Viewer directives and receipts derived from the geometry results (see viewer_payload.py).
    highlight_groups: list[HighlightGroup] = Field(default_factory=list)
    spatial_edges: list[SpatialEdge] = Field(default_factory=list)
    focus_ids: list[str] = Field(default_factory=list)
    clear_previous: bool = True
    spatial_evidence: SpatialEvidence | None = None

class SceneListItem(BaseModel):
    id: str
    label: str
    ready: bool  # has the splat, labels and structure files the viewer needs
    files: dict[str, int] = Field(default_factory=dict)  # asset key -> size in bytes, for files that exist
    ply_size_bytes: int | None = None
    preview_url: str | None = None  # expiring URL (or a local path) for the floor-plan image


class SceneListResponse(BaseModel):
    storage: Literal["local", "b2"]
    demo_scene_id: str | None = None
    scenes: list[SceneListItem] = Field(default_factory=list)
    preview_expires_in: int | None = None


class SceneAssetsResponse(BaseModel):
    scene_id: str
    local: bool  # true: same-origin paths served by the frontend dev server; false: expiring storage URLs
    urls: dict[str, str]  # keys: ply, labels, structure, occupancy_json, occupancy_png (only files that exist)
    sizes: dict[str, int]
    expires_at: float | None = None  # epoch seconds
    expires_in: int | None = None  # seconds from now


class SceneSummaryResponse(BaseModel):
    scene_id: str
    object_count: int
    top_labels: list[dict[str, object]] = Field(default_factory=list)