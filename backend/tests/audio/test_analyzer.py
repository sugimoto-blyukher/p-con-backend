from __future__ import annotations

import pytest

from audio.turn_taking.analyzer import MorphologicalAnalyzer


@pytest.fixture(scope="module")
def analyzer() -> MorphologicalAnalyzer:
    return MorphologicalAnalyzer(split_mode="C")


def test_analyze_extracts_full_morpheme_info(analyzer: MorphologicalAnalyzer) -> None:
    res = analyzer.analyze("今日は大学に行きます。")
    assert res.raw_text == "今日は大学に行きます。"
    assert res.analysis_ms >= 0.0
    assert res.has_terminal_punctuation is True
    assert res.has_question_mark is False
    assert len(res.tokens) > 0
    assert res.last_token is not None
    assert res.last_token.surface == "ます"
    assert res.last_token.dictionary_form == "ます"
    assert res.last_token.normalized_form == "ます"
    assert res.last_token.pos == "助動詞"
    assert res.last_token.conjugation_type == "助動詞-マス"
    assert res.last_token.conjugation_form.startswith("終止形")
    assert res.last_token.is_terminal_conjugation is True


def test_terminal_conjugation_uses_conjugation_form_not_dict_comparison(
    analyzer: MorphologicalAnalyzer,
) -> None:
    # 「どうするの」の「する」は表層形と辞書形が同じ「する」だが、活用形は連体形
    res = analyzer.analyze("どうするの")
    verb_tokens = [t for t in res.meaningful_tokens if t.pos == "動詞"]
    assert len(verb_tokens) == 1
    assert verb_tokens[0].surface == verb_tokens[0].dictionary_form == "する"
    assert verb_tokens[0].conjugation_form.startswith("連体形")
    assert verb_tokens[0].is_terminal_conjugation is False

    # 「明日行く」の「行く」は活用形が終止形
    res2 = analyzer.analyze("明日行く")
    assert res2.last_token is not None
    assert res2.last_token.conjugation_form.startswith("終止形")
    assert res2.last_token.is_terminal_conjugation is True


def test_analyze_empty_and_punctuation_only(analyzer: MorphologicalAnalyzer) -> None:
    for text in ("", "   ", "。。。", "、！？"):
        res = analyzer.analyze(text)
        assert res.meaningful_tokens == []
        assert res.last_token is None
        assert res.analysis_ms >= 0.0


def test_analyze_question_mark_detection(analyzer: MorphologicalAnalyzer) -> None:
    res_full = analyzer.analyze("どうするの？")
    assert res_full.has_question_mark is True
    assert res_full.has_terminal_punctuation is True

    res_half = analyzer.analyze("本当?")
    assert res_half.has_question_mark is True

    res_none = analyzer.analyze("明日行く。")
    assert res_none.has_question_mark is False
    assert res_none.has_terminal_punctuation is True


def test_invalid_split_mode_raises() -> None:
    with pytest.raises(ValueError):
        MorphologicalAnalyzer(split_mode="Z")
