"""Consolidated synthetic geometry suite (task 3.19): gap-fillers on top of tasks 3.3-3.18.

Covers fixtures, Property 15 (transform agreement), and positive / negative / boundary cases for distance,
containment, contact, support, direction, between, comparisons, composed plans and seating that the
per-task test files do not already exercise. Randomised checks use a seeded `random.Random` with
`pytest.mark.parametrize` (no hypothesis). Real-scene tests assert structure and ID membership only and
skip when the catalog files are not found.

Viewer-world axes everywhere: X right, Y up (vertical), Z forward; the horizontal plane is XZ.
"""

from __future__ import annotations

import json
import math
import random
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models import ComparisonSpec, QueryResponse, SceneObject
from app.planner import execute_steps, parse_steps, run_composed_plan
from app.spatial import (
    BETWEEN_LATERAL_TOLERANCE,
    CONTACT_TOLERANCE,
    DIRECTION_DEAD_ZONE,
    PENETRATION_TOLERANCE,
    SUPPORT_GAP_MAX,
    SUPPORT_GAP_MIN,
    aabb_surface_distance,
    above_below,
    analyse_seating,
    bbox_surface_distance,
    between,
    between_evidence,
    center_distance,
    compare,
    directional,
    inside,
    load_catalog,
    obb_surface_distance,
    on_top_of,
    penetration_depth,
    source_to_viewer,
    touching,
)
from fixtures_geometry import (
    load_real_catalog,
    make_box,
    make_catalog,
    make_table_with_chairs,
    rot_y,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


# =====================================================================================================
# Fixtures: make_catalog and the make_box <-> load_catalog contract
# =====================================================================================================


def test_make_catalog_accepts_tuples_dicts_and_prebuilt_objects():
    prebuilt = make_box("pre", "lamp", (5.0, 0.5, 5.0), (0.3, 1.0, 0.3))
    objects, by_id = make_catalog(
        [
            ("a", "table", (0.0, 0.4, 0.0), (1.0, 0.8, 1.0)),
            ("b", "chair", (2.0, 0.4, 0.0), (0.5, 0.8, 0.5), 30.0),
            {"object_id": "c", "label": "window", "center": (0.0, 1.5, 4.0), "size": (1.0, 1.0, 0.1)},
            prebuilt,
        ]
    )
    assert [o.object_id for o in objects] == ["a", "b", "c", "pre"]
    assert by_id["pre"] is prebuilt and all(by_id[o.object_id] is o for o in objects)
    assert by_id["b"].obb is not None and by_id["b"].obb.yaw_rad == pytest.approx(math.radians(30.0))


def test_make_catalog_rejects_duplicate_ids_and_allows_empty():
    with pytest.raises(ValueError):
        make_catalog([("a", "x", (0, 0, 0), (1, 1, 1)), ("a", "y", (3, 0, 0), (1, 1, 1))])
    assert make_catalog([]) == ([], {})


@pytest.mark.parametrize("yaw_deg", [0.0, 25.0, 90.0])
def test_make_box_matches_load_catalog_single_transform(tmp_path, yaw_deg):
    """The fixture's AABB/OBB equal what load_catalog derives from the same source corners."""
    original = make_box("o1", "Table", (1.0, 0.5, -2.0), (2.0, 1.0, 1.0), yaw_deg)
    assets = tmp_path / "public" / "assets"
    assets.mkdir(parents=True)
    labels = [{"ins_id": "o1", "label": "Table", "bounding_box": original.source_corners}]
    (assets / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
    (assets / "structure.json").write_text(json.dumps({"rooms": []}), encoding="utf-8")
    objects, rooms, warnings = load_catalog(tmp_path)
    assert warnings == [] and rooms == [] and len(objects) == 1
    loaded = objects[0]
    assert loaded.min == pytest.approx(original.min) and loaded.max == pytest.approx(original.max)
    assert loaded.obb is not None and original.obb is not None
    assert loaded.obb.center == pytest.approx(original.obb.center)
    assert loaded.obb.half_extents == pytest.approx(original.obb.half_extents)
    assert loaded.obb.yaw_rad == pytest.approx(original.obb.yaw_rad)
    assert original.center == pytest.approx((1.0, 0.5, -2.0), abs=1e-9)  # centre is in viewer space, not source


# =====================================================================================================
# Property 15: backend / frontend transform agreement
# =====================================================================================================


def _frontend_splat_rotation_x() -> float:
    path = REPO_ROOT / "frontend" / "src" / "sceneTransform.ts"
    if not path.is_file():
        pytest.skip("frontend/src/sceneTransform.ts not found")
    match = re.search(r"SPLAT_ROTATION_X\s*=\s*(-?)\s*Math\.PI\s*/\s*(\d+)", path.read_text(encoding="utf-8"))
    assert match, "SPLAT_ROTATION_X is no longer `±Math.PI / n`; update the backend transform and this test together"
    return (-1 if match.group(1) else 1) * math.pi / int(match.group(2))


def _apply_euler_x(point: tuple[float, float, float], angle: float) -> tuple[float, float, float]:
    """three.js Euler(angle, 0, 0) applied to a vector."""
    x, y, z = point
    c, s = math.cos(angle), math.sin(angle)
    return (x, y * c - z * s, y * s + z * c)


@pytest.mark.parametrize("seed", range(10))
def test_property_15_backend_matches_frontend_transform(seed):
    """Property 15: source_to_viewer(p) == Euler(-pi/2, 0, 0) * p == (x, z, -y), within 1e-6 per axis.

    **Validates: Requirements 29.4**
    """
    rotation_x = _frontend_splat_rotation_x()
    assert rotation_x == pytest.approx(-math.pi / 2)
    rng = random.Random(15_000 + seed)
    for _ in range(25):
        x, y, z = (rng.uniform(-100, 100) for _ in range(3))
        backend = source_to_viewer({"x": x, "y": y, "z": z})
        frontend = _apply_euler_x((x, y, z), rotation_x)
        for axis in range(3):
            assert backend[axis] == pytest.approx(frontend[axis], abs=1e-6)
        assert backend == pytest.approx((x, z, -y), abs=1e-6)


def test_source_to_viewer_rejects_incomplete_points():
    with pytest.raises((KeyError, TypeError, ValueError)):
        source_to_viewer({"x": 1.0, "y": 2.0})


# =====================================================================================================
# Distance
# =====================================================================================================


def _unit(object_id: str, center: tuple[float, float, float], yaw_deg: float = 0.0) -> SceneObject:
    return make_box(object_id, "box", center, (1.0, 1.0, 1.0), yaw_deg)


@pytest.mark.parametrize("axis", [0, 1, 2], ids=["x", "y", "z"])
@pytest.mark.parametrize("gap", [0.0, 0.01, 0.5, 3.0])
def test_surface_distance_along_each_axis_equals_the_gap(axis, gap):
    """Boundary: gap 0 is touching (distance 0); any positive gap is reported exactly, on every viewer axis."""
    offset = [0.0, 0.0, 0.0]
    offset[axis] = 1.0 + gap
    first = _unit("a", (0.0, 5.0, 0.0))
    second = _unit("b", (offset[0], 5.0 + offset[1], offset[2]))
    for metric in (obb_surface_distance, aabb_surface_distance, bbox_surface_distance):
        assert metric(first, second) == pytest.approx(gap, abs=1e-9)
        assert metric(second, first) == pytest.approx(gap, abs=1e-9)


def test_nested_boxes_have_zero_surface_distance_but_positive_centre_distance():
    outer = make_box("outer", "room", (0.0, 1.0, 0.0), (6.0, 2.0, 6.0), 20.0)
    inner = make_box("inner", "cup", (0.5, 0.5, 0.5), (0.2, 0.2, 0.2), 20.0)
    for metric in (obb_surface_distance, aabb_surface_distance, bbox_surface_distance):
        assert metric(outer, inner) == 0.0
    assert penetration_depth(outer, inner) > 0.0
    assert center_distance(outer, inner) > 0.5


# =====================================================================================================
# Containment (inside)
# =====================================================================================================


def _spec(rng: random.Random):
    center = (rng.uniform(-4, 4), rng.uniform(0.5, 2.0), rng.uniform(-4, 4))
    size = (rng.uniform(2.0, 5.0), rng.uniform(1.5, 3.0), rng.uniform(2.0, 5.0))
    return center, size, rng.uniform(0.0, 180.0)


def _local_to_world(center, offset, yaw_deg):
    rotated = rot_y(offset, math.radians(yaw_deg))
    return (center[0] + rotated[0], center[1] + rotated[1], center[2] + rotated[2])


def _inside_pair(rng: random.Random, offset_scale: float = 1.0, push: tuple[float, float, float] | None = None):
    """(reference, subject, ref_size, sub_size); subject aligned to the reference, `push` overriding local offsets."""
    center, size, yaw = _spec(rng)
    sub_size = tuple(rng.uniform(0.2, 0.5) for _ in range(3))
    slack = [(size[i] - sub_size[i]) / 2 - 0.1 for i in range(3)]
    local = [rng.uniform(-1, 1) * slack[i] * offset_scale for i in range(3)]
    if push is not None:  # a non-zero entry replaces that local coordinate
        local = [push[i] if push[i] else local[i] for i in range(3)]
    reference = make_box("ref", "room", center, size, yaw)
    subject = make_box("sub", "cup", _local_to_world(center, tuple(local), yaw), sub_size, yaw)
    return reference, subject, size, sub_size


@pytest.mark.parametrize("seed", range(30))
def test_inside_property_contained_subject_is_inside_and_not_the_reverse(seed):
    rng = random.Random(7000 + seed)
    reference, subject, _, _ = _inside_pair(rng)
    assert inside(subject, reference) is True
    assert inside(reference, subject) is False
    assert touching(subject, reference) != "separate"  # contained boxes are never "separate"
    assert bbox_surface_distance(subject, reference) == 0.0


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("axis", [0, 1, 2], ids=["u", "y", "v"])
def test_inside_property_pushed_out_along_any_local_axis_is_not_inside(seed, axis):
    rng = random.Random(8000 + seed)
    probe, _, size, sub_size = _inside_pair(rng)
    push = [0.0, 0.0, 0.0]
    push[axis] = (size[axis] + sub_size[axis]) / 2 + 0.2  # centre moved beyond the far face
    reference, subject, _, _ = _inside_pair(random.Random(8000 + seed), push=tuple(push))
    assert inside(subject, reference) is False


@pytest.mark.parametrize("seed", range(20))
def test_inside_is_invariant_under_a_common_rigid_motion(seed):
    """Translate + rotate about Y both boxes: containment is unchanged (positive and negative cases)."""
    rng = random.Random(9000 + seed)
    center, size, yaw = _spec(rng)
    sub_size = (0.4, 0.4, 0.4)
    for local_x, expected in ((0.0, True), (size[0] / 2 + 0.5, False)):
        theta, shift = rng.uniform(0, 360), (rng.uniform(-9, 9), 0.0, rng.uniform(-9, 9))
        results = []
        for rotation, translation in ((0.0, (0.0, 0.0, 0.0)), (theta, shift)):
            ref_center = rot_y(center, math.radians(rotation))
            ref_center = tuple(ref_center[i] + translation[i] for i in range(3))
            sub_center = _local_to_world(ref_center, (local_x, 0.0, 0.0), yaw + rotation)
            reference = make_box("ref", "room", ref_center, size, yaw + rotation)
            subject = make_box("sub", "cup", sub_center, sub_size, yaw + rotation)
            results.append(inside(subject, reference))
        assert results == [expected, expected]


# =====================================================================================================
# Contact (touching)
# =====================================================================================================


@pytest.mark.parametrize("seed", range(60))
def test_touching_classification_is_symmetric_and_consistent_with_distance_and_penetration(seed):
    rng = random.Random(10_000 + seed)
    first = make_box("a", "box", (rng.uniform(-1, 1), 0.5, rng.uniform(-1, 1)),
                     (rng.uniform(0.4, 1.6), 1.0, rng.uniform(0.4, 1.6)), rng.uniform(0, 180))
    second = make_box("b", "box", (rng.uniform(-1.5, 1.5), 0.5, rng.uniform(-1.5, 1.5)),
                      (rng.uniform(0.4, 1.6), 1.0, rng.uniform(0.4, 1.6)), rng.uniform(0, 180))
    distance = bbox_surface_distance(first, second)
    depth = penetration_depth(first, second)
    if abs(distance - CONTACT_TOLERANCE) < 1e-6 or abs(depth - PENETRATION_TOLERANCE) < 1e-6:
        pytest.skip("sampled exactly on a tolerance boundary")
    result = touching(first, second)
    assert result == touching(second, first)
    if result == "separate":
        assert distance > CONTACT_TOLERANCE
    else:
        assert distance <= CONTACT_TOLERANCE
        assert (depth > PENETRATION_TOLERANCE) == (result == "intersecting")


@pytest.mark.parametrize(
    ("gap", "expected"),
    [(0.0, "touching"), (CONTACT_TOLERANCE, "touching"), (CONTACT_TOLERANCE + 1e-4, "separate"), (1.0, "separate")],
)
@pytest.mark.parametrize("axis", [0, 1, 2], ids=["x", "y", "z"])
def test_touching_gap_boundary_holds_on_every_axis(gap, expected, axis):
    offset = [0.0, 0.0, 0.0]
    offset[axis] = 1.0 + gap
    first = _unit("a", (0.0, 5.0, 0.0))
    second = _unit("b", (offset[0], 5.0 + offset[1], offset[2]))
    assert touching(first, second) == expected


# =====================================================================================================
# Support (on_top_of / above_below)
# =====================================================================================================


def _table_and_cup(rng: random.Random, gap: float, cup_offset_scale: float = 0.1):
    table_size = (rng.uniform(1.0, 2.5), rng.uniform(0.4, 1.0), rng.uniform(1.0, 2.5))
    table_yaw = rng.uniform(0, 180)
    table = make_box("table", "table", (rng.uniform(-3, 3), table_size[1] / 2, rng.uniform(-3, 3)), table_size, table_yaw)
    cup_size = tuple(rng.uniform(0.1, 0.3) for _ in range(3))
    local = (rng.uniform(-1, 1) * cup_offset_scale, 0.0, rng.uniform(-1, 1) * cup_offset_scale)
    xz = _local_to_world(table.center, local, table_yaw)
    cup = make_box("cup", "cup", (xz[0], table.max[1] + gap + cup_size[1] / 2, xz[2]), cup_size, rng.uniform(0, 180))
    return table, cup


@pytest.mark.parametrize("seed", range(30))
def test_support_property_gap_inside_the_band_is_supported_and_above(seed):
    rng = random.Random(11_000 + seed)
    gap = rng.uniform(SUPPORT_GAP_MIN + 0.001, SUPPORT_GAP_MAX - 0.001)
    table, cup = _table_and_cup(rng, gap)
    assert on_top_of(cup, table) is True
    assert on_top_of(table, cup) is False
    assert above_below(cup, table) == "above"
    assert above_below(table, cup) == "below"


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("gap", [SUPPORT_GAP_MAX + 0.01, 0.5, SUPPORT_GAP_MIN - 0.01, -0.2])
def test_support_property_gap_outside_the_band_is_not_supported(seed, gap):
    table, cup = _table_and_cup(random.Random(12_000 + seed), gap)
    assert on_top_of(cup, table) is False


@pytest.mark.parametrize("seed", range(20))
def test_support_property_cup_beside_the_table_is_not_supported(seed):
    rng = random.Random(13_000 + seed)
    table, cup = _table_and_cup(rng, 0.0)
    # Move the cup entirely off the table footprint, keeping its height.
    shift = (table.dimensions[0] + table.dimensions[2]) / 2 + 1.0
    far = make_box("cup", "cup", (cup.center[0] + shift, cup.center[1], cup.center[2] + shift), cup.dimensions)
    assert on_top_of(far, table) is False


# =====================================================================================================
# Direction
# =====================================================================================================


def _signed(rng: random.Random, low: float = 0.1, high: float = 3.0) -> float:
    return rng.choice((-1, 1)) * rng.uniform(low, high)


@pytest.mark.parametrize("seed", range(30))
def test_direction_property_world_axes_partition_and_swap(seed):
    rng = random.Random(14_000 + seed)
    ref_center = (rng.uniform(-3, 3), rng.uniform(1, 3), rng.uniform(-3, 3))
    delta = (_signed(rng), _signed(rng), _signed(rng))
    reference = make_box("ref", "box", ref_center, (0.4, 0.4, 0.4))
    subject = make_box("sub", "box", tuple(ref_center[i] + delta[i] for i in range(3)), (0.4, 0.4, 0.4))
    expected = {
        "right": delta[0] > 0, "left": delta[0] < 0,
        "above": delta[1] > 0, "below": delta[1] < 0,
        "front": delta[2] > 0, "behind": delta[2] < 0,  # front is +Z, behind is -Z
    }
    opposite = {"right": "left", "left": "right", "above": "below", "below": "above", "front": "behind", "behind": "front"}
    for direction, value in expected.items():
        assert directional(subject, reference, direction) is value
        assert directional(reference, subject, opposite[direction]) is value  # swapping roles mirrors the answer


@pytest.mark.parametrize("seed", range(20))
def test_direction_property_offsets_inside_the_dead_zone_match_nothing(seed):
    rng = random.Random(15_500 + seed)
    limit = DIRECTION_DEAD_ZONE - 0.005
    delta = tuple(rng.uniform(-limit, limit) for _ in range(3))
    reference = make_box("ref", "box", (1.0, 2.0, 3.0), (0.4, 0.4, 0.4))
    subject = make_box("sub", "box", tuple(c + d for c, d in zip((1.0, 2.0, 3.0), delta)), (0.4, 0.4, 0.4))
    for direction in ("left", "right", "above", "below", "front", "behind"):
        assert directional(subject, reference, direction) is False


@pytest.mark.parametrize(
    ("direction", "axis", "sign"),
    [("right", 0, 1), ("left", 0, -1), ("above", 1, 1), ("below", 1, -1), ("front", 2, 1), ("behind", 2, -1)],
)
@pytest.mark.parametrize(("offset", "expected"), [(DIRECTION_DEAD_ZONE, False), (DIRECTION_DEAD_ZONE + 1e-4, True)])
def test_direction_dead_zone_boundary_on_every_axis(direction, axis, sign, offset, expected):
    base = [1.0, 2.0, 3.0]
    moved = list(base)
    moved[axis] += sign * offset
    reference = make_box("ref", "box", tuple(base), (0.4, 0.4, 0.4))
    subject = make_box("sub", "box", tuple(moved), (0.4, 0.4, 0.4))
    assert directional(subject, reference, direction) is expected


@pytest.mark.parametrize("seed", range(20))
def test_direction_property_object_frame_follows_the_facing_vector(seed):
    """Rotating the scene and the facing together leaves object-frame answers unchanged."""
    rng = random.Random(16_000 + seed)
    angle = rng.uniform(0, 2 * math.pi)
    facing = (math.cos(angle), math.sin(angle))
    while True:  # resample until both object-frame offsets are clear of the dead zone
        delta = (_signed(rng), 0.0, _signed(rng))
        right = delta[0] * facing[1] - delta[2] * facing[0]
        front = delta[0] * facing[0] + delta[2] * facing[1]
        if min(abs(right), abs(front)) >= DIRECTION_DEAD_ZONE + 0.01:
            break
    theta = rng.uniform(0, 360)

    def build(rotation_deg: float):
        r = math.radians(rotation_deg)
        ref_center = rot_y((2.0, 1.0, -1.0), r)
        sub_vec = rot_y((2.0 + delta[0], 1.0, -1.0 + delta[2]), r)
        face = rot_y((facing[0], 0.0, facing[1]), r)
        reference = make_box("ref", "box", ref_center, (0.4, 0.4, 0.4)).model_copy(update={"facing": (face[0], face[2])})
        subject = make_box("sub", "box", sub_vec, (0.4, 0.4, 0.4))
        return subject, reference

    base_subject, base_reference = build(0.0)
    turned_subject, turned_reference = build(theta)
    for direction, value in (("right", right > 0), ("left", right < 0), ("front", front > 0), ("behind", front < 0)):
        assert directional(base_subject, base_reference, direction, frame="object") is value
        assert directional(turned_subject, turned_reference, direction, frame="object") is value


# =====================================================================================================
# Between
# =====================================================================================================


def _between_scene(rng: random.Random, t: float, lateral: float):
    a_center = (rng.uniform(-4, 4), 0.5, rng.uniform(-4, 4))
    angle = rng.uniform(0, 2 * math.pi)
    length = rng.uniform(3.0, 6.0)
    direction = (math.cos(angle), math.sin(angle))
    b_center = (a_center[0] + direction[0] * length, 0.5, a_center[2] + direction[1] * length)
    normal = (-direction[1], direction[0])
    target_center = (
        a_center[0] + direction[0] * length * t + normal[0] * lateral,
        rng.uniform(0.2, 3.0),  # height is ignored
        a_center[2] + direction[1] * length * t + normal[1] * lateral,
    )
    size = (0.2, 0.2, 0.2)
    return (
        make_box("target", "box", target_center, size),
        make_box("A", "box", a_center, size),
        make_box("B", "box", b_center, size),
    )


@pytest.mark.parametrize("seed", range(30))
def test_between_property_inside_segment_and_lateral_band_matches(seed):
    rng = random.Random(17_000 + seed)
    t = rng.uniform(0.05, 0.95)
    lateral = rng.uniform(-0.8, 0.8) * BETWEEN_LATERAL_TOLERANCE
    target, a, b = _between_scene(rng, t, lateral)
    matched, evidence = between_evidence(target, a, b)
    assert matched is True and between(target, b, a) is True
    assert evidence.measurements["t"] == pytest.approx(t, abs=1e-6)


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize(
    ("t", "lateral"),
    [(-0.2, 0.0), (1.2, 0.0), (0.5, 1.5 * BETWEEN_LATERAL_TOLERANCE), (0.5, -1.5 * BETWEEN_LATERAL_TOLERANCE)],
    ids=["before_a", "past_b", "too_far_left", "too_far_right"],
)
def test_between_property_outside_segment_or_lateral_band_does_not_match(seed, t, lateral):
    target, a, b = _between_scene(random.Random(18_000 + seed), t, lateral)
    assert between(target, a, b) is False and between(target, b, a) is False


@pytest.mark.parametrize(("t", "expected"), [(0.0, True), (1.0, True), (-0.02, False), (1.02, False)])
def test_between_endpoint_boundaries_on_the_segment(t, expected):
    target, a, b = _between_scene(random.Random(5), t, 0.0)
    assert between(target, a, b) is expected


# =====================================================================================================
# Comparisons
# =====================================================================================================


def _spec_compare(attribute: str, op: str, **kwargs) -> ComparisonSpec:
    return ComparisonSpec(attribute=attribute, op=op, **kwargs)


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("attribute", ["volume", "height", "footprint_area"])
def test_compare_property_extremes_and_greater_less_partition(seed, attribute):
    rng = random.Random(19_000 + seed)
    steps = list(range(6))
    rng.shuffle(steps)  # sizes grow 25 % per rank, far outside the 1 % equality band
    boxes = []
    for index, rank in enumerate(steps):
        scale = 0.5 * 1.25**rank
        boxes.append(make_box(f"o{rank}", "box", (index * 4.0, scale / 2, 0.0), (scale, scale, scale), rng.uniform(0, 90)))
    by_id = {b.object_id: b for b in boxes}
    ids = sorted(by_id)  # o0 smallest .. o5 largest

    assert [o.object_id for o, _ in compare(boxes, _spec_compare(attribute, "max"), by_id)] == ["o5"]
    assert [o.object_id for o, _ in compare(boxes, _spec_compare(attribute, "min"), by_id)] == ["o0"]
    pivot = rng.choice(ids[1:-1])
    greater = {o.object_id for o, _ in compare(boxes, _spec_compare(attribute, "greater", reference_id=pivot), by_id)}
    less = {o.object_id for o, _ in compare(boxes, _spec_compare(attribute, "less", reference_id=pivot), by_id)}
    assert greater == {i for i in ids if i > pivot} and less == {i for i in ids if i < pivot}
    assert not greater & less and pivot not in greater | less


def test_compare_empty_subject_list_returns_empty():
    assert compare([], _spec_compare("volume", "max"), {}) == []


# =====================================================================================================
# Composed queries
# =====================================================================================================

_NEAR_FILTER = [
    {"id": "chairs", "op": "select", "label": "chair"},
    {"id": "windows", "op": "select", "label": "window"},
    {"id": "rel", "op": "relate", "input": "chairs", "reference": "windows", "predicate": "near", "radius": 2.0},
    {"id": "close", "op": "filter", "input": "rel", "condition": {"field": "distance", "op": "<=", "value": 1.0}},
]


@pytest.mark.parametrize("seed", range(20))
def test_composed_near_then_distance_filter_matches_direct_geometry(seed):
    rng = random.Random(20_000 + seed)
    objects = [
        make_box(f"chair_{i}", "chair", (rng.uniform(-5, 5), 0.45, rng.uniform(-5, 5)), (0.5, 0.9, 0.5), rng.uniform(0, 90))
        for i in range(rng.randint(1, 6))
    ] + [
        make_box(f"window_{i}", "window", (rng.uniform(-5, 5), 1.5, rng.uniform(-5, 5)), (1.0, 1.0, 0.2), rng.uniform(0, 90))
        for i in range(rng.randint(1, 4))
    ]
    chairs = [o for o in objects if o.label == "chair"]
    windows = [o for o in objects if o.label == "window"]
    distances = {(c.object_id, w.object_id): bbox_surface_distance(c, w) for c in chairs for w in windows}
    if any(abs(d - 1.0) < 1e-6 or abs(d - 2.0) < 1e-6 for d in distances.values()):
        pytest.skip("sampled exactly on a radius boundary")
    expected = {pair for pair, d in distances.items() if d <= 1.0}

    outcome = execute_steps(parse_steps(_NEAR_FILTER), objects, None)
    if not expected:
        assert outcome.status == "not_found"
        return
    assert outcome.status == "success"
    assert {(r.subject_id, r.reference_id) for r in outcome.evidence["relations"]} == expected
    assert {row.object_id for row in outcome.results} == {pair[0] for pair in expected}


def test_composed_plan_boundary_of_exactly_eight_steps_is_accepted():
    objects = [
        make_box("c1", "chair", (0.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("w1", "window", (1.0, 1.5, 0.0), (0.2, 1.0, 1.0)),
    ]
    raw = list(_NEAR_FILTER) + [
        {"id": f"f{i}", "op": "filter", "input": "close" if i == 0 else f"f{i - 1}",
         "condition": {"field": "distance", "op": "<=", "value": 1.0}}
        for i in range(3)
    ] + [{"id": "n", "op": "aggregate", "input": "f2", "agg": "count"}]
    assert len(raw) == 8
    response = run_composed_plan(raw, objects, None)
    assert response.status == "success"
    assert response.evidence["aggregate"] == {"agg": "count", "value": 1}
    assert [s["id"] for s in response.evidence["steps"]][-1] == "n"


# =====================================================================================================
# Seating
# =====================================================================================================

_TABLE_SIZE = (2.0, 0.75, 1.0)  # aspect 2.0, so u is the long axis
_CHAIR_V = 0.85  # chair centre offset from the table centre across a long side (0.10 m gap)
_CHAIR_U = 1.35  # ... and past a short end


def _random_seating_layout(rng: random.Random) -> list[tuple[float, float]]:
    offsets: list[tuple[float, float]] = []
    for side in rng.sample(["+v", "-v", "+u", "-u"], rng.randint(1, 4)):
        for _ in range(rng.randint(1, 2)):
            if side in ("+v", "-v"):
                offsets.append((rng.uniform(-0.5, 0.5), _CHAIR_V * (1 if side == "+v" else -1)))
            else:
                offsets.append((_CHAIR_U * (1 if side == "+u" else -1), rng.uniform(-0.15, 0.15)))
    return offsets


@pytest.mark.parametrize("seed", range(25))
def test_seating_property_result_is_invariant_under_rotating_the_arrangement(seed):
    rng = random.Random(21_000 + seed)
    offsets = _random_seating_layout(rng)
    yaw = rng.uniform(0, 360)
    base = analyse_seating(make_table_with_chairs("t", (3.0, 0.375, -2.0), _TABLE_SIZE, offsets, 0.0))[0]
    turned = analyse_seating(make_table_with_chairs("t", (3.0, 0.375, -2.0), _TABLE_SIZE, offsets, yaw))[0]
    assert turned.chair_count == base.chair_count == len(offsets)
    assert turned.pattern == base.pattern
    assert sorted(turned.side_counts.values()) == sorted(base.side_counts.values())
    assert turned.angular_coverage_deg == pytest.approx(base.angular_coverage_deg, abs=1e-6)
    assert turned.largest_gap_deg == pytest.approx(base.largest_gap_deg, abs=1e-6)


@pytest.mark.parametrize("distance_beyond", [0.2, 1.0, 5.0])
def test_seating_negative_chairs_past_the_search_radius_are_not_counted(distance_beyond):
    chair_u = _TABLE_SIZE[0] / 2 + 0.25 + 1.5 + distance_beyond  # surface gap = 1.5 + distance_beyond > radius
    objects = make_table_with_chairs("t", (0.0, 0.375, 0.0), _TABLE_SIZE, [(chair_u, 0.0)])
    result = analyse_seating(objects)[0]
    assert result.chair_count == 0 and result.chair_ids == [] and result.pattern == "no_seating"


def test_seating_non_chair_labels_are_never_counted():
    objects = make_table_with_chairs("t", (0.0, 0.375, 0.0), _TABLE_SIZE, [(0.0, _CHAIR_V)], chair_label="lamp")
    result = analyse_seating(objects)[0]
    assert result.chair_count == 0 and result.sofa_ids == [] and result.ambiguous_seat_ids == {}


# =====================================================================================================
# Real scene: structure and ID membership only (skipped when the catalog files are not found)
# =====================================================================================================


def test_real_scene_seating_results_are_structurally_consistent():
    """Properties 8, 9 and 17 on the real catalog. Empty results are fine; only structure is asserted."""
    objects, _, _ = load_real_catalog()
    by_id = {o.object_id: o for o in objects}
    results = analyse_seating(objects)
    table_ids = [o.object_id for o in objects if o.label.startswith("table")]
    assert sorted(r.table_id for r in results) == sorted(table_ids)  # Property 8
    seen: set[str] = set()
    for result in results:
        assert result.chair_count == len(result.chair_ids)  # Property 9
        assert set(result.chair_ids) | set(result.sofa_ids) | set(result.ambiguous_seat_ids) <= set(by_id)
        assert not set(result.chair_ids) & set(result.sofa_ids)  # Property 17
        assert not set(result.chair_ids) & set(result.ambiguous_seat_ids)
        assert not set(result.chair_ids) & seen
        seen.update(result.chair_ids)


def test_real_scene_helper_skips_when_files_are_missing(monkeypatch):
    import fixtures_geometry

    monkeypatch.setattr(fixtures_geometry, "_load_real_catalog_cached", lambda: None)
    with pytest.raises(pytest.skip.Exception):
        fixtures_geometry.load_real_catalog()


def _collect_ids(node, found: set[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("object_id", "subject_id", "reference_id", "reference_b_id", "table_id") and isinstance(value, str):
                found.add(value)
            elif key in ("object_ids", "chair_ids", "sofa_ids") and isinstance(value, list):
                found.update(v for v in value if isinstance(v, str))
            else:
                _collect_ids(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_ids(item, found)


@pytest.fixture
def real_client(monkeypatch):
    objects, _, _ = load_real_catalog()
    from test_api import main  # reuses its import-time catalog redirect; app.main would otherwise read PROJECT_ROOT

    monkeypatch.setattr(main, "OBJECTS", objects)
    monkeypatch.setattr(main, "BY_ID", {o.object_id: o for o in objects})
    monkeypatch.setattr(main, "parse_with_llm", lambda question, labels, history=None: None)
    monkeypatch.setattr(main, "answer_with_llm", lambda question, response, context=None, history=None: None)
    return TestClient(main.app), objects


def _real_plans(objects: list[SceneObject]) -> list[dict]:
    labels = sorted({o.label for o in objects})
    table_label = next((label for label in labels if label.startswith("table")), labels[0])
    chair_label = next((label for label in labels if label == "chair"), labels[-1])
    table = next(o for o in objects if o.label == table_label)
    return [
        {"intent": "count", "target_label": chair_label},
        {"intent": "seating"},
        {"intent": "near", "reference_id": table.object_id, "target_label": chair_label, "radius": 2.0},
        {"intent": "nearest", "reference_id": table.object_id, "target_label": chair_label, "limit": 3},
        {"intent": "on_surface", "reference_id": table.object_id},
        {"intent": "inside", "reference_id": table.object_id},
        {"intent": "touching", "reference_id": table.object_id},
        {"intent": "around", "reference_id": table.object_id, "target_label": chair_label},
        {"intent": "compare", "target_label": chair_label, "comparison": {"attribute": "volume", "op": "max"}},
        {
            "intent": "composed",
            "steps": [
                {"id": "a", "op": "select", "label": chair_label},
                {"id": "b", "op": "select", "label": table_label},
                {"id": "r", "op": "relate", "input": "a", "reference": "b", "predicate": "near", "radius": 2.0},
            ],
        },
    ]


def test_real_scene_query_responses_have_valid_structure_and_only_catalog_ids(real_client):
    client, objects = real_client
    valid_ids = {o.object_id for o in objects}
    for plan in _real_plans(objects):
        response = client.post("/api/query", json={"plan": plan, "context": {}})
        assert response.status_code == 200, plan
        body = response.json()
        parsed = QueryResponse.model_validate(body)  # structure only; emptiness is never asserted
        assert parsed.status in ("success", "not_found", "ambiguous", "invalid"), plan
        assert isinstance(parsed.answer, str)
        found: set[str] = set()
        _collect_ids(body["results"], found)
        _collect_ids(body["actions"], found)
        _collect_ids(body.get("evidence", {}), found)
        assert found <= valid_ids, (plan, sorted(found - valid_ids)[:5])


def test_real_scene_listing_and_seating_endpoints_return_only_catalog_ids(real_client):
    client, objects = real_client
    valid_ids = {o.object_id for o in objects}
    listing = client.get("/api/scene/objects", params={"limit": 5})
    assert listing.status_code == 200 and isinstance(listing.json(), list) and len(listing.json()) <= 5
    seating = client.get("/api/scene/seating")
    assert seating.status_code == 200 and isinstance(seating.json(), list)
    found: set[str] = set()
    _collect_ids(listing.json(), found)
    _collect_ids(seating.json(), found)
    assert found <= valid_ids
