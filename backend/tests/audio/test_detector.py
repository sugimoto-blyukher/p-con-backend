from __future__ import annotations

import pytest

from audio.turn_taking.config import TurnConfig
from audio.turn_taking.detector import TurnTakingDetector, compute_turn_score
from audio.turn_taking.models import (
    FEATURE_AUXILIARY_END,
    FEATURE_CONTINUATION,
    FEATURE_FINAL_PARTICLE,
    FEATURE_POLITE_END,
    FEATURE_QUESTION,
    Utterance,
)


@pytest.fixture(scope="module")
def detector() -> TurnTakingDetector:
    return TurnTakingDetector(TurnConfig())


def _utt(text: str, utt_id: str = "utt_001", is_valid: bool = True) -> Utterance:
    return Utterance(
        utterance_id=utt_id,
        speaker_id="person1",
        cluster_key="c1",
        start_s=0.0,
        end_s=1.5,
        text=text,
        model_name="faster-whisper-small-int8",
        is_valid=is_valid,
    )


def test_no_double_counting_of_base_ending_features() -> None:
    cfg = TurnConfig()
    # 丁寧表現(0.80)と助動詞終止形(0.70)が同時検出されても最大値 0.80 のみ採用
    score = compute_turn_score([FEATURE_POLITE_END, FEATURE_AUXILIARY_END], cfg)
    assert score == pytest.approx(0.80)


def test_score_clamped_between_zero_and_one() -> None:
    cfg = TurnConfig()
    assert compute_turn_score([FEATURE_CONTINUATION], cfg) == 0.0
    assert (
        compute_turn_score(
            [FEATURE_POLITE_END, FEATURE_FINAL_PARTICLE, "QUESTION"], cfg
        )
        == 1.0
    )


def test_detector_candidates_and_non_candidates(detector: TurnTakingDetector) -> None:
    r_verb = detector.detect(_utt("今日は大学に行く"))
    assert r_verb.score == pytest.approx(0.70)
    assert r_verb.is_turn_candidate is True

    r_multi = detector.detect(_utt("そうなんだね"))
    assert r_multi.score == pytest.approx(0.90)
    assert r_multi.is_turn_candidate is True

    r_noun = detector.detect(_utt("それが今回の目的"))
    assert r_noun.score == pytest.approx(0.60)
    assert r_noun.is_turn_candidate is True

    r_cont = detector.detect(_utt("それを実装して"))
    assert r_cont.score == pytest.approx(0.00)
    assert r_cont.is_turn_candidate is False

    r_kedo = detector.detect(_utt("面白いけど"))
    assert r_kedo.score == pytest.approx(0.30)
    assert r_kedo.is_turn_candidate is False

    r_bc = detector.detect(_utt("うん"))
    assert r_bc.is_turn_candidate is False

    r_filler = detector.detect(_utt("えーと"))
    assert r_filler.is_turn_candidate is False


def test_invalid_asr_result_is_not_candidate(detector: TurnTakingDetector) -> None:
    res = detector.detect(_utt("明日行きます", is_valid=False))
    assert res.utterance.is_valid is False
    assert res.is_turn_candidate is False


@pytest.mark.parametrize(
    "text", ["どなたが担当なの", "どちらにするの", "どっちが先なの"]
)
def test_dictionary_question_below_candidate_threshold(
    detector: TurnTakingDetector, text: str
) -> None:
    result = detector.detect(_utt(text))
    assert FEATURE_QUESTION in result.classification.features
    assert result.score == pytest.approx(0.50)
    assert not result.is_turn_candidate


@pytest.mark.parametrize("text", ["ふうん", "へー", "へえ", "へぇ", "へえー"])
def test_dictionary_backchannel_is_not_a_candidate(
    detector: TurnTakingDetector, text: str
) -> None:
    result = detector.detect(_utt(text))
    assert result.classification.is_backchannel
    assert result.score == 0.0
    assert not result.is_turn_candidate
