"""Unit tests for the spatial predicates in app.spatial (viewer-world: X right, Y up, Z forward).

Sections:
  1. Shared helpers
  2. inside / touching / above_below / on_top_of      (task 3.13)
  3. between / compare / object-relative directional  (task 3.14, added later)
All geometry is synthetic (make_box); no catalog is loaded.
"""

from __future__ import annotations

import math

import pytest
from fixtures_geometry import make_box

from app.models import ComparisonSpec, RelationEvidence, SceneObject
from app.spatial import (
    BETWEEN_LATERAL_TOLERANCE,
    BETWEEN_MAX_PAIRS,
    CONTACT_TOLERANCE,
    DIRECTION_DEAD_ZONE,
    PENETRATION_TOLERANCE,
    SUPPORT_FOOTPRINT_OVERLAP_MIN,
    SUPPORT_GAP_MAX,
    SUPPORT_GAP_MIN,
    VERTICAL_RELATION_TOLERANCE,
    above_below,
    above_below_evidence,
    bbox_surface_distance,
    between,
    between_evidence,
    between_sets,
    between_sets_evidence,
    compare,
    compare_evidence,
    directional,
    directional_evidence,
    inside,
    inside_evidence,
    on_top_of,
    on_top_of_evidence,
    touching,
    touching_evidence,
)

# ---------------------------------------------------------------------------
# 1. Shared helpers
# ---------------------------------------------------------------------------


def box(
    object_id: str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    yaw_deg: float = 0.0,
) -> SceneObject:
    return make_box(object_id, "box", center, size, yaw_deg)


def slab(object_id: str, y_min: float, y_max: float, x: float = 0.0, z: float = 0.0, width: float = 1.0) -> SceneObject:
    """Axis-aligned box with the given vertical extent and a width x width footprint."""
    return box(object_id, (x, (y_min + y_max) / 2, z), (width, y_max - y_min, width))


def test_constants_match_design() -> None:
    assert (CONTACT_TOLERANCE, PENETRATION_TOLERANCE, VERTICAL_RELATION_TOLERANCE) == (0.02, 0.05, 0.05)
    assert (SUPPORT_GAP_MIN, SUPPORT_GAP_MAX, SUPPORT_FOOTPRINT_OVERLAP_MIN) == (-0.03, 0.15, 0.25)


# ---------------------------------------------------------------------------
# 2a. inside
# ---------------------------------------------------------------------------


def test_inside_fully_contained() -> None:
    room = box("room", (0, 1, 0), (4, 2, 4))
    item = box("item", (0, 1, 0), (1, 1, 1))
    result, evidence = inside_evidence(item, room)
    assert result is True and inside(item, room) is True
    assert evidence.measurements == {"corners_inside": 8.0, "center_inside": 1.0}
    assert evidence.matched is True and evidence.coordinate_space == "viewer_world"
    assert evidence.geometry_method == "obb_upright"


def test_inside_is_not_symmetric() -> None:
    room = box("room", (0, 1, 0), (4, 2, 4))
    item = box("item", (0, 1, 0), (1, 1, 1))
    assert inside(room, item) is False


def test_inside_center_inside_but_one_corner_outside_is_false() -> None:
    room = box("room", (0, 1, 0), (4, 2, 4))
    sticking_out = box("long", (1.0, 1, 0), (3, 1, 1))  # x in [-0.5, 2.5]; room x max is 2
    result, evidence = inside_evidence(sticking_out, room)
    assert result is False
    assert evidence.measurements["center_inside"] == 1.0
    assert evidence.measurements["corners_inside"] == 4.0


def test_inside_vertical_axis_is_y() -> None:
    room = box("room", (0, 1, 0), (4, 2, 4))
    too_tall = box("tall", (0, 1, 0), (1, 3, 1))  # y in [-0.5, 2.5]
    assert inside(too_tall, room) is False


@pytest.mark.parametrize(
    ("width", "expected"),
    [(4.0, True), (4.08, True), (4.1, True), (4.12, False)],  # overshoot per side: 0, 0.04, 0.05 (boundary), 0.06
)
def test_inside_tolerance_boundary(width: float, expected: bool) -> None:
    room = box("room", (0, 1, 0), (4, 2, 4))
    item = box("item", (0, 1, 0), (width, 1, 1))
    assert inside(item, room) is expected


def test_inside_explicit_tolerance_override() -> None:
    room = box("room", (0, 1, 0), (4, 2, 4))
    item = box("item", (0, 1, 0), (4.2, 1, 1))  # 0.1 per side
    assert inside(item, room) is False
    assert inside(item, room, tolerance=0.1) is True


def test_inside_rotated_reference_contains_rotated_subject() -> None:
    room = box("room", (1, 1, 2), (4, 2, 2), yaw_deg=30)
    item = box("item", (1, 1, 2), (1, 1, 0.5), yaw_deg=30)
    assert room.obb is not None and item.obb is not None
    assert inside(item, room) is True


def test_inside_uses_oriented_frame_not_aabb() -> None:
    room = box("room", (0, 1, 0), (4, 1, 1), yaw_deg=45)
    along_axis = box("on_axis", (1.2, 1, 1.2), (0.2, 0.5, 0.2))
    off_axis = box("off_axis", (1.2, 1, -1.2), (0.2, 0.5, 0.2))  # inside the room's AABB, outside its OBB
    assert room.min[0] < 1.3 < room.max[0] and room.min[2] < -1.3 < room.max[2]
    assert inside(off_axis, room) is False
    assert inside(along_axis, room) is True


def test_inside_identity_excluded() -> None:
    item = box("item", (0, 1, 0), (1, 1, 1))
    result, evidence = inside_evidence(item, item)
    assert result is False and evidence.matched is False and evidence.fallback == "same_object"


def test_inside_falls_back_to_aabb_when_reference_has_no_obb() -> None:
    room = box("room", (0, 1, 0), (4, 2, 4)).model_copy(update={"obb": None})
    item = box("item", (0, 1, 0), (1, 1, 1))
    result, evidence = inside_evidence(item, room)
    assert result is True
    assert evidence.geometry_method == "aabb" and evidence.fallback == "obb_unavailable→aabb"


# ---------------------------------------------------------------------------
# 2b. touching (vs near)
# ---------------------------------------------------------------------------


def _pair_along_x(gap: float, yaw_deg: float = 0.0) -> tuple[SceneObject, SceneObject]:
    """Two unit cubes separated by `gap` (negative = penetration) along the first box's local u axis."""
    yaw = math.radians(yaw_deg)
    offset = 1.0 + gap
    first = box("a", (0, 0.5, 0), (1, 1, 1), yaw_deg)
    second = box("b", (offset * math.cos(yaw), 0.5, offset * math.sin(yaw)), (1, 1, 1), yaw_deg)
    return first, second


@pytest.mark.parametrize("yaw_deg", [0.0, 30.0])
@pytest.mark.parametrize(
    ("gap", "expected"),
    [
        (0.0, "touching"),
        (0.01, "touching"),
        (0.02, "touching"),  # boundary
        (0.03, "separate"),
        (-0.04, "touching"),  # penetration 0.04
        (-0.05, "touching"),  # boundary
        (-0.06, "intersecting"),
        (-0.5, "intersecting"),
    ],
)
def test_touching_classification(gap: float, expected: str, yaw_deg: float) -> None:
    first, second = _pair_along_x(gap, yaw_deg)
    assert touching(first, second) == expected
    assert touching(second, first) == expected


def test_touching_gap_003_is_separate_but_near_at_radius_half_metre() -> None:
    first, second = _pair_along_x(0.03)
    assert touching(first, second) == "separate"
    assert bbox_surface_distance(first, second) <= 0.5  # `near` with radius 0.5 matches


def test_touching_evidence_measurements() -> None:
    first, second = _pair_along_x(-0.04)
    result, evidence = touching_evidence(first, second)
    assert result == "touching" and evidence.matched is True
    assert evidence.measurements["penetration"] == pytest.approx(0.04)
    assert evidence.measurements["distance"] == pytest.approx(0.0)
    assert evidence.threshold == CONTACT_TOLERANCE and evidence.tolerance == PENETRATION_TOLERANCE

    result, evidence = touching_evidence(*_pair_along_x(0.01))
    assert result == "touching"
    assert evidence.measurements["distance"] == pytest.approx(0.01)
    assert evidence.measurements["penetration"] == 0.0


def test_touching_vertical_contact_and_penetration_use_y_axis() -> None:
    base = slab("base", 0.0, 1.0)
    assert touching(slab("on_base", 1.01, 2.0), base) == "touching"
    assert touching(slab("sunk", 0.94, 2.0), base) == "intersecting"
    assert touching(slab("floating", 1.05, 2.0), base) == "separate"


def test_touching_identity_excluded() -> None:
    item = box("item", (0, 0.5, 0), (1, 1, 1))
    result, evidence = touching_evidence(item, item)
    assert result == "separate" and evidence.matched is False and evidence.fallback == "same_object"


# ---------------------------------------------------------------------------
# 2c. above_below
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("gap", "expected"),
    [
        (0.10, "above"),
        (0.0, "above"),
        (-0.04, "above"),  # annotation noise
        (-0.05, "above"),  # boundary
        (-0.06, "vertically_overlapping"),
        (-0.5, "vertically_overlapping"),
    ],
)
def test_above_and_mirrored_below(gap: float, expected: str) -> None:
    reference = slab("ref", 0.0, 1.0)
    above_subject = slab("s_above", 1.0 + gap, 2.0 + gap)
    below_subject = slab("s_below", -1.0 - gap, 0.0 - gap)
    assert above_below(above_subject, reference) == expected
    mirrored = {"above": "below"}.get(expected, expected)
    assert above_below(below_subject, reference) == mirrored


def test_above_below_thin_coplanar_boxes_are_vertically_overlapping() -> None:
    first = slab("a", 0.0, 0.01)
    second = slab("b", 0.0, 0.01, x=3.0)
    assert above_below(first, second) == "vertically_overlapping"
    assert above_below(second, first) == "vertically_overlapping"


def test_above_below_ignores_horizontal_position() -> None:
    reference = slab("ref", 0.0, 1.0)
    far_above = slab("far", 1.2, 2.0, x=10.0, z=-7.0)
    assert above_below(far_above, reference) == "above"


def test_above_below_evidence_measurements() -> None:
    reference = slab("ref", 0.0, 1.0)
    result, evidence = above_below_evidence(slab("s", 1.10, 2.0), reference)
    assert result == "above" and evidence.matched is True
    assert evidence.measurements["vertical_gap"] == pytest.approx(0.10)
    assert evidence.measurements["xz_overlap_ratio"] == pytest.approx(1.0)
    result, evidence = above_below_evidence(slab("s", -1.0, -0.10, x=0.5), reference)
    assert result == "below"
    assert evidence.measurements["vertical_gap"] == pytest.approx(0.10)
    assert evidence.measurements["xz_overlap_ratio"] == pytest.approx(0.5)
    result, evidence = above_below_evidence(slab("s", 0.5, 1.5), reference)
    assert result == "vertically_overlapping" and evidence.matched is False
    assert evidence.measurements["vertical_gap"] == pytest.approx(-0.5)


def test_above_below_identity_excluded() -> None:
    item = slab("item", 0.0, 1.0)
    result, evidence = above_below_evidence(item, item)
    assert result == "vertically_overlapping" and evidence.matched is False and evidence.fallback == "same_object"


# ---------------------------------------------------------------------------
# 2d. on_top_of
# ---------------------------------------------------------------------------

TABLE_TOP = 0.75


def make_table() -> SceneObject:
    return box("table", (0, TABLE_TOP / 2, 0), (1.0, TABLE_TOP, 1.0))


def make_cup(
    gap: float = 0.0, x: float = 0.0, z: float = 0.0, size: float = 0.1, yaw_deg: float = 0.0, height: float = 0.1
) -> SceneObject:
    """A flat-bottomed object whose underside is `gap` above the table top (negative = sunk)."""
    return box("cup", (x, TABLE_TOP + gap + height / 2, z), (size, height, size), yaw_deg)


def test_on_top_of_cup_on_table() -> None:
    result, evidence = on_top_of_evidence(make_cup(), make_table())
    assert result is True and on_top_of(make_cup(), make_table()) is True
    assert evidence.measurements["vertical_gap"] == pytest.approx(0.0)
    assert evidence.measurements["footprint_overlap_ratio"] == pytest.approx(1.0)
    assert evidence.measurements["center_supported"] == 1.0
    assert evidence.geometry_method == "polygon_clip_xz"
    assert evidence.coordinate_space == "viewer_world" and evidence.confidence is None


def test_on_top_of_is_not_symmetric() -> None:
    assert on_top_of(make_table(), make_cup()) is False


@pytest.mark.parametrize(
    ("gap", "expected"),
    [
        (0.2, False),  # floating
        (0.16, False),
        (0.15, True),  # SUPPORT_GAP_MAX boundary
        (0.05, True),
        (-0.02, True),  # sunk 0.02
        (-0.03, True),  # SUPPORT_GAP_MIN boundary
        (-0.05, False),  # sunk 0.05
    ],
)
def test_on_top_of_vertical_gap(gap: float, expected: bool) -> None:
    assert on_top_of(make_cup(gap=gap), make_table()) is expected


def test_on_top_of_overlap_ratio_03_with_centre_over_table() -> None:
    # 1.8 x 1.8 tray whose centre (0.4, 0.4) is over the 1 x 1 table: overlap 1.0 / 3.24 = 0.31
    tray = make_cup(x=0.4, z=0.4, size=1.8)
    result, evidence = on_top_of_evidence(tray, make_table())
    assert 0.25 <= evidence.measurements["footprint_overlap_ratio"] < 0.35
    assert evidence.measurements["center_supported"] == 1.0
    assert result is True


def test_on_top_of_overlap_ratio_03_with_centre_off_the_edge() -> None:
    # 1 x 1 object shifted so 0.3 of its footprint is over the table but its centre is past the edge
    overhanging = make_cup(x=0.7, size=1.0)
    result, evidence = on_top_of_evidence(overhanging, make_table())
    assert evidence.measurements["footprint_overlap_ratio"] == pytest.approx(0.3)
    assert evidence.measurements["center_supported"] == 0.0
    assert result is False


def test_on_top_of_overlap_ratio_02_is_false_even_with_centre_over_table() -> None:
    wide = make_cup(size=2.2)  # centred; overlap 1.0 / 4.84 = 0.207
    result, evidence = on_top_of_evidence(wide, make_table())
    assert evidence.measurements["footprint_overlap_ratio"] == pytest.approx(1 / 4.84)
    assert evidence.measurements["center_supported"] == 1.0
    assert result is False


def test_on_top_of_overlap_ratio_boundary() -> None:
    assert on_top_of(make_cup(size=2.0), make_table()) is True  # ratio exactly 0.25
    assert on_top_of(make_cup(size=2.05), make_table()) is False  # ratio 0.238


def test_on_top_of_object_beside_table_at_same_height_is_false() -> None:
    table = make_table()
    neighbour = box("neighbour", (1.0, TABLE_TOP / 2, 0), (0.5, TABLE_TOP, 0.5))
    assert bbox_surface_distance(neighbour, table) <= 0.5  # `near` is true
    assert on_top_of(neighbour, table) is False


def test_on_top_of_vertical_axis_is_y_not_z() -> None:
    table = make_table()
    in_front = box("in_front", (0, TABLE_TOP / 2, 1.0), (0.5, 0.1, 0.5))
    assert on_top_of(in_front, table) is False


def test_on_top_of_rotated_support_uses_oriented_footprint() -> None:
    table = box("table", (0, TABLE_TOP / 2, 0), (2.0, TABLE_TOP, 0.6), yaw_deg=45)
    centred = make_cup(yaw_deg=45)
    corner_of_aabb = make_cup(x=0.7, z=-0.7)  # inside the table's AABB, off its rotated top
    assert table.min[0] < 0.7 < table.max[0] and table.min[2] < -0.7 < table.max[2]
    assert on_top_of(centred, table) is True
    assert on_top_of(corner_of_aabb, table) is False


def test_on_top_of_aabb_fallback_when_no_obb() -> None:
    table = make_table().model_copy(update={"obb": None})
    result, evidence = on_top_of_evidence(make_cup(), table)
    assert result is True and evidence.fallback == "obb_unavailable→aabb"


def test_on_top_of_identity_excluded() -> None:
    cup = make_cup()
    result, evidence = on_top_of_evidence(cup, cup)
    assert result is False and evidence.matched is False and evidence.fallback == "same_object"


def test_evidence_is_a_relation_evidence() -> None:
    assert isinstance(on_top_of_evidence(make_cup(), make_table())[1], RelationEvidence)


# ---------------------------------------------------------------------------
# 3. between / compare / object-relative directional  (task 3.14 adds tests below)
# ---------------------------------------------------------------------------

# ---- 3a. between ----


def make_ab(half_gap: float = 2.0) -> tuple[SceneObject, SceneObject]:
    return (
        box("A", (-half_gap, 0.25, 0), (0.5, 0.5, 0.5)),
        box("B", (half_gap, 0.25, 0), (0.5, 0.5, 0.5)),
    )


def small(object_id: str, x: float, z: float, size: float = 0.5) -> SceneObject:
    return box(object_id, (x, 0.25, z), (size, 0.5, size))


def test_between_valid_midpoint() -> None:
    a, b = make_ab()
    result, evidence = between_evidence(small("P", 0.0, 0.1), a, b)
    assert result is True and between(small("P", 0.0, 0.1), a, b) is True
    assert evidence.measurements["t"] == pytest.approx(0.5)
    assert evidence.measurements["perpendicular_distance"] == pytest.approx(0.1)
    assert evidence.geometry_method == "segment_projection_xz"
    assert (evidence.reference_id, evidence.reference_b_id) == ("A", "B")
    assert evidence.tolerance == BETWEEN_LATERAL_TOLERANCE


@pytest.mark.parametrize("x", [-3.0, 3.0])
def test_between_outside_segment_is_false(x: float) -> None:
    a, b = make_ab()
    result, evidence = between_evidence(small("P", x, 0.0), a, b)
    assert result is False
    assert not 0.0 <= evidence.measurements["t"] <= 1.0


def test_between_lateral_tolerance() -> None:
    a, b = make_ab()
    assert between(small("P", 0.0, 0.6), a, b) is False
    assert between(small("P", 0.0, BETWEEN_LATERAL_TOLERANCE), a, b) is True  # boundary is inclusive


def test_between_degenerate_segment() -> None:
    a = small("A", 1.0, 1.0)
    b = small("B", 1.0, 1.0)
    result, evidence = between_evidence(small("P", 1.0, 1.0), a, b)
    assert result is False and evidence.fallback == "degenerate_segment"


def test_between_ignores_height() -> None:
    a, b = make_ab()
    high = box("P", (0, 5.0, 0), (0.5, 0.5, 0.5))
    assert between(high, a, b) is True


def test_between_target_equal_to_reference_is_excluded() -> None:
    a, b = make_ab()
    result, evidence = between_evidence(a, a, b)
    assert result is False and evidence.fallback == "same_object"


def test_between_extents_exclude_target_overlapping_a() -> None:
    a = box("A", (-2, 0.5, 0), (2, 1, 2))  # half extent 1 along the segment
    b = box("B", (2, 0.5, 0), (0.5, 1, 0.5))
    near_a = small("P", -1.5, 0.0)  # t = 0.125, overlaps A's footprint
    assert between(near_a, a, b) is True
    result, evidence = between_evidence(near_a, a, b, use_extents=True)
    assert result is False
    assert evidence.measurements["t_min"] == pytest.approx(0.25)
    assert evidence.measurements["t_max"] == pytest.approx(1 - 0.25 / 4)
    assert between(small("P", 0.0, 0.0), a, b, use_extents=True) is True


def test_between_extents_account_for_target_width() -> None:
    a, b = make_ab()
    wide = box("P", (0, 0.25, 0.7), (0.5, 0.5, 1.0))  # d_perp 0.7, half width 0.5 -> 0.2 <= 0.5
    assert between(wide, a, b) is False
    assert between(wide, a, b, use_extents=True) is True


def test_between_extents_references_overlap() -> None:
    a = box("A", (-0.2, 0.5, 0), (1, 1, 1))
    b = box("B", (0.2, 0.5, 0), (1, 1, 1))
    result, evidence = between_evidence(small("P", 0.0, 0.0), a, b, use_extents=True)
    assert result is False and evidence.fallback == "references_overlap"


def test_between_sets_any_pair_matches() -> None:
    a_set = [small("A1", -2.0, 5.0), small("A2", -2.0, 0.0)]
    b_set = [small("B1", 2.0, 5.0), small("B2", 2.0, 0.0)]
    target = small("P", 0.0, 0.05)
    result, evidence = between_sets_evidence(target, a_set, b_set)
    assert result is True and between_sets(target, a_set, b_set) is True
    assert (evidence.reference_id, evidence.reference_b_id) == ("A2", "B2")
    assert between_sets(small("Q", 0.0, 3.5), a_set, b_set) is False


def test_between_sets_pair_cap() -> None:
    many_a = [small(f"A{i}", -2.0, 0.0) for i in range(21)]
    many_b = [small(f"B{i}", 2.0, 0.0) for i in range(20)]
    assert len(many_a) * len(many_b) > BETWEEN_MAX_PAIRS == 400
    with pytest.raises(ValueError):
        between_sets(small("P", 0.0, 0.0), many_a, many_b)
    assert between_sets(small("P", 0.0, 0.0), many_a[:20], many_b) is True


def test_property_18_between_projection_bounds_and_symmetry() -> None:
    """Property 18: a True result has t in [0, 1] and d_perp <= tolerance; the result is symmetric in A and B.

    **Validates: Requirements 7.1**
    """
    import random

    rng = random.Random(18)
    for index in range(300):
        a = box("A", (rng.uniform(-3, 3), 0.5, rng.uniform(-3, 3)), (rng.uniform(0.2, 1.5), 1, rng.uniform(0.2, 1.5)), rng.uniform(0, 90))
        b = box("B", (rng.uniform(-3, 3), 0.5, rng.uniform(-3, 3)), (rng.uniform(0.2, 1.5), 1, rng.uniform(0.2, 1.5)), rng.uniform(0, 90))
        p = box("P", (rng.uniform(-4, 4), 0.5, rng.uniform(-4, 4)), (rng.uniform(0.2, 1.5), 1, rng.uniform(0.2, 1.5)), rng.uniform(0, 90))
        for use_extents in (False, True):
            forward, evidence = between_evidence(p, a, b, use_extents)
            backward, _ = between_evidence(p, b, a, use_extents)
            assert forward == backward, (index, use_extents)
            if forward:
                assert 0.0 <= evidence.measurements["t"] <= 1.0
                assert evidence.measurements["perpendicular_distance"] <= BETWEEN_LATERAL_TOLERANCE + (
                    evidence.measurements.get("target_perpendicular_extent", 0.0)
                ) + 1e-9
                if not use_extents:
                    assert evidence.measurements["perpendicular_distance"] <= BETWEEN_LATERAL_TOLERANCE + 1e-9


# ---- 3b. compare ----


def spec(attribute: str, op: str, **kwargs: object) -> ComparisonSpec:
    return ComparisonSpec(attribute=attribute, op=op, **kwargs)  # type: ignore[arg-type]


def index(*objects: SceneObject) -> dict[str, SceneObject]:
    return {obj.object_id: obj for obj in objects}


def test_compare_larger_and_smaller_by_volume() -> None:
    big = box("big", (0, 0.5, 0), (2, 1, 2))  # 4
    mid = box("mid", (5, 0.5, 0), (1, 1, 1))  # 1
    tiny = box("tiny", (9, 0.25, 0), (0.5, 0.5, 0.5))  # 0.125
    by_id = index(big, mid, tiny)
    assert [o.object_id for o, _ in compare([tiny, big, mid], spec("volume", "max"), by_id)] == ["big"]
    assert [o.object_id for o, _ in compare([tiny, big, mid], spec("volume", "min"), by_id)] == ["tiny"]
    larger = compare([tiny, big, mid], spec("volume", "greater", reference_id="mid"), by_id)
    assert [(o.object_id, v) for o, v in larger] == [("big", pytest.approx(4.0))]
    smaller = compare([tiny, big, mid], spec("volume", "less", reference_id="mid"), by_id)
    assert [o.object_id for o, _ in smaller] == ["tiny"]


def test_compare_taller_uses_y_height() -> None:
    tall = box("tall", (0, 1.0, 0), (0.5, 2.0, 0.5))
    wide = box("wide", (3, 0.25, 0), (4.0, 0.5, 4.0))
    result = compare([wide, tall], spec("height", "max"), index(tall, wide))
    assert [(o.object_id, v) for o, v in result] == [("tall", pytest.approx(2.0))]


def test_compare_wider_uses_obb_width_on_rotated_box() -> None:
    rotated = box("rot", (0, 0.5, 0), (3, 1, 1), yaw_deg=90)  # runs 3 m along Z; AABB x-extent is 1
    plain = box("plain", (5, 0.5, 0), (2, 1, 1))
    assert rotated.dimensions[0] == pytest.approx(1.0)  # the AABB would call `plain` wider
    result, evidences = compare_evidence([rotated, plain], spec("width", "max"), index(rotated, plain))
    assert [(o.object_id, v) for o, v in result] == [("rot", pytest.approx(3.0))]
    assert all(e.geometry_method == "obb_upright" and e.fallback is None for e in evidences)


def test_compare_aabb_fallback_when_obb_missing() -> None:
    rotated = box("rot", (0, 0.5, 0), (3, 1, 1), yaw_deg=90).model_copy(update={"obb": None})
    plain = box("plain", (5, 0.5, 0), (2, 1, 1))
    result, evidences = compare_evidence([rotated, plain], spec("width", "max"), index(rotated, plain))
    assert [o.object_id for o, _ in result] == ["plain"]
    by_subject = {e.subject_id: e for e in evidences}
    assert by_subject["rot"].fallback == "aabb_dimensions" and by_subject["rot"].geometry_method == "aabb"
    assert by_subject["plain"].fallback is None


def test_compare_depth_and_footprint_area_use_obb() -> None:
    item = box("item", (0, 0.5, 0), (3, 1, 1), yaw_deg=90)
    other = box("other", (5, 0.5, 0), (1, 1, 1))
    by_id = index(item, other)
    assert compare([item], spec("depth", "max"), by_id)[0][1] == pytest.approx(1.0)
    assert compare([item], spec("footprint_area", "max"), by_id)[0][1] == pytest.approx(3.0)


def test_compare_closer_and_farther_by_selected_metric() -> None:
    ref = box("ref", (0, 0.5, 0), (1, 1, 1))
    near_big = box("near_big", (3, 0.5, 0), (4, 1, 1))  # centre 3, surface gap 0.5
    far_small = box("far_small", (-2.5, 0.5, 0), (0.5, 1, 0.5))  # centre 2.5, surface gap 1.75
    by_id = index(ref, near_big, far_small)
    surface = compare([near_big, far_small], spec("distance", "min", distance_to_id="ref"), by_id)
    assert [o.object_id for o, _ in surface] == ["near_big"] and surface[0][1] == pytest.approx(0.5)
    centre = compare([near_big, far_small], spec("distance", "min", distance_to_id="ref", distance_metric="center"), by_id)
    assert [o.object_id for o, _ in centre] == ["far_small"]
    farthest = compare([near_big, far_small], spec("distance", "max", distance_to_id="ref"), by_id)
    assert [o.object_id for o, _ in farthest] == ["far_small"]
    result, evidences = compare_evidence([near_big], spec("distance", "min", distance_to_id="ref"), by_id)
    assert evidences[0].distance_metric == "bbox_surface" and evidences[0].reference_id == "ref"


def test_compare_ties_inside_equality_band_are_equal() -> None:
    first = box("first", (0, 0.5, 0), (1, 1.000, 1))
    second = box("second", (3, 0.5, 0), (1, 1.005, 1))  # 0.005 m taller, 0.5 % more volume
    by_id = index(first, second)
    for attribute in ("height", "volume"):
        result, evidences = compare_evidence([first, second], spec(attribute, "max"), by_id)
        assert [o.object_id for o, _ in result] == ["second", "first"]  # both reported, larger value first
        assert all(e.measurements["equal"] == 1.0 for e in evidences)
        assert compare([first], spec(attribute, "greater", reference_id="second"), by_id) == []
        assert compare([second], spec(attribute, "greater", reference_id="first"), by_id) == []
    clearly = box("clearly", (6, 0.5, 0), (1, 1.02, 1))
    assert [o.object_id for o, _ in compare([first, clearly], spec("height", "max"), index(first, clearly))] == ["clearly"]


def test_compare_planar_object_is_flagged() -> None:
    rug = box("rug", (0, 0.005, 0), (3, 0.01, 3))
    table = box("table", (5, 0.5, 0), (1, 1, 1))
    result, evidences = compare_evidence([rug, table], spec("volume", "max"), index(rug, table))
    by_subject = {e.subject_id: e for e in evidences}
    assert by_subject["rug"].measurements["degenerate_dimension"] == 1.0
    assert by_subject["rug"].fallback == "degenerate_dimension"
    assert by_subject["table"].measurements["degenerate_dimension"] == 0.0 and by_subject["table"].fallback is None
    _, height_evidences = compare_evidence([rug], spec("height", "max"), index(rug))
    assert height_evidences[0].measurements["degenerate_dimension"] == 1.0 and height_evidences[0].fallback is None


def test_compare_missing_reference_raises() -> None:
    item = box("item", (0, 0.5, 0), (1, 1, 1))
    with pytest.raises(ValueError):
        compare([item], spec("height", "greater"), index(item))
    with pytest.raises(ValueError):
        compare([item], spec("distance", "min"), index(item))


# ---- 3c. directional ----


def test_directional_world_front_is_plus_z_behind_is_minus_z() -> None:
    ref = box("ref", (0, 0.5, 0), (1, 1, 1))
    ahead = box("ahead", (0, 0.5, 2), (1, 1, 1))
    back = box("back", (0, 0.5, -2), (1, 1, 1))
    assert directional(ahead, ref, "front") is True and directional(ahead, ref, "behind") is False
    assert directional(back, ref, "behind") is True and directional(back, ref, "front") is False


def test_directional_world_left_right_above_below() -> None:
    ref = box("ref", (0, 1, 0), (1, 1, 1))
    assert directional(box("r", (2, 1, 0), (1, 1, 1)), ref, "right") is True
    assert directional(box("l", (-2, 1, 0), (1, 1, 1)), ref, "left") is True
    assert directional(box("u", (0, 3, 0), (1, 1, 1)), ref, "above") is True
    assert directional(box("d", (0, -1, 0), (1, 1, 1)), ref, "below") is True
    assert directional(box("r", (2, 1, 0), (1, 1, 1)), ref, "left") is False


def test_directional_dead_zone() -> None:
    assert DIRECTION_DEAD_ZONE == 0.05
    ref = box("ref", (0, 0.5, 0), (1, 1, 1))
    inside_zone = box("p", (0.04, 0.54, 0.04), (1, 1, 1))
    for direction in ("left", "right", "above", "below", "front", "behind"):
        assert directional(inside_zone, ref, direction) is False
    just_outside = box("q", (0, 0.5, 0.06), (1, 1, 1))
    assert directional(just_outside, ref, "front") is True
    assert directional(just_outside, ref, "front", dead_zone=0.1) is False


def test_directional_same_object_excluded() -> None:
    ref = box("ref", (0, 0.5, 0), (1, 1, 1))
    result, evidence = directional_evidence(ref, ref, "front")
    assert result is False and evidence.fallback == "same_object"


def test_directional_unknown_direction_or_frame_raises() -> None:
    ref = box("ref", (0, 0.5, 0), (1, 1, 1))
    other = box("o", (2, 0.5, 0), (1, 1, 1))
    with pytest.raises(ValueError):
        directional(other, ref, "sideways")
    with pytest.raises(ValueError):
        directional(other, ref, "front", frame="camera")  # type: ignore[arg-type]


def test_directional_object_frame_with_rotated_facing_differs_from_world() -> None:
    subject = box("s", (3, 0.5, 0), (1, 1, 1))  # +X of the reference
    ref = box("ref", (0, 0.5, 0), (1, 1, 1)).model_copy(update={"facing": (1.0, 0.0)})  # faces +X
    assert directional(subject, ref, "right") is True  # world frame
    assert directional(subject, ref, "front") is False
    assert directional(subject, ref, "front", frame="object") is True  # in front of an object facing +X
    assert directional(subject, ref, "right", frame="object") is False
    result, evidence = directional_evidence(subject, ref, "front", frame="object")
    assert result is True and evidence.fallback is None and evidence.measurements["object_frame"] == 1.0


def test_directional_object_frame_right_vector() -> None:
    ref = box("ref", (0, 0.5, 0), (1, 1, 1)).model_copy(update={"facing": (1.0, 0.0)})
    behind_z = box("s", (0, 0.5, -3), (1, 1, 1))  # r = (f_z, -f_x) = (0, -1): -Z is the object's right
    assert directional(behind_z, ref, "right", frame="object") is True
    assert directional(behind_z, ref, "behind", frame="object") is False
    assert directional(box("a", (0, 3.5, 0), (1, 1, 1)), ref, "above", frame="object") is True  # Y unchanged


def test_directional_facing_plus_z_matches_world() -> None:
    ref = box("ref", (0, 0.5, 0), (1, 1, 1)).model_copy(update={"facing": (0.0, 1.0)})
    subject = box("s", (2, 0.5, 3), (1, 1, 1))
    for direction in ("left", "right", "front", "behind"):
        assert directional(subject, ref, direction, frame="object") == directional(subject, ref, direction)


def test_directional_missing_facing_falls_back_to_world_and_records_it() -> None:
    ref = box("ref", (0, 0.5, 0), (1, 1, 1), yaw_deg=40)  # yaw must not be used as facing
    assert ref.facing is None
    subject = box("s", (0, 0.5, 3), (1, 1, 1))
    result, evidence = directional_evidence(subject, ref, "front", frame="object")
    assert result is True and evidence.fallback == "no_facing→world_frame"
    assert evidence.measurements["object_frame"] == 0.0
    assert directional_evidence(subject, ref, "front")[1].fallback is None  # world frame: nothing to disclose
