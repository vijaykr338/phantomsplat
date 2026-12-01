from __future__ import annotations

import json
import logging
import time
from typing import get_args
from urllib import error, request

from pydantic import ValidationError

from .config import LLM_ANSWER_TIMEOUT, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_PLAN_TIMEOUT
from .models import ComparisonSpec, DistanceMetric, Intent, QueryPlan, RelatePredicate, StepCondition, StepOp
from .planner import PlannerError, validate_steps

logger = logging.getLogger("app.llm")
if not logger.handlers and not logging.getLogger().handlers:
    # uvicorn only configures its own loggers, so give ours a console handler to make the lines visible.
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [llm] %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _build_headers(api_key: str) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "spatial-rag-backend/1.0",
    }
    if "openrouter.ai" in LLM_BASE_URL:
        headers["X-OpenRouter-Title"] = "Spatial RAG"
    return headers


def _log_call(kind: str, attempt: int, started: float, outcome: str, level: int = logging.INFO) -> None:
    """One line per LLM request attempt. Never logs the API key or the prompt body."""
    logger.log(
        level,
        "%s call attempt=%d/2 model=%s endpoint=%s/chat/completions -> %s (%.2fs)",
        kind, attempt + 1, LLM_MODEL, LLM_BASE_URL, outcome, time.monotonic() - started,
    )


def _is_timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or (isinstance(exc, error.URLError) and isinstance(exc.reason, TimeoutError))


def _failure_outcome(exc: BaseException) -> str:
    if isinstance(exc, error.HTTPError):
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            detail = ""
        return f"HTTP {exc.code} {exc.reason} {detail}".strip()
    return f"{type(exc).__name__}: {exc}"[:200]


_INTENTS: list[str] = list(get_args(Intent))
_DISTANCE_METRICS: list[str] = list(get_args(DistanceMetric))
_DIRECTIONS = ["left", "right", "above", "below", "front", "behind"]
_DIRECTION_FRAMES = ["world", "object"]
_AGGREGATES = ["count", "count_by_reference", "max_by_count", "list", "winners"]


def _literal_values(model: type, field_name: str) -> list[str]:
    return [value for value in get_args(model.model_fields[field_name].annotation) if isinstance(value, str)]


_COMPARISON_SCHEMA = {
    "type": ["object", "null"],
    "properties": {
        "attribute": {"type": "string", "enum": _literal_values(ComparisonSpec, "attribute")},
        "op": {"type": "string", "enum": _literal_values(ComparisonSpec, "op")},
        "reference_id": {"type": ["string", "null"]},
        "distance_to_id": {"type": ["string", "null"]},
        "distance_metric": {"type": "string", "enum": _DISTANCE_METRICS},
    },
    "required": ["attribute", "op"],
}

_STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": r"^[a-z][a-z0-9_]{0,31}$"},
        "op": {"type": "string", "enum": list(get_args(StepOp))},
        "input": {"type": ["string", "null"]},
        "reference": {"type": ["string", "null"]},
        "reference_b": {"type": ["string", "null"]},
        "label": {"type": ["string", "null"]},
        "predicate": {"type": ["string", "null"], "enum": [*get_args(RelatePredicate), None]},
        "direction": {"type": ["string", "null"], "enum": [*_DIRECTIONS, None]},
        "direction_frame": {"type": "string", "enum": _DIRECTION_FRAMES},
        "radius": {"type": ["number", "null"], "exclusiveMinimum": 0, "maximum": 20},
        "tolerance": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
        "distance_metric": {"type": "string", "enum": _DISTANCE_METRICS},
        "condition": {
            "type": ["object", "null"],
            "properties": {
                "field": {"type": "string", "enum": _literal_values(StepCondition, "field")},
                "op": {"type": "string", "enum": ["<=", "<", ">=", ">", "=="]},
                "value": {"type": ["number", "string", "boolean"]},
            },
            "required": ["field", "op", "value"],
        },
        "agg": {"type": ["string", "null"], "enum": [*_AGGREGATES, None]},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
    },
    "required": ["id", "op"],
}

_QUERY_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": _INTENTS},
        "reference_label": {"type": ["string", "null"]},
        "reference_id": {"type": ["string", "null"]},
        "reference_b_label": {"type": ["string", "null"]},
        "target_label": {"type": ["string", "null"]},
        "direction": {"type": ["string", "null"], "enum": [*_DIRECTIONS, None]},
        "direction_frame": {"type": "string", "enum": _DIRECTION_FRAMES},
        "comparison": _COMPARISON_SCHEMA,
        "radius": {"type": ["number", "null"]},
        "tolerance": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
        "limit": {"type": "integer"},
        "distance_metric": {"type": "string", "enum": _DISTANCE_METRICS},
        "min_sides": {"type": ["integer", "null"], "minimum": 1, "maximum": 4},
        "steps": {"type": ["array", "null"], "items": _STEP_SCHEMA, "maxItems": 8},
    },
    "required": ["intent"],
}


# A worked multi-step plan, so the model produces the whole chain and not just its first half.
_COMPOSED_EXAMPLE = (
    '"What is on the table with the most chairs?" -> {"intent":"composed","steps":['
    '{"id":"tables","op":"select","label":"table"},'
    '{"id":"chairs","op":"select","label":"chair"},'
    '{"id":"seated","op":"relate","input":"chairs","reference":"tables","predicate":"seated_at"},'
    '{"id":"top","op":"aggregate","input":"seated","agg":"max_by_count"},'
    '{"id":"best","op":"aggregate","input":"top","agg":"winners"},'
    '{"id":"everything","op":"select","label":"*"},'
    '{"id":"onit","op":"relate","input":"everything","reference":"best","predicate":"on_surface"}]}'
)


_COMPOSED_EXAMPLE_RANK = (
    '"Which table has the most objects on it?" -> {"intent":"composed","steps":['
    '{"id":"tables","op":"select","label":"table"},'
    '{"id":"everything","op":"select","label":"*"},'
    '{"id":"onit","op":"relate","input":"everything","reference":"tables","predicate":"on_surface"},'
    '{"id":"top","op":"aggregate","input":"onit","agg":"max_by_count"},'
    '{"id":"best","op":"aggregate","input":"top","agg":"winners"}]}'
)


def _prompt(question: str, labels: list[str]) -> str:
    vocabulary = ", ".join(labels[:200])
    intents = "|".join(_INTENTS)
    metrics = "|".join(_DISTANCE_METRICS)
    directions = "|".join(_DIRECTIONS)
    predicates = "|".join(get_args(RelatePredicate))
    aggregates = "|".join(_AGGREGATES)
    return (
        "Return JSON only matching this schema: "
        f'{{"intent":"{intents}",'
        '"reference_label":string|null,"reference_id":string|null,"reference_b_label":string|null,'
        '"target_label":string|null,'
        f'"direction":"{directions}"|null,"direction_frame":"world|object",'
        '"comparison":{"attribute":"volume|footprint_area|height|width|depth|distance",'
        '"op":"greater|less|max|min","reference_id":string|null,"distance_to_id":string|null,'
        f'"distance_metric":"{metrics}"}}|null,'
        '"radius":number|null,"tolerance":number|null,'
        f'"limit":integer,"distance_metric":"{metrics}","min_sides":1|2|3|4|null,"steps":[step]|null}}. '
        "Intents: search/count list objects by target_label; near/nearest measure distance to reference_label; "
        "directional uses direction relative to the reference (direction_frame world unless the question asks for "
        "the object's own facing); overlap, inside, touching, above_below (direction above|below), on_top_of "
        "(supported by the reference) and on_surface (resting on the reference) filter target_label against the "
        "reference; between needs reference_label and reference_b_label; compare needs comparison (greater/less "
        "need a reference object, max/min rank the targets); around means surrounding the reference on several sides; "
        "seating analyses tables and chairs and returns the matching TABLES (not the chairs): set min_sides to N "
        "to keep only tables with chairs on at least N of their four sides (\"chairs on all four sides\" -> 4), "
        "and set limit 1 only for \"the table with the most chairs\"; "
        "room_query/wall_query/opening_query are structural questions; "
        "composed needs steps. If intent is not composed, omit steps and min_sides or set them to null. "
        "Use composed only for multi-step questions, and finish the whole chain: the LAST step must produce what "
        "the question asks for. agg winners turns a max_by_count/count_by_reference ranking back into the ranked "
        "objects so later steps can use them; select label \"*\" means every object. Example: "
        f"{_COMPOSED_EXAMPLE} Another: {_COMPOSED_EXAMPLE_RANK}. "
        "Each step is "
        '{"id":"lowercase_id","op":"select|filter|relate|aggregate","input":stepId|null,"reference":stepId|null,'
        '"reference_b":stepId|null,"label":string|null,'
        f'"predicate":"{predicates}"|null,'
        '"direction":string|null,"radius":number|null,"tolerance":number|null,'
        '"condition":{"field":"distance|matched|label|height|width|depth|volume|footprint_area",'
        '"op":"<=|<|>=|>|==","value":number|string|boolean}|null,'
        f'"agg":"{aggregates}"|null}}; at most 8 steps; inputs may only name earlier steps; '
        "select steps use label only, never object_ids. "
        "Set radius to null unless the question states a distance in metres. "
        "Set tolerance to null unless the question states one. "
        f"Use only these labels: {vocabulary}. Never invent IDs, coordinates, distances, or relations. "
        f"Question: {question}"
    )


def _extract_json(text: str) -> object:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("LLM response did not contain a JSON object.")
    return json.loads(text[start : end + 1])


def _message_text(message: object) -> str | None:
    """Text of a chat message. Accepts a plain string or a list of content blocks such as
    [{"type": "text", "text": "..."}]; returns None for null, missing or non-text content."""
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [block["text"] for block in content if isinstance(block, dict) and isinstance(block.get("text"), str)]
        return "".join(parts) if parts else None
    return None


def _is_positive_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _clamp_limit(data: dict, maximum: int) -> None:
    """Small models send limit 0 or -1 for "no limit"; bring it into the accepted 1..maximum range."""
    value = data.get("limit")
    if isinstance(value, bool) or not isinstance(value, int):
        return
    if value < 1:
        data["limit"] = maximum
    elif value > maximum:
        data["limit"] = maximum


def _normalise_plan_payload(data: object) -> object:
    """Replace null values for fields that have non-null model defaults.

    Pydantic applies a default when a field is omitted but rejects an explicit null, and LLMs often send null
    for optional-looking fields."""
    if not isinstance(data, dict):
        return data
    # Small models often add a redundant `steps` to non-composed plans; the model rejects that combination.
    if data.get("intent") != "composed":
        data["steps"] = None
    plan_defaults = {"direction_frame": "world", "distance_metric": "bbox_surface", "limit": 10}
    step_defaults = {"direction_frame": "world", "distance_metric": "bbox_surface", "limit": 100}
    for field, default in plan_defaults.items():
        if data.get(field) is None:
            data[field] = default
    _clamp_limit(data, 100)
    if not _is_positive_number(data.get("radius")):
        data["radius"] = None  # 0 / negative / non-numeric radius means "not stated"
    steps = data.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if isinstance(step, dict):
                for field, default in step_defaults.items():
                    if step.get(field) is None:
                        step[field] = default
                _clamp_limit(step, 100)
                if step.get("radius") is not None and not (
                    _is_positive_number(step["radius"]) and step["radius"] <= 20
                ):
                    step["radius"] = None
    if data.get("intent") != "seating" or data.get("min_sides") not in (1, 2, 3, 4):
        data["min_sides"] = None  # only meaningful for seating; an out-of-range value is dropped, not fatal
    comparison = data.get("comparison")
    if isinstance(comparison, dict) and comparison.get("distance_metric") is None:
        comparison["distance_metric"] = "bbox_surface"
    return data


def parse_with_llm(
    question: str,
    labels: list[str],
    history: list[dict[str, str]] | None = None,
) -> QueryPlan | None:
    """Ask the LLM for a QueryPlan. Returns None unless the plan passes Pydantic and, for composed plans,
    `planner.validate_steps` (labels must be in the catalog vocabulary; object ids are never accepted from the LLM).
    Up to the last `_HISTORY_LIMIT` well-formed history entries are sent as prior messages so follow-up
    questions can be resolved; with no history the request is unchanged."""
    api_key = LLM_API_KEY
    if not api_key:
        logger.warning("plan call skipped: LLM_API_KEY is not set")
        return None
    endpoint = f"{LLM_BASE_URL}/chat/completions"

    request_body: dict = {
        "model": LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": "You are a spatial query planner. Return only valid JSON.",
            },
            *_clean_history(history),
            {"role": "user", "content": _prompt(question, labels)},
        ],
        "temperature": 0,
    }

    if "openrouter.ai" in LLM_BASE_URL:
        request_body["response_format"] = {"type": "json_object"}
        request_body["plugins"] = [{"id": "response-healing"}]
    else:
        request_body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "query_plan",
                "strict": False,
                "schema": _QUERY_PLAN_SCHEMA,
            },
        }

    payload = json.dumps(request_body).encode()
    logger.info("plan request: question=%.80r", question)
    for attempt in range(2):
        started = time.monotonic()
        try:
            response = request.urlopen(
                request.Request(
                    endpoint,
                    data=payload,
                    headers=_build_headers(api_key),
                ),
                timeout=LLM_PLAN_TIMEOUT,
            )
            body = json.loads(response.read().decode())
            if "error" in body:
                raise ValueError(f"OpenRouter error: {body['error']}")
            text = _message_text(body["choices"][0]["message"])
            if not text:
                raise ValueError("LLM returned empty message content")
            raw_plan = _normalise_plan_payload(_extract_json(text))
            plan = QueryPlan.model_validate(raw_plan)
            if plan.steps:
                validate_steps(plan.steps, {}, labels)
            _log_call("plan", attempt, started, f"HTTP {getattr(response, 'status', 200)} ok, intent={plan.intent}")
            return plan
        except PlannerError as exc:
            _log_call("plan", attempt, started, f"rejected, invalid composed plan: {exc}", logging.WARNING)
            return None  # a structurally invalid composed plan is not retried; the regex fallback takes over
        except ValidationError as exc:
            # The response arrived but is not a valid plan; retrying the same request will not fix it.
            # (pydantic's ValidationError subclasses ValueError, so this handler must come first.)
            _log_call("plan", attempt, started, f"rejected, invalid QueryPlan: {exc}", logging.WARNING)
            logger.warning("plan rejected; falling back to regex parser")
            return None
        except (error.URLError, TimeoutError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            _log_call("plan", attempt, started, f"failed, {_failure_outcome(exc)}", logging.WARNING)
            if _is_timeout(exc):
                # A second identical request would just wait out the same timeout again. The rule-based parser
                # answers instead, so the user is not kept waiting twice as long.
                logger.warning("plan timed out after %gs; falling back to the regex parser", LLM_PLAN_TIMEOUT)
                return None
            if attempt == 1:
                logger.warning("plan gave up after 2 attempts; falling back to the regex parser")
                return None
    return None


_HISTORY_LIMIT = 10
_ANSWER_TIMEOUT_SECONDS = LLM_ANSWER_TIMEOUT
_ANSWER_SYSTEM_PROMPT = (
    "You are a spatial assistant. Given a JSON query result, write a concise, grounded answer in 1-3 sentences. "
    "Say what was done (the operation and the reference objects it used), how many objects matched, and name the "
    "most relevant results. Use only the object IDs, labels, counts and distances present in the JSON. Do not "
    "invent objects, numbers or relations. When the JSON lists fallbacks or ambiguities, or a status other than "
    "success, say so. Never contradict template_answer."
)


def grounding_summary(response: dict) -> dict:
    """Compact facts for the answer prompt: what ran, on which references, how many matched, and any caveats."""
    plan = response.get("plan") or {}
    evidence = response.get("evidence") or {}
    results = response.get("results") or []
    ambiguities = evidence.get("ambiguities")
    reference_ids = evidence.get("reference_ids") or sorted(
        {r.get("reference_id") for r in results if isinstance(r, dict) and r.get("reference_id")}
    )
    summary = {
        "status": response.get("status"),
        "operation": plan.get("intent"),
        "target_label": plan.get("target_label"),
        "reference_label": plan.get("reference_label"),
        "reference_ids": reference_ids,
        "matched_count": len(results),
        "top_results": [
            {
                "object_id": r.get("object_id"),
                "label": r.get("label"),
                "distance_m": None if r.get("distance") is None else round(r["distance"], 2),
            }
            for r in results[:15]
            if isinstance(r, dict)
        ],
        "fallbacks": evidence.get("fallbacks") or [],
        "ambiguities": list(ambiguities)[:5] if isinstance(ambiguities, (dict, list)) else [],
        "steps": evidence.get("steps") or [],
        "template_answer": response.get("answer"),
    }
    for key in ("total_matches", "min_sides", "count", "stopped_at"):
        if key in evidence:
            summary[key] = evidence[key]
    # What the viewer highlights, so "the table and its 8 chairs: 9 objects" is a number the answer may use.
    groups = [g for g in (response.get("highlight_groups") or []) if isinstance(g, dict)]
    sizes = [len(g.get("object_ids") or []) for g in groups]
    summary["highlight_groups"] = [{"role": g.get("label"), "count": n} for g, n in zip(groups, sizes)]
    summary["highlighted_total"] = sum(sizes)
    return summary


def _clean_history(history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    """Keep the last `_HISTORY_LIMIT` well-formed user/assistant entries; malformed entries are skipped."""
    if not isinstance(history, list):
        return []
    cleaned = [
        {"role": entry["role"], "content": entry["content"]}
        for entry in history
        if isinstance(entry, dict)
        and entry.get("role") in ("user", "assistant")
        and isinstance(entry.get("content"), str)
    ]
    return cleaned[-_HISTORY_LIMIT:]


def answer_with_llm(
    question: str,
    query_response_dict: dict,
    context: dict | None = None,
    history: list[dict[str, str]] | None = None,
) -> str | None:
    """Ask the LLM for a grounded prose answer to `question` from the structured result.
    Returns None when no API key is set, on repeated network failure, or on an empty/malformed response,
    so the caller keeps the template answer."""
    api_key = LLM_API_KEY
    if not api_key:
        logger.warning("answer call skipped: LLM_API_KEY is not set")
        return None
    try:
        user_content = (
            f"Question: {question}\nFacts: {json.dumps(grounding_summary(query_response_dict), default=str)}"
            f"\nResult: {json.dumps(query_response_dict, default=str)}"
        )
        if context:
            user_content += f"\nContext: {json.dumps(context, default=str)}"
    except (TypeError, ValueError):
        return None
    messages = [
        {"role": "system", "content": _ANSWER_SYSTEM_PROMPT},
        *_clean_history(history),
        {"role": "user", "content": user_content},
    ]
    payload = json.dumps({
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": 0.3,
        # Generous on purpose: routed reasoning models spend tokens on reasoning before the 1-3 sentence answer.
        "max_tokens": 800,
    }).encode()
    endpoint = f"{LLM_BASE_URL}/chat/completions"
    logger.info("answer request: question=%.80r", question)
    for attempt in range(2):
        started = time.monotonic()
        try:
            response = request.urlopen(
                request.Request(
                    endpoint,
                    data=payload,
                    headers=_build_headers(api_key),
                ),
                timeout=_ANSWER_TIMEOUT_SECONDS,
            )
            raw = response.read()
        except (error.URLError, TimeoutError, OSError) as exc:
            _log_call("answer", attempt, started, f"failed, {_failure_outcome(exc)}", logging.WARNING)
            if _is_timeout(exc):
                logger.warning("answer timed out after %gs; keeping the template answer", _ANSWER_TIMEOUT_SECONDS)
                return None
            if attempt == 1:
                logger.warning("answer gave up after 2 attempts; keeping the template answer")
                return None
            continue
        try:
            body = json.loads(raw.decode())
            if "error" in body:
                raise ValueError(f"OpenRouter error: {body['error']}")
            choice = body["choices"][0]
            text = _message_text(choice["message"])
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            _log_call("answer", attempt, started, f"malformed response, {_failure_outcome(exc)}", logging.WARNING)
            return None  # a malformed response is not a network failure and is not retried
        if text is None:
            # null or non-text content, typically a reasoning model that spent max_tokens on its reasoning.
            # With a routed model a second attempt may land on a different one, so retry once.
            _log_call(
                "answer", attempt, started,
                f"no text content (finish_reason={choice.get('finish_reason')}, "
                f"reasoning present={isinstance(choice['message'], dict) and bool(choice['message'].get('reasoning'))})",
                logging.WARNING,
            )
            if attempt == 1:
                logger.warning("answer gave up after 2 attempts; keeping the template answer")
                return None
            continue
        text = text.strip()
        _log_call(
            "answer", attempt, started,
            f"HTTP {getattr(response, 'status', 200)} ok, {len(text)} chars" if text else "empty answer",
        )
        return text or None
    return None


parse_with_gemini = parse_with_llm