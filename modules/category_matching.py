"""Find category values that probably mean the same thing.

Given the distinct values of a column and how often each occurs, we group
values in three increasingly uncertain ways:

1. **Case / spacing**: "Finance", "FINANCE", " finance "            (confidence 0.95)
2. **Punctuation / separators / accents**: "H.R." vs "HR", "Puné" vs "Pune" (0.90)
3. **Spelling (fuzzy)**: "Hyderbad" vs "Hyderabad" via RapidFuzz     (score-based, <= 0.85)
4. **Abbreviation (prefix)**: "Fin" vs "Finance"                     (0.60, always needs review)

Each group gets a proposed canonical value: the most frequent member.
Abbreviations a prefix cannot catch (HR -> Human Resources, Bombay ->
Mumbai) are left to the AI, which explains its reasoning and
still needs the user's approval.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from config import settings

_NON_ALNUM = re.compile(r"[^0-9a-z]+")
_SPACES = re.compile(r"\s+")
_DIGITS = re.compile(r"\D")

METHOD_CONFIDENCE = {"case_spacing": 0.95, "punctuation": 0.90, "fuzzy": 0.85, "prefix": 0.60}
METHOD_LABEL = {
    "case_spacing": "differ only by capitalisation or spacing",
    "punctuation": "differ only by punctuation, separators or accents",
    "fuzzy": "look like spelling variants",
    "prefix": "one looks like an abbreviation of the other",
}


def case_key(value: str) -> str:
    """'  FINANCE ' -> 'finance'."""
    return _SPACES.sub(" ", value.strip()).casefold()


def loose_key(value: str) -> str:
    """'H.R.' -> 'hr', 'Puné' -> 'pune', 'Sales-Ops' -> 'salesops'."""
    text = unicodedata.normalize("NFKD", value)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return _NON_ALNUM.sub("", text.casefold())


@dataclass
class CategoryGroup:
    """Values believed to be the same category."""

    canonical: str
    members: dict[str, int]  # value -> row count (includes the canonical value)
    method: str  # weakest link used to join the group (see METHOD_CONFIDENCE)
    confidence: float
    support: float = 0.0  # canonical's share of the group's rows
    member_methods: dict[str, str] = field(default_factory=dict)  # variant -> how it matches canonical

    def confidence_of(self, variant: str) -> float:
        return METHOD_CONFIDENCE[self.member_methods.get(variant, self.method)]

    @property
    def mapping(self) -> dict[str, str]:
        """Variant -> canonical, excluding the canonical value itself."""
        return {v: self.canonical for v in self.members if v != self.canonical}

    @property
    def affected_rows(self) -> int:
        return sum(n for v, n in self.members.items() if v != self.canonical)


class _UnionFind:
    def __init__(self, items: list[str]):
        self.parent = {i: i for i in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


_STRENGTH = ["case_spacing", "punctuation", "fuzzy", "prefix"]  # strongest first


def _choose_canonical(members: dict[str, int]) -> str:
    """Pick the value the others should become.

    Among values used at least 60% as often as the most common one, prefer a
    tidy spelling: no stray spaces, not all lower-case, and not ALL CAPS unless
    it is a short code like "HR". Frequency breaks remaining ties.
    """
    top = max(members.values())
    candidates = [v for v, n in members.items() if n >= 0.6 * top]

    def score(v: str) -> tuple:
        tidy = v == v.strip() and "  " not in v
        letters = sum(ch.isalpha() for ch in v)
        good_case = not v.islower() and (not v.isupper() or letters <= 4)
        plain = not any(ch in ".-_/" for ch in v)  # 'HR' over 'H.R.'
        return (tidy, good_case, plain, members[v], -len(v))

    return max(candidates, key=score)


def _direct_method(variant: str, canonical: str, fallback: str) -> str:
    """How a single variant relates to the canonical value (strongest test that passes)."""
    if case_key(variant) == case_key(canonical):
        return "case_spacing"
    a, b = loose_key(variant), loose_key(canonical)
    if a == b:
        return "punctuation"
    if fuzz.ratio(a, b) >= settings.CATEGORY_FUZZY_THRESHOLD:
        return "fuzzy"
    if a and b and (a.startswith(b) or b.startswith(a)):
        return "prefix"
    return fallback  # joined through another member; as weak as the group's weakest link


def find_category_groups(value_counts: dict[str, int]) -> list[CategoryGroup]:
    """Group equivalent values. ``value_counts`` maps each distinct value to its row count."""
    values = [v for v in value_counts if isinstance(v, str) and v.strip()]
    if len(values) < 2:
        return []

    uf = _UnionFind(values)
    link_method: dict[frozenset, str] = {}

    def link(a: str, b: str, method: str) -> None:
        if uf.find(a) == uf.find(b):
            return  # already joined by a stronger rule
        uf.union(a, b)
        link_method[frozenset((a, b))] = method

    # 1 + 2: exact matches on normalised keys.
    for key_fn, method in ((case_key, "case_spacing"), (loose_key, "punctuation")):
        first_by_key: dict[str, str] = {}
        for v in values:
            k = key_fn(v)
            if not k:
                continue
            if k in first_by_key:
                link(first_by_key[k], v, method)
            else:
                first_by_key[k] = v

    # 3 + 4: compare one representative per loose key.
    reps: dict[str, str] = {}
    for v in sorted(values, key=lambda x: -value_counts[x]):
        reps.setdefault(loose_key(v), v)
    keys = [k for k in reps if k]
    if len(keys) > 1:
        scores = process.cdist(keys, keys, scorer=fuzz.ratio, score_cutoff=settings.CATEGORY_FUZZY_THRESHOLD)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                a, b = keys[i], keys[j]
                if _DIGITS.sub("", a) != _DIGITS.sub("", b):
                    continue  # 'Customer 001' vs 'Customer 002' are different things
                if scores[i][j] and min(len(a), len(b)) >= 4:  # very short codes are too risky
                    link(reps[a], reps[b], "fuzzy")
                elif len(a) >= 3 and len(b) >= 3 and (a.startswith(b) or b.startswith(a)) \
                        and abs(len(a) - len(b)) >= 1:
                    link(reps[a], reps[b], "prefix")

    # Collect groups.
    groups: dict[str, list[str]] = {}
    for v in values:
        groups.setdefault(uf.find(v), []).append(v)

    result = []
    for members in groups.values():
        if len(members) < 2:
            continue
        member_set = set(members)
        methods = [m for pair, m in link_method.items() if pair <= member_set]
        weakest = max(methods, key=_STRENGTH.index) if methods else "case_spacing"
        counts = {m: int(value_counts[m]) for m in members}
        canonical = _choose_canonical(counts)
        confidence = METHOD_CONFIDENCE[weakest]
        support = counts[canonical] / sum(counts.values())
        member_methods = {m: _direct_method(m, canonical, weakest) for m in members if m != canonical}
        result.append(CategoryGroup(canonical, dict(sorted(counts.items(), key=lambda x: -x[1])),
                                    weakest, confidence, round(support, 3), member_methods))
    return sorted(result, key=lambda g: -g.affected_rows)
