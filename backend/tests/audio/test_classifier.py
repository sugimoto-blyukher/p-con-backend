from __future__ import annotations

import pytest

from audio.turn_taking.analyzer import MorphologicalAnalyzer
from audio.turn_taking.classifier import UtteranceClassifier
from audio.turn_taking.models import (
    FEATURE_ADJECTIVE_END,
    FEATURE_AUXILIARY_END,
    FEATURE_BACKCHANNEL,
    FEATURE_CONTINUATION,
    FEATURE_FILLER,
    FEATURE_FINAL_PARTICLE,
    FEATURE_NOUN_END,
    FEATURE_POLITE_END,
    FEATURE_QUESTION,
    FEATURE_UNKNOWN,
    FEATURE_VERB_END,
)


@pytest.fixture(scope="module")
def analyzer() -> MorphologicalAnalyzer:
    return MorphologicalAnalyzer(split_mode="C")


@pytest.fixture(scope="module")
def classifier() -> UtteranceClassifier:
    return UtteranceClassifier()


# Section 19 テスト仕様テーブルの全13ケース
@pytest.mark.parametrize(
    ("text", "expected_feature"),
    [
        ("今回の目的", FEATURE_NOUN_END),
        ("明日行く", FEATURE_VERB_END),
        ("これは面白い", FEATURE_ADJECTIVE_END),
        ("昨日行った", FEATURE_AUXILIARY_END),
        ("明日行きます", FEATURE_POLITE_END),
        ("面白いね", FEATURE_FINAL_PARTICLE),
        ("そうだねー", FEATURE_FINAL_PARTICLE),
        ("どうするの？", FEATURE_QUESTION),
        ("それを実装して", FEATURE_CONTINUATION),
        ("面白いけど", FEATURE_CONTINUATION),
        ("うん", FEATURE_BACKCHANNEL),
        ("えーと", FEATURE_FILLER),
        ("", FEATURE_UNKNOWN),
    ],
)
def test_specification_table_cases(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
    text: str,
    expected_feature: str,
) -> None:
    analysis = analyzer.analyze(text)
    result = classifier.classify(analysis)
    assert expected_feature in result.features, (
        f"text={text!r}: expected {expected_feature} in {result.features}"
    )


def test_multiple_features_detected_together(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
) -> None:
    # Section 8 の例: 「明日行くよ」 -> VERB_END, FINAL_PARTICLE
    res1 = classifier.classify(analyzer.analyze("明日行くよ"))
    assert res1.features == [FEATURE_VERB_END, FEATURE_FINAL_PARTICLE]

    # Section 14 の例: 「そうなんだね」 -> AUXILIARY_END, FINAL_PARTICLE
    res2 = classifier.classify(analyzer.analyze("そうなんだね"))
    assert res2.features == [FEATURE_AUXILIARY_END, FEATURE_FINAL_PARTICLE]

    # 終助詞の直前に体言止め: 「今回の目的ね」 -> NOUN_END, FINAL_PARTICLE
    res3 = classifier.classify(analyzer.analyze("今回の目的ね"))
    assert FEATURE_NOUN_END in res3.features
    assert FEATURE_FINAL_PARTICLE in res3.features

    # 丁寧表現＋疑問＋終助詞: 「本当ですか？」
    res4 = classifier.classify(analyzer.analyze("本当ですか？"))
    assert FEATURE_POLITE_END in res4.features
    assert FEATURE_FINAL_PARTICLE in res4.features
    assert FEATURE_QUESTION in res4.features


@pytest.mark.parametrize(
    "text",
    [
        "昨日行った",
        "行かない",
        "面白かった",
    ],
)
def test_compound_predicates_auxiliary_end(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
    text: str,
) -> None:
    res = classifier.classify(analyzer.analyze(text))
    assert FEATURE_AUXILIARY_END in res.features


@pytest.mark.parametrize(
    "text",
    [
        "そう思います",
        "大丈夫です",
        "行きました",
        "行きません",
        "行きませんでした",
        "会議を始めましょう",
    ],
)
def test_polite_variants(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
    text: str,
) -> None:
    res = classifier.classify(analyzer.analyze(text))
    assert FEATURE_POLITE_END in res.features


@pytest.mark.parametrize(
    "text",
    [
        "面白いね",
        "そうだねー",
        "明日行くよ",
        "そうだよね",
        "そうだなあ",
        "いいかな",
        "本当ですか",
        "行くぞ",
        "行くぜ",
        "そうさ",
    ],
)
def test_final_particle_variants(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
    text: str,
) -> None:
    res = classifier.classify(analyzer.analyze(text))
    assert FEATURE_FINAL_PARTICLE in res.features


@pytest.mark.parametrize(
    "text",
    [
        "面白いけど",
        "面白いけれど",
        "面白いけれども",
        "そうだから",
        "行くので",
        "それを実装して",
        "それで",
        "面白いし",
        "行ったり",
        "それっていう",
    ],
)
def test_continuation_variants(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
    text: str,
) -> None:
    res = classifier.classify(analyzer.analyze(text))
    assert FEATURE_CONTINUATION in res.features


def test_toiu_does_not_trigger_verb_end(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
) -> None:
    res = classifier.classify(analyzer.analyze("それっていう"))
    assert res.features == [FEATURE_CONTINUATION]


@pytest.mark.parametrize(
    "text", ["うん", "はい", "ええ", "そう", "なるほど", "うん、なるほど"]
)
def test_backchannel_lexicon(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
    text: str,
) -> None:
    res = classifier.classify(analyzer.analyze(text))
    assert FEATURE_BACKCHANNEL in res.features
    assert res.is_backchannel is True


@pytest.mark.parametrize(
    "text", ["あー", "えー", "えっと", "えーと", "あのー", "えーと、あのー"]
)
def test_filler_lexicon(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
    text: str,
) -> None:
    res = classifier.classify(analyzer.analyze(text))
    assert FEATURE_FILLER in res.features
    assert res.is_filler is True


def test_leading_filler_or_backchannel_does_not_mask_predicate(
    analyzer: MorphologicalAnalyzer,
    classifier: UtteranceClassifier,
) -> None:
    res1 = classifier.classify(analyzer.analyze("えーと、明日行きます"))
    assert FEATURE_POLITE_END in res1.features
    assert res1.is_filler is False

    res2 = classifier.classify(analyzer.analyze("はい、わかりました"))
    assert FEATURE_POLITE_END in res2.features
    assert res2.is_backchannel is False


@pytest.mark.parametrize(
    "text", ["どなたが担当なの", "何方が担当なの", "どちらにするの", "どっちが先なの"]
)
def test_added_interrogative_words(
    text: str, analyzer: MorphologicalAnalyzer, classifier: UtteranceClassifier
) -> None:
    result = classifier.classify(analyzer.analyze(text))

    assert FEATURE_QUESTION in result.features


@pytest.mark.parametrize("text", ["ふうん", "へー", "へえ", "へぇ", "へえー"])
def test_added_backchannel_spellings(
    text: str, analyzer: MorphologicalAnalyzer, classifier: UtteranceClassifier
) -> None:
    result = classifier.classify(analyzer.analyze(text))

    assert result.is_backchannel


@pytest.mark.parametrize(
    "text", ["みんなで参加できるの", "ふうんと言った", "へえと言った", "布団を干す"]
)
def test_added_vocabulary_does_not_match_outside_its_context(
    text: str, analyzer: MorphologicalAnalyzer, classifier: UtteranceClassifier
) -> None:
    result = classifier.classify(analyzer.analyze(text))

    assert FEATURE_QUESTION not in result.features
    assert not result.is_backchannel


@pytest.mark.parametrize(
    "text", ["どなたでも参加できるの", "どなたが来たのかわからないの"]
)
def test_explanatory_no_is_a_known_question_false_positive(
    text: str, analyzer: MorphologicalAnalyzer, classifier: UtteranceClassifier
) -> None:
    assert FEATURE_QUESTION in classifier.classify(analyzer.analyze(text)).features
