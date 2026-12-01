"""Where scene files live, and how the browser and the geometry engine get them.

- The browser downloads the big splat (PLY) straight from storage through a short-lived presigned URL. The PLY never
  passes through this service.
- The geometry engine needs only the two small JSON files (`labels.json`, `structure.json`). B2Storage downloads them
  into a cache directory, re-downloading when the cache is empty (a Render restart) or no longer matches the bucket.
- B2 credentials stay in this process. The browser only ever sees expiring URLs.

`LocalStorage` serves the same API from `<root>/public/assets/<scene_id>/` for development without a bucket.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger("app.storage")

# Browser-facing name -> file name in the scene folder. This is also the allow-list of files that may be presigned.
ASSET_FILES: dict[str, str] = {
    "ply": "3dgs_compressed.ply",
    "labels": "labels.json",
    "structure": "structure.json",
    "occupancy_json": "occupancy.json",
    "occupancy_png": "occupancy.png",
}
REQUIRED_ASSETS = ("ply", "labels", "structure")
CATALOG_FILES = ("labels.json", "structure.json")
MAX_JSON_BYTES = 25 * 1024 * 1024  # labels/structure are well under 1 MB; refuse anything absurd

_SCENE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_FILE_TO_ASSET = {name: key for key, name in ASSET_FILES.items()}


class StorageError(RuntimeError):
    """The storage service could not be reached or returned something unusable (HTTP 503)."""


class SceneNotFound(LookupError):
    """No scene with this id exists in storage (HTTP 404)."""


class InvalidSceneId(ValueError):
    """The scene id is not a plain folder name (HTTP 400)."""


class AssetsIncomplete(LookupError):
    """The scene exists but lacks files the viewer needs (HTTP 409)."""

    def __init__(self, scene_id: str, missing: list[str]) -> None:
        super().__init__(f"Scene {scene_id!r} is missing required files: {', '.join(missing)}")
        self.missing = missing


def validate_scene_id(scene_id: str) -> str:
    """A scene id is a single folder name: letters, digits, `_` and `-`. Anything else could escape the prefix."""
    if not isinstance(scene_id, str) or not _SCENE_ID.match(scene_id):
        raise InvalidSceneId(f"Invalid scene id {scene_id!r}")
    return scene_id


@dataclass
class AssetBundle:
    scene_id: str
    urls: dict[str, str]  # keys of ASSET_FILES that exist
    sizes: dict[str, int]
    local: bool
    expires_at: float | None  # epoch seconds, None for local files
    expires_in: int | None


class SceneStorage(Protocol):
    kind: str

    def list_scenes(self) -> dict[str, dict[str, int]]: ...
    def asset_bundle(self, scene_id: str) -> AssetBundle: ...
    def catalog_root(self, scene_id: str) -> Path: ...


def _bundle_missing(scene_id: str, sizes: dict[str, int]) -> list[str]:
    return [ASSET_FILES[key] for key in REQUIRED_ASSETS if key not in sizes]


class LocalStorage:
    """`<root>/public/assets/<scene_id>/...`, served to the browser by the frontend dev server at `/assets/...`."""

    kind = "local"

    def __init__(self, root: Path) -> None:
        self.root = root

    @property
    def assets_dir(self) -> Path:
        return self.root / "public" / "assets"

    def _sizes(self, folder: Path) -> dict[str, int]:
        return {key: (folder / name).stat().st_size for key, name in ASSET_FILES.items() if (folder / name).is_file()}

    def list_scenes(self) -> dict[str, dict[str, int]]:
        if not self.assets_dir.is_dir():
            return {}
        scenes: dict[str, dict[str, int]] = {}
        for folder in sorted(self.assets_dir.iterdir()):
            if folder.is_dir() and _SCENE_ID.match(folder.name):
                sizes = self._sizes(folder)
                if sizes:
                    scenes[folder.name] = sizes
        return scenes

    def asset_bundle(self, scene_id: str) -> AssetBundle:
        validate_scene_id(scene_id)
        folder = self.assets_dir / scene_id
        if not folder.is_dir():
            raise SceneNotFound(scene_id)
        sizes = self._sizes(folder)
        missing = _bundle_missing(scene_id, sizes)
        if missing:
            raise AssetsIncomplete(scene_id, missing)
        urls = {key: f"/assets/{scene_id}/{ASSET_FILES[key]}" for key in sizes}
        return AssetBundle(scene_id, urls, sizes, local=True, expires_at=None, expires_in=None)

    def catalog_root(self, scene_id: str) -> Path:
        validate_scene_id(scene_id)
        if not (self.assets_dir / scene_id).is_dir():
            raise SceneNotFound(scene_id)
        return self.root


@dataclass
class _Listing:
    scenes: dict[str, dict[str, int]]
    etags: dict[str, dict[str, str]]
    fetched_at: float


@dataclass
class B2Storage:
    """Private Backblaze B2 bucket through its S3-compatible API.

    `client` is a boto3 S3 client; tests pass a fake with the same methods. Presigning is a local computation (no
    network call), so listing 15 scene previews costs nothing beyond the one listing request.
    """

    client: Any
    bucket: str
    prefix: str
    cache_dir: Path
    expiry_seconds: int = 3600
    listing_ttl: float = 60.0
    clock: Any = time.time
    kind: str = "b2"
    _listing: _Listing | None = field(default=None, init=False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    # -- listing ---------------------------------------------------------------------------------------------

    def _key(self, scene_id: str, name: str) -> str:
        return f"{self.prefix}{scene_id}/{name}"

    def _fetch_listing(self) -> _Listing:
        scenes: dict[str, dict[str, int]] = {}
        etags: dict[str, dict[str, str]] = {}
        token: str | None = None
        try:
            while True:
                args: dict[str, Any] = {"Bucket": self.bucket, "Prefix": self.prefix}
                if token:
                    args["ContinuationToken"] = token
                page = self.client.list_objects_v2(**args)
                for item in page.get("Contents", []):
                    parts = item["Key"][len(self.prefix):].split("/")
                    if len(parts) != 2 or not _SCENE_ID.match(parts[0]) or parts[1] not in _FILE_TO_ASSET:
                        continue  # ignore folders, stray files and anything outside the allow-list
                    asset = _FILE_TO_ASSET[parts[1]]
                    scenes.setdefault(parts[0], {})[asset] = int(item["Size"])
                    etags.setdefault(parts[0], {})[asset] = str(item.get("ETag", "")).strip('"')
                if not page.get("IsTruncated"):
                    break
                token = page.get("NextContinuationToken")
        except Exception as exc:  # botocore errors vary; none of their detail should reach the browser
            logger.warning("B2 listing failed: %s", type(exc).__name__)
            raise StorageError("Scene storage is unavailable") from exc
        return _Listing(scenes, etags, self.clock())

    def listing(self, refresh: bool = False) -> _Listing:
        with self._lock:
            stale = self._listing is None or self.clock() - self._listing.fetched_at > self.listing_ttl
            if refresh or stale:
                self._listing = self._fetch_listing()
            assert self._listing is not None
            return self._listing

    def list_scenes(self) -> dict[str, dict[str, int]]:
        return {scene: dict(sizes) for scene, sizes in sorted(self.listing().scenes.items())}

    def _sizes_for(self, scene_id: str) -> dict[str, int]:
        validate_scene_id(scene_id)
        sizes = self.listing().scenes.get(scene_id)
        if sizes is None:  # a scene uploaded after the cached listing was taken
            sizes = self.listing(refresh=True).scenes.get(scene_id)
        if sizes is None:
            raise SceneNotFound(scene_id)
        return sizes

    # -- browser URLs ----------------------------------------------------------------------------------------

    def presign(self, scene_id: str, asset: str) -> str:
        """A GET URL for one allow-listed file. Raises StorageError if signing fails."""
        if asset not in ASSET_FILES:
            raise KeyError(asset)
        try:
            return self.client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": self._key(scene_id, ASSET_FILES[asset])},
                ExpiresIn=self.expiry_seconds,
            )
        except Exception as exc:
            logger.warning("B2 presign failed: %s", type(exc).__name__)
            raise StorageError("Could not create a download link") from exc

    def asset_bundle(self, scene_id: str) -> AssetBundle:
        sizes = self._sizes_for(scene_id)
        missing = _bundle_missing(scene_id, sizes)
        if missing:
            raise AssetsIncomplete(scene_id, missing)
        # Only files that exist are signed, so the browser never receives a link that is certain to 404.
        urls = {asset: self.presign(scene_id, asset) for asset in sizes}
        return AssetBundle(
            scene_id, urls, dict(sizes), local=False,
            expires_at=self.clock() + self.expiry_seconds, expires_in=self.expiry_seconds,
        )

    def preview_urls(self) -> dict[str, str]:
        return {
            scene_id: self.presign(scene_id, "occupancy_png")
            for scene_id, sizes in self.listing().scenes.items()
            if "occupancy_png" in sizes
        }

    # -- geometry engine files -------------------------------------------------------------------------------

    def _scene_cache(self, scene_id: str) -> Path:
        return self.cache_dir / "public" / "assets" / scene_id

    def _download(self, scene_id: str, name: str, target: Path) -> None:
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=self._key(scene_id, name))["Body"]
            data = body.read(MAX_JSON_BYTES + 1)
        except Exception as exc:
            logger.warning("B2 download of %s/%s failed: %s", scene_id, name, type(exc).__name__)
            raise StorageError(f"Could not download {name} for scene {scene_id}") from exc
        if len(data) > MAX_JSON_BYTES:
            raise StorageError(f"{name} for scene {scene_id} is unexpectedly large")
        try:
            json.loads(data)
        except ValueError as exc:
            raise StorageError(f"{name} for scene {scene_id} is not valid JSON") from exc
        tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)  # atomic: a reader never sees a half-written file

    def catalog_root(self, scene_id: str) -> Path:
        """Make labels.json and structure.json available on disk and return the root they sit under
        (`<root>/public/assets/<scene_id>/`, the layout `spatial.resolve_catalog` expects).

        A cached file is reused only when its recorded size and ETag still match the bucket. After a restart the
        cache is empty (or stale), so the files are fetched again; nothing relies on persistent disk."""
        sizes = self._sizes_for(scene_id)
        listing = self.listing()
        missing = [name for name in CATALOG_FILES if _FILE_TO_ASSET[name] not in sizes]
        if missing:
            raise AssetsIncomplete(scene_id, missing)
        folder = self._scene_cache(scene_id)
        folder.mkdir(parents=True, exist_ok=True)
        meta_path = folder / ".meta.json"
        with self._lock:
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
            for name in CATALOG_FILES:
                asset = _FILE_TO_ASSET[name]
                expected = {"size": sizes[asset], "etag": listing.etags.get(scene_id, {}).get(asset, "")}
                target = folder / name
                if target.is_file() and meta.get(name) == expected:
                    continue
                self._download(scene_id, name, target)
                meta[name] = expected
                meta_path.write_text(json.dumps(meta), encoding="utf-8")
        return self.cache_dir


def build_storage(settings: Any) -> SceneStorage:
    """The storage selected by STORAGE_BACKEND. Creating the B2 client makes no network call."""
    if settings.storage_backend == "local":
        return LocalStorage(settings.project_root)
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3",
        endpoint_url=settings.b2_endpoint,
        region_name=settings.b2_region,
        aws_access_key_id=settings.b2_key_id,
        aws_secret_access_key=settings.b2_application_key,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=20,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
    return B2Storage(
        client=client,
        bucket=settings.b2_bucket,
        prefix=settings.b2_prefix,
        cache_dir=settings.cache_dir,
        expiry_seconds=settings.presign_expiry_seconds,
    )


def summarise_labels(labels_path: Path, top: int = 4) -> dict[str, Any]:
    """Object count and most common labels from a labels.json, counting only records the viewer can draw."""
    records = json.loads(labels_path.read_text(encoding="utf-8"))
    counts: dict[str, int] = {}
    total = 0
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict) or not isinstance(record.get("label"), str):
            continue
        box = record.get("bounding_box")
        if not isinstance(box, list) or len(box) != 8:
            continue
        total += 1
        counts[record["label"]] = counts.get(record["label"], 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return {"object_count": total, "top_labels": [{"label": label, "count": count} for label, count in ranked]}