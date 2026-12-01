"""B2Storage and LocalStorage against a fake S3 client."""

from __future__ import annotations

import json
from urllib.parse import parse_qs, urlparse

import pytest

from app.storage import (
    ASSET_FILES,
    AssetsIncomplete,
    B2Storage,
    InvalidSceneId,
    LocalStorage,
    SceneNotFound,
    StorageError,
    summarise_labels,
    validate_scene_id,
)
from fake_s3 import FakeS3, bucket_with, scene_files


def make_storage(tmp_path, objects=None, **kwargs) -> tuple[B2Storage, FakeS3]:
    client = FakeS3(objects if objects is not None else bucket_with("0001_a", "0002_b"))
    return B2Storage(client=client, bucket="phantomsplat-scenes", prefix="assets/", cache_dir=tmp_path / "cache", **kwargs), client


# --- scene ids ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "..", "a/b", "../x", "a\\b", "a b", "x" * 65, ".hidden", "a%2Fb", "scene.ply"])
def test_scene_ids_must_be_plain_folder_names(bad):
    with pytest.raises(InvalidSceneId):
        validate_scene_id(bad)


def test_ordinary_scene_ids_are_accepted():
    for good in ("0001_839920", "scene-2", "A_b-9"):
        assert validate_scene_id(good) == good


# --- listing ----------------------------------------------------------------------------------------------------


def test_listing_follows_pagination_and_ignores_files_outside_the_allow_list(tmp_path):
    objects = bucket_with("0001_a", "0002_b")
    objects.update({
        "assets/0001_a/notes.txt": b"x",  # not an allow-listed file
        "assets/0001_a/sub/3dgs_compressed.ply": b"x",  # nested path
        "assets/stray.json": b"x",  # not inside a scene folder
        "other/0003_c/labels.json": b"x",  # outside the prefix
        "assets/bad name/labels.json": b"x",  # not a valid scene id
    })
    storage, client = make_storage(tmp_path, objects, listing_ttl=0)
    scenes = storage.list_scenes()
    assert list(scenes) == ["0001_a", "0002_b"]
    assert set(scenes["0001_a"]) == set(ASSET_FILES)
    assert client.count("list") >= 4  # several pages of 3 keys


def test_listing_is_cached_for_its_ttl(tmp_path):
    now = [1000.0]
    storage, client = make_storage(tmp_path, clock=lambda: now[0], listing_ttl=60)
    storage.list_scenes()
    storage.list_scenes()
    first = client.count("list")
    now[0] += 61
    storage.list_scenes()
    assert client.count("list") > first


def test_a_storage_failure_becomes_a_storage_error_without_leaking_details(tmp_path):
    storage, client = make_storage(tmp_path)
    client.fail = RuntimeError("AccessDenied: key AKIA-SECRET-123")
    with pytest.raises(StorageError) as caught:
        storage.list_scenes()
    assert "AKIA" not in str(caught.value) and "AccessDenied" not in str(caught.value)


# --- presigned URLs -----------------------------------------------------------------------------------------------


def test_asset_bundle_signs_only_files_that_exist(tmp_path):
    objects = bucket_with("0001_a")
    del objects["assets/0001_a/occupancy.png"]
    del objects["assets/0001_a/occupancy.json"]
    storage, client = make_storage(tmp_path, objects, expiry_seconds=900, clock=lambda: 5000.0)
    bundle = storage.asset_bundle("0001_a")
    assert set(bundle.urls) == {"ply", "labels", "structure"}
    assert not bundle.local and bundle.expires_in == 900 and bundle.expires_at == 5900.0
    signed_keys = [key for kind, key in client.calls if kind == "presign"]
    assert sorted(signed_keys) == [
        "assets/0001_a/3dgs_compressed.ply", "assets/0001_a/labels.json", "assets/0001_a/structure.json",
    ]
    assert parse_qs(urlparse(bundle.urls["ply"]).query)["X-Amz-Expires"] == ["900"]


def test_a_scene_missing_required_files_is_reported_not_signed(tmp_path):
    objects = bucket_with("0001_a")
    del objects["assets/0001_a/3dgs_compressed.ply"]
    storage, client = make_storage(tmp_path, objects)
    with pytest.raises(AssetsIncomplete) as caught:
        storage.asset_bundle("0001_a")
    assert caught.value.missing == ["3dgs_compressed.ply"]
    assert client.count("presign") == 0


def test_unknown_scene_triggers_one_refresh_then_not_found(tmp_path):
    storage, client = make_storage(tmp_path, listing_ttl=3600)
    storage.list_scenes()
    before = client.count("list")
    with pytest.raises(SceneNotFound):
        storage.asset_bundle("9999_missing")
    assert client.count("list") > before  # looked again in case it was just uploaded
    client.objects.update(bucket_with("9999_missing"))
    assert storage.asset_bundle("9999_missing").scene_id == "9999_missing"


def test_unsafe_ids_never_reach_the_bucket(tmp_path):
    storage, client = make_storage(tmp_path)
    for bad in ("../0001_a", "0001_a/../0002_b", "a/b"):
        with pytest.raises(InvalidSceneId):
            storage.asset_bundle(bad)
        with pytest.raises(InvalidSceneId):
            storage.catalog_root(bad)
    assert client.calls == []


def test_signing_failure_is_a_storage_error(tmp_path):
    storage, client = make_storage(tmp_path)

    def boom(*args, **kwargs):
        raise ValueError("bad credentials ABC")

    client.generate_presigned_url = boom  # type: ignore[method-assign]
    with pytest.raises(StorageError) as caught:
        storage.asset_bundle("0001_a")
    assert "ABC" not in str(caught.value)


def test_the_real_boto3_client_signs_offline_without_exposing_the_secret():
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3", endpoint_url="https://s3.us-east-005.backblazeb2.com", region_name="us-east-005",
        aws_access_key_id="KEYID", aws_secret_access_key="TOP-SECRET-VALUE",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    storage = B2Storage(client=client, bucket="phantomsplat-scenes", prefix="assets/", cache_dir=None, expiry_seconds=600)  # type: ignore[arg-type]
    url = storage.presign("0001_a", "ply")
    parsed = urlparse(url)
    assert parsed.scheme == "https" and parsed.netloc == "s3.us-east-005.backblazeb2.com"
    assert parsed.path == "/phantomsplat-scenes/assets/0001_a/3dgs_compressed.ply"
    query = parse_qs(parsed.query)
    assert query["X-Amz-Expires"] == ["600"] and query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
    assert "TOP-SECRET-VALUE" not in url
    assert "KEYID" in query["X-Amz-Credential"][0]  # the key id is part of a presigned URL by design; the secret is not


# --- catalogue files for the geometry engine ---------------------------------------------------------------------


def test_catalog_files_are_downloaded_once_and_reused(tmp_path):
    storage, client = make_storage(tmp_path)
    root = storage.catalog_root("0001_a")
    folder = root / "public" / "assets" / "0001_a"
    assert json.loads((folder / "labels.json").read_text())[0]["label"] == "table"
    assert (folder / "structure.json").is_file()
    assert client.count("get") == 2
    storage.catalog_root("0001_a")
    assert client.count("get") == 2  # served from the cache
    assert [k for _, k in client.calls if _ == "get"] == ["assets/0001_a/labels.json", "assets/0001_a/structure.json"]


def test_the_big_splat_is_never_downloaded_by_the_service(tmp_path):
    storage, client = make_storage(tmp_path)
    storage.catalog_root("0001_a")
    storage.asset_bundle("0001_a")
    assert all("3dgs_compressed.ply" not in key for kind, key in client.calls if kind == "get")


def test_an_empty_cache_after_a_restart_is_refilled(tmp_path):
    storage, client = make_storage(tmp_path)
    storage.catalog_root("0001_a")
    import shutil

    shutil.rmtree(tmp_path / "cache")  # what a Render restart does to the ephemeral disk
    fresh, _ = make_storage(tmp_path, client.objects)
    fresh.client = client
    root = fresh.catalog_root("0001_a")
    assert (root / "public" / "assets" / "0001_a" / "labels.json").is_file()
    assert client.count("get") == 4


def test_a_changed_object_is_downloaded_again_but_a_deleted_cache_entry_alone_is_enough(tmp_path):
    storage, client = make_storage(tmp_path, listing_ttl=0)
    storage.catalog_root("0001_a")
    client.objects["assets/0001_a/labels.json"] = json.dumps([{"ins_id": "x", "label": "sofa", "bounding_box": []}]).encode()
    folder = storage.catalog_root("0001_a") / "public" / "assets" / "0001_a"
    assert json.loads((folder / "labels.json").read_text())[0]["label"] == "sofa"  # size/etag changed -> refreshed
    (folder / "structure.json").unlink()
    storage.catalog_root("0001_a")
    assert (folder / "structure.json").is_file()


def test_invalid_json_in_the_bucket_is_rejected_and_not_cached(tmp_path):
    objects = bucket_with("0001_a")
    objects["assets/0001_a/labels.json"] = b"<html>error</html>"
    storage, _ = make_storage(tmp_path, objects)
    with pytest.raises(StorageError):
        storage.catalog_root("0001_a")
    assert not (tmp_path / "cache" / "public" / "assets" / "0001_a" / "labels.json").exists()
    assert not list((tmp_path / "cache").rglob("*.tmp"))  # no half-written files left behind


def test_a_download_failure_is_a_storage_error(tmp_path):
    storage, client = make_storage(tmp_path)
    storage.list_scenes()
    client.fail = RuntimeError("timeout reading from endpoint")
    with pytest.raises(StorageError):
        storage.catalog_root("0001_a")


def test_summary_counts_only_drawable_objects(tmp_path):
    storage, _ = make_storage(tmp_path)
    root = storage.catalog_root("0002_b")
    summary = summarise_labels(root / "public" / "assets" / "0002_b" / "labels.json")
    assert summary["object_count"] == 4  # one table and three chairs
    assert summary["top_labels"][0] == {"label": "chair", "count": 3}


# --- local development storage ------------------------------------------------------------------------------------


def test_local_storage_serves_same_origin_paths_for_files_that_exist(tmp_path):
    folder = tmp_path / "public" / "assets" / "0001_a"
    folder.mkdir(parents=True)
    for name, data in scene_files().items():
        if name != "occupancy.png":
            (folder / name).write_bytes(data)
    (tmp_path / "public" / "assets" / "not a scene").mkdir()
    storage = LocalStorage(tmp_path)
    assert list(storage.list_scenes()) == ["0001_a"]
    bundle = storage.asset_bundle("0001_a")
    assert bundle.local and bundle.expires_at is None
    assert bundle.urls["ply"] == "/assets/0001_a/3dgs_compressed.ply"
    assert "occupancy_png" not in bundle.urls
    assert storage.catalog_root("0001_a") == tmp_path
    with pytest.raises(SceneNotFound):
        storage.asset_bundle("0002_b")
    with pytest.raises(InvalidSceneId):
        storage.asset_bundle("../etc")