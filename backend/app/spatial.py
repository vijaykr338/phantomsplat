from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .models import ComparisonSpec, RelationEvidence, SceneObject, SceneRoom, SeatCandidate, SeatingResult, UprightBox, Vec3

# Spatial relationship constants
ON_SURFACE_VERTICAL_TOLERANCE: float = 0.15
# How far an object's bottom may sit BELOW the support's box top. Annotated boxes are loose, and a raised part
# of a table (a turntable) lifts the box top above the rim where plates rest.
ON_SURFACE_SINK_TOLERANCE: float = 0.10
# Stacked objects (fruit in a bowl on a tray): gap allowed above the supporting object's box.
STACK_GAP_MAX: float = 0.05
NEAR_DEFAULT_RADIUS: float = 2.0
AROUND_DEFAULT_RADIUS: float = 2.0
SEATING_CHAIR_TABLE_RADIUS: float = float(os.environ.get("SEATING_RADIUS", "1.5"))
DIRECTION_DEAD_ZONE: float = 0.05
CONTACT_TOLERANCE: float = 0.02
PENETRATION_TOLERANCE: float = 0.05
VERTICAL_RELATION_TOLERANCE: float = 0.05
SUPPORT_GAP_MIN: float = -0.03
SUPPORT_GAP_MAX: float = 0.15
# Minimum fraction of an object's horizontal footprint that must overlap its support.
# Override with SUPPORT_FOOTPRINT_OVERLAP_MIN (a ratio in (0, 1]) when tuning a dataset.
try:
    SUPPORT_FOOTPRINT_OVERLAP_MIN: float = float(os.environ.get("SUPPORT_FOOTPRINT_OVERLAP_MIN", "0.25"))
except ValueError as exc:
    raise ValueError("SUPPORT_FOOTPRINT_OVERLAP_MIN must be a number in (0, 1].") from exc
if not 0.0 < SUPPORT_FOOTPRINT_OVERLAP_MIN <= 1.0:
    raise ValueError("SUPPORT_FOOTPRINT_OVERLAP_MIN must be in (0, 1].")
BETWEEN_LATERAL_TOLERANCE: float = 0.5
SEATING_AMBIGUITY_TOLERANCE: float = 0.05
OBB_VALIDATION_TOLERANCE: float = 1e-3
SEATING_SQUARE_ASPECT_MAX: float = 1.3
SEATING_CORNER_RATIO: float = 1.15


def source_to_viewer(point: dict[str, float]) -> tuple[float, float, float]:
    return (point["x"], point["z"], -point["y"])


def polygon_area(polygon: list[tuple[float, float]]) -> float:
    return abs(
        sum(
            polygon[index][0] * polygon[(index + 1) % len(polygon)][1]
            - polygon[(index + 1) % len(polygon)][0] * polygon[index][1]
            for index in range(len(polygon))
        )
        / 2
    )


def point_in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    inside = False
    previous = len(polygon) - 1
    for index, (x, y) in enumerate(polygon):
        previous_x, previous_y = polygon[previous]
        if (y > point[1]) != (previous_y > point[1]):
            crossing = (previous_x - x) * (point[1] - y) / (previous_y - y) + x
            if point[0] < crossing:
                inside = not inside
        previous = index
    return inside


def center_distance(first: SceneObject, second: SceneObject) -> float:
    return math.dist(first.center, second.center)


Point2 = tuple[float, float]
_GEOMETRY_EPSILON: float = 1e-12


def build_upright_box(viewer_corners: list[Vec3]) -> UprightBox | None:
    """Build a yaw-only box from 8 viewer-world corners, or None if they do not form an upright prism."""
    tol = OBB_VALIDATION_TOLERANCE
    if len(viewer_corners) != 8:
        return None
    ordered = sorted(viewer_corners, key=lambda point: point[1])
    bottom, top = ordered[:4], ordered[4:]
    for ring in (bottom, top):
        if ring[-1][1] - ring[0][1] > tol:
            return None

    # Vertical edges: every bottom corner needs a distinct top corner with the same XZ.
    heights: list[float] = []
    used: set[int] = set()
    for corner in bottom:
        best = min(
            (index for index in range(4) if index not in used),
            key=lambda index: math.hypot(top[index][0] - corner[0], top[index][2] - corner[2]),
        )
        if math.hypot(top[best][0] - corner[0], top[best][2] - corner[2]) > tol:
            return None
        used.add(best)
        heights.append(top[best][1] - corner[1])
    height = sum(heights) / 4
    if height <= 0 or max(heights) - min(heights) > tol:
        return None

    # Rectangle: order the bottom ring counter-clockwise in XZ, then check edges.
    cx = sum(point[0] for point in bottom) / 4
    cz = sum(point[2] for point in bottom) / 4
    ring = sorted(bottom, key=lambda point: math.atan2(point[2] - cz, point[0] - cx))
    footprint: list[Point2] = [(point[0], point[2]) for point in ring]
    edges = [
        (footprint[(i + 1) % 4][0] - footprint[i][0], footprint[(i + 1) % 4][1] - footprint[i][1])
        for i in range(4)
    ]
    lengths = [math.hypot(*edge) for edge in edges]
    if min(lengths) <= tol:
        return None
    for i in range(4):
        j = (i + 1) % 4
        dot = edges[i][0] * edges[j][0] + edges[i][1] * edges[j][1]
        if abs(dot) > tol * lengths[i] * lengths[j]:
            return None
    if abs(lengths[0] - lengths[2]) > tol or abs(lengths[1] - lengths[3]) > tol:
        return None

    # Local axes: u is the longer edge; a (near-)square uses yaw modulo a quarter turn.
    long_index = 0 if lengths[0] >= lengths[1] else 1
    long_length = max(lengths[0], lengths[1])
    short_length = min(lengths[0], lengths[1])
    yaw = math.atan2(edges[long_index][1], edges[long_index][0]) % math.pi
    if long_length - short_length <= tol:
        yaw %= math.pi / 2
    if math.pi - yaw < _GEOMETRY_EPSILON:
        yaw = 0.0

    center = (
        sum(point[0] for point in viewer_corners) / 8,
        sum(point[1] for point in viewer_corners) / 8,
        sum(point[2] for point in viewer_corners) / 8,
    )
    return UprightBox(
        center=center,
        half_extents=(long_length / 2, height / 2, short_length / 2),
        yaw_rad=yaw,
        footprint=footprint,
    )


def aabb_surface_distance(first: SceneObject, second: SceneObject) -> float:
    gaps = [
        max(0.0, first.min[index] - second.max[index], second.min[index] - first.max[index])
        for index in range(3)
    ]
    return math.sqrt(sum(gap * gap for gap in gaps))


def _normals(polygon: list[Point2]) -> list[Point2]:
    normals: list[Point2] = []
    for i in range(len(polygon)):
        ex = polygon[(i + 1) % len(polygon)][0] - polygon[i][0]
        ez = polygon[(i + 1) % len(polygon)][1] - polygon[i][1]
        length = math.hypot(ex, ez)
        normals.append((-ez / length, ex / length))
    return normals


def _project(polygon: list[Point2], axis: Point2) -> tuple[float, float]:
    values = [point[0] * axis[0] + point[1] * axis[1] for point in polygon]
    return min(values), max(values)


def _rect_axis_overlaps(first: list[Point2], second: list[Point2]) -> list[float]:
    """Signed overlap of the two rectangles' projections on each of the 4 edge normals (<= 0 means separated)."""
    overlaps_: list[float] = []
    for axis in _normals(first) + _normals(second):
        a_min, a_max = _project(first, axis)
        b_min, b_max = _project(second, axis)
        overlaps_.append(min(a_max, b_max) - max(a_min, b_min))
    return overlaps_


def _point_segment_distance(point: Point2, start: Point2, end: Point2) -> float:
    dx, dz = end[0] - start[0], end[1] - start[1]
    length_sq = dx * dx + dz * dz
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dz) / length_sq))
    return math.hypot(point[0] - (start[0] + t * dx), point[1] - (start[1] + t * dz))


def _rect_distance(first: list[Point2], second: list[Point2]) -> float:
    if all(overlap >= -_GEOMETRY_EPSILON for overlap in _rect_axis_overlaps(first, second)):
        return 0.0
    best = math.inf
    for source, target in ((first, second), (second, first)):
        for vertex in source:
            for i in range(len(target)):
                best = min(best, _point_segment_distance(vertex, target[i], target[(i + 1) % len(target)]))
    return best


def obb_surface_distance(first: SceneObject, second: SceneObject) -> float:
    """Exact distance between two upright prisms. Raises ValueError if either object has no obb."""
    if first.obb is None or second.obb is None:
        raise ValueError("obb_surface_distance requires both objects to have a valid upright obb")
    horizontal = _rect_distance(first.obb.footprint, second.obb.footprint)
    a_y, a_h = first.obb.center[1], first.obb.half_extents[1]
    b_y, b_h = second.obb.center[1], second.obb.half_extents[1]
    vertical = max(0.0, (a_y - a_h) - (b_y + b_h), (b_y - b_h) - (a_y + a_h))
    return math.hypot(horizontal, vertical)


def surface_distance_with_method(
    first: SceneObject, second: SceneObject
) -> tuple[float, Literal["obb_upright", "aabb"]]:
    if first.obb is not None and second.obb is not None:
        return obb_surface_distance(first, second), "obb_upright"
    return aabb_surface_distance(first, second), "aabb"


def bbox_surface_distance(first: SceneObject, second: SceneObject) -> float:
    """OBB surface distance when both objects have a valid upright box, else AABB."""
    return surface_distance_with_method(first, second)[0]


def penetration_depth(first: SceneObject, second: SceneObject) -> float:
    """Minimum overlap over the separating axes (Y plus XZ axes); 0 when the boxes are separated."""
    if first.obb is not None and second.obb is not None:
        a_y, a_h = first.obb.center[1], first.obb.half_extents[1]
        b_y, b_h = second.obb.center[1], second.obb.half_extents[1]
        depths = [min(a_y + a_h, b_y + b_h) - max(a_y - a_h, b_y - b_h)]
        depths.extend(_rect_axis_overlaps(first.obb.footprint, second.obb.footprint))
    else:
        depths = [
            min(first.max[axis], second.max[axis]) - max(first.min[axis], second.min[axis]) for axis in range(3)
        ]
    smallest = min(depths)
    return smallest if smallest > 0 else 0.0


# ---------------------------------------------------------------------------
# Containment / contact / vertical / support predicates (task 3.13)
# Viewer-world axes: X right, Y up (vertical), Z forward; the horizontal plane is XZ.
# Every predicate has an `*_evidence` variant returning (result, RelationEvidence); the plain
# function returns only the result.
# ---------------------------------------------------------------------------
_PREDICATE_EPS: float = 1e-9  # float slack so values exactly on a tolerance boundary stay on the "inside" side


def _footprint_xz(obj: SceneObject) -> list[Point2]:
    """Counter-clockwise XZ footprint: the OBB rectangle, or the AABB rectangle as fallback."""
    if obj.obb is not None:
        polygon = [(float(x), float(z)) for x, z in obj.obb.footprint]
    else:
        polygon = [
            (obj.min[0], obj.min[2]),
            (obj.max[0], obj.min[2]),
            (obj.max[0], obj.max[2]),
            (obj.min[0], obj.max[2]),
        ]
    signed = sum(
        polygon[i][0] * polygon[(i + 1) % len(polygon)][1] - polygon[(i + 1) % len(polygon)][0] * polygon[i][1]
        for i in range(len(polygon))
    )
    return polygon if signed >= 0 else polygon[::-1]


def _footprint_center_xz(obj: SceneObject) -> Point2:
    if obj.obb is not None:
        return (obj.obb.center[0], obj.obb.center[2])
    return (obj.center[0], obj.center[2])


def _clip_convex(subject: list[Point2], clip: list[Point2]) -> list[Point2]:
    """Sutherland-Hodgman: clip `subject` against the convex counter-clockwise polygon `clip`."""
    output = list(subject)
    for i in range(len(clip)):
        if not output:
            break
        a, b = clip[i], clip[(i + 1) % len(clip)]

        def side(p: Point2, a: Point2 = a, b: Point2 = b) -> float:
            return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

        previous_input, output = output, []
        start = previous_input[-1]
        for end in previous_input:
            start_side, end_side = side(start), side(end)
            if end_side >= 0:
                if start_side < 0:
                    output.append(_edge_crossing(start, end, start_side, end_side))
                output.append(end)
            elif start_side >= 0:
                output.append(_edge_crossing(start, end, start_side, end_side))
            start = end
    return output


def _edge_crossing(start: Point2, end: Point2, start_side: float, end_side: float) -> Point2:
    t = start_side / (start_side - end_side)
    return (start[0] + t * (end[0] - start[0]), start[1] + t * (end[1] - start[1]))


def footprint_overlap_area(first: SceneObject, second: SceneObject) -> float:
    """Area (m^2) of the XZ footprint intersection (Sutherland-Hodgman clip + shoelace)."""
    clipped = _clip_convex(_footprint_xz(first), _footprint_xz(second))
    return polygon_area(clipped) if len(clipped) >= 3 else 0.0


def _box_corners(obj: SceneObject) -> list[Vec3]:
    """The 8 viewer-world corners of the object's OBB, or of its AABB when there is no OBB."""
    if obj.obb is not None:
        y_low = obj.obb.center[1] - obj.obb.half_extents[1]
        y_high = obj.obb.center[1] + obj.obb.half_extents[1]
        return [(x, y, z) for x, z in obj.obb.footprint for y in (y_low, y_high)]
    return [(x, y, z) for x in (obj.min[0], obj.max[0]) for y in (obj.min[1], obj.max[1]) for z in (obj.min[2], obj.max[2])]


def _local_offsets(reference: SceneObject, point: Vec3) -> tuple[float, float, float, Vec3]:
    """Offsets of `point` from the reference centre along its local axes, plus the half extents.

    OBB: (u, y, v) in the reference frame. AABB: plain (x, y, z) offsets from the centre.
    """
    if reference.obb is not None:
        box = reference.obb
        dx, dy, dz = point[0] - box.center[0], point[1] - box.center[1], point[2] - box.center[2]
        cos_yaw, sin_yaw = math.cos(box.yaw_rad), math.sin(box.yaw_rad)
        return (dx * cos_yaw + dz * sin_yaw, dy, -dx * sin_yaw + dz * cos_yaw, box.half_extents)
    half = (reference.dimensions[0] / 2, reference.dimensions[1] / 2, reference.dimensions[2] / 2)
    return (
        point[0] - reference.center[0],
        point[1] - reference.center[1],
        point[2] - reference.center[2],
        half,
    )


def _point_in_box(reference: SceneObject, point: Vec3, tolerance: float) -> bool:
    u, y, v, half = _local_offsets(reference, point)
    slack = tolerance + _PREDICATE_EPS
    return abs(u) <= half[0] + slack and abs(y) <= half[1] + slack and abs(v) <= half[2] + slack


def _same_object_evidence(subject: SceneObject, reference: SceneObject, predicate: str) -> RelationEvidence:
    return RelationEvidence(
        subject_id=subject.object_id,
        predicate=predicate,
        reference_id=reference.object_id,
        matched=False,
        geometry_method="aabb",
        fallback="same_object",
    )


def inside_evidence(
    subject: SceneObject, reference: SceneObject, tolerance: float = VERTICAL_RELATION_TOLERANCE
) -> tuple[bool, RelationEvidence]:
    if subject.object_id == reference.object_id:
        return False, _same_object_evidence(subject, reference, "inside")
    corners_inside = sum(1 for corner in _box_corners(subject) if _point_in_box(reference, corner, tolerance))
    center_inside = _point_in_box(reference, subject.center, tolerance)
    matched = corners_inside == 8  # centre containment is informational and never sufficient
    use_obb = reference.obb is not None
    return matched, RelationEvidence(
        subject_id=subject.object_id,
        predicate="inside",
        reference_id=reference.object_id,
        matched=matched,
        tolerance=tolerance,
        geometry_method="obb_upright" if use_obb else "aabb",
        fallback=None if use_obb else "obb_unavailable→aabb",
        measurements={"corners_inside": float(corners_inside), "center_inside": 1.0 if center_inside else 0.0},
    )


def inside(subject: SceneObject, reference: SceneObject, tolerance: float = VERTICAL_RELATION_TOLERANCE) -> bool:
    """True when all 8 subject corners lie in the reference's local box (within `tolerance`)."""
    return inside_evidence(subject, reference, tolerance)[0]


def touching_evidence(
    subject: SceneObject, reference: SceneObject
) -> tuple[Literal["touching", "intersecting", "separate"], RelationEvidence]:
    if subject.object_id == reference.object_id:
        return "separate", _same_object_evidence(subject, reference, "touching")
    distance, method = surface_distance_with_method(subject, reference)
    penetration = penetration_depth(subject, reference)
    result: Literal["touching", "intersecting", "separate"]
    if distance > CONTACT_TOLERANCE + _PREDICATE_EPS:
        result = "separate"
    elif penetration > PENETRATION_TOLERANCE + _PREDICATE_EPS:
        result = "intersecting"
    else:
        result = "touching"
    return result, RelationEvidence(
        subject_id=subject.object_id,
        predicate="touching",
        reference_id=reference.object_id,
        matched=result == "touching",
        distance=distance,
        distance_metric="bbox_surface",
        threshold=CONTACT_TOLERANCE,
        tolerance=PENETRATION_TOLERANCE,
        geometry_method=method,
        fallback=None if method == "obb_upright" else "obb_unavailable→aabb",
        measurements={"distance": distance, "penetration": penetration},
    )


def touching(subject: SceneObject, reference: SceneObject) -> Literal["touching", "intersecting", "separate"]:
    """Surface gap <= CONTACT_TOLERANCE with penetration <= PENETRATION_TOLERANCE is touching."""
    return touching_evidence(subject, reference)[0]


def above_below_evidence(
    subject: SceneObject, reference: SceneObject
) -> tuple[Literal["above", "below", "vertically_overlapping"], RelationEvidence]:
    if subject.object_id == reference.object_id:
        return "vertically_overlapping", _same_object_evidence(subject, reference, "above_below")
    tolerance = VERTICAL_RELATION_TOLERANCE + _PREDICATE_EPS
    above_gap = subject.min[1] - reference.max[1]
    below_gap = reference.min[1] - subject.max[1]
    is_above = above_gap >= -tolerance
    is_below = below_gap >= -tolerance
    result: Literal["above", "below", "vertically_overlapping"]
    if is_above and not is_below:
        result, vertical_gap = "above", above_gap
    elif is_below and not is_above:
        result, vertical_gap = "below", below_gap
    else:  # thin coplanar boxes satisfy both; mid-overlap satisfies neither
        result, vertical_gap = "vertically_overlapping", max(above_gap, below_gap)
    footprint_area = polygon_area(_footprint_xz(subject))
    ratio = footprint_overlap_area(subject, reference) / footprint_area if footprint_area > 0 else 0.0
    use_obb = subject.obb is not None and reference.obb is not None
    return result, RelationEvidence(
        subject_id=subject.object_id,
        predicate="above_below",
        reference_id=reference.object_id,
        matched=result != "vertically_overlapping",
        tolerance=VERTICAL_RELATION_TOLERANCE,
        geometry_method="obb_upright" if use_obb else "aabb",
        fallback=None if use_obb else "obb_unavailable→aabb",
        measurements={"vertical_gap": vertical_gap, "xz_overlap_ratio": ratio},
    )


def above_below(
    subject: SceneObject, reference: SceneObject
) -> Literal["above", "below", "vertically_overlapping"]:
    """Classify the subject against the reference along Y, within VERTICAL_RELATION_TOLERANCE."""
    return above_below_evidence(subject, reference)[0]


def _support_relation_evidence(
    subject: SceneObject,
    support: SceneObject,
    *,
    predicate: str,
    bottom_min: float,
    bottom_max: float,
) -> tuple[bool, RelationEvidence]:
    """Shared support test used for direct tabletop and nested/stacked objects.

    The subject bottom must fall inside the supplied viewer-world Y interval. In XZ,
    at least SUPPORT_FOOTPRINT_OVERLAP_MIN of the SUBJECT footprint must overlap the
    support footprint, and the subject footprint centre must also be over the support.
    Keeping the centre guard rejects marginal edge intersections; the overlap ratio
    prevents centre containment alone from admitting mostly unsupported objects.
    """
    if subject.object_id == support.object_id:
        return False, _same_object_evidence(subject, support, predicate)

    gap = subject.min[1] - support.max[1]
    subject_area = polygon_area(_footprint_xz(subject))
    overlap_area = footprint_overlap_area(subject, support)
    ratio = overlap_area / subject_area if subject_area > _GEOMETRY_EPSILON else 0.0
    center_supported = point_in_polygon(_footprint_center_xz(subject), _footprint_xz(support))
    vertical_supported = bottom_min - _PREDICATE_EPS <= subject.min[1] <= bottom_max + _PREDICATE_EPS
    overlap_supported = ratio + _PREDICATE_EPS >= SUPPORT_FOOTPRINT_OVERLAP_MIN
    matched = vertical_supported and overlap_supported and center_supported

    use_obb = subject.obb is not None and support.obb is not None
    method = "polygon_clip_xz"
    return matched, RelationEvidence(
        subject_id=subject.object_id,
        predicate=predicate,
        reference_id=support.object_id,
        matched=matched,
        tolerance=SUPPORT_FOOTPRINT_OVERLAP_MIN,
        geometry_method=method,
        fallback=None if use_obb else "obb_unavailable→aabb",
        measurements={
            "vertical_gap": gap,
            "bottom_y": subject.min[1],
            "support_bottom_min": bottom_min,
            "support_bottom_max": bottom_max,
            "footprint_overlap_area": overlap_area,
            "footprint_overlap_ratio": ratio,
            "footprint_overlap_threshold": SUPPORT_FOOTPRINT_OVERLAP_MIN,
            "center_supported": 1.0 if center_supported else 0.0,
            "vertical_supported": 1.0 if vertical_supported else 0.0,
            "overlap_supported": 1.0 if overlap_supported else 0.0,
        },
    )


def on_surface_evidence(subject: SceneObject, reference: SceneObject) -> tuple[bool, RelationEvidence]:
    """Evidence for the preserved direct on-surface AABB contract."""
    matched = on_surface(subject, reference)
    return matched, RelationEvidence(
        subject_id=subject.object_id,
        predicate="on_surface",
        reference_id=reference.object_id,
        matched=matched,
        tolerance=ON_SURFACE_VERTICAL_TOLERANCE,
        geometry_method="aabb",
        measurements={
            "vertical_gap": subject.min[1] - reference.max[1],
            "x_overlap": 1.0 if subject.min[0] < reference.max[0] and subject.max[0] > reference.min[0] else 0.0,
            "z_overlap": 1.0 if subject.min[2] < reference.max[2] and subject.max[2] > reference.min[2] else 0.0,
        },
    )


def on_top_of_evidence(subject: SceneObject, support: SceneObject) -> tuple[bool, RelationEvidence]:
    """Strict top-of predicate using the shared footprint and vertical support calculation."""
    top = support.max[1]
    return _support_relation_evidence(
        subject,
        support,
        predicate="on_top_of",
        bottom_min=top + SUPPORT_GAP_MIN,
        bottom_max=top + SUPPORT_GAP_MAX,
    )


def on_top_of(subject: SceneObject, support: SceneObject) -> bool:
    """True when vertical alignment, footprint overlap and centre support all pass."""
    return on_top_of_evidence(subject, support)[0]


def overlaps(first: SceneObject, second: SceneObject) -> bool:
    return all(
        first.min[index] <= second.max[index] and second.min[index] <= first.max[index]
        for index in range(3)
    )


# ---------------------------------------------------------------------------
# between / compare / directional (task 3.14)
# Viewer-world axes: X right, Y up (vertical), Z forward; the horizontal plane is XZ.
# front = +Z, behind = -Z. Camera direction is never an input.
# ---------------------------------------------------------------------------
BETWEEN_MAX_PAIRS: int = 400
_BETWEEN_DEGENERATE_LENGTH_SQ: float = 1e-6
COMPARE_LENGTH_BAND: float = 0.01  # m; lengths (height, width, depth, distance) closer than this are equal
COMPARE_RELATIVE_BAND: float = 0.01  # 1 %; areas and volumes closer than this are equal
DEGENERATE_DIMENSION_MAX: float = 0.02  # m; any dimension below this flags a planar object


def _between_evidence_stub(
    target: SceneObject, a: SceneObject, b: SceneObject, fallback: str | None, measurements: dict[str, float] | None = None
) -> RelationEvidence:
    return RelationEvidence(
        subject_id=target.object_id,
        predicate="between",
        reference_id=a.object_id,
        reference_b_id=b.object_id,
        matched=False,
        tolerance=BETWEEN_LATERAL_TOLERANCE,
        geometry_method="segment_projection_xz",
        fallback=fallback,
        measurements=measurements or {},
    )


def _half_extent_along(obj: SceneObject, axis: Point2) -> float:
    """Largest |dot(corner - centre, axis)| over the XZ footprint corners; `axis` must be a unit vector."""
    centre = _footprint_center_xz(obj)
    return max(abs((x - centre[0]) * axis[0] + (z - centre[1]) * axis[1]) for x, z in _footprint_xz(obj))


def between_evidence(
    target: SceneObject,
    a: SceneObject,
    b: SceneObject,
    use_extents: bool = False,
    tolerance: float = BETWEEN_LATERAL_TOLERANCE,
) -> tuple[bool, RelationEvidence]:
    """XZ projection of the target centre on segment A-B; see design.md "between"."""
    if target.object_id in (a.object_id, b.object_id):
        return False, _between_evidence_stub(target, a, b, "same_object")
    start, end, point = _footprint_center_xz(a), _footprint_center_xz(b), _footprint_center_xz(target)
    ux, uz = end[0] - start[0], end[1] - start[1]
    length_sq = ux * ux + uz * uz
    if length_sq < _BETWEEN_DEGENERATE_LENGTH_SQ:
        return False, _between_evidence_stub(target, a, b, "degenerate_segment")
    t = ((point[0] - start[0]) * ux + (point[1] - start[1]) * uz) / length_sq
    foot = (start[0] + t * ux, start[1] + t * uz)
    perpendicular = math.hypot(point[0] - foot[0], point[1] - foot[1])
    measurements: dict[str, float] = {"t": t, "perpendicular_distance": perpendicular, "t_min": 0.0, "t_max": 1.0}
    lateral = perpendicular
    t_min, t_max = 0.0, 1.0
    if use_extents:
        length = math.sqrt(length_sq)
        axis = (ux / length, uz / length)
        normal = (-axis[1], axis[0])
        t_min = _half_extent_along(a, axis) / length
        t_max = 1.0 - _half_extent_along(b, axis) / length
        r_perp = _half_extent_along(target, normal)
        lateral = perpendicular - r_perp
        measurements.update({"t_min": t_min, "t_max": t_max, "target_perpendicular_extent": r_perp})
        if t_min > t_max + _PREDICATE_EPS:
            return False, _between_evidence_stub(target, a, b, "references_overlap", measurements)
    matched = (
        t_min - _PREDICATE_EPS <= t <= t_max + _PREDICATE_EPS and lateral <= tolerance + _PREDICATE_EPS
    )
    evidence = _between_evidence_stub(target, a, b, None, measurements)
    evidence.matched = matched
    evidence.tolerance = tolerance
    evidence.distance = perpendicular
    evidence.distance_metric = None
    return matched, evidence


def between(
    target: SceneObject,
    a: SceneObject,
    b: SceneObject,
    use_extents: bool = False,
    tolerance: float = BETWEEN_LATERAL_TOLERANCE,
) -> bool:
    return between_evidence(target, a, b, use_extents, tolerance)[0]


def between_sets_evidence(
    target: SceneObject,
    references_a: list[SceneObject],
    references_b: list[SceneObject],
    use_extents: bool = False,
    tolerance: float = BETWEEN_LATERAL_TOLERANCE,
) -> tuple[bool, RelationEvidence]:
    """Any-pair matching over two reference sets. Evidence is the matching pair with the smallest d_perp.

    Raises ValueError when len(references_a) * len(references_b) exceeds BETWEEN_MAX_PAIRS.
    """
    if len(references_a) * len(references_b) > BETWEEN_MAX_PAIRS:
        raise ValueError(f"between reference sets exceed {BETWEEN_MAX_PAIRS} pairs")
    best_match: tuple[float, RelationEvidence] | None = None
    best_miss: tuple[float, RelationEvidence] | None = None
    for a in references_a:
        for b in references_b:
            if a.object_id == b.object_id:
                continue
            matched, evidence = between_evidence(target, a, b, use_extents, tolerance)
            d_perp = evidence.measurements.get("perpendicular_distance", math.inf)
            if matched and (best_match is None or d_perp < best_match[0]):
                best_match = (d_perp, evidence)
            elif not matched and (best_miss is None or d_perp < best_miss[0]):
                best_miss = (d_perp, evidence)
    if best_match is not None:
        return True, best_match[1]
    if best_miss is not None:
        return False, best_miss[1]
    return False, RelationEvidence(
        subject_id=target.object_id,
        predicate="between",
        reference_id=references_a[0].object_id if references_a else None,
        reference_b_id=references_b[0].object_id if references_b else None,
        matched=False,
        tolerance=tolerance,
        geometry_method="segment_projection_xz",
        fallback="no_reference_pairs",
    )


def between_sets(
    target: SceneObject,
    references_a: list[SceneObject],
    references_b: list[SceneObject],
    use_extents: bool = False,
    tolerance: float = BETWEEN_LATERAL_TOLERANCE,
) -> bool:
    return between_sets_evidence(target, references_a, references_b, use_extents, tolerance)[0]


_LENGTH_ATTRIBUTES = ("height", "width", "depth", "distance")


def _horizontal_dimensions(obj: SceneObject) -> tuple[float, float, bool]:
    """(width, depth, used_obb): OBB long/short footprint edges, else AABB X/Z extents."""
    if obj.obb is not None:
        return obj.obb.half_extents[0] * 2, obj.obb.half_extents[2] * 2, True
    return obj.dimensions[0], obj.dimensions[2], False


def _attribute_value(
    obj: SceneObject, spec: ComparisonSpec, by_id: dict[str, SceneObject]
) -> tuple[float, RelationEvidence]:
    """Value of `spec.attribute` for one object plus a partially filled evidence record."""
    width, depth, used_obb = _horizontal_dimensions(obj)
    height = obj.dimensions[1]
    degenerate = min(width, depth, height) < DEGENERATE_DIMENSION_MAX
    fallbacks: list[str] = []
    distance: float | None = None
    metric: Literal["center", "bbox_surface", "aabb_surface", "obb_surface"] | None = None
    method = "obb_upright" if used_obb else "aabb"
    attribute = spec.attribute
    if attribute == "height":
        value = height
    elif attribute == "width":
        value = width
    elif attribute == "depth":
        value = depth
    elif attribute == "footprint_area":
        value = width * depth
    elif attribute == "volume":
        value = width * depth * height
        if degenerate:
            fallbacks.append("degenerate_dimension")
    else:  # distance
        other = by_id.get(spec.distance_to_id) if spec.distance_to_id else None
        if other is None:
            raise ValueError("compare by distance requires distance_to_id naming a known object")
        metric = spec.distance_metric
        if metric == "center":
            distance, method = center_distance(obj, other), "center"
        elif metric == "aabb_surface":
            distance, method = aabb_surface_distance(obj, other), "aabb"
        elif metric == "obb_surface":
            distance, method = obb_surface_distance(obj, other), "obb_upright"
        else:
            distance, method = surface_distance_with_method(obj, other)
            if method == "aabb":
                fallbacks.append("obb_unavailable→aabb")
        value = distance
    if attribute in ("width", "depth", "footprint_area", "volume") and not used_obb:
        fallbacks.insert(0, "aabb_dimensions")
    evidence = RelationEvidence(
        subject_id=obj.object_id,
        predicate="compare",
        reference_id=spec.distance_to_id if attribute == "distance" else spec.reference_id,
        matched=False,
        distance=distance,
        distance_metric=metric,
        geometry_method=method,
        fallback="; ".join(fallbacks) if fallbacks else None,
        measurements={"value": value, "degenerate_dimension": 1.0 if degenerate else 0.0},
    )
    return value, evidence


def _values_equal(first: float, second: float, attribute: str) -> bool:
    if attribute in _LENGTH_ATTRIBUTES:
        return abs(first - second) <= COMPARE_LENGTH_BAND + _PREDICATE_EPS
    return abs(first - second) <= COMPARE_RELATIVE_BAND * max(abs(first), abs(second)) + _PREDICATE_EPS


def compare_evidence(
    subjects: list[SceneObject], spec: ComparisonSpec, by_id: dict[str, SceneObject]
) -> tuple[list[tuple[SceneObject, float]], list[RelationEvidence]]:
    """Compare subjects on one attribute.

    greater/less: subjects strictly greater/less than the reference object `spec.reference_id`
    (values inside the equality band are `equal` and excluded). max/min: every subject equal, within the
    band, to the extreme value. Results are ordered best-first, ties by object_id. Evidence is returned for
    every subject with `matched` set and `measurements["equal"]` marking band ties.
    """
    values: list[tuple[SceneObject, float, RelationEvidence]] = [
        (obj, *_attribute_value(obj, spec, by_id)) for obj in subjects
    ]
    descending = spec.op in ("greater", "max")
    sign = 1.0 if descending else -1.0
    reference_value: float | None = None
    if spec.op in ("greater", "less"):
        reference = by_id.get(spec.reference_id) if spec.reference_id else None
        if reference is None:
            raise ValueError(f"compare op '{spec.op}' requires reference_id naming a known object")
        reference_value = _attribute_value(reference, spec, by_id)[0]
        extreme: float | None = None
    else:
        extreme = max((sign * value for _, value, _ in values), default=None)
    results: list[tuple[SceneObject, float]] = []
    evidences: list[RelationEvidence] = []
    for obj, value, evidence in values:
        if reference_value is not None:
            equal = _values_equal(value, reference_value, spec.attribute)
            matched = not equal and sign * (value - reference_value) > 0
            evidence.measurements["reference_value"] = reference_value
        else:
            assert extreme is not None
            equal = False
            matched = _values_equal(value, sign * extreme, spec.attribute)
        evidence.matched = matched
        evidence.measurements["equal"] = 1.0 if equal else 0.0
        evidences.append(evidence)
        if matched:
            results.append((obj, value))
    if reference_value is None and len(results) > 1:  # several subjects tie for the extreme
        for evidence in evidences:
            if evidence.matched:
                evidence.measurements["equal"] = 1.0
    results.sort(key=lambda pair: (-sign * pair[1], pair[0].object_id))
    return results, evidences


def compare(
    subjects: list[SceneObject], spec: ComparisonSpec, by_id: dict[str, SceneObject]
) -> list[tuple[SceneObject, float]]:
    return compare_evidence(subjects, spec, by_id)[0]


def directional_evidence(
    subject: SceneObject,
    reference: SceneObject,
    direction: str,
    frame: Literal["world", "object"] = "world",
    dead_zone: float = DIRECTION_DEAD_ZONE,
) -> tuple[bool, RelationEvidence]:
    """Centre-to-centre direction test in the world frame or the reference's explicit facing frame."""
    if direction not in ("left", "right", "above", "below", "front", "behind"):
        raise ValueError(f"unknown direction: {direction}")
    if frame not in ("world", "object"):
        raise ValueError(f"unknown frame: {frame}")
    if subject.object_id == reference.object_id:
        return False, _same_object_evidence(subject, reference, "directional")
    dx = subject.center[0] - reference.center[0]
    dy = subject.center[1] - reference.center[1]
    dz = subject.center[2] - reference.center[2]
    fallback: str | None = None
    right, front = dx, dz
    facing_norm = math.hypot(*reference.facing) if reference.facing is not None else 0.0
    if frame == "object":
        if reference.facing is not None and facing_norm > _GEOMETRY_EPSILON:
            fx, fz = reference.facing[0] / facing_norm, reference.facing[1] / facing_norm
            right = dx * fz - dz * fx  # r = (f_z, 0, -f_x)
            front = dx * fx + dz * fz
        else:
            fallback = "no_facing→world_frame"
    slack = dead_zone + _PREDICATE_EPS
    matched = {
        "right": right > slack,
        "left": right < -slack,
        "above": dy > slack,
        "below": dy < -slack,
        "front": front > slack,
        "behind": front < -slack,
    }[direction]
    used_frame = "object" if frame == "object" and fallback is None else "world"
    return matched, RelationEvidence(
        subject_id=subject.object_id,
        predicate="directional",
        reference_id=reference.object_id,
        matched=matched,
        tolerance=dead_zone,
        geometry_method="center",
        fallback=fallback,
        measurements={
            "right_offset": right,
            "up_offset": dy,
            "front_offset": front,
            "object_frame": 1.0 if used_frame == "object" else 0.0,
        },
    )


def directional(
    subject: SceneObject,
    reference: SceneObject,
    direction: str,
    frame: Literal["world", "object"] = "world",
    dead_zone: float = DIRECTION_DEAD_ZONE,
) -> bool:
    """World frame: right +X, left -X, above +Y, below -Y, front +Z, behind -Z. Offsets inside the dead zone match nothing."""
    return directional_evidence(subject, reference, direction, frame, dead_zone)[0]


def on_surface(subject: SceneObject, reference: SceneObject) -> bool:
    """True when the subject rests on the reference top using the legacy AABB overlap contract.

    ``on_top_of`` is the stricter OBB/polygon support predicate. The public
    ``on_surface`` query intentionally preserves the existing demo behaviour:
    closed Y gap [0, tolerance] and strict AABB XZ overlap.
    """
    if subject.object_id == reference.object_id:
        return False
    bottom_y = subject.min[1]
    top_y = reference.max[1]
    if not top_y - _PREDICATE_EPS <= bottom_y <= top_y + ON_SURFACE_VERTICAL_TOLERANCE + _PREDICATE_EPS:
        return False
    return (
        subject.min[0] < reference.max[0]
        and subject.max[0] > reference.min[0]
        and subject.min[2] < reference.max[2]
        and subject.max[2] > reference.min[2]
    )


def surface_stack_details(reference: SceneObject, objects: list[SceneObject]) -> dict[str, tuple[int, SceneObject]]:
    """Return each carried object as ``id -> (stack level, immediate supporting object)``.

    Objects are processed from low to high. A candidate is attached to the deepest
    already-carried object that geometrically supports it; only when no such parent
    exists is it attached directly to the requested reference. This prevents a bowl
    or fruit sitting on a tray from also being misclassified as directly on the table
    merely because its bounding box is still within the table's vertical tolerance.
    """
    others = sorted(
        (obj for obj in objects if obj.object_id != reference.object_id),
        key=lambda obj: (obj.min[1], obj.object_id),
    )
    details: dict[str, tuple[int, SceneObject]] = {}
    objects_by_id = {obj.object_id: obj for obj in others}

    for item in others:
        possible_parents: list[tuple[int, float, float, str, SceneObject]] = []
        # Only previously established members can support a nested member. The strict
        # bottom-height ordering prevents cycles between overlapping annotations.
        for support_id, (support_level, _) in details.items():
            support = objects_by_id[support_id]
            if support.min[1] >= item.min[1] - _PREDICATE_EPS:
                continue
            matched, _ = _support_relation_evidence(
                item,
                support,
                predicate="on_top_of",
                bottom_min=support.min[1] - CONTACT_TOLERANCE,
                bottom_max=support.max[1] + STACK_GAP_MAX,
            )
            if matched:
                support_area = polygon_area(_footprint_xz(support))
                possible_parents.append((support_level, support.min[1], -support_area, support_id, support))

        if possible_parents:
            # Prefer the deepest known support; ties prefer the higher and then smaller
            # footprint, which is usually the most specific containing/supporting object.
            _, _, _, parent_id, parent = max(possible_parents, key=lambda entry: entry[:4])
            parent_level = details[parent_id][0]
            details[item.object_id] = (parent_level + 1, parent)
            continue

        if on_surface(item, reference):
            details[item.object_id] = (1, reference)

    return details


def surface_stack(reference: SceneObject, objects: list[SceneObject]) -> dict[str, int]:
    """Compatibility view: object_id -> level (1 = directly on reference, 2+ = nested/stacked)."""
    return {object_id: level for object_id, (level, _) in surface_stack_details(reference, objects).items()}


def carried_evidence(
    predicate: str,
    subject: SceneObject,
    reference: SceneObject,
    level: int,
    supporter: SceneObject | None = None,
) -> RelationEvidence:
    """Evidence for a carried item, measured against its immediate support while retaining the root reference."""
    actual_support = supporter or reference
    if level <= 1:
        matched, measured = on_surface_evidence(subject, actual_support)
    else:
        matched, measured = _support_relation_evidence(
            subject,
            actual_support,
            predicate="on_top_of",
            bottom_min=actual_support.min[1] - CONTACT_TOLERANCE,
            bottom_max=actual_support.max[1] + STACK_GAP_MAX,
        )
    measurements = dict(measured.measurements)
    measurements["stack_level"] = float(level)
    if actual_support.object_id != reference.object_id:
        measurements["root_vertical_gap"] = subject.min[1] - reference.max[1]
    return RelationEvidence(
        subject_id=subject.object_id,
        predicate=predicate,
        reference_id=reference.object_id,
        reference_b_id=actual_support.object_id if actual_support.object_id != reference.object_id else None,
        matched=matched,
        tolerance=SUPPORT_FOOTPRINT_OVERLAP_MIN,
        geometry_method=measured.geometry_method,
        fallback=measured.fallback,
        measurements=measurements,
    )


def stack_split(edges: list[RelationEvidence]) -> tuple[int, int]:
    """(directly on the reference, stacked on or in another carried object), counting each subject once."""
    levels: dict[str, float] = {}
    for edge in edges:
        level = edge.measurements.get("stack_level", 1.0)
        levels[edge.subject_id] = min(level, levels.get(edge.subject_id, level))
    direct = sum(1 for level in levels.values() if level <= 1.0)
    return direct, len(levels) - direct


def stack_split(edges: list[RelationEvidence]) -> tuple[int, int]:
    """(directly on the reference, stacked on or in another carried object), counting each subject once."""
    levels: dict[str, float] = {}
    for edge in edges:
        level = edge.measurements.get("stack_level", 1.0)
        levels[edge.subject_id] = min(level, levels.get(edge.subject_id, level))
    direct = sum(1 for level in levels.values() if level <= 1.0)
    return direct, len(levels) - direct


def _around_within(
    candidates: list[SceneObject], reference: SceneObject, radius: float, dead_zone: float
) -> list[tuple[SceneObject, float, float]]:
    """Shared by `around` and `around_evidence` so they cannot diverge.

    Returns (candidate, surface distance, XZ angle in [0, 360)) for every candidate with
    dead_zone < distance <= radius. The reference itself is excluded.
    """
    within: list[tuple[SceneObject, float, float]] = []
    for candidate in candidates:
        if candidate.object_id == reference.object_id:
            continue
        distance = bbox_surface_distance(candidate, reference)
        if dead_zone < distance <= radius:
            angle = (
                math.degrees(
                    math.atan2(candidate.center[2] - reference.center[2], candidate.center[0] - reference.center[0])
                )
                % 360.0
            )
            within.append((candidate, distance, angle))
    return within


def _circular_gaps(angles_deg: list[float]) -> list[float]:
    """Gaps between consecutive sorted angles incl. the wrap-around gap; [360.0] for one angle, [] for none."""
    angles = sorted(angles_deg)
    if not angles:
        return []
    gaps = [angles[i + 1] - angles[i] for i in range(len(angles) - 1)]
    gaps.append(angles[0] + 360.0 - angles[-1])
    return gaps


def around(
    candidates: list[SceneObject], reference: SceneObject, radius: float = AROUND_DEFAULT_RADIUS, dead_zone: float = 0.0
) -> list[SceneObject]:
    """Return candidates that are around the reference object within a radius and angular coverage >= 180 degrees.

    Viewer-world axes: the horizontal plane is XZ, so angles are atan2(dz, dx). Y (vertical) is never used.
    """
    within = _around_within(candidates, reference, radius, dead_zone)

    # If only one or no candidate within radius, return empty list
    if len(within) <= 1:
        return []

    circular_gaps = _circular_gaps([angle for _, _, angle in within])
    angular_coverage = 360.0 - max(circular_gaps)
    if angular_coverage >= 180.0:
        return [candidate for candidate, _, _ in within]

    return []


def around_evidence(
    candidates: list[SceneObject], reference: SceneObject, radius: float = AROUND_DEFAULT_RADIUS, dead_zone: float = 0.0
) -> dict[str, Any]:
    """Evidence behind `around`, using the same radius / dead-zone filter.

    Returns {"candidates": [{object_id, distance, angle_deg}] for candidates within the radius, "angular_coverage",
    "largest_gap_deg", "circular_gaps", "classification", "radius", "dead_zone"}. classification is
    "not_near" (no candidate within the radius), "near_one_side" (within radius, coverage < 180) or "around"
    (within radius, coverage >= 180). With fewer than 2 candidates coverage is 0.0 and the largest gap 360.0.
    `around(...)` is non-empty exactly when the classification is "around".
    """
    within = _around_within(candidates, reference, radius, dead_zone)
    gaps = _circular_gaps([angle for _, _, angle in within])
    largest_gap = max(gaps) if gaps else 360.0
    coverage = 360.0 - largest_gap
    classification: Literal["not_near", "near_one_side", "around"]
    if not within:
        classification = "not_near"
    elif len(within) >= 2 and coverage >= 180.0:
        classification = "around"
    else:
        classification = "near_one_side"
    return {
        "candidates": [
            {"object_id": candidate.object_id, "distance": distance, "angle_deg": angle}
            for candidate, distance, angle in within
        ],
        "angular_coverage": coverage,
        "largest_gap_deg": largest_gap,
        "circular_gaps": gaps,
        "classification": classification,
        "radius": radius,
        "dead_zone": dead_zone,
    }


# Scene id reported for a flat `<root>/public/assets/{labels,structure}.json` layout when none is configured.
LEGACY_FLAT_SCENE_ID: str = "0001_839920"
_CATALOG_FILES: tuple[str, str] = ("labels.json", "structure.json")


class AmbiguousSceneError(ValueError):
    """Several scene folders hold a catalog and no scene id was configured to choose between them."""


@dataclass(frozen=True)
class CatalogLocation:
    """Where a scene catalog was found: `scene_id` and the two files `load_catalog` reads and hashes."""

    scene_id: str
    labels_path: Path
    structure_path: Path
    layout: Literal["scene", "flat"]


def _has_catalog(directory: Path) -> bool:
    return all((directory / name).is_file() for name in _CATALOG_FILES)


def resolve_catalog(
    root: Path,
    scene_id: str | None = None,
    flat_scene_id: str = LEGACY_FLAT_SCENE_ID,
) -> CatalogLocation:
    """Locate labels.json + structure.json under `<root>/public/assets`.

    With a `scene_id`: `<assets>/<scene_id>/` first, then the legacy flat `<assets>/` layout (reported as
    `scene_id`). Without one: the flat layout first (reported as `flat_scene_id`), then auto-detection: the
    single sub-folder of `<assets>` holding both files is used and its name is the scene id. Several such
    folders raise `AmbiguousSceneError` (set SPATIAL_RAG_SCENE_ID to pick one). When nothing is found a
    `FileNotFoundError` lists every path tried.
    """
    assets = root / "public" / "assets"
    if scene_id is not None and (not scene_id or scene_id in {".", ".."} or "/" in scene_id or "\\" in scene_id):
        raise ValueError(f"Invalid scene id {scene_id!r}: it must be a single folder name.")
    scene_dir = assets / scene_id if scene_id else None
    if scene_dir is not None and _has_catalog(scene_dir):
        return CatalogLocation(scene_id or "", scene_dir / _CATALOG_FILES[0], scene_dir / _CATALOG_FILES[1], "scene")
    if _has_catalog(assets):
        return CatalogLocation(scene_id or flat_scene_id, assets / _CATALOG_FILES[0], assets / _CATALOG_FILES[1], "flat")

    tried = [(scene_dir or assets) / name for name in _CATALOG_FILES] if scene_dir else []
    tried += [assets / name for name in _CATALOG_FILES]
    if scene_id is None:
        folders = sorted(path for path in assets.iterdir() if path.is_dir()) if assets.is_dir() else []
        candidates = [folder for folder in folders if _has_catalog(folder)]
        if len(candidates) == 1:
            folder = candidates[0]
            return CatalogLocation(folder.name, folder / _CATALOG_FILES[0], folder / _CATALOG_FILES[1], "scene")
        if len(candidates) > 1:
            names = ", ".join(folder.name for folder in candidates)
            raise AmbiguousSceneError(
                f"Several scene folders under {assets} contain {' and '.join(_CATALOG_FILES)}: {names}. "
                "Set SPATIAL_RAG_SCENE_ID to choose one."
            )
        tried += [folder / name for folder in folders for name in _CATALOG_FILES]
    listing = "\n".join(f"  {path}" for path in tried)
    raise FileNotFoundError(f"Scene catalog not found under {assets}. Paths tried:\n{listing}")


def catalog_paths(root: Path, scene_id: str | None = None) -> tuple[Path, Path]:
    """(labels.json, structure.json) paths read by `load_catalog`; also the inputs of the catalog hash."""
    location = resolve_catalog(root, scene_id)
    return location.labels_path, location.structure_path


def load_catalog(
    source: Path | CatalogLocation, scene_id: str | None = None
) -> tuple[list[SceneObject], list[SceneRoom], list[str]]:
    """Load objects, rooms and warnings from a project root (resolved via `resolve_catalog`) or a location."""
    location = source if isinstance(source, CatalogLocation) else resolve_catalog(source, scene_id)
    labels_path, structure_path = location.labels_path, location.structure_path
    labels: list[dict[str, Any]] = json.loads(labels_path.read_text(encoding="utf-8"))
    structure: dict[str, Any] = json.loads(structure_path.read_text(encoding="utf-8"))
    warnings: list[str] = []
    rooms: list[SceneRoom] = []
    for index, room in enumerate(structure.get("rooms", []), 1):
        profile = room.get("profile", [])
        polygon = [(float(point[0]), -float(point[1])) for point in profile]
        rooms.append(SceneRoom(room_id=f"room_{index:03d}", polygon=polygon, area=polygon_area(polygon)))

    objects: list[SceneObject] = []
    for index, record in enumerate(labels):
        corners = record.get("bounding_box")
        object_id = str(record.get("ins_id", ""))
        if not object_id and record.get("label", "").strip().lower() == "room":
            continue
        if not object_id or not isinstance(corners, list) or len(corners) != 8:
            warnings.append(f"Skipped malformed label record at index {index}.")
            continue
        try:
            viewer_corners = [source_to_viewer(point) for point in corners]
        except (KeyError, TypeError, ValueError):
            warnings.append(f"Skipped malformed label record {object_id}.")
            continue
        minimum = tuple(min(point[axis] for point in viewer_corners) for axis in range(3))
        maximum = tuple(max(point[axis] for point in viewer_corners) for axis in range(3))
        center = tuple((minimum[axis] + maximum[axis]) / 2 for axis in range(3))
        dimensions = tuple(maximum[axis] - minimum[axis] for axis in range(3))
        room_id = next(
            (room.room_id for room in rooms if point_in_polygon((center[0], center[2]), room.polygon)),
            None,
        )
        obb = build_upright_box(viewer_corners)
        if obb is None:
            warnings.append(f"Object {object_id} does not form an upright box; using AABB fallback.")
        objects.append(
            SceneObject(
                object_id=object_id,
                label=str(record["label"]).strip().lower(),
                source_corners=corners,
                min=minimum,
                max=maximum,
                center=center,
                dimensions=dimensions,
                volume=math.prod(dimensions),
                room_id=room_id,
                obb=obb,
            )
        )
    return objects, rooms, warnings


# --- Seating analysis (design.md "analyse_seating") -------------------------------------------------

_SIDE_KEYS: tuple[str, ...] = ("+u", "-u", "+v", "-v", "corner")
_SOFA_LABEL = "multi person sofa"


def _table_frame(table: SceneObject) -> tuple[Point2, Point2, float, float, bool]:
    """Return (u_hat, v_hat, hu, hv, used_obb) for the table's horizontal frame in XZ.

    u is the long axis and v the short axis (hu >= hv). Without a valid obb the AABB X/Z axes are used,
    with the longer one as u; the caller records this as a disclosed fallback.
    """
    if table.obb is not None:
        yaw = table.obb.yaw_rad
        u_hat: Point2 = (math.cos(yaw), math.sin(yaw))
        v_hat: Point2 = (-math.sin(yaw), math.cos(yaw))
        return u_hat, v_hat, table.obb.half_extents[0], table.obb.half_extents[2], True
    half_x, half_z = table.dimensions[0] / 2, table.dimensions[2] / 2
    if half_x >= half_z:
        return (1.0, 0.0), (0.0, 1.0), half_x, half_z, False
    return (0.0, 1.0), (1.0, 0.0), half_z, half_x, False


def _assign_side(
    seat: SceneObject, table: SceneObject, corner_ratio: float = SEATING_CORNER_RATIO
) -> tuple[str, float, float]:
    """Classify which side of the table a seat is on, in the table's local XZ frame.

    Returns (side, a, b) with a = dot(delta, u_hat) / hu and b = dot(delta, v_hat) / hv, where delta is
    seat.center - table.center in XZ. side is one of "+u", "-u", "+v", "-v", "corner".
    """
    u_hat, v_hat, hu, hv, _ = _table_frame(table)
    dx = seat.center[0] - table.center[0]
    dz = seat.center[2] - table.center[2]
    a = (dx * u_hat[0] + dz * u_hat[1]) / max(hu, _GEOMETRY_EPSILON)
    b = (dx * v_hat[0] + dz * v_hat[1]) / max(hv, _GEOMETRY_EPSILON)
    if abs(a) > corner_ratio * abs(b):
        return ("+u" if a > 0 else "-u"), a, b
    if abs(b) > corner_ratio * abs(a):
        return ("+v" if b > 0 else "-v"), a, b
    return "corner", a, b


def _classify_pattern(
    chair_count: int,
    side_counts: dict[str, int],
    aspect: float,
    angular_coverage_deg: float,
) -> str:
    """Apply the design.md pattern rules 1-8; the first matching rule wins."""
    if chair_count == 0:
        return "no_seating"
    if aspect <= SEATING_SQUARE_ASPECT_MAX and chair_count >= 4 and angular_coverage_deg >= 270.0:
        return "surrounding"
    if side_counts.get("corner", 0) > chair_count / 2:
        return "irregular"
    occupied = {side for side in ("+u", "-u", "+v", "-v") if side_counts.get(side, 0) >= 1}
    k = len(occupied)
    if k == 1:
        return "one_sided"
    if k == 2 and (occupied == {"+u", "-u"} or occupied == {"+v", "-v"}):
        return "two_sided"
    if k == 3:
        return "three_sided"
    if k == 4:
        return "four_sided"
    return "irregular"


def _angular_gap_stats(angles_deg: list[float]) -> tuple[float, float]:
    """Return (angular_coverage_deg, largest_gap_deg) for XZ angles; (0.0, 360.0) with fewer than 2 angles."""
    if len(angles_deg) < 2:
        return 0.0, 360.0
    angles = sorted(angles_deg)
    gaps = [angles[i + 1] - angles[i] for i in range(len(angles) - 1)]
    gaps.append(angles[0] + 360.0 - angles[-1])
    largest = max(gaps)
    return 360.0 - largest, largest


def analyse_seating(
    objects: list[SceneObject], evidence: list[RelationEvidence] | None = None
) -> list[SeatingResult]:
    """Group chairs and sofas by table and classify each table's seating pattern.

    Viewer-world axes: horizontal plane is XZ, angles are atan2(dz, dx). Seats within
    SEATING_CHAIR_TABLE_RADIUS (surface distance) are candidates; a seat whose best table is not unique
    within SEATING_AMBIGUITY_TOLERANCE is ambiguous and is never counted. If `evidence` is a list, one
    RelationEvidence(predicate="seated_at") per confirmed or ambiguous seat-table pair is appended to it.
    """
    tables: dict[str, SceneObject] = {}
    seats: dict[str, SceneObject] = {}
    for obj in objects:
        label = obj.label.strip().lower()
        if label.startswith("table"):
            tables.setdefault(obj.object_id, obj)
        elif label.startswith("chair") or label == _SOFA_LABEL:
            seats.setdefault(obj.object_id, obj)

    confirmed: dict[str, list[tuple[SceneObject, float, str]]] = {table_id: [] for table_id in tables}
    ambiguous: dict[str, dict[str, list[SeatCandidate]]] = {table_id: {} for table_id in tables}
    pairs: list[tuple[SceneObject, SceneObject, float, str, bool]] = []  # seat, table, d, method, is_ambiguous

    for seat_id in sorted(seats):
        seat = seats[seat_id]
        candidates: list[tuple[str, float, str]] = []
        for table_id in sorted(tables):
            # The AABB gap never exceeds the OBB gap, so a table outside the radius by AABB is outside by OBB.
            if aabb_surface_distance(seat, tables[table_id]) > SEATING_CHAIR_TABLE_RADIUS + _GEOMETRY_EPSILON:
                continue
            distance, method = surface_distance_with_method(seat, tables[table_id])
            if distance <= SEATING_CHAIR_TABLE_RADIUS:
                candidates.append((table_id, distance, method))
        if not candidates:
            continue
        d_min = min(distance for _, distance, _ in candidates)
        tied = [c for c in candidates if c[1] - d_min <= SEATING_AMBIGUITY_TOLERANCE + 1e-9]
        if len(tied) == 1:
            table_id, distance, method = tied[0]
            confirmed[table_id].append((seat, distance, method))
            pairs.append((seat, tables[table_id], distance, method, False))
        else:
            options = [SeatCandidate(object_id=table_id, distance=distance) for table_id, distance, _ in tied]
            for table_id, distance, method in tied:
                ambiguous[table_id][seat_id] = list(options)
                pairs.append((seat, tables[table_id], distance, method, True))

    results: list[SeatingResult] = []
    for table_id, table in tables.items():
        members = confirmed[table_id]
        chairs = sorted(
            (m for m in members if not m[0].label.strip().lower() == _SOFA_LABEL), key=lambda m: m[0].object_id
        )
        sofas = sorted(
            (m for m in members if m[0].label.strip().lower() == _SOFA_LABEL), key=lambda m: m[0].object_id
        )
        _, _, hu, hv, _ = _table_frame(table)
        aspect = hu / max(hv, _GEOMETRY_EPSILON)

        angles = [
            math.degrees(math.atan2(seat.center[2] - table.center[2], seat.center[0] - table.center[0])) % 360.0
            for seat, _, _ in chairs
        ]
        coverage, largest_gap = _angular_gap_stats(angles)

        side_counts = {key: 0 for key in _SIDE_KEYS}
        for seat, _, _ in chairs:
            side_counts[_assign_side(seat, table)[0]] += 1

        pattern = _classify_pattern(len(chairs), side_counts, aspect, coverage)
        all_obb = bool(members) and all(method == "obb_upright" for _, _, method in members)
        results.append(
            SeatingResult(
                table_id=table_id,
                table_label=table.label,
                chair_ids=[seat.object_id for seat, _, _ in chairs],
                sofa_ids=[seat.object_id for seat, _, _ in sofas],
                ambiguous_seat_ids=ambiguous[table_id],
                chair_count=len(chairs),
                pattern=pattern,  # type: ignore[arg-type]
                distances={seat.object_id: distance for seat, distance, _ in chairs + sofas},
                distance_metric="obb_surface" if all_obb else "bbox_surface",
                angular_coverage_deg=coverage,
                largest_gap_deg=largest_gap,
                side_counts=side_counts,
            )
        )

    if evidence is not None:
        for seat, table, distance, method, is_ambiguous in pairs:
            side, a, b = _assign_side(seat, table)
            angle = math.degrees(math.atan2(seat.center[2] - table.center[2], seat.center[0] - table.center[0])) % 360.0
            fallback = "ambiguous" if is_ambiguous else ("obb_unavailable→aabb" if method == "aabb" else None)
            evidence.append(
                RelationEvidence(
                    subject_id=seat.object_id,
                    predicate="seated_at",
                    reference_id=table.object_id,
                    matched=not is_ambiguous,
                    distance=distance,
                    distance_metric="obb_surface" if method == "obb_upright" else "bbox_surface",
                    threshold=SEATING_CHAIR_TABLE_RADIUS,
                    tolerance=SEATING_AMBIGUITY_TOLERANCE,
                    geometry_method=method,
                    fallback=fallback,
                    measurements={"angle_deg": angle, "a": a, "b": b},
                )
            )

    results.sort(key=lambda result: (-result.chair_count, result.table_id))
    return results
