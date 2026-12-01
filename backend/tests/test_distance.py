"""Geometric distance engine tests (task 3.12). All fixtures are synthetic; no real catalog is loaded."""

from __future__ import annotations

import math
import random

import pytest

from app.models import SceneObject
from app.spatial import (
    aabb_surface_distance,
    bbox_surface_distance,
    build_upright_box,
    center_distance,
    obb_surface_distance,
    penetration_depth,
    source_to_viewer,
    surface_distance_with_method,
)

from fixtures_geometry import make_box, rot_y, viewer_box_corners  # noqa: E402

SQRT2 = math.sqrt(2.0)


def unit(object_id: str, center, size=(1.0, 1.0, 1.0), yaw_deg=0.0) -> SceneObject:
    return make_box(object_id, "box", center, size, yaw_deg)


# ---------------------------------------------------------------- center / AABB distance


def test_center_distance_identical_centres_is_zero():
    a = unit("a", (1.0, 2.0, 3.0))
    b = unit("b", (1.0, 2.0, 3.0), size=(4.0, 0.5, 2.0), yaw_deg=33.0)
    assert center_distance(a, b) == pytest.approx(0.0, abs=1e-12)


def test_center_distance_known_value():
    assert center_distance(unit("a", (0, 0, 0)), unit("b", (3, 4, 0))) == pytest.approx(5.0)


def test_separated_aabbs_345():
    a = unit("a", (0, 0, 0))
    b = unit("b", (4, 5, 0))  # x gap 3, y gap 4
    assert aabb_surface_distance(a, b) == pytest.approx(5.0)
    assert bbox_surface_distance(a, b) == pytest.approx(5.0)


def test_overlapping_aabbs_zero():
    assert aabb_surface_distance(unit("a", (0, 0, 0)), unit("b", (0.5, 0.25, -0.5))) == 0.0


@pytest.mark.parametrize(
    "offset",
    [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 0.0), (1.0, 1.0, 1.0)],
    ids=["face_x", "face_y", "face_z", "edge", "corner"],
)
def test_touching_aabbs_zero(offset):
    a = unit("a", (0, 0, 0))
    b = unit("b", offset)
    assert aabb_surface_distance(a, b) == 0.0
    assert obb_surface_distance(a, b) == pytest.approx(0.0, abs=1e-12)


# ---------------------------------------------------------------- OBB distance


def test_obb_axis_aligned_with_diagonal_gap_and_height():
    a = unit("a", (0, 0, 0))
    b = unit("b", (4, 4, 3))  # x gap 3, z gap 2 -> horizontal sqrt(13); y gap 3
    assert obb_surface_distance(a, b) == pytest.approx(math.sqrt(9 + 4 + 9))


def test_rotated_45_vs_axis_aligned_straight_gap():
    a = unit("a", (0, 0, 0), size=(2, 1, 2))
    b = unit("b", (5, 0, 0), size=(2, 1, 2), yaw_deg=45)  # diamond vertex at x = 5 - sqrt2
    assert obb_surface_distance(a, b) == pytest.approx(5 - SQRT2 - 1)


def test_rotated_45_vs_axis_aligned_diagonal_gap():
    a = unit("a", (0, 0, 0), size=(2, 1, 2))
    b = unit("b", (3, 0, 3), size=(2, 1, 2), yaw_deg=45)
    # corner (1, 1) of a to the diamond edge x + z = 6 - sqrt2
    expected = (6 - SQRT2 - 2) / SQRT2
    assert obb_surface_distance(a, b) == pytest.approx(expected)
    assert aabb_surface_distance(a, b) == pytest.approx(math.hypot(3 - SQRT2 - 1, 3 - SQRT2 - 1))
    assert aabb_surface_distance(a, b) < obb_surface_distance(a, b)


def test_rotated_pair_aabbs_overlap_but_obbs_do_not():
    diamond = unit("d", (0, 0, 0), size=(2, 1, 2), yaw_deg=45)
    square = unit("s", (1.4, 0, 1.4), size=(1, 1, 1))
    assert aabb_surface_distance(diamond, square) == 0.0
    # nearest square corner (0.9, 0.9) to the diamond edge x + z = sqrt2
    expected = (1.8 - SQRT2) / SQRT2
    assert obb_surface_distance(diamond, square) == pytest.approx(expected)
    assert obb_surface_distance(diamond, square) > 0.0


def test_rotated_vertex_touching_face_is_zero():
    a = unit("a", (0, 0, 0), size=(2, 1, 2), yaw_deg=45)  # vertex at x = sqrt2
    b = unit("b", (SQRT2 + 1, 0, 0), size=(2, 1, 2))
    assert obb_surface_distance(a, b) == pytest.approx(0.0, abs=1e-9)


def test_obb_intersection_is_zero():
    a = unit("a", (0, 0, 0), size=(2, 1, 2), yaw_deg=45)
    b = unit("b", (1.5, 0, 0), size=(2, 1, 2))
    assert obb_surface_distance(a, b) == 0.0


def test_vertical_gap_combines_with_horizontal():
    a = unit("a", (0, 0, 0), yaw_deg=20)
    b = unit("b", (0, 3, 0), yaw_deg=70)  # stacked, y gap 2
    assert obb_surface_distance(a, b) == pytest.approx(2.0)


def test_penetration_depth_axis_aligned_and_separated():
    a = unit("a", (0, 0, 0))
    assert penetration_depth(a, unit("b", (0.75, 0, 0))) == pytest.approx(0.25)
    assert penetration_depth(a, unit("c", (2.0, 0, 0))) == 0.0
    assert penetration_depth(a, unit("d", (1.0, 0, 0))) == 0.0  # touching


def test_penetration_depth_rotated():
    a = unit("a", (0, 0, 0), size=(2, 1, 2), yaw_deg=45)
    b = unit("b", (1.5, 0, 0), size=(2, 1, 2))
    # smallest overlap is on b's X axis: diamond spans [-sqrt2, sqrt2], b spans [0.5, 2.5]
    assert penetration_depth(a, b) == pytest.approx(SQRT2 - 0.5)


def test_penetration_depth_aabb_fallback():
    a = unit("a", (0, 0, 0)).model_copy(update={"obb": None})
    b = unit("b", (0.75, 0, 0))
    assert penetration_depth(a, b) == pytest.approx(0.25)


# ---------------------------------------------------------------- Property 16 (seeded random)


def random_box(rng: random.Random, name: str, axis_aligned: bool = False) -> SceneObject:
    center = (rng.uniform(-3, 3), rng.uniform(-1, 1), rng.uniform(-3, 3))
    size = (rng.uniform(0.2, 2.5), rng.uniform(0.2, 2.0), rng.uniform(0.2, 2.5))
    yaw = 0.0 if axis_aligned else rng.uniform(0, 180)
    return make_box(name, "box", center, size, yaw)


def transformed(obj: SceneObject, shift: tuple[float, float, float], yaw_deg: float, spec) -> SceneObject:
    center, size, yaw = spec
    rotated = rot_y(center, math.radians(yaw_deg))
    moved = (rotated[0] + shift[0], rotated[1] + shift[1], rotated[2] + shift[2])
    return make_box(obj.object_id, obj.label, moved, size, yaw + yaw_deg)


def random_spec(rng: random.Random, axis_aligned: bool = False):
    center = (rng.uniform(-3, 3), rng.uniform(-1, 1), rng.uniform(-3, 3))
    size = (rng.uniform(0.2, 2.5), rng.uniform(0.2, 2.0), rng.uniform(0.2, 2.5))
    yaw = 0.0 if axis_aligned else rng.uniform(0, 180)
    return center, size, yaw


@pytest.mark.parametrize("seed", range(40))
def test_property_16_surface_distance_laws(seed):
    rng = random.Random(seed)
    spec_a, spec_b = random_spec(rng), random_spec(rng)
    a = make_box("a", "box", *spec_a)
    b = make_box("b", "box", *spec_b)
    assert a.obb is not None and b.obb is not None

    d_ab = obb_surface_distance(a, b)
    d_ba = obb_surface_distance(b, a)
    assert d_ab >= 0.0
    assert d_ab == pytest.approx(d_ba, abs=1e-9)

    # intersect/touch <-> zero distance <-> positive penetration
    pen = penetration_depth(a, b)
    if pen > 1e-9:
        assert d_ab <= 1e-9
    if d_ab > 1e-9:
        assert pen == 0.0

    # each AABB contains its OBB
    assert aabb_surface_distance(a, b) <= d_ab + 1e-9

    # common translation
    shift = (rng.uniform(-5, 5), rng.uniform(-5, 5), rng.uniform(-5, 5))
    a_t = transformed(a, shift, 0.0, spec_a)
    b_t = transformed(b, shift, 0.0, spec_b)
    assert obb_surface_distance(a_t, b_t) == pytest.approx(d_ab, abs=1e-9)

    # common rotation about Y
    theta = rng.uniform(0, 360)
    a_r = transformed(a, (0, 0, 0), theta, spec_a)
    b_r = transformed(b, (0, 0, 0), theta, spec_b)
    assert obb_surface_distance(a_r, b_r) == pytest.approx(d_ab, abs=1e-9)


@pytest.mark.parametrize("seed", range(20))
def test_property_16_axis_aligned_obb_equals_aabb(seed):
    rng = random.Random(1000 + seed)
    a = random_box(rng, "a", axis_aligned=True)
    b = random_box(rng, "b", axis_aligned=True)
    assert obb_surface_distance(a, b) == pytest.approx(aabb_surface_distance(a, b), abs=1e-9)


# ---------------------------------------------------------------- build_upright_box


@pytest.mark.parametrize("yaw_deg", [0.0, 30.0, 90.0, 120.0, -30.0, 45.0])
def test_build_upright_box_accepts_axis_aligned_and_rotated(yaw_deg):
    center = (1.0, 0.75, -2.0)
    box = build_upright_box(viewer_box_corners(center, (4.0, 1.5, 2.0), yaw_deg))
    assert box is not None
    assert box.center == pytest.approx(center)
    assert box.half_extents == pytest.approx((2.0, 0.75, 1.0))
    assert math.radians(yaw_deg % 180.0) == pytest.approx(box.yaw_rad, abs=1e-9)
    assert len(box.footprint) == 4
    area2 = sum(
        box.footprint[i][0] * box.footprint[(i + 1) % 4][1] - box.footprint[(i + 1) % 4][0] * box.footprint[i][1]
        for i in range(4)
    )
    assert area2 / 2 == pytest.approx(8.0)  # positive => counter-clockwise in (x, z)


def test_build_upright_box_square_footprint_is_accepted():
    box = build_upright_box(viewer_box_corners((0, 0, 0), (2.0, 1.0, 2.0), 0.0))
    assert box is not None
    assert box.half_extents == pytest.approx((1.0, 0.5, 1.0))


def test_build_upright_box_rejects_tilted_box():
    tilt = math.radians(10)
    corners = []
    for x, y, z in viewer_box_corners((0, 0, 0), (2.0, 1.0, 1.0)):
        corners.append((x, y * math.cos(tilt) - z * math.sin(tilt), y * math.sin(tilt) + z * math.cos(tilt)))
    assert build_upright_box(corners) is None


def test_build_upright_box_rejects_sheared_vertical_edges():
    corners = [(x + (0.1 if y > 0 else 0.0), y, z) for x, y, z in viewer_box_corners((0, 0, 0), (2.0, 1.0, 1.0))]
    assert build_upright_box(corners) is None


def test_build_upright_box_rejects_non_rectangular_quad():
    corners = viewer_box_corners((0, 0, 0), (2.0, 1.0, 2.0))
    # move one vertical edge sideways: parallelogram footprint
    skewed = [(x + 0.5, y, z) if (x > 0 and z > 0) else (x, y, z) for x, y, z in corners]
    assert build_upright_box(skewed) is None
    # trapezoid: opposite edges differ in length
    trapezoid = [(x * 0.5 if z > 0 else x, y, z) for x, y, z in corners]
    assert build_upright_box(trapezoid) is None


def test_build_upright_box_rejects_inconsistent_heights():
    corners = viewer_box_corners((0, 0, 0), (2.0, 1.0, 2.0))
    top_index = max(range(8), key=lambda i: corners[i][1])
    bumped = list(corners)
    bumped[top_index] = (corners[top_index][0], corners[top_index][1] + 0.01, corners[top_index][2])
    assert build_upright_box(bumped) is None


def test_build_upright_box_rejects_wrong_corner_count():
    assert build_upright_box(viewer_box_corners((0, 0, 0), (1.0, 1.0, 1.0))[:7]) is None


def test_make_box_obb_matches_aabb_for_axis_aligned():
    obj = unit("a", (1, 2, 3), size=(2, 4, 6))
    assert obj.obb is not None
    assert obj.min == pytest.approx((0, 0, 0))
    assert obj.max == pytest.approx((2, 4, 6))


# ---------------------------------------------------------------- metric selection


def test_explicit_metric_selection_on_rotated_fixture():
    a = unit("a", (0, 0, 0), size=(2, 2, 2))
    b = unit("b", (3, 0, 3), size=(2, 2, 2), yaw_deg=45)
    center = center_distance(a, b)
    aabb = aabb_surface_distance(a, b)
    obb = obb_surface_distance(a, b)

    assert center == pytest.approx(math.sqrt(18))
    assert aabb == pytest.approx(math.hypot(2 - SQRT2, 2 - SQRT2))  # (3 - sqrt2) - 1 per axis
    assert obb == pytest.approx(2 * SQRT2 - 1)
    assert len({round(center, 6), round(aabb, 6), round(obb, 6)}) == 3

    assert bbox_surface_distance(a, b) == pytest.approx(obb)
    assert surface_distance_with_method(a, b) == (pytest.approx(obb), "obb_upright")


def test_bbox_surface_falls_back_to_aabb_without_obb():
    a = unit("a", (0, 0, 0), size=(2, 2, 2))
    b = unit("b", (3, 0, 3), size=(2, 2, 2), yaw_deg=45).model_copy(update={"obb": None})
    distance, method = surface_distance_with_method(a, b)
    assert method == "aabb"
    assert distance == pytest.approx(aabb_surface_distance(a, b))
    assert bbox_surface_distance(a, b) == pytest.approx(distance)


def test_obb_surface_without_obb_raises_value_error():
    a = unit("a", (0, 0, 0))
    b = unit("b", (3, 0, 0)).model_copy(update={"obb": None})
    with pytest.raises(ValueError):
        obb_surface_distance(a, b)
    with pytest.raises(ValueError):
        obb_surface_distance(b, a)
