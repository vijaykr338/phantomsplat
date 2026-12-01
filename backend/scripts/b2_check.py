"""Check Backblaze B2 access with the credentials in the environment (or backend/.env).

    python scripts/b2_check.py [--scene 0001_839920]

Lists the scenes the API would offer, reports which files each one has, signs a download link and fetches the first
bytes of the splat through it. Nothing is written. Exit code 0 only if at least one scene is complete and downloadable.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import SETTINGS  # noqa: E402  (loads backend/.env in development)
from app.storage import ASSET_FILES, REQUIRED_ASSETS, B2Storage, StorageError, build_storage  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scene", help="Scene id to download a sample from (default: the first complete one)")
    args = parser.parse_args()

    settings = dataclasses.replace(SETTINGS, storage_backend="b2", errors=tuple(e for e in SETTINGS.errors if "B2_" in e))
    try:
        settings.validate()
    except Exception as error:  # ConfigError: say what is missing
        print(error)
        return 2
    storage = build_storage(settings)
    assert isinstance(storage, B2Storage)
    print(f"Bucket {settings.b2_bucket} at {settings.b2_endpoint} (prefix {settings.b2_prefix!r})")
    try:
        scenes = storage.list_scenes()
    except StorageError as error:
        print(f"FAIL: cannot list the bucket: {error}. Check B2_KEY_ID, B2_APPLICATION_KEY, the endpoint and the key's bucket access.")
        return 1
    if not scenes:
        print(f"FAIL: no scenes under {settings.b2_prefix!r}. Expected {settings.b2_prefix}<scene_id>/3dgs_compressed.ply etc.")
        return 1

    complete: list[str] = []
    for scene_id, files in scenes.items():
        missing = [ASSET_FILES[k] for k in REQUIRED_ASSETS if k not in files]
        optional = [ASSET_FILES[k] for k in ASSET_FILES if k not in files and k not in REQUIRED_ASSETS]
        print(f"  {scene_id}: {'OK' if not missing else 'INCOMPLETE'}"
              f"  ply={files.get('ply', 0) / 1048576:.0f} MB" + (f"  MISSING {missing}" if missing else "") + (f"  (no {optional})" if optional else ""))
        if not missing:
            complete.append(scene_id)
    if not complete:
        print("FAIL: no scene has all required files.")
        return 1

    scene = args.scene or complete[0]
    url = storage.asset_bundle(scene).urls["ply"]
    request = urllib.request.Request(url, headers={"Range": "bytes=0-1023"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            print(f"Signed download of {scene}: HTTP {response.status}, got {len(response.read())} bytes")
    except urllib.error.HTTPError as error:
        print(f"FAIL: signed link for {scene} returned HTTP {error.code}. A 403 usually means a wrong key, wrong bucket or a clock problem.")
        return 1
    except (urllib.error.URLError, OSError) as error:
        print(f"FAIL: could not reach storage: {error}")
        return 1
    print(f"OK: {len(complete)} of {len(scenes)} scenes complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())