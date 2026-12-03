"""Explainable, deterministic relevance score for saved procurement profiles."""

from __future__ import annotations

from collections.abc import Iterable
import re


_WORD = re.compile(r"[\w-]+", re.UNICODE)


def _matches_words(text: str, term: str) -> bool:
    if term in text:
        return True
    text_words = [word.casefold() for word in _WORD.findall(text)]
    term_words = [word.casefold() for word in _WORD.findall(term)]
    if not term_words:
        return False
    for wanted in term_words:
        if len(wanted) < 4:
            if wanted not in text_words:
                return False
            continue
        stem = wanted[: max(4, len(wanted) - 2)]
        if not any(word.startswith(stem) or stem.startswith(word[:4]) for word in text_words):
            return False
    return True


def _as_terms(filters: dict) -> list[str]:
    raw = filters.get("include_terms") or filters.get("keywords") or []
    if isinstance(raw, str):
        raw = [raw]
    query = filters.get("q") or filters.get("phrase")
    values = ([query] if query else []) + list(raw)
    return list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def build_profile_relevance(tenders: Iterable, filters: dict, document_matches: dict) -> dict[str, dict]:
    """Score only evidence visible in indexed tender fields and extracted documents.

    All hard filters have already been applied by find_template_tenders. This
    score ranks the strength of the textual evidence; it never rescues a tender
    that failed a mandatory filter.
    """
    terms = _as_terms(filters or {})
    output: dict[str, dict] = {}
    for tender in tenders:
        title = " ".join((tender.title or "", tender.subject or "")).casefold()
        description = (tender.description or "").casefold()
        docs = document_matches.get(str(tender.id), [])
        doc_terms = [str(item.get("matched_term") or "").casefold() for item in docs]
        scores: list[int] = []
        reasons: list[str] = []
        for term in terms:
            needle = term.casefold()
            if _matches_words(title, needle):
                scores.append(100)
                reasons.append(f"«{term}» — название/предмет закупки")
            elif _matches_words(description, needle):
                scores.append(85)
                reasons.append(f"«{term}» — описание закупки")
            elif any(needle in value or value in needle for value in doc_terms if value):
                scores.append(75)
                reasons.append(f"«{term}» — приложенная документация")
            else:
                # OpenSearch может найти русскую словоформу, синоним или
                # fuzzy-совпадение, не совпадающее с исходной строкой буквально.
                scores.append(60)
                reasons.append(f"«{term}» — полнотекстовое совпадение (словоформа/синоним)")
        score = round(sum(scores) / len(scores)) if scores else 100
        output[str(tender.id)] = {
            "score": score,
            "reasons": list(dict.fromkeys(reasons)) or ["Все заданные структурированные фильтры выполнены"],
            "basis": "textual_evidence" if terms else "structured_filters",
        }
    return output
