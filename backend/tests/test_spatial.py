import math
import random

import pytest

from app.models import SceneObject
from app.spatial import (
    AROUND_DEFAULT_RADIUS,
    ON_SURFACE_VERTICAL_TOLERANCE,
    around,
    around_evidence,
    bbox_surface_distance,
    on_surface,
    source_to_viewer,
)
from fixtures_geometry import load_real_catalog, make_box


def test_catalog_preserves_dataset_and_coordinates():
    """Structure-only checks on the real catalog; skipped when the files are missing.

    The real data has malformed records (reported as warnings), so counts and `not warnings` are not asserted.
    """
    objects, rooms, warnings = load_real_catalog()
    assert objects, "a catalog with no valid objects cannot be checked"
    assert isinstance(warnings, list) and all(isinstance(message, str) for message in warnings)
    assert all(isinstance(room.room_id, str) and room.area >= 0 for room in rooms)

    ids = [obj.object_id for obj in objects]
    assert len(ids) == len(set(ids))
    for obj in objects:
        assert all(obj.min[axis] <= obj.center[axis] <= obj.max[axis] for axis in range(3))
        assert all(obj.dimensions[axis] == pytest.approx(obj.max[axis] - obj.min[axis]) for axis in range(3))
        assert len(obj.source_corners) == 8
        # Coordinates pass through source_to_viewer exactly once: viewer AABB == AABB of (x, z, -y) of the source.
        viewer = [source_to_viewer(point) for point in obj.source_corners]
        lo = tuple(min(p[axis] for p in viewer) for axis in range(3))
        hi = tuple(max(p[axis] for p in viewer) for axis in range(3))
        assert obj.min == pytest.approx(lo) and obj.max == pytest.approx(hi)
        # obb is None (disclosed AABB fallback) or consistent with the AABB it was built from.
        if obj.obb is not None:
            assert obj.obb.center == pytest.approx(tuple((a + b) / 2 for a, b in zip(lo, hi)), abs=1e-6)
            assert obj.obb.half_extents[1] == pytest.approx(obj.dimensions[1] / 2, abs=1e-6)
            assert all(lo[0] - 1e-6 <= x <= hi[0] + 1e-6 for x, _ in obj.obb.footprint)
            assert all(lo[2] - 1e-6 <= z <= hi[2] + 1e-6 for _, z in obj.obb.footprint)
    # Each object without an OBB has a matching warning; none is silent.
    without_obb = [obj.object_id for obj in objects if obj.obb is None]
    assert all(any(object_id in message for message in warnings) for object_id in without_obb)


def test_surface_distance_is_zero_for_intersection():
    objects, _, _ = load_real_catalog()
    assert bbox_surface_distance(objects[0], objects[0]) == 0


# ---------------------------------------------------------------- on_surface (task 3.3)
# Synthetic fixtures only. Viewer-world axes: X right, Y up (vertical), Z forward. Footprint is XZ.

TOL = ON_SURFACE_VERTICAL_TOLERANCE


def reference_box(rng: random.Random | None = None, yaw_deg: float = 0.0) -> SceneObject:
    if rng is None:
        return make_box("ref", "table", (0.0, 0.5, 0.0), (2.0, 1.0, 2.0), yaw_deg)
    center = (rng.uniform(-5, 5), rng.uniform(0.2, 2.0), rng.uniform(-5, 5))
    size = (rng.uniform(0.5, 3.0), rng.uniform(0.2, 2.0), rng.uniform(0.5, 3.0))
    return make_box("ref", "table", center, size, yaw_deg)


def subject_with_min_y(
    target_min_y: float,
    xz_center: tuple[float, float],
    size=(0.5, 0.5, 0.5),
    object_id: str = "sub",
    exact: bool = False,
) -> SceneObject:
    """Subject whose ``min[1]`` is ``target_min_y``.

    With ``exact=True`` the centre is nudged so ``min[1] == target_min_y`` bit-for-bit. That is only possible when the
    target and centre share a float binade, so exact callers pick targets in [1, 1.75).
    """
    cy = target_min_y + size[1] / 2
    obj = make_box(object_id, "cup", (xz_center[0], cy, xz_center[1]), size)
    if not exact:
        return obj
    for _ in range(8):
        if obj.min[1] == target_min_y:
            return obj
        cy = math.nextafter(cy, math.inf if obj.min[1] < target_min_y else -math.inf)
        obj = make_box(object_id, "cup", (xz_center[0], cy, xz_center[1]), size)
    raise AssertionError("could not realise requested min y exactly")


def inside_xz(ref: SceneObject, rng: random.Random, size_xz: tuple[float, float]) -> tuple[float, float]:
    """A subject XZ centre whose footprint strictly overlaps ref's AABB footprint."""
    x = rng.uniform(ref.min[0] - size_xz[0] / 2 + 0.05, ref.max[0] + size_xz[0] / 2 - 0.05)
    z = rng.uniform(ref.min[2] - size_xz[1] / 2 + 0.05, ref.max[2] + size_xz[1] / 2 - 0.05)
    return x, z


def outside_xz(ref: SceneObject, rng: random.Random, size_xz: tuple[float, float]) -> tuple[float, float]:
    """A subject XZ centre whose footprint is disjoint from ref's, separated on X, Z or both."""
    gap = rng.uniform(0.05, 3.0)
    axis = rng.choice(("x", "z", "xz"))
    sx = rng.choice((-1, 1))
    sz = rng.choice((-1, 1))
    cx = (ref.min[0] + ref.max[0]) / 2
    cz = (ref.min[2] + ref.max[2]) / 2
    if "x" in axis:
        cx = ref.max[0] + size_xz[0] / 2 + gap if sx > 0 else ref.min[0] - size_xz[0] / 2 - gap
    if "z" in axis:
        cz = ref.max[2] + size_xz[1] / 2 + gap if sz > 0 else ref.min[2] - size_xz[1] / 2 - gap
    return cx, cz


SEEDS = list(range(12))


# Property 4: identity exclusion
@pytest.mark.parametrize("seed", SEEDS)
def test_on_surface_identity_is_always_false(seed):
    """**Validates: Requirements 7.2**"""
    rng = random.Random(seed)
    obj = make_box(
        f"obj{seed}",
        "thing",
        (rng.uniform(-5, 5), rng.uniform(0.2, 3), rng.uniform(-5, 5)),
        (rng.uniform(0.2, 3), rng.uniform(0.2, 3), rng.uniform(0.2, 3)),
        rng.uniform(0, 180),
    )
    assert on_surface(obj, obj) is False


def test_on_surface_same_id_different_geometry_is_false():
    """Identity is decided by object_id, even when the geometry would otherwise qualify."""
    ref = reference_box()
    twin = subject_with_min_y(ref.max[1], (0.0, 0.0), object_id=ref.object_id)
    assert on_surface(twin, ref) is False


# Property 5: classification
@pytest.mark.parametrize("seed", SEEDS)
def test_on_surface_true_when_y_gap_in_range_and_xz_overlaps(seed):
    """**Validates: Requirements 7.1, 7.7**"""
    rng = random.Random(1000 + seed)
    ref = reference_box(rng, yaw_deg=rng.choice((0.0, rng.uniform(0, 180))))
    size = (rng.uniform(0.2, 1.5), rng.uniform(0.2, 1.0), rng.uniform(0.2, 1.5))
    gap = rng.uniform(0.001, TOL - 0.001)
    sub = subject_with_min_y(ref.max[1] + gap, inside_xz(ref, rng, (size[0], size[2])), size)
    assert ref.max[1] <= sub.min[1] <= ref.max[1] + TOL
    assert on_surface(sub, ref) is True


@pytest.mark.parametrize("seed", SEEDS)
def test_on_surface_false_when_y_gap_outside_range_even_if_xz_overlaps(seed):
    """**Validates: Requirements 7.1, 7.7**"""
    rng = random.Random(2000 + seed)
    ref = reference_box(rng)
    size = (rng.uniform(0.2, 1.5), rng.uniform(0.2, 1.0), rng.uniform(0.2, 1.5))
    # Alternate between floating too high and sunk below the reference top.
    gap = TOL + rng.uniform(0.01, 3.0) if seed % 2 == 0 else -rng.uniform(0.01, ref.dimensions[1])
    sub = subject_with_min_y(ref.max[1] + gap, inside_xz(ref, rng, (size[0], size[2])), size)
    assert on_surface(sub, ref) is False


@pytest.mark.parametrize("seed", SEEDS)
def test_on_surface_false_when_xz_disjoint_even_if_y_gap_holds(seed):
    """**Validates: Requirements 7.1, 7.7**"""
    rng = random.Random(3000 + seed)
    ref = reference_box(rng)
    size = (rng.uniform(0.2, 1.5), rng.uniform(0.2, 1.0), rng.uniform(0.2, 1.5))
    gap = rng.uniform(0.001, TOL - 0.001)
    sub = subject_with_min_y(ref.max[1] + gap, outside_xz(ref, rng, (size[0], size[2])), size)
    assert ref.max[1] <= sub.min[1] <= ref.max[1] + TOL
    assert on_surface(sub, ref) is False


def test_on_surface_xz_touching_edges_do_not_overlap():
    """Footprint overlap is strict: sharing only an edge is not support."""
    ref = reference_box()  # X, Z in [-1, 1]
    sub = subject_with_min_y(ref.max[1], (1.25, 0.0), exact=True)  # subject X in [1.0, 1.5]
    assert sub.min[0] == ref.max[0]
    assert on_surface(sub, ref) is False


@pytest.mark.parametrize(
    ("gap_offset", "expected"),
    [
        (0.0, True),
        (TOL, True),
        (TOL + 1e-6, False),
        (-1e-6, False),
    ],
    ids=["gap_0.0", "gap_0.15", "gap_0.15+1e-6", "gap_-1e-6"],
)
def test_on_surface_vertical_boundaries(gap_offset, expected):
    """**Validates: Requirements 7.1, 7.7**"""
    ref = reference_box()
    if gap_offset == TOL:
        target = ref.max[1] + ON_SURFACE_VERTICAL_TOLERANCE  # exactly the predicate's upper bound
    elif gap_offset == TOL + 1e-6:
        target = ref.max[1] + ON_SURFACE_VERTICAL_TOLERANCE + 1e-6
    else:
        target = ref.max[1] + gap_offset
    sub = subject_with_min_y(target, (0.0, 0.0), exact=target >= 1.0)
    assert on_surface(sub, ref) is expected


def test_on_surface_cup_on_table_and_reverse():
    table = make_box("table", "table", (0.0, 0.375, 0.0), (1.5, 0.75, 1.0))
    cup = make_box("cup", "cup", (0.25, 0.75 + 0.05, 0.1), (0.1, 0.1, 0.1))
    assert on_surface(cup, table) is True
    assert on_surface(table, cup) is False


def test_on_surface_regression_depth_separation_is_not_stacked():
    """Two objects at the same height separated only along Z (viewer depth) are not stacked.

    The old implementation read Z as vertical, so a depth offset inside the 0.15 m tolerance looked like stacking.
    """
    ref = make_box("ref", "table", (0.0, 0.5, 0.0), (2.0, 1.0, 2.0))  # Z in [-1, 1], Y in [0, 1]
    # Subject sits right behind/in front of the table in Z (gap 0.05 <= 0.15), same floor height, same X span.
    for z_center in (1.0 + 0.05 + 0.25, -(1.0 + 0.05 + 0.25)):
        sub = make_box("sub", "chair", (0.0, 0.25, z_center), (0.5, 0.5, 0.5))
        assert on_surface(sub, ref) is False
        assert on_surface(ref, sub) is False
    # Same configuration in the true vertical direction is stacked.
    stacked = make_box("stacked", "cup", (0.0, 1.0 + 0.05 + 0.25, 0.0), (0.5, 0.5, 0.5))
    assert on_surface(stacked, ref) is True


# ---------------------------------------------------------------- around (task 3.5)
# Synthetic fixtures only. Angles are atan2(dz, dx) on the XZ plane (X right, Y up, Z forward); Y is never an angle input.

AROUND_SEEDS = list(range(15))
AROUND_BOUNDARY_EPS = 1e-6  # skip float-ambiguous coverage == 180 draws in the random tests


def around_reference(rng: random.Random | None = None) -> SceneObject:
    if rng is None:
        return make_box("ref", "table", (0.0, 0.5, 0.0), (1.0, 1.0, 1.0))
    center = (rng.uniform(-4, 4), rng.uniform(0.3, 1.5), rng.uniform(-4, 4))
    size = (rng.uniform(0.6, 1.2), rng.uniform(0.5, 1.5), rng.uniform(0.6, 1.2))
    return make_box("ref", "table", center, size, rng.uniform(0, 180))


def candidate_at(
    object_id: str, ref: SceneObject, angle_deg: float, distance: float, y: float | None = None
) -> SceneObject:
    """Small chair whose centre lies `distance` from the reference centre at XZ angle `angle_deg`."""
    theta = math.radians(angle_deg)
    cy = ref.center[1] if y is None else y
    center = (ref.center[0] + distance * math.cos(theta), cy, ref.center[2] + distance * math.sin(theta))
    return make_box(object_id, "chair", center, (0.3, 0.4, 0.3))


def xz_angle_deg(candidate: SceneObject, ref: SceneObject) -> float:
    return math.degrees(math.atan2(candidate.center[2] - ref.center[2], candidate.center[0] - ref.center[0])) % 360.0


def xz_coverage_deg(objects: list[SceneObject], ref: SceneObject) -> float:
    """360 minus the largest circular gap between XZ angles (independent re-implementation)."""
    angles = sorted(xz_angle_deg(obj, ref) for obj in objects)
    gaps = [b - a for a, b in zip(angles, angles[1:])]
    gaps.append(angles[0] + 360.0 - angles[-1])
    return 360.0 - max(gaps)


def in_radius(candidates: list[SceneObject], ref: SceneObject, radius: float) -> list[SceneObject]:
    return [
        c for c in candidates if c.object_id != ref.object_id and 0.0 < bbox_surface_distance(c, ref) <= radius
    ]


def assert_around_properties(candidates: list[SceneObject], ref: SceneObject, radius: float) -> list[SceneObject]:
    result = around(candidates, ref, radius)
    within = in_radius(candidates, ref, radius)
    # Property 6: radius filter invariant
    for obj in result:
        assert bbox_surface_distance(obj, ref) <= radius
        assert obj.object_id != ref.object_id
    # Property 7: angular span gating
    if result:
        assert xz_coverage_deg(result, ref) >= 180.0 - AROUND_BOUNDARY_EPS
        assert {o.object_id for o in result} == {o.object_id for o in within}
    elif len(within) >= 2:
        coverage = xz_coverage_deg(within, ref)
        if abs(coverage - 180.0) > AROUND_BOUNDARY_EPS:
            assert coverage < 180.0
    return result


# Property 6 / Property 7, random scenes whose in-radius candidates sit inside a < 180 degree window -> []
@pytest.mark.parametrize("seed", AROUND_SEEDS)
def test_around_one_sided_scene_returns_empty(seed):
    """**Validates: Requirements 8.1, 8.2**"""
    rng = random.Random(4000 + seed)
    ref = around_reference(rng)
    start = rng.uniform(0, 360)
    width = rng.uniform(10, 150)
    candidates = [
        candidate_at(f"near{i}", ref, start + rng.uniform(0, width), rng.uniform(1.2, 1.9), rng.uniform(0.1, 2.0))
        for i in range(rng.randint(2, 6))
    ]
    # Out-of-radius extras at arbitrary angles must not influence the outcome.
    candidates += [
        candidate_at(f"far{i}", ref, rng.uniform(0, 360), rng.uniform(3.3, 4.0)) for i in range(rng.randint(0, 3))
    ]
    assert len(in_radius(candidates, ref, AROUND_DEFAULT_RADIUS)) >= 2
    assert assert_around_properties(candidates, ref, AROUND_DEFAULT_RADIUS) == []


# Property 6 / Property 7, random scenes with in-radius candidates spread over >= 240 degrees -> returned
@pytest.mark.parametrize("seed", AROUND_SEEDS)
def test_around_spread_scene_returns_in_radius_candidates(seed):
    """**Validates: Requirements 8.1, 8.2**"""
    rng = random.Random(5000 + seed)
    ref = around_reference(rng)
    base = rng.uniform(0, 360)
    candidates = [
        candidate_at(f"ring{i}", ref, base + 120.0 * i + rng.uniform(-10, 10), rng.uniform(1.2, 1.9))
        for i in range(3)
    ]
    candidates += [
        candidate_at(f"extra{i}", ref, rng.uniform(0, 360), rng.uniform(1.2, 4.0), rng.uniform(0.1, 2.0))
        for i in range(rng.randint(0, 4))
    ]
    result = assert_around_properties(candidates, ref, AROUND_DEFAULT_RADIUS)
    assert result, "three candidates ~120 degrees apart must be returned"
    assert {"ring0", "ring1", "ring2"} <= {o.object_id for o in result}


# Property 6: radius filter invariant for arbitrary radii, including candidates outside the radius
@pytest.mark.parametrize("seed", AROUND_SEEDS)
def test_around_radius_filter_invariant_random_radius(seed):
    """**Validates: Requirements 8.1**"""
    rng = random.Random(6000 + seed)
    ref = around_reference(rng)
    radius = rng.uniform(0.3, 3.0)
    candidates = [
        candidate_at(f"c{i}", ref, rng.uniform(0, 360), rng.uniform(1.2, 4.0), rng.uniform(0.1, 2.0))
        for i in range(rng.randint(2, 10))
    ]
    assert_around_properties(candidates, ref, radius)


def test_around_excludes_the_reference_itself():
    """**Validates: Requirements 8.1**"""
    ref = around_reference()
    chairs = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate((0, 120, 240))]
    result = around([ref, *chairs], ref)
    assert ref.object_id not in {o.object_id for o in result}
    assert len(result) == 3


# Explicit angular cases (reference is a 1 m cube at the origin; chairs 1.2 m from its centre)
@pytest.mark.parametrize(
    ("angles", "expected"),
    [
        ((0, 40, 80), False),  # one side, coverage 80
        ((10, 90, 170), False),  # coverage 160, just under a half turn
        ((0, 100, 200), True),  # coverage 200
        ((0, 170, 190), True),  # chairs on opposite sides, coverage 190
        ((45, 135, 225, 315), True),  # all round
        ((0, 90, 180), True),  # coverage exactly 180 is enough
    ],
    ids=["one_side_80", "one_side_160", "span_200", "opposite_190", "all_round", "exactly_180"],
)
def test_around_angular_cases(angles, expected):
    """**Validates: Requirements 8.2**"""
    ref = around_reference()
    chairs = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate(angles)]
    result = around(chairs, ref)
    assert bool(result) is expected
    if expected:
        assert {o.object_id for o in result} == {c.object_id for c in chairs}


def test_around_angles_use_xz_not_xy():
    """Chairs spread across the full circle in XZ but at the same X: an XY reading would see one side only."""
    ref = around_reference()
    # Same X as the reference centre, on both sides in Z (front and behind).
    chairs = [candidate_at("front", ref, 90, 1.2), candidate_at("behind", ref, 270, 1.2)]
    assert [c.center[0] for c in chairs] == pytest.approx([ref.center[0]] * 2)
    assert {o.object_id for o in around(chairs, ref)} == {"front", "behind"}


def test_around_chairs_differing_only_in_height_are_one_side():
    """Same XZ angle at different heights is one direction, so it gives no angular spread."""
    ref = around_reference()
    chairs = [candidate_at(f"c{i}", ref, 30, 1.2, y=0.3 + 0.4 * i) for i in range(3)]
    assert around(chairs, ref) == []


# A candidate stacked directly above the reference (same XZ, different Y) does not change coverage.
# Its XZ offset is zero, so its angle is atan2(0, 0) = 0; the cases below keep 0 degrees inside the existing span.
@pytest.mark.parametrize("stack_gap", [0.05, 0.5, 1.5])
def test_around_stacked_candidate_does_not_rescue_one_sided_chairs(stack_gap):
    """**Validates: Requirements 8.2**"""
    ref = around_reference()  # Y in [0, 1]
    chairs = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate((-40, 0, 40))]
    stacked = make_box("stacked", "lamp", (ref.center[0], 1.0 + stack_gap + 0.15, ref.center[2]), (0.3, 0.3, 0.3))
    assert 0.0 < bbox_surface_distance(stacked, ref) <= AROUND_DEFAULT_RADIUS
    assert around(chairs, ref) == []
    assert around([*chairs, stacked], ref) == []


@pytest.mark.parametrize("stack_gap", [0.05, 0.5, 1.5])
def test_around_stacked_candidate_does_not_break_opposite_chairs(stack_gap):
    """**Validates: Requirements 8.2**"""
    ref = around_reference()
    chairs = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate((0, 100, 200))]
    stacked = make_box("stacked", "lamp", (ref.center[0], 1.0 + stack_gap + 0.15, ref.center[2]), (0.3, 0.3, 0.3))
    without = {o.object_id for o in around(chairs, ref)}
    with_stacked = {o.object_id for o in around([*chairs, stacked], ref)}
    assert without == {"c0", "c1", "c2"}
    assert {"c0", "c1", "c2"} <= with_stacked
    assert xz_coverage_deg([*chairs, stacked], ref) == pytest.approx(xz_coverage_deg(chairs, ref))


# ---------------------------------------------------------------- around_evidence (task 3.15)
# Synthetic fixtures only; reuses the around helpers above (reference = 1 m cube at the origin).


def test_around_evidence_not_near_when_nothing_is_within_radius():
    """**Validates: Requirements 8.1, 8.2**"""
    ref = around_reference()
    far = [candidate_at(f"far{i}", ref, angle, 4.0) for i, angle in enumerate((0, 120, 240))]
    evidence = around_evidence(far, ref)
    assert evidence["classification"] == "not_near"
    assert evidence["candidates"] == []
    assert evidence["angular_coverage"] == 0.0
    assert evidence["largest_gap_deg"] == 360.0
    assert evidence["circular_gaps"] == []
    assert around(far, ref) == []


def test_around_evidence_empty_candidates_and_reference_only_are_not_near():
    """**Validates: Requirements 8.1**"""
    ref = around_reference()
    assert around_evidence([], ref)["classification"] == "not_near"
    assert around_evidence([ref], ref)["classification"] == "not_near"


def test_around_evidence_one_side_cluster_is_near_one_side():
    """**Validates: Requirements 8.2**"""
    ref = around_reference()
    chairs = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate((0, 40, 80))]
    evidence = around_evidence(chairs, ref)
    assert evidence["classification"] == "near_one_side"
    assert evidence["angular_coverage"] == pytest.approx(80.0)
    assert evidence["largest_gap_deg"] == pytest.approx(280.0)
    assert around(chairs, ref) == []


def test_around_evidence_single_candidate_is_near_one_side():
    """Proximity alone never yields `around`."""
    ref = around_reference()
    evidence = around_evidence([candidate_at("c0", ref, 30, 1.2)], ref)
    assert evidence["classification"] == "near_one_side"
    assert evidence["angular_coverage"] == 0.0
    assert evidence["largest_gap_deg"] == 360.0
    assert evidence["circular_gaps"] == [360.0]
    assert around([candidate_at("c0", ref, 30, 1.2)], ref) == []


def test_around_evidence_full_ring_is_around():
    """**Validates: Requirements 8.1, 8.2**"""
    ref = around_reference()
    chairs = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate((0, 120, 240))]
    evidence = around_evidence(chairs, ref)
    assert evidence["classification"] == "around"
    assert evidence["angular_coverage"] == pytest.approx(240.0)
    assert evidence["largest_gap_deg"] == pytest.approx(120.0)
    assert evidence["circular_gaps"] == pytest.approx([120.0, 120.0, 120.0])
    assert sum(evidence["circular_gaps"]) == pytest.approx(360.0)
    assert {o.object_id for o in around(chairs, ref)} == {"c0", "c1", "c2"}


def test_around_evidence_per_candidate_fields_and_xz_angles():
    """**Validates: Requirements 8.1, 8.2**"""
    ref = around_reference()
    chairs = [candidate_at("east", ref, 0, 1.2), candidate_at("south", ref, 90, 1.3), candidate_at("west", ref, 180, 1.2)]
    far = candidate_at("far", ref, 270, 4.0)
    evidence = around_evidence([*chairs, far, ref], ref)
    by_id = {item["object_id"]: item for item in evidence["candidates"]}
    assert set(by_id) == {"east", "south", "west"}  # reference and out-of-radius candidate are absent
    assert by_id["east"]["angle_deg"] == pytest.approx(0.0, abs=1e-6) or by_id["east"]["angle_deg"] == pytest.approx(360.0)
    assert by_id["south"]["angle_deg"] == pytest.approx(90.0)  # +Z is 90 degrees: the angle is atan2(dz, dx)
    assert by_id["west"]["angle_deg"] == pytest.approx(180.0)
    for chair in chairs:
        assert by_id[chair.object_id]["distance"] == pytest.approx(bbox_surface_distance(chair, ref))
        assert 0.0 <= by_id[chair.object_id]["angle_deg"] < 360.0


@pytest.mark.parametrize(
    ("angles", "expected"),
    [
        ((0, 40, 80), "near_one_side"),
        ((10, 90, 170), "near_one_side"),
        ((0, 100, 200), "around"),
        ((0, 170, 190), "around"),
        ((45, 135, 225, 315), "around"),
        ((0, 90, 180), "around"),  # coverage exactly 180 counts as around, as in `around`
    ],
    ids=["one_side_80", "one_side_160", "span_200", "opposite_190", "all_round", "exactly_180"],
)
def test_around_evidence_matches_around_on_explicit_cases(angles, expected):
    """**Validates: Requirements 8.2**"""
    ref = around_reference()
    chairs = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate(angles)]
    assert around_evidence(chairs, ref)["classification"] == expected
    assert bool(around(chairs, ref)) is (expected == "around")


@pytest.mark.parametrize("seed", AROUND_SEEDS)
def test_around_evidence_consistent_with_around_on_random_scenes(seed):
    """`around` is non-empty iff the classification is "around"; both share the radius / dead-zone filter.

    **Validates: Requirements 8.1, 8.2**
    """
    rng = random.Random(7000 + seed)
    ref = around_reference(rng)
    radius = rng.uniform(0.5, 3.0)
    dead_zone = rng.choice([0.0, rng.uniform(0.0, 0.6)])
    candidates = [
        candidate_at(f"c{i}", ref, rng.uniform(0, 360), rng.uniform(1.0, 4.0), rng.uniform(0.1, 2.0))
        for i in range(rng.randint(0, 8))
    ]
    evidence = around_evidence(candidates, ref, radius, dead_zone)
    result = around(candidates, ref, radius, dead_zone)

    assert {item["object_id"] for item in evidence["candidates"]} == {
        c.object_id for c in candidates if dead_zone < bbox_surface_distance(c, ref) <= radius
    }
    if evidence["candidates"]:
        within = [c for c in candidates if c.object_id in {i["object_id"] for i in evidence["candidates"]}]
        assert evidence["angular_coverage"] == pytest.approx(xz_coverage_deg(within, ref))
        assert evidence["largest_gap_deg"] == pytest.approx(360.0 - evidence["angular_coverage"])
    if abs(evidence["angular_coverage"] - 180.0) > AROUND_BOUNDARY_EPS:
        assert bool(result) is (evidence["classification"] == "around")
    if result:
        assert {o.object_id for o in result} == {item["object_id"] for item in evidence["candidates"]}
        assert evidence["classification"] == "around"
    else:
        assert evidence["classification"] in ("not_near", "near_one_side")
    assert (evidence["classification"] == "not_near") is (not evidence["candidates"])


def test_around_evidence_dead_zone_excludes_touching_candidates_like_around():
    """**Validates: Requirements 8.1**"""
    ref = around_reference()
    ring = [candidate_at(f"c{i}", ref, angle, 1.2) for i, angle in enumerate((0, 120, 240))]
    distances = [bbox_surface_distance(c, ref) for c in ring]  # differ with the angle on a cube
    above_all, below_all = max(distances) + 0.01, min(distances) - 0.01
    evidence = around_evidence(ring, ref, dead_zone=above_all)
    assert evidence["classification"] == "not_near"
    assert evidence["candidates"] == []
    assert around(ring, ref, dead_zone=above_all) == []
    assert around_evidence(ring, ref, dead_zone=below_all)["classification"] == "around"
    assert len(around(ring, ref, dead_zone=below_all)) == 3
