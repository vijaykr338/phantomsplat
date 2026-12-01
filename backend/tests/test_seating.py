"""Tests for analyse_seating (tasks 3.7; 3.15 adds side/pattern unit tests in its own section below).

All catalogs are synthetic and built with make_box, so they go through source corners -> source_to_viewer
once, exactly like load_catalog. Random catalogs use a seeded random.Random.
"""

from __future__ import annotations

import math
import random
import time

import pytest
from fixtures_geometry import make_box, make_table_with_chairs

from app.models import SceneObject
from app.spatial import (
    SEATING_CORNER_RATIO,
    SEATING_SQUARE_ASPECT_MAX,
    _assign_side,
    _classify_pattern,
    analyse_seating,
)

# Rectangular table 2.0 (u, long) x 1.0 (v, short), standing on the floor. Half extents 1.0 x 0.5.
TABLE_CENTER = (0.0, 0.375, 0.0)
TABLE_SIZE = (2.0, 0.75, 1.0)
SQUARE_SIZE = (1.0, 0.75, 1.0)

# Chair centres (0.5 m square) leaving a 0.10 m gap to the table surface.
LONG_PLUS = 0.85  # v offset of a chair on the +v long side
END_PLUS = 1.35  # u offset of a chair on the +u short end


def _only(objects: list[SceneObject]):
    results = analyse_seating(objects)
    assert len(results) == 1
    return results[0]


# --- Invariants (Properties 8, 9, 17) ------------------------------------------------------------------


def _random_catalog(seed: int) -> list[SceneObject]:
    rng = random.Random(seed)
    objects: list[SceneObject] = []
    for index in range(rng.randint(0, 6)):
        size = (rng.uniform(0.6, 2.4), 0.75, rng.uniform(0.6, 1.4))
        center = (rng.uniform(-4, 4), size[1] / 2, rng.uniform(-4, 4))
        objects.append(make_box(f"table_{index}", "table", center, size, rng.choice([0.0, 30.0, 70.0, 135.0])))
    for index in range(rng.randint(0, 24)):
        label = rng.choice(["chair", "chair", "chair", "multi person sofa", "lamp"])
        size = (1.6, 0.8, 0.8) if label == "multi person sofa" else (0.5, 0.9, 0.5)
        center = (rng.uniform(-5, 5), size[1] / 2, rng.uniform(-5, 5))
        objects.append(make_box(f"{label.split()[0]}_{index}", label, center, size))
    rng.shuffle(objects)
    return objects


@pytest.mark.parametrize("seed", range(25))
def test_table_coverage_one_result_per_table(seed: int) -> None:
    """Property 8: exactly one SeatingResult per table, no duplicate table_id."""
    objects = _random_catalog(seed)
    table_ids = [obj.object_id for obj in objects if obj.label == "table"]
    results = analyse_seating(objects)
    result_ids = [result.table_id for result in results]
    assert len(result_ids) == len(set(result_ids))
    assert sorted(result_ids) == sorted(table_ids)
    assert all(result.table_label == "table" for result in results)


@pytest.mark.parametrize("seed", range(25))
def test_count_consistency_and_exclusive_assignment(seed: int) -> None:
    """Property 9 and Property 17: counts match IDs; sofas and ambiguous seats are never chairs; one table per chair."""
    objects = _random_catalog(seed)
    labels = {obj.object_id: obj.label for obj in objects}
    results = analyse_seating(objects)

    ambiguous_ids = {seat_id for result in results for seat_id in result.ambiguous_seat_ids}
    confirmed_chairs: list[str] = []
    for result in results:
        assert result.chair_count == len(result.chair_ids)
        assert result.chair_ids == sorted(result.chair_ids)
        assert all(labels[chair_id] == "chair" for chair_id in result.chair_ids)
        assert all(labels[sofa_id] == "multi person sofa" for sofa_id in result.sofa_ids)
        assert not set(result.chair_ids) & set(result.sofa_ids)
        assert not set(result.chair_ids) & ambiguous_ids
        assert not set(result.sofa_ids) & ambiguous_ids
        assert set(result.distances) == set(result.chair_ids) | set(result.sofa_ids)
        confirmed_chairs.extend(result.chair_ids)

    assert len(confirmed_chairs) == len(set(confirmed_chairs))  # each confirmed chair belongs to one table
    # A seat that is confirmed somewhere is also never ambiguous, and an ambiguous seat lists >= 2 tables.
    all_confirmed = confirmed_chairs + [sofa for result in results for sofa in result.sofa_ids]
    assert not set(all_confirmed) & ambiguous_ids
    for result in results:
        for seat_id, options in result.ambiguous_seat_ids.items():
            assert len(options) >= 2
            assert result.table_id in {option.object_id for option in options}
            holders = [other for other in results if seat_id in other.ambiguous_seat_ids]
            assert {other.table_id for other in holders} == {option.object_id for option in options}


@pytest.mark.parametrize("seed", range(5))
def test_results_are_deterministic_for_shuffled_input(seed: int) -> None:
    objects = _random_catalog(seed)
    shuffled = list(objects)
    random.Random(seed + 1000).shuffle(shuffled)
    assert [r.model_dump() for r in analyse_seating(objects)] == [r.model_dump() for r in analyse_seating(shuffled)]


# --- Pattern examples ----------------------------------------------------------------------------------


def test_one_sided() -> None:
    result = _only(
        make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, [(-0.5, LONG_PLUS), (0.5, LONG_PLUS)])
    )
    assert result.pattern == "one_sided"
    assert result.chair_count == 2
    assert result.side_counts["+v"] == 2


def test_two_sided_on_both_long_sides() -> None:
    offsets = [(-0.5, LONG_PLUS), (0.5, LONG_PLUS), (-0.5, -LONG_PLUS), (0.5, -LONG_PLUS)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets))
    assert result.pattern == "two_sided"
    assert result.chair_count == 4
    assert (result.side_counts["+v"], result.side_counts["-v"]) == (2, 2)


def test_adjacent_sides_are_irregular() -> None:
    offsets = [(0.0, LONG_PLUS), (END_PLUS, 0.0)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets))
    assert result.pattern == "irregular"
    assert result.side_counts["+v"] == 1 and result.side_counts["+u"] == 1


def test_three_sided() -> None:
    offsets = [(0.0, LONG_PLUS), (0.0, -LONG_PLUS), (END_PLUS, 0.0)]
    assert _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets)).pattern == "three_sided"


def test_four_sided_on_rectangular_table() -> None:
    offsets = [(0.0, LONG_PLUS), (0.0, -LONG_PLUS), (END_PLUS, 0.0), (-END_PLUS, 0.0)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets))
    assert result.pattern == "four_sided"  # aspect 2.0 > 1.3, so not "surrounding"
    assert result.chair_count == 4


def test_surrounding_on_square_table_with_wide_coverage() -> None:
    # Six chairs every 60 degrees on a 1.0 m radius: coverage 300 degrees, aspect 1.0.
    offsets = [(math.cos(math.radians(a)), math.sin(math.radians(a))) for a in range(0, 360, 60)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2), offsets))
    assert result.pattern == "surrounding"
    assert result.chair_count == 6
    assert result.angular_coverage_deg >= 270.0


def test_square_table_with_chairs_on_one_half_is_not_surrounding() -> None:
    offsets = [(math.cos(math.radians(a)), math.sin(math.radians(a))) for a in (0, 25, 50, 75)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), SQUARE_SIZE, offsets))
    assert result.chair_count == 4
    assert result.angular_coverage_deg < 270.0
    assert result.pattern != "surrounding"


def test_rotated_table_uses_obb_local_axes() -> None:
    offsets = [(-0.5, LONG_PLUS), (0.5, LONG_PLUS), (-0.5, -LONG_PLUS), (0.5, -LONG_PLUS)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets, yaw_deg=70.0))
    assert result.pattern == "two_sided"
    assert (result.side_counts["+v"], result.side_counts["-v"]) == (2, 2)
    assert result.distance_metric == "obb_surface"


def test_majority_corner_chairs_are_irregular() -> None:
    # Offsets (+-1.3, +-0.65) are at the table's diagonal: a == b once normalised by the half extents.
    offsets = [(1.3, 0.65), (-1.3, 0.65), (-1.3, -0.65)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets))
    assert result.side_counts["corner"] == 3
    assert result.pattern == "irregular"


def test_no_chairs_is_no_seating() -> None:
    result = _only([make_box("t", "table", TABLE_CENTER, TABLE_SIZE)])
    assert result.pattern == "no_seating"
    assert result.chair_count == 0
    assert result.chair_ids == [] and result.sofa_ids == [] and result.ambiguous_seat_ids == {}


def test_chair_beyond_radius_is_not_counted() -> None:
    far = make_box("far", "chair", (4.0, 0.45, 0.0), (0.5, 0.9, 0.5))
    result = _only([make_box("t", "table", TABLE_CENTER, TABLE_SIZE), far])
    assert result.pattern == "no_seating" and result.chair_count == 0


def test_table_without_obb_uses_aabb_fallback() -> None:
    objects = make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, [(-0.5, LONG_PLUS), (0.5, LONG_PLUS)])
    objects = [obj.model_copy(update={"obb": None}) for obj in objects]
    result = _only(objects)
    assert result.pattern == "one_sided"
    assert result.chair_count == 2
    assert result.distance_metric == "bbox_surface"


# --- Sofas, ambiguity, multiple tables -----------------------------------------------------------------


def test_sofa_is_listed_separately_from_chairs() -> None:
    objects = [
        make_box("t", "table", TABLE_CENTER, TABLE_SIZE),
        make_box("sofa", "multi person sofa", (0.0, 0.4, 1.0), (1.8, 0.8, 0.8)),
    ]
    result = _only(objects)
    assert result.sofa_ids == ["sofa"]
    assert result.chair_ids == []
    assert result.chair_count == 0
    assert result.pattern == "no_seating"
    assert "sofa" in result.distances


@pytest.mark.parametrize("offset", [0.0, 0.02])  # gap difference is 2 * offset, so 0.04 m <= 0.05 m tolerance
def test_chair_equidistant_from_two_tables_is_ambiguous_and_uncounted(offset: float) -> None:
    objects = [
        make_box("t1", "table", (0.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("t2", "table", (3.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("c", "chair", (1.5 + offset, 0.45, 0.0), (0.5, 0.9, 0.5)),
    ]
    results = {result.table_id: result for result in analyse_seating(objects)}
    assert set(results) == {"t1", "t2"}
    for table_id, result in results.items():
        assert result.chair_count == 0 and result.chair_ids == []
        assert result.pattern == "no_seating"
        assert "c" in result.ambiguous_seat_ids
        assert {option.object_id for option in result.ambiguous_seat_ids["c"]} == {"t1", "t2"}


def test_chair_clearly_nearer_one_table_is_confirmed_not_ambiguous() -> None:
    objects = [
        make_box("t1", "table", (0.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("t2", "table", (3.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("c", "chair", (1.4, 0.45, 0.0), (0.5, 0.9, 0.5)),  # 0.15 m nearer to t1
    ]
    results = {result.table_id: result for result in analyse_seating(objects)}
    assert results["t1"].chair_ids == ["c"] and results["t1"].chair_count == 1
    assert results["t2"].chair_ids == [] and results["t2"].ambiguous_seat_ids == {}
    assert results["t1"].ambiguous_seat_ids == {}


def test_two_nearby_tables_each_chair_goes_to_nearest_table() -> None:
    objects = [
        make_box("t1", "table", (0.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("t2", "table", (3.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("a1", "chair", (-0.85, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("a2", "chair", (0.0, 0.45, 0.85), (0.5, 0.9, 0.5)),
        make_box("b1", "chair", (3.85, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("b2", "chair", (3.0, 0.45, -0.85), (0.5, 0.9, 0.5)),
        make_box("b3", "chair", (2.2, 0.45, 0.0), (0.5, 0.9, 0.5)),  # 0.45 from t2, 1.45 from t1
    ]
    results = {result.table_id: result for result in analyse_seating(objects)}
    assert results["t1"].chair_ids == ["a1", "a2"]
    assert results["t2"].chair_ids == ["b1", "b2", "b3"]
    assert results["t1"].ambiguous_seat_ids == {} and results["t2"].ambiguous_seat_ids == {}
    assert results["t2"].distances["b3"] < results["t1"].distances.get("b3", float("inf"))


def test_results_sorted_by_chair_count_then_table_id() -> None:
    objects = [
        make_box("t_empty", "table", (20.0, 0.375, 0.0), TABLE_SIZE),
        *make_table_with_chairs("t_two", (0.0, 0.375, 0.0), TABLE_SIZE, [(-0.5, LONG_PLUS), (0.5, LONG_PLUS)]),
        *make_table_with_chairs("t_one", (-10.0, 0.375, 0.0), TABLE_SIZE, [(0.0, LONG_PLUS)]),
    ]
    assert [r.table_id for r in analyse_seating(objects)] == ["t_two", "t_one", "t_empty"]


def test_empty_catalog_returns_empty_list() -> None:
    assert analyse_seating([]) == []


def test_catalog_without_tables_returns_empty_list() -> None:
    objects = [
        make_box("c", "chair", (0.0, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("s", "multi person sofa", (2.0, 0.4, 0.0), (1.8, 0.8, 0.8)),
        make_box("l", "lamp", (4.0, 0.5, 0.0), (0.3, 1.0, 0.3)),
    ]
    assert analyse_seating(objects) == []


def test_evidence_list_records_seated_at_for_confirmed_and_ambiguous_pairs() -> None:
    objects = [
        make_box("t1", "table", (0.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("t2", "table", (3.0, 0.375, 0.0), SQUARE_SIZE),
        make_box("c_amb", "chair", (1.5, 0.45, 0.0), (0.5, 0.9, 0.5)),
        make_box("c_ok", "chair", (-0.85, 0.45, 0.0), (0.5, 0.9, 0.5)),
    ]
    evidence: list = []
    analyse_seating(objects, evidence)
    assert all(item.predicate == "seated_at" for item in evidence)
    assert {(e.subject_id, e.reference_id, e.matched) for e in evidence} == {
        ("c_amb", "t1", False),
        ("c_amb", "t2", False),
        ("c_ok", "t1", True),
    }


# --- Performance (Requirement 32.4) --------------------------------------------------------------------


def test_analyse_seating_2000_objects_within_100_ms() -> None:
    rng = random.Random(7)
    objects: list[SceneObject] = []
    for index in range(20):  # 20 tables on a 5 x 4 grid, 6 m apart
        center = ((index % 5) * 6.0, 0.375, (index // 5) * 6.0)
        offsets = [(-0.5, LONG_PLUS), (0.5, LONG_PLUS), (-0.5, -LONG_PLUS), (0.5, -LONG_PLUS), (END_PLUS, 0.0)]
        objects.extend(make_table_with_chairs(f"table_{index}", center, TABLE_SIZE, offsets, rng.choice([0.0, 70.0])))
    while len(objects) < 2000:
        index = len(objects)
        objects.append(make_box(f"obj_{index}", "lamp", (rng.uniform(-3, 27), 0.5, rng.uniform(-3, 21)), (0.3, 1.0, 0.3)))
    assert len(objects) == 2000

    best = float("inf")
    results = []
    for _ in range(3):  # best of three keeps scheduler noise from failing the budget
        start = time.perf_counter()
        results = analyse_seating(objects)
        best = min(best, time.perf_counter() - start)

    assert len(results) == 20
    assert all(result.chair_count == 5 for result in results)
    assert best <= 0.100, f"analyse_seating took {best * 1000:.1f} ms for 2,000 objects"


# --- Side assignment and pattern rules (task 3.15 adds unit tests here) --------------------------------

# Chair offsets around the SQUARE_SIZE (1.0 x 1.0) table: 0.10 m gap + 0.25 m half chair + 0.5 m half table.
SQ = 0.85


def _ring(count: int, radius: float, start_deg: float = 0.0) -> list[tuple[float, float]]:
    return [
        (radius * math.cos(math.radians(start_deg + 360.0 * i / count)),
         radius * math.sin(math.radians(start_deg + 360.0 * i / count)))
        for i in range(count)
    ]


def _counts(**sides: int) -> dict[str, int]:
    counts = {"+u": 0, "-u": 0, "+v": 0, "-v": 0, "corner": 0}
    counts.update({key.replace("p_", "+").replace("m_", "-"): value for key, value in sides.items()})
    return counts


# -- Rule table (design.md "analyse_seating" rules 1-8), exercised directly on _classify_pattern --------

ALL_SIDES = {"+u": 1, "-u": 1, "+v": 1, "-v": 1, "corner": 0}


@pytest.mark.parametrize(
    ("chair_count", "side_counts", "aspect", "coverage", "expected"),
    [
        (0, _counts(), 1.0, 0.0, "no_seating"),  # rule 1
        (0, _counts(), 1.0, 360.0, "no_seating"),  # rule 1 wins whatever the geometry
        (4, ALL_SIDES, SEATING_SQUARE_ASPECT_MAX, 270.0, "surrounding"),  # rule 2: both boundaries inclusive
        (4, ALL_SIDES, SEATING_SQUARE_ASPECT_MAX + 1e-6, 270.0, "four_sided"),  # aspect just over the limit
        (4, ALL_SIDES, 1.0, 270.0 - 1e-6, "four_sided"),  # coverage just under 270
        (3, _counts(p_u=1, m_u=1, p_v=1), 1.0, 300.0, "three_sided"),  # fewer than 4 chairs never surround
        (6, {"+u": 2, "-u": 1, "+v": 2, "-v": 1, "corner": 0}, 1.0, 330.0, "surrounding"),
        (4, _counts(corner=4), 1.0, 270.0, "surrounding"),  # rule 2 precedes rule 3
        (4, _counts(corner=4), 1.0, 180.0, "irregular"),  # rule 3
        (4, _counts(corner=3, p_v=1), 2.0, 270.0, "irregular"),  # aspect 2.0: not round, corners are the majority
        (4, _counts(corner=2, p_v=1, m_v=1), 2.0, 200.0, "two_sided"),  # exactly half corners is not a majority
        (1, _counts(corner=1), 2.0, 0.0, "irregular"),  # 1 > 0.5
        (2, _counts(corner=1, p_v=1), 2.0, 0.0, "one_sided"),  # 1 > 1 is false
        (2, _counts(p_v=2), 2.0, 40.0, "one_sided"),  # rule 4
        (2, _counts(p_u=1, m_u=1), 2.0, 180.0, "two_sided"),  # rule 5, short ends
        (2, _counts(p_v=1, m_v=1), 2.0, 180.0, "two_sided"),  # rule 5, long sides
        (2, _counts(p_u=1, p_v=1), 2.0, 90.0, "irregular"),  # rule 8: adjacent sides
        (2, _counts(m_u=1, m_v=1), 2.0, 90.0, "irregular"),
        (3, _counts(p_u=1, m_u=1, m_v=1), 2.0, 270.0, "three_sided"),  # rule 6
        (4, ALL_SIDES, 2.0, 270.0, "four_sided"),  # rule 7
    ],
)
def test_classify_pattern_rules(chair_count, side_counts, aspect, coverage, expected):
    """**Validates: Requirements 9.4, 9.6**"""
    assert _classify_pattern(chair_count, side_counts, aspect, coverage) == expected


# -- Side assignment (OBB local u/v with SEATING_CORNER_RATIO) -----------------------------------------


def _seat(x: float, z: float) -> SceneObject:
    return make_box("s", "chair", (x, 0.45, z), (0.5, 0.9, 0.5))


@pytest.mark.parametrize(
    ("x", "z", "expected"),
    [
        (0.6, 0.0, "+u"),
        (-0.6, 0.0, "-u"),
        (0.0, 0.6, "+v"),
        (0.0, -0.6, "-v"),
        (0.6, 0.5, "+u"),  # |a| / |b| = 1.2 > 1.15
        (-0.6, -0.5, "-u"),
        (0.5, 0.6, "+v"),
        (-0.5, -0.6, "-v"),
        (0.55, 0.5, "corner"),  # ratio 1.10 <= 1.15
        (0.5, 0.55, "corner"),
        (-0.5, 0.5, "corner"),
    ],
)
def test_assign_side_square_table_boundaries(x, z, expected):
    """**Validates: Requirements 9.4**"""
    table = make_box("t", "table", (0.0, 0.375, 0.0), SQUARE_SIZE)
    assert _assign_side(_seat(x, z), table)[0] == expected


def test_assign_side_ratio_exactly_at_corner_ratio_is_corner():
    table = make_box("t", "table", (0.0, 0.375, 0.0), SQUARE_SIZE)
    # a = x / 0.5, b = z / 0.5, so a == SEATING_CORNER_RATIO * b when x == SEATING_CORNER_RATIO * z. The rule uses ">".
    side, a, b = _assign_side(_seat(0.5 * SEATING_CORNER_RATIO, 0.5), table)
    assert a / b == pytest.approx(SEATING_CORNER_RATIO)
    assert side in ("corner", "+u")  # float noise may tip an exact tie either way; just above is unambiguous
    assert _assign_side(_seat(0.5 * SEATING_CORNER_RATIO + 1e-6, 0.5), table)[0] == "+u"
    assert _assign_side(_seat(0.5 * SEATING_CORNER_RATIO - 1e-6, 0.5), table)[0] == "corner"


def test_assign_side_returns_normalised_local_offsets_on_rectangular_table():
    """a and b are offsets divided by the half extents (u long = 1.0, v short = 0.5)."""
    table = make_box("t", "table", TABLE_CENTER, TABLE_SIZE)
    side, a, b = _assign_side(_seat(END_PLUS, 0.25), table)
    assert (side, a, b) == ("+u", pytest.approx(1.35), pytest.approx(0.5))


@pytest.mark.parametrize("yaw_deg", [0.0, 35.0, 90.0, 135.0, 200.0])
def test_assign_side_follows_table_yaw(yaw_deg):
    """A chair placed on the table's +v long side stays +v or flips to -v only with the sign of the OBB axis."""
    objects = make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, [(0.0, LONG_PLUS), (END_PLUS, 0.0)], yaw_deg)
    table, long_side_chair, end_chair = objects
    assert _assign_side(long_side_chair, table)[0] in ("+v", "-v")
    assert _assign_side(end_chair, table)[0] in ("+u", "-u")


def test_assign_side_aabb_fallback_uses_longer_axis_as_u():
    """Without an obb the AABB axes are used with the longer one as u; the table here is long in Z."""
    long_in_z = make_box("t", "table", (0.0, 0.375, 0.0), (1.0, 0.75, 2.0))
    no_obb = long_in_z.model_copy(update={"obb": None})
    end_seat = _seat(0.0, 1.35)  # on the table's short end, along Z
    side_seat = _seat(0.85, 0.0)  # on the long side, along X
    assert _assign_side(end_seat, no_obb)[0] == "+u"
    assert _assign_side(side_seat, no_obb)[0] == "+v"
    # The OBB frame may flip the sign of an axis; the axis letter (u = short ends, v = long sides) must agree.
    assert _assign_side(end_seat, long_in_z)[0][1] == _assign_side(end_seat, no_obb)[0][1] == "u"
    assert _assign_side(side_seat, long_in_z)[0][1] == _assign_side(side_seat, no_obb)[0][1] == "v"


# -- End-to-end patterns: rectangular table ------------------------------------------------------------


def test_one_sided_on_short_end() -> None:
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, [(END_PLUS, 0.0)]))
    assert result.pattern == "one_sided"
    assert result.side_counts["+u"] + result.side_counts["-u"] == 1


def test_two_sided_on_opposite_short_ends() -> None:
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, [(END_PLUS, 0.0), (-END_PLUS, 0.0)]))
    assert result.pattern == "two_sided"
    assert result.chair_count == 2


@pytest.mark.parametrize("yaw_deg", [35.0, 135.0, 250.0])
def test_rotated_rectangular_table_three_and_four_sided(yaw_deg: float) -> None:
    three = [(0.0, LONG_PLUS), (0.0, -LONG_PLUS), (-END_PLUS, 0.0)]
    four = [*three, (END_PLUS, 0.0)]
    assert _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, three, yaw_deg)).pattern == "three_sided"
    assert _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, four, yaw_deg)).pattern == "four_sided"


def test_rotated_rectangular_table_adjacent_sides_are_irregular() -> None:
    offsets = [(0.0, LONG_PLUS), (END_PLUS, 0.0)]
    assert _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets, yaw_deg=40.0)).pattern == "irregular"


def test_rectangular_table_with_four_corner_chairs_is_irregular() -> None:
    offsets = [(1.3, 0.65), (-1.3, 0.65), (-1.3, -0.65), (1.3, -0.65)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets))
    assert result.side_counts["corner"] == 4
    assert result.pattern == "irregular"  # aspect 2.0, so rule 2 cannot apply


def test_exactly_half_corner_chairs_is_not_irregular_by_corner_rule() -> None:
    offsets = [(1.3, 0.65), (-1.3, 0.65), (0.0, LONG_PLUS), (0.0, -LONG_PLUS)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets))
    assert result.side_counts["corner"] == 2
    assert result.pattern == "two_sided"


def test_rectangular_table_with_wide_coverage_is_never_surrounding() -> None:
    offsets = [(0.0, LONG_PLUS), (0.0, -LONG_PLUS), (END_PLUS, 0.0), (-END_PLUS, 0.0), (0.6, LONG_PLUS), (-0.6, -LONG_PLUS)]
    result = _only(make_table_with_chairs("t", TABLE_CENTER, TABLE_SIZE, offsets))
    assert result.angular_coverage_deg >= 270.0
    assert result.pattern == "four_sided"


# -- End-to-end patterns: square and round-approximated tables -----------------------------------------


def test_square_table_four_chairs_on_four_sides_is_surrounding() -> None:
    offsets = [(SQ, 0.0), (0.0, SQ), (-SQ, 0.0), (0.0, -SQ)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), SQUARE_SIZE, offsets))
    assert result.chair_count == 4
    assert result.angular_coverage_deg == pytest.approx(270.0)
    assert result.pattern == "surrounding"


def test_square_table_three_chairs_on_three_sides_is_three_sided() -> None:
    offsets = [(SQ, 0.0), (0.0, SQ), (-SQ, 0.0)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), SQUARE_SIZE, offsets))
    assert result.chair_count == 3
    assert result.pattern == "three_sided"  # chair_count < 4 rules out "surrounding"


def test_square_table_four_chairs_at_corners_is_surrounding_by_rule_precedence() -> None:
    """Rule 2 (square, >= 4 chairs, coverage 270) precedes rule 3 (corner majority)."""
    offsets = [(SQ, SQ), (-SQ, SQ), (-SQ, -SQ), (SQ, -SQ)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), SQUARE_SIZE, offsets))
    assert result.side_counts["corner"] == 4
    assert result.angular_coverage_deg == pytest.approx(270.0)
    assert result.pattern == "surrounding"


def test_square_table_three_chairs_at_corners_is_irregular() -> None:
    offsets = [(SQ, SQ), (-SQ, SQ), (-SQ, -SQ)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), SQUARE_SIZE, offsets))
    assert result.side_counts["corner"] == 3
    assert result.pattern == "irregular"


def test_square_table_four_chairs_in_a_half_circle_is_not_surrounding() -> None:
    offsets = [(SQ, 0.0), (0.0, SQ), (-SQ, 0.0), (0.0, SQ * 0.9)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), SQUARE_SIZE, offsets))
    assert result.angular_coverage_deg < 270.0
    assert result.pattern == "three_sided"


@pytest.mark.parametrize(
    ("table_size", "expected"),
    [
        ((1.2, 0.75, 1.0), "surrounding"),  # aspect 1.2: round-approximated
        ((1.28, 0.75, 1.0), "surrounding"),  # just inside the limit
        ((1.32, 0.75, 1.0), "four_sided"),  # just outside the limit
        ((1.5, 0.75, 1.0), "four_sided"),
    ],
    ids=["aspect_1.2", "aspect_1.28", "aspect_1.32", "aspect_1.5"],
)
def test_four_chair_ring_depends_on_table_aspect_ratio(table_size, expected) -> None:
    hu, hv = table_size[0] / 2, table_size[2] / 2
    offsets = [(hu + 0.35, 0.0), (0.0, hv + 0.35), (-hu - 0.35, 0.0), (0.0, -hv - 0.35)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), table_size, offsets))
    assert result.angular_coverage_deg == pytest.approx(270.0)
    assert result.pattern == expected


def test_aspect_ratio_exactly_at_limit_is_surrounding() -> None:
    """Aspect 1.3 is the inclusive limit; float noise in the box build must not push it over."""
    table_size = (1.3, 0.75, 1.0)
    offsets = [(1.0, 0.0), (0.0, 0.85), (-1.0, 0.0), (0.0, -0.85)]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), table_size, offsets))
    assert result.pattern == "surrounding"


def test_round_approximated_table_eight_chairs_is_surrounding_and_rotation_independent() -> None:
    offsets = _ring(8, 1.0, start_deg=10.0)
    for yaw in (0.0, 33.0):
        result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), (1.2, 0.75, 1.0), offsets, yaw))
        assert result.chair_count == 8
        assert result.pattern == "surrounding"


def test_round_approximated_table_with_chairs_on_one_side_is_not_surrounding() -> None:
    offsets = _ring(5, 1.0)[:3] + [(math.cos(math.radians(100)), math.sin(math.radians(100)))]
    result = _only(make_table_with_chairs("t", (0.0, 0.375, 0.0), (1.2, 0.75, 1.0), offsets))
    assert result.chair_count == 4
    assert result.angular_coverage_deg < 270.0
    assert result.pattern != "surrounding"
