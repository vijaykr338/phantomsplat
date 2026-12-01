"""A fake S3 client with the handful of methods B2Storage uses, so no test needs the network or real credentials."""

from __future__ import annotations

import io
import json
from typing import Any

from fixtures_geometry import make_box


def scene_files(chairs: int = 2) -> dict[str, bytes]:
    objects = [make_box("t", "table", (0.0, 0.375, 0.0), (1.2, 0.75, 1.2))] + [
        make_box(f"c{i}", "chair", (3.0 + i, 0.45, 0.0), (0.5, 0.9, 0.5)) for i in range(chairs)
    ]
    labels = [{"ins_id": o.object_id, "label": o.label, "bounding_box": o.source_corners} for o in objects]
    return {
        "3dgs_compressed.ply": b"ply\nPRETEND-SPLAT",
        "labels.json": json.dumps(labels).encode(),
        "structure.json": json.dumps({"rooms": []}).encode(),
        "occupancy.json": b"{}",
        "occupancy.png": b"\x89PNG",
    }


class FakeS3:
    def __init__(self, objects: dict[str, bytes], page_size: int = 3) -> None:
        self.objects = dict(objects)
        self.page_size = page_size
        self.calls: list[tuple[str, str]] = []
        self.fail: Exception | None = None
        self.etag_version = 1

    def _check(self) -> None:
        if self.fail is not None:
            raise self.fail

    def list_objects_v2(self, Bucket: str, Prefix: str, ContinuationToken: str | None = None) -> dict[str, Any]:
        self.calls.append(("list", Prefix))
        self._check()
        keys = sorted(k for k in self.objects if k.startswith(Prefix))
        start = int(ContinuationToken or 0)
        page = keys[start : start + self.page_size]
        more = start + self.page_size < len(keys)
        result: dict[str, Any] = {
            "Contents": [
                {"Key": k, "Size": len(self.objects[k]), "ETag": f'"v{self.etag_version}-{len(self.objects[k])}"'}
                for k in page
            ],
            "IsTruncated": more,
        }
        if more:
            result["NextContinuationToken"] = str(start + self.page_size)
        return result

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append(("get", Key))
        self._check()
        return {"Body": io.BytesIO(self.objects[Key])}

    def generate_presigned_url(self, op: str, Params: dict[str, str], ExpiresIn: int) -> str:
        self.calls.append(("presign", Params["Key"]))
        return f"https://signed.example/{Params['Bucket']}/{Params['Key']}?X-Amz-Expires={ExpiresIn}&X-Amz-Signature=abc"

    def count(self, kind: str) -> int:
        return sum(1 for call_kind, _ in self.calls if call_kind == kind)


def bucket_with(*scene_ids: str, prefix: str = "assets/") -> dict[str, bytes]:
    objects: dict[str, bytes] = {}
    for index, scene_id in enumerate(scene_ids):
        for name, data in scene_files(chairs=2 + index).items():
            objects[f"{prefix}{scene_id}/{name}"] = data
    return objects