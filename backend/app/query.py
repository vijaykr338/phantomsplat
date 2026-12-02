from __future__ import annotations

import re
from collections.abc import Iterable

from .labels import canonical_key, known_label_forms
from .models import ComparisonSpec, QueryPlan

_DEFAULT_LABELS = (
    "chair", "table", "sofa", "multi person sofa", "cabinet", "display cabinet",
    "wardrobe", "window", "door", "shelf", "storage rack", "coffee_maker",
)
# Longest label first so "display cabinet" wins over "cabinet" and "high chair" over "chair".
_LABELS_BY_LENGTH: list[str] = known_label_forms(_DEFAULT_LABELS)


def set_vocabulary(labels: Iterable[str]) -> None:
    """Make the fallback parser recognise every label in the loaded catalog (plus the defaults)."""
    global _LABELS_BY_LENGTH
    _LABELS_BY_LENGTH = known_label_forms([*_DEFAULT_LABELS, *labels])
_ARTICLES = ("the ", "a ", "an ", "this ", "that ", "these ", "those ", "my ")
_STOP_WORDS = {"in", "on", "at", "near", "with", "and", "that", "which", "who", "from", "by", "to", "is", "are", "of"}
_PRONOUNS = {"", "it", "this", "that", "one", "them", "object", "objects", "thing", "things", "here"}

# "<comparative> than" -> (attribute, op)
_COMPARATIVES: dict[str, tuple[str, str]] = {
    "larger": ("volume", "greater"),
    "bigger": ("volume", "greater"),
    "smaller": ("volume", "less"),
    "taller": ("height", "greater"),
    "higher": ("height", "greater"),
    "shorter": ("height", "less"),
    "wider": ("width", "greater"),
    "narrower": ("width", "less"),
    "deeper": ("depth", "greater"),
}
_COMPARE_PATTERN = re.compile(r"\b(" + "|".join(_COMPARATIVES) + r")\s+than\b")
_SIDE_WORDS = {"two": 2, "2": 2, "three": 3, "3": 3, "four": 4, "4": 4, "all": 4, "every": 4, "each": 4}
# "on all four sides", "on three sides", "on every side", "on each side"
_SIDES_PATTERN = re.compile(r"\b(?:all\s+)?(two|three|four|2|3|4|all|every|each)\s+(?:four\s+)?sides?\b")
_BETWEEN_PATTERN = re.compile(r"\bbetween\s+(.+?)\s+and\s+(.+)$")
# "the table with the most chairs (around it)", "which table has the most chairs": a superlative over tables.
_MOST_SEATING_PATTERN = re.compile(
    r"\b(?:most|highest|largest|greatest|maximum|max)\s+(?:number\s+of\s+)?(?:chairs?|seats?|seating)\b"
)
# "how many ..." questions that name a surface; only "on this/that/the/a table|shelf" counts as a surface.
_SURFACE_PATTERN = re.compile(r"\bon\s+(?:(?:this|that)\b|(?:the|a)\s+(?:table|shelf)\b)")
# Proximity phrase of a counting question ("how many chairs are near the windows", "... within 2 m of the door").
_NEAR_PHRASE_PATTERN = re.compile(
    r"\bnear\s?by\b\s*|\bclose\s?by\b\s*|\bnear(?:\s+to)?\s+|\bnext\s+to\s+|\bclose\s+to\s+"
    r"|\bwithin\s+(?:\d+(?:\.\d+)?\s*(?:metres?|meters?|m)\s+)?(?:of|from)\s+"
)


# "the table with the most objects on it" / "which table has the most things on it"
_MOST_OBJECTS_PATTERN = re.compile(
    r"\bmost\s+(?:(?:number|amount|count)\s+of\s+)?(?:objects?|things?|items?|stuff)\b(?:\s+(?:placed\s+|resting\s+|sitting\s+)?on\b)?"
)
# What follows "...the most chairs" when the user also wants what rests on that table:
# ", then identify objects on it", "and what is on it", "and show the objects on that table".
_FOLLOW_ON_PATTERN = re.compile(r"\bon\s+(?:it|that|this|that\s+table|the\s+table)\b|\b(?:resting|sitting)\s+on\b")
_FOLLOW_VERB_PATTERN = re.compile(r"\b(?:then|and|also|identify|find|show|list|what|which)\b")


# "...objects on the surface of that table", "what is on it", "anything resting on the same table": a follow-up that
# names its table with a deictic word, so the reference comes from the selection or the previous answer.
_FOLLOW_SURFACE_PATTERN = re.compile(
    r"\b(?:on|resting on|sitting on|placed on|lying on)\s+(?:the\s+)?(?:(?:surface|top)\s+of\s+)?"
    r"(?:that|this|the\s+same|same|it)\b(?:\s+(?P<noun>[a-z]+))?"
)
_FOLLOW_SUBJECT_PATTERN = re.compile(r"\b(?:objects?|things?|items?|stuff|what|anything|which)\b")


def surface_followup_plan(question: str) -> QueryPlan | None:
    """`on_surface` plan for a deictic surface follow-up, else None. Only the unambiguous shape is claimed here;
    "what is on the table" (no deictic word) still goes through the normal planner."""
    normalized = question.strip().lower()
    match = _FOLLOW_SURFACE_PATTERN.search(normalized)
    if match is None or not _FOLLOW_SUBJECT_PATTERN.search(normalized[: match.start()]):
        return None
    noun = match.group("noun")
    reference = _label_in(noun) if noun else None
    return QueryPlan(intent="on_surface", reference_label=reference)


def _tables_and_all_objects() -> list[dict[str, object]]:
    return [
        {"id": "tables", "op": "select", "label": "table"},
        {"id": "everything", "op": "select", "label": "*"},
    ]


def _composed_table_plan(normalized: str) -> QueryPlan | None:
    """Fixed multi-step plans for the two table questions that need a ranking followed by a relation.

    1. "the table with the most objects on it": rank tables by how many objects satisfy `on_surface`.
    2. "the table with the most chairs, then identify objects on it": rank by confirmed seated chairs, then
       relate every object to the winning table with `on_surface`.
    Both reuse the existing planner ops; nothing here evaluates geometry."""
    if not re.search(r"\btables?\b", normalized):
        return None
    # "the table with the most objects on it", and the shorter "tables which have the most amount of objects".
    if _MOST_OBJECTS_PATTERN.search(normalized):
        steps = [
            *_tables_and_all_objects(),
            {"id": "onit", "op": "relate", "input": "everything", "reference": "tables", "predicate": "on_surface"},
            {"id": "top", "op": "aggregate", "input": "onit", "agg": "max_by_count"},
            {"id": "best", "op": "aggregate", "input": "top", "agg": "winners"},
        ]
        return QueryPlan(intent="composed", steps=steps)  # type: ignore[arg-type]
    most = _MOST_SEATING_PATTERN.search(normalized)
    if most:
        tail = normalized[most.end():]
        if _FOLLOW_ON_PATTERN.search(tail) and _FOLLOW_VERB_PATTERN.search(tail):
            steps = [
                {"id": "tables", "op": "select", "label": "table"},
                {"id": "chairs", "op": "select", "label": "chair"},
                {"id": "seated", "op": "relate", "input": "chairs", "reference": "tables", "predicate": "seated_at"},
                {"id": "top", "op": "aggregate", "input": "seated", "agg": "max_by_count"},
                {"id": "best", "op": "aggregate", "input": "top", "agg": "winners"},
                {"id": "everything", "op": "select", "label": "*"},
                {"id": "onit", "op": "relate", "input": "everything", "reference": "best", "predicate": "on_surface"},
            ]
            return QueryPlan(intent="composed", steps=steps)  # type: ignore[arg-type]
    return None


def _label_in(text: str) -> str | None:
    """Return the longest catalog label mentioned in `text`.

    Exact multi-word labels win. When a catalog label has a distinctive head noun, also accept
    that noun as a shorter user description (for example, "painting" -> "decorative painting").
    A head noun shared by multiple catalog labels is deliberately not guessed.
    """
    for label in _LABELS_BY_LENGTH:
        if re.search(rf"\b{re.escape(label)}(?:e?s)?\b", text):
            return label

    heads: dict[str, set[str]] = {}
    for label in _LABELS_BY_LENGTH:
        head = label.split()[-1]
        heads.setdefault(head, set()).add(label)

    for word in re.findall(r"[a-z]+", text):
        # Fold simple plurals using the same canonicalisation as catalog lookup.
        head = canonical_key(word)
        candidates = heads.get(head, set())
        if len(candidates) == 1:
            return next(iter(candidates))
    return None


def _noun(text: str) -> str | None:
    """The object noun at the start of `text` ("the table in the kitchen" -> "table"); None for a bare pronoun."""
    cleaned = re.sub(r"[?!.,;:]+", " ", text).strip()
    for article in _ARTICLES:
        if cleaned.startswith(article):
            cleaned = cleaned[len(article):].strip()
            break
    words: list[str] = []
    for word in cleaned.split():
        if word in _STOP_WORDS:
            break
        words.append(word)
        if len(words) == 3:
            break
    phrase = " ".join(words)
    if phrase in _PRONOUNS:
        return None
    return _label_in(phrase) or phrase


def _target_and_reference(left: str, right: str) -> tuple[str | None, str | None]:
    """Target label from the text before a relation phrase and reference label from the text after it."""
    return _label_in(left), (_noun(right) or None)


def parse_question(question: str) -> QueryPlan:
    normalized = question.strip().lower()
    limit_match = re.search(r"\b(?:three|3|five|5|ten|10)\b", normalized)
    limits = {"three": 3, "3": 3, "five": 5, "5": 5, "ten": 10, "10": 10}
    limit = limits.get(limit_match.group(0), 10) if limit_match else 10
    distance_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:metres?|meters?|m)\b", normalized)
    # None unless the user states a distance; the router applies each intent's own default.
    radius = float(distance_match.group(1)) if distance_match and float(distance_match.group(1)) > 0 else None
    known_hint = _label_in(normalized)
    reference_hint = None
    reference_match = re.search(
        r"(?:to|near|next to|behind|in front of|above|below|left of|right of)\s+(?:the\s+)?([a-z_ ]+)",
        normalized,
    )
    if reference_match:
        reference_text = reference_match.group(1).strip()
        reference_hint = _label_in(reference_text) or reference_text

    # Relations added by the extended spatial engine. They are checked before "how many" so that
    # "how many chairs are around the table" keeps its relation instead of degrading to a plain count.
    between_match = _BETWEEN_PATTERN.search(normalized)
    if between_match:
        target, _ = _target_and_reference(normalized[: between_match.start()], "")
        return QueryPlan(
            intent="between",
            target_label=target,
            reference_label=_noun(between_match.group(1)),
            reference_b_label=_noun(between_match.group(2)),
        )
    compare_match = _COMPARE_PATTERN.search(normalized)
    if compare_match:
        attribute, op = _COMPARATIVES[compare_match.group(1)]
        target, reference = _target_and_reference(normalized[: compare_match.start()], normalized[compare_match.end():])
        return QueryPlan(
            intent="compare",
            target_label=target,
            reference_label=reference,
            comparison=ComparisonSpec(attribute=attribute, op=op),  # type: ignore[arg-type]
        )
    composed = _composed_table_plan(normalized)
    if composed is not None:
        return composed
    # "which tables have chairs on all four sides": tables filtered by how many of their sides have seating.
    sides_match = _SIDES_PATTERN.search(normalized)
    if sides_match and re.search(r"\btables?\b", normalized):
        word = sides_match.group(1)
        return QueryPlan(intent="seating", min_sides=_SIDE_WORDS.get(word, 4))
    # "the table with the most chairs around it" ranks tables by chair_count; it must win over the
    # "around" relation below, which would instead list the chairs around one reference table.
    if re.search(r"\btables?\b", normalized) and _MOST_SEATING_PATTERN.search(normalized):
        return QueryPlan(intent="seating", limit=1)
    for pattern, intent in (
        (r"\binside\b", "inside"),
        (r"\btouch(?:es|ing)?\b|\bin contact with\b", "touching"),
        (r"\bon top of\b", "on_top_of"),
        (r"\baround\b", "around"),
    ):
        relation = re.search(pattern, normalized)
        if relation:
            target, reference = _target_and_reference(normalized[: relation.start()], normalized[relation.end():])
            return QueryPlan(
                intent=intent,  # type: ignore[arg-type]
                target_label=target,
                reference_label=reference,
                radius=radius if intent == "around" else None,
            )
    vertical = re.search(r"\b(above|below)\b", normalized)
    if vertical:
        target, reference = _target_and_reference(normalized[: vertical.start()], normalized[vertical.end():])
        return QueryPlan(
            intent="above_below", target_label=target, reference_label=reference, direction=vertical.group(1)  # type: ignore[arg-type]
        )

    if normalized.startswith(("how many", "count")):
        # Counting questions that carry a relation keep it ("how many objects are on this table" ->
        # on_surface, "how many chairs are near the windows" -> near); everything else is a plain count.
        surface = _SURFACE_PATTERN.search(normalized)
        if surface:
            target, reference = _target_and_reference(normalized[: surface.start()], normalized[surface.start() + 2:])
            return QueryPlan(intent="on_surface", target_label=target, reference_label=reference)
        proximity = _NEAR_PHRASE_PATTERN.search(normalized)
        if proximity:
            target, reference = _target_and_reference(normalized[: proximity.start()], normalized[proximity.end():])
            return QueryPlan(intent="near", target_label=target, reference_label=reference, radius=radius)
        return QueryPlan(intent="count", target_label=known_hint)
    if "closest" in normalized or "nearest" in normalized:
        return QueryPlan(intent="nearest", target_label=known_hint, reference_label=reference_hint, limit=limit)
    if "seating" in normalized or "arrangement" in normalized:
        return QueryPlan(intent="seating", target_label=known_hint)
    surface_match = re.search(r"on\s+(?:this|the\s+(?:table|shelf))", normalized)
    if surface_match:
        # "on this ..." with no selected object resolves to the noun after "this" when one is given. The
        # reference noun is not also the target: "what is on the table" has no target label.
        target, reference = _target_and_reference(normalized[: surface_match.start()], normalized[surface_match.start() + 2:])
        return QueryPlan(intent="on_surface", target_label=target, reference_label=reference)
    proximity = _NEAR_PHRASE_PATTERN.search(normalized)
    if proximity:
        # Preserve a named target type as well as the reference. Without this extraction,
        # "is there a painting near this table?" degrades to an unrestricted scene-wide search.
        target, reference = _target_and_reference(normalized[: proximity.start()], normalized[proximity.end():])
        return QueryPlan(intent="near", target_label=target, reference_label=reference, radius=radius)
    for direction in ("behind", "in front of", "left", "right"):
        if direction in normalized:
            return QueryPlan(
                intent="directional",
                reference_label=reference_hint or known_hint,
                direction="front" if direction == "in front of" else direction,
            )
    return QueryPlan(intent="search", target_label=known_hint)
