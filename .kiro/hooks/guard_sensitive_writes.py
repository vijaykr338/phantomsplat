"""PreToolUse hook guard: block agent writes to secret .env files or raw 3DGS dataset assets."""

from __future__ import annotations

import json
import re
import sys

_PROTECTED_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(^|[\\/])\.env($|\.(?!example$))", re.IGNORECASE),
        "Refusing to modify environment/secret files (.env). Edit .env.example or configure secrets outside the agent.",
    ),
    (
        re.compile(r"frontend[\\/]public[\\/]assets[\\/].+\.(ply|json|png)$", re.IGNORECASE),
        "Refusing to overwrite raw InteriorGS scene assets in frontend/public/assets/.",
    ),
]


def _extract_paths(payload: object) -> list[str]:
    paths: list[str] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in {"path", "file_path", "filePath", "target_file", "targetFile", "TargetFile"} and isinstance(value, str):
                paths.append(value)
            else:
                paths.extend(_extract_paths(value))
    elif isinstance(payload, list):
        for item in payload:
            paths.extend(_extract_paths(item))
    return paths


def main() -> int:
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return 0

    for candidate in _extract_paths(payload):
        normalized = candidate.replace("\\", "/")
        for pattern, reason in _PROTECTED_PATTERNS:
            if pattern.search(normalized):
                sys.stderr.write(f"[protect-secrets-and-assets] Blocked write to '{candidate}': {reason}\n")
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
