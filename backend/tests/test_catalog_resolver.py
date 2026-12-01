"""Scene-aware catalog resolution (task 3.20): flat layout, scene folders, auto-detect, errors."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.spatial import (
    LEGACY_FLAT_SCENE_ID,
    AmbiguousSceneError,
    CatalogLocation,
    catalog_paths,
    load_catalog,
    resolve_catalog,
)
from fixtures_geometry import make_box


def _write_catalog(directory: Path, object_ids: tuple[str, ...] = ("1",)) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    labels = []
    for index, object_id in enumerate(object_ids):
        box = make_box(object_id, "Chair", (float(index) * 3, 0.5, 0.0), (1.0, 1.0, 1.0))
        labels.append({"ins_id": object_id, "label": box.label, "bounding_box": box.source_corners})
    (directory / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
    (directory / "structure.json").write_text(json.dumps({"rooms": []}), encoding="utf-8")


def _assets(root: Path) -> Path:
    return root / "public" / "assets"


def test_flat_layout_without_scene_id(tmp_path):
    _write_catalog(_assets(tmp_path))
    location = resolve_catalog(tmp_path)
    assert location == CatalogLocation(
        LEGACY_FLAT_SCENE_ID, _assets(tmp_path) / "labels.json", _assets(tmp_path) / "structure.json", "flat"
    )
    assert catalog_paths(tmp_path) == (location.labels_path, location.structure_path)
    assert [item.object_id for item in load_catalog(tmp_path)[0]] == ["1"]


def test_flat_layout_takes_configured_scene_id_when_scene_folder_absent(tmp_path):
    _write_catalog(_assets(tmp_path))
    location = resolve_catalog(tmp_path, "scene_x")
    assert location.layout == "flat" and location.scene_id == "scene_x"


def test_scene_folder_with_explicit_scene_id_wins_over_flat_files(tmp_path):
    _write_catalog(_assets(tmp_path), ("flat",))
    _write_catalog(_assets(tmp_path) / "scene_a", ("a1", "a2"))
    location = resolve_catalog(tmp_path, "scene_a")
    assert location.layout == "scene" and location.scene_id == "scene_a"
    assert location.labels_path == _assets(tmp_path) / "scene_a" / "labels.json"
    assert [item.object_id for item in load_catalog(tmp_path, "scene_a")[0]] == ["a1", "a2"]
    assert [item.object_id for item in load_catalog(location)[0]] == ["a1", "a2"]


def test_single_scene_folder_is_auto_detected(tmp_path):
    _write_catalog(_assets(tmp_path) / "0042_scene")
    (_assets(tmp_path) / "not_a_scene").mkdir()  # sub-folder without catalog files is ignored
    location = resolve_catalog(tmp_path)
    assert location.layout == "scene" and location.scene_id == "0042_scene"
    assert catalog_paths(tmp_path) == (location.labels_path, location.structure_path)
    assert len(load_catalog(tmp_path)[0]) == 1


def test_flat_files_take_precedence_over_auto_detection(tmp_path):
    _write_catalog(_assets(tmp_path))
    _write_catalog(_assets(tmp_path) / "scene_a")
    assert resolve_catalog(tmp_path).layout == "flat"


def test_several_scene_folders_without_scene_id_raise_clear_error(tmp_path):
    _write_catalog(_assets(tmp_path) / "scene_b")
    _write_catalog(_assets(tmp_path) / "scene_a")
    with pytest.raises(AmbiguousSceneError, match=r"scene_a, scene_b.*SPATIAL_RAG_SCENE_ID"):
        resolve_catalog(tmp_path)
    assert resolve_catalog(tmp_path, "scene_b").scene_id == "scene_b"  # an explicit id resolves the ambiguity


def test_missing_files_raise_file_not_found_listing_every_path_tried(tmp_path):
    _write_catalog(_assets(tmp_path) / "scene_a")
    (_assets(tmp_path) / "scene_a" / "structure.json").unlink()  # incomplete folder is not a candidate
    with pytest.raises(FileNotFoundError) as excinfo:
        resolve_catalog(tmp_path)
    message = str(excinfo.value)
    for name in ("labels.json", "structure.json"):
        assert str(_assets(tmp_path) / name) in message
        assert str(_assets(tmp_path) / "scene_a" / name) in message


def test_missing_scene_folder_with_scene_id_lists_scene_and_flat_paths(tmp_path):
    _write_catalog(_assets(tmp_path) / "other_scene")
    with pytest.raises(FileNotFoundError) as excinfo:
        load_catalog(tmp_path, "scene_a")
    message = str(excinfo.value)
    for name in ("labels.json", "structure.json"):
        assert str(_assets(tmp_path) / "scene_a" / name) in message
        assert str(_assets(tmp_path) / name) in message


def test_missing_assets_directory_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError, match="Paths tried"):
        resolve_catalog(tmp_path)


@pytest.mark.parametrize("bad_id", ["..", "a/b", "a\\b", ""])
def test_scene_id_must_be_a_single_folder_name(tmp_path, bad_id):
    with pytest.raises(ValueError, match="Invalid scene id"):
        resolve_catalog(tmp_path, bad_id)


def test_real_scene_resolves_to_its_folder_name_and_loads_with_production_loader():
    from fixtures_geometry import find_real_scene, load_real_catalog

    objects, _, warnings = load_real_catalog()  # skips when the real files are missing
    location = find_real_scene()
    assert location is not None
    assert objects and all(isinstance(message, str) for message in warnings)  # malformed records only warn
    if location.layout == "scene":
        assert location.scene_id == location.labels_path.parent.name
