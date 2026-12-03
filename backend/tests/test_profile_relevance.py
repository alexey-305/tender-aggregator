from types import SimpleNamespace

from app.services.profile_relevance import build_profile_relevance


def test_profile_relevance_explains_title_and_document_matches():
    tender = SimpleNamespace(
        id="tender-1",
        title="Поставка насосного оборудования",
        subject="Поставка насосов",
        description="",
    )
    result = build_profile_relevance(
        [tender],
        {"include_terms": ["насосы", "частотный преобразователь"]},
        {"tender-1": [{"matched_term": "частотный преобразователь"}]},
    )
    assert result["tender-1"]["score"] == 88
    assert "насосы" in result["tender-1"]["reasons"][0]
    assert "документация" in result["tender-1"]["reasons"][1]


def test_profile_relevance_for_structured_only_profile_is_full_match():
    tender = SimpleNamespace(id="tender-2", title="Тест", subject="Тест", description=None)
    result = build_profile_relevance([tender], {"laws": ["44-ФЗ"]}, {})
    assert result["tender-2"]["score"] == 100
    assert result["tender-2"]["basis"] == "structured_filters"
