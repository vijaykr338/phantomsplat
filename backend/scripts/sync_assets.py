"""Upload local scene folders to the B2 bucket (only the allow-listed files, skipping what is already there).

    python scripts/sync_assets.py --source ../frontend/public/assets --dry-run
    python scripts/sync_assets.py --source ../frontend/public/assets [--scene 0001_839920 ...]

Uses B2_KEY_ID / B2_APPLICATION_KEY from the environment. Uploading needs a key with WRITE access; use a separate
key from the read-only one the API runs with. Objects land at <B2_ASSET_PREFIX><scene_id>/<file>.
"""

from __future__ import annotations

import argparse
import mimetypes
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import SETTINGS  # noqa: E402
from app.storage import ASSET_FILES, validate_scene_id  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", required=True, type=Path, help="Folder containing one sub-folder per scene")
    parser.add_argument("--scene", action="append", help="Only this scene (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be uploaded without uploading")
    args = parser.parse_args()

    if not (SETTINGS.b2_key_id and SETTINGS.b2_application_key):
        print("Set B2_KEY_ID and B2_APPLICATION_KEY (a key with write access) first.")
        return 2
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3", endpoint_url=SETTINGS.b2_endpoint, region_name=SETTINGS.b2_region,
        aws_access_key_id=SETTINGS.b2_key_id, aws_secret_access_key=SETTINGS.b2_application_key,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    scenes = sorted(p for p in args.source.iterdir() if p.is_dir())
    uploaded = skipped = 0
    for folder in scenes:
        if args.scene and folder.name not in args.scene:
            continue
        try:
            validate_scene_id(folder.name)
        except ValueError:
            print(f"skip {folder.name}: not a valid scene id")
            continue
        for name in ASSET_FILES.values():
            path = folder / name
            if not path.is_file():
                continue
            key = f"{SETTINGS.b2_prefix}{folder.name}/{name}"
            try:
                existing = client.head_object(Bucket=SETTINGS.b2_bucket, Key=key)["ContentLength"]
            except Exception:
                existing = None
            if existing == path.stat().st_size:
                skipped += 1
                continue
            print(f"{'would upload' if args.dry_run else 'uploading'} {key} ({path.stat().st_size / 1048576:.1f} MB)")
            if not args.dry_run:
                content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
                client.upload_file(str(path), SETTINGS.b2_bucket, key, ExtraArgs={"ContentType": content_type})
            uploaded += 1
    print(f"{uploaded} file(s) {'to upload' if args.dry_run else 'uploaded'}, {skipped} already up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())