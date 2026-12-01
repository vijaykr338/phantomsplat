"""Deployment smoke test: exercises a running PhantomSplat API the way the deployed frontend does.

    python scripts/smoke_test.py --api https://phantomsplat-api.onrender.com --origin https://phantomsplat.vercel.app

Needs no credentials and only the Python standard library. It checks, in order: /health (waiting out a cold start),
the scene list, signed asset links, CORS for the frontend origin, a direct download from storage, a spatial query,
and a two-turn conversation. Exit code 0 only if every check passed. Use --scene to pick a scene (default: the demo
scene), --skip-query to test just hosting and storage.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""), flush=True)
    return ok


def call(url: str, *, method: str = "GET", body: Any = None, headers: dict[str, str] | None = None, timeout: float = 30):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={**({"Content-Type": "application/json"} if body is not None else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def wait_for_health(api: str, wait: float) -> bool:
    deadline = time.monotonic() + wait
    attempt = 0
    while True:
        attempt += 1
        try:
            status, _, body = call(f"{api}/health", timeout=15)
            if status == 200 and json.loads(body).get("status") == "ok":
                return record("health", True, f"after {attempt} attempt(s), storage={json.loads(body).get('storage')}")
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            pass
        if time.monotonic() > deadline:
            return record("health", False, f"no healthy answer within {wait:.0f}s")
        time.sleep(min(10, 2 * attempt))


def ask(api: str, scene: str, question: str, context: dict[str, str] | None = None, timeout: float = 150) -> dict[str, Any]:
    status, _, body = call(
        f"{api}/api/query", method="POST", timeout=timeout,
        body={"question": question, "context": {"scene_id": scene, **(context or {})}, "history": []},
    )
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {body[:200]!r}")
    return json.loads(body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", required=True, help="Backend base URL, e.g. https://phantomsplat-api.onrender.com")
    parser.add_argument("--origin", default="http://localhost:5173", help="Frontend origin to test CORS with")
    parser.add_argument("--scene", help="Scene id to test (default: the demo scene)")
    parser.add_argument("--wait", type=float, default=120, help="Seconds to wait for a cold start (default 120)")
    parser.add_argument("--skip-query", action="store_true", help="Skip the spatial query checks (no LLM needed)")
    args = parser.parse_args()
    api = args.api.rstrip("/")

    if not wait_for_health(api, args.wait):
        return summary()

    status, _, body = call(f"{api}/api/scenes")
    scenes = json.loads(body) if status == 200 else {}
    ready = [s for s in scenes.get("scenes", []) if s.get("ready")]
    record("scene list", status == 200 and bool(ready), f"{len(ready)} ready scene(s), demo={scenes.get('demo_scene_id')}")
    if not ready:
        return summary()
    scene = args.scene or scenes.get("demo_scene_id") or ready[0]["id"]

    status, _, body = call(f"{api}/api/scenes/{scene}/assets")
    assets = json.loads(body) if status == 200 else {}
    urls = assets.get("urls", {})
    record("signed asset links", status == 200 and {"ply", "labels", "structure"} <= set(urls),
           f"scene {scene}, expire in {assets.get('expires_in')}s, local={assets.get('local')}")
    record("signed links are not API paths", not assets.get("local") or "localhost" in api or "127.0.0.1" in api,
           "production must hand out storage URLs, not local files")

    status, headers, _ = call(f"{api}/api/query", method="OPTIONS", headers={
        "Origin": args.origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
    allowed = {k.lower(): v for k, v in headers.items()}.get("access-control-allow-origin")
    record("API CORS for the frontend origin", status == 200 and allowed == args.origin, f"{args.origin} -> {allowed}")
    _, bad_headers, _ = call(f"{api}/api/query", method="OPTIONS", headers={
        "Origin": "https://not-allowed.example", "Access-Control-Request-Method": "POST"})
    record("API CORS refuses other origins", "access-control-allow-origin" not in {k.lower() for k in bad_headers})

    if assets.get("local"):
        record("direct download from storage", True, "skipped: local mode serves files from the frontend dev server")
    elif urls:
        # The browser downloads these itself, so test them the way it will: from the frontend origin.
        for key in ("labels", "ply"):
            url = urls[key] if urls[key].startswith("http") else f"{api}{urls[key]}"
            extra = {"Range": "bytes=0-1023"} if key == "ply" else {}
            try:
                status, headers, body = call(url, headers={"Origin": args.origin, **extra}, timeout=60)
                cors = {k.lower(): v for k, v in headers.items()}.get("access-control-allow-origin")
                ok = status in (200, 206) and (cors in (args.origin, "*") or not urls[key].startswith("http"))
                if key == "labels" and ok:
                    ok = isinstance(json.loads(body), list)
                record(f"direct download of {key} from storage", ok, f"HTTP {status}, allow-origin={cors}")
            except (urllib.error.URLError, ValueError, OSError) as error:
                record(f"direct download of {key} from storage", False, str(error))

    if args.skip_query:
        return summary()

    try:
        answer = ask(api, scene, "How many chairs are there?")
        record("spatial query", answer.get("status") in ("success", "not_found") and "answer" in answer,
               f"status={answer.get('status')}, {len(answer.get('results', []))} result(s)")
        best = ask(api, scene, "Find the table with the most chairs around it.")
        focus = (best.get("focus_ids") or [None])[0] or (best.get("results") or [{}])[0].get("object_id")
        record("table with the most chairs", best.get("status") == "success" and bool(focus), f"table {focus}")
        if focus:
            follow = ask(api, scene, "What is on that table?", {"previous_object_id": focus})
            record("follow-up uses the previous answer", follow.get("plan", {}).get("reference_id") == focus,
                   f"reference={follow.get('plan', {}).get('reference_id')}, {len(follow.get('results', []))} object(s)")
    except (RuntimeError, urllib.error.URLError, TimeoutError, ValueError, OSError) as error:
        record("spatial query", False, str(error))
    return summary()


def summary() -> int:
    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())