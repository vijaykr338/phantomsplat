"""Shared synthetic geometry fixtures, plus a skip-aware locator for the real scene catalog.

The synthetic helpers never read the real catalog. `load_real_catalog` is the only entry point to real data and
calls `pytest.skip` when the files cannot be found.
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import pytest

from app.models import SceneObject, SceneRoom
from app.spatial import (
    LEGACY_FLAT_SCENE_ID,
    CatalogLocation,
    build_upright_box,
    load_catalog,
    resolve_catalog,
    source_to_viewer,
)


def rot_y(point: tuple[float, float, float], yaw_rad: float) -> tuple[float, float, float]:
    """Rotate about the viewer Y axis; positive yaw turns +X toward +Z."""
    x, y, z = point
    c, s = math.cos(yaw_rad), math.sin(yaw_rad)
    return (x * c - z * s, y, x * s + z * c)


def viewer_box_corners(
    center: tuple[float, float, float], size: tuple[float, float, float], yaw_deg: float = 0.0
) -> list[tuple[float, float, float]]:
    """8 viewer-world corners of a yaw-rotated box. size = (X extent, Y extent, Z extent) before rotation."""
    yaw = math.radians(yaw_deg)
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    corners = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                x, y, z = rot_y((sx * hx, sy * hy, sz * hz), yaw)
                corners.append((center[0] + x, center[1] + y, center[2] + z))
    return corners


def make_box(
    object_id: str,
    label: str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    yaw_deg: float = 0.0,
) -> SceneObject:
    """Build a SceneObject the way load_catalog does: source corners -> source_to_viewer once -> AABB + OBB."""
    # viewer (x, y, z) = source (x, z, -y)  <=>  source (x, y, z) = viewer (x, -z, y)
    source_corners = [{"x": x, "y": -z, "z": y} for x, y, z in viewer_box_corners(center, size, yaw_deg)]
    viewer = [source_to_viewer(point) for point in source_corners]
    minimum = tuple(min(p[a] for p in viewer) for a in range(3))
    maximum = tuple(max(p[a] for p in viewer) for a in range(3))
    mid = tuple((minimum[a] + maximum[a]) / 2 for a in range(3))
    dims = tuple(maximum[a] - minimum[a] for a in range(3))
    return SceneObject(
        object_id=object_id,
        label=label,
        source_corners=source_corners,
        min=minimum,
        max=maximum,
        center=mid,
        dimensions=dims,
        volume=math.prod(dims),
        room_id=None,
        obb=build_upright_box(viewer),
    )


def make_table_with_chairs(
    table_id: str,
    center: tuple[float, float, float],
    table_size: tuple[float, float, float],
    chair_offsets: list[tuple[float, float]],
    yaw_deg: float = 0.0,
    chair_size: tuple[float, float, float] = (0.5, 0.9, 0.5),
    chair_label: str = "chair",
) -> list[SceneObject]:
    """A table followed by chairs placed at (u, v) offsets in the table's own frame.

    u runs along the table's X extent and v along its Z extent before the yaw is applied, so the same
    offsets describe the same arrangement at any yaw. Chair ids are f"{table_id}_c{index}".
    """
    objects = [make_box(table_id, "table", center, table_size, yaw_deg)]
    yaw = math.radians(yaw_deg)
    for index, (u, v) in enumerate(chair_offsets):
        dx, _, dz = rot_y((u, 0.0, v), yaw)
        chair_center = (center[0] + dx, chair_size[1] / 2, center[2] + dz)
        objects.append(make_box(f"{table_id}_c{index}", chair_label, chair_center, chair_size))
    return objects


def make_catalog(specs: Iterable[Any]) -> tuple[list[SceneObject], dict[str, SceneObject]]:
    """Build (objects, by_id) from box specs.

    Each spec is `(object_id, label, center, size)` or `(object_id, label, center, size, yaw_deg)`, or a dict with
    those keys (`yaw_deg` optional). Already-built SceneObjects are accepted and passed through unchanged, so
    helper output such as `make_table_with_chairs(...)` can be mixed in. Duplicate ids raise ValueError.
    """
    objects: list[SceneObject] = []
    for spec in specs:
        if isinstance(spec, SceneObject):
            objects.append(spec)
        elif isinstance(spec, dict):
            objects.append(
                make_box(spec["object_id"], spec["label"], spec["center"], spec["size"], spec.get("yaw_deg", 0.0))
            )
        else:
            objects.append(make_box(*spec))
    by_id = {obj.object_id: obj for obj in objects}
    if len(by_id) != len(objects):
        raise ValueError("make_catalog: duplicate object ids")
    return objects, by_id


# --- Real scene (structure checks only) --------------------------------------------------------------------

def _real_scene_roots() -> list[Path]:
    """Project roots that may hold `public/assets`, the configured one first."""
    repo_root = Path(__file__).resolve().parents[2]  # repository root
    roots: list[Path] = []
    try:
        from app.config import PROJECT_ROOT

        roots.append(PROJECT_ROOT)
    except Exception:  # pragma: no cover - config import problems must not break collection
        pass
    roots.extend([repo_root / "frontend", repo_root])
    return roots


def find_real_scene() -> CatalogLocation | None:
    """Resolve the real scene with the production resolver (configured scene id, flat layout, auto-detect)."""
    try:
        from app.config import CONFIGURED_SCENE_ID, SCENE_ID
    except Exception:  # pragma: no cover
        CONFIGURED_SCENE_ID, SCENE_ID = None, None
    for root in _real_scene_roots():
        try:
            return resolve_catalog(root, CONFIGURED_SCENE_ID, flat_scene_id=SCENE_ID or LEGACY_FLAT_SCENE_ID)
        except (OSError, ValueError):
            continue
    return None


def find_real_scene_dir() -> Path | None:
    location = find_real_scene()
    return location.labels_path.parent if location is not None else None


@lru_cache(maxsize=1)
def _load_real_catalog_cached() -> tuple[list[SceneObject], list[SceneRoom], list[str]] | None:
    location = find_real_scene()
    if location is None:
        return None
    try:
        return load_catalog(location)  # production loader, straight from the real files (no copies)
    except (OSError, ValueError):
        return None


def load_real_catalog() -> tuple[list[SceneObject], list[SceneRoom], list[str]]:
    """(objects, rooms, warnings) of the real scene; skips the calling test when the files are unavailable."""
    loaded = _load_real_catalog_cached()
    if loaded is None:
        pytest.skip("real scene catalog (labels.json / structure.json) not found")
    return loaded
