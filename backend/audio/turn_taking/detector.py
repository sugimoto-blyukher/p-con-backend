from __future__ import annotations

import logging
import re

from .analyzer import MorphologicalAnalyzer
from .classifier import UtteranceClassifier
from .config import FilterScores, TurnConfig
from .models import (
    BASE_ENDING_FEATURES,
    MODIFIER_FEATURES,
    ClassificationResult,
    TurnDetectionResult,
    Utterance,
)

logger = logging.getLogger(__name__)

_PUNCT_RE = re.compile(r"[\s\u3000、。・！!？?…ー～〜]+")


def _normalize_for_filter(text: str) -> str:
    return _PUNCT_RE.sub("", text).strip()


def _resolve_filter_scores(config: TurnConfig | None) -> FilterScores:
    if config is not None:
        # config.filter_scores があればそれを優先し、なければデフォルト生成
        custom = getattr(config, "filter_scores", None)
        if isinstance(custom, FilterScores):
            return custom
    return FilterScores()


def compute_turn_score(
    features: list[str],
    config: TurnConfig,
) -> float:
    """言語的特徴のリストからターン終了候補スコア（0.0〜1.0）を計算する。

    同一の文法的基礎特徴（体言止め・動詞/形容詞/助動詞終止形・丁寧表現）は
    重複加算せず最大値を基礎スコアとし、終助詞・疑問・継続・相づち・フィラーを
    加減点として反映する。
    """
    print(f"\nfeatures: {features}")
    weights = config.weights
    base_weights = [
        weights.weight_for(feat) for feat in features if feat in BASE_ENDING_FEATURES
    ]
    base_score = max(base_weights) if base_weights else 0.0

    modifier_score = sum(
        weights.weight_for(feat) for feat in features if feat in MODIFIER_FEATURES
    )

    raw_score = base_score + modifier_score
    return max(0.0, min(1.0, round(raw_score, 6)))


def decide_turn_candidate(
    score: float,
    classification: ClassificationResult,
    is_valid: bool,
    config: TurnConfig,
) -> bool:
    """スコアおよび除外ルールからターン終了候補かどうかを判定する。"""
    if not is_valid:
        return False
    if config.detector.exclude_fillers and classification.is_filler:
        return False
    if config.detector.exclude_backchannels and classification.is_backchannel:
        return False
    return score >= config.detector.threshold


class FilterWords:
    @staticmethod
    def get_score(text: str | None, config: TurnConfig | None = None) -> float:
        """ハルシネーションとして発現しやすいワードを一覧からスコア化する"""
        if not text:
            return 0.0

        filter_scores = _resolve_filter_scores(config)
        normalized = _normalize_for_filter(text)
        if not normalized:
            return 0.0

        total = 0.0
        for word, weight in filter_scores.scores.items():
            if not word:
                continue
            target = _normalize_for_filter(word)
            if target and target in normalized:
                total += weight
        return round(total, 6)

    @staticmethod
    def reject(
        text: str | None,
        config: TurnConfig | None = None,
        threshold: float = 1.0,
    ) -> bool:
        """ハルシネーションと判定してブロックするなら True を返す"""
        score = FilterWords.get_score(text, config)
        return score >= threshold


class TurnTakingDetector:
    """発話単位で形態素解析・特徴分類・ターン終了候補判定を行うパイプライン"""

    def __init__(
        self,
        config: TurnConfig,
        analyzer: MorphologicalAnalyzer | None = None,
        classifier: UtteranceClassifier | None = None,
    ) -> None:
        self.config = config
        self.analyzer = analyzer or MorphologicalAnalyzer(
            split_mode=config.linguistics.split_mode
        )
        self.classifier = classifier or UtteranceClassifier()

    def detect(
        self,
        utterance: Utterance,
        detection_latency_ms: float | None = None,
    ) -> TurnDetectionResult:
        hallucination_score = FilterWords.get_score(utterance.text, self.config)
        if FilterWords.reject(utterance.text, self.config):
            print(
                f"\n[HALLUCINATION REJECTED] score={hallucination_score} "
                f"text={utterance.text}"
            )
            logger.info(
                "Hallucination rejected score=%.2f text=%r",
                hallucination_score,
                utterance.text,
            )
            analysis = self.analyzer.analyze("")
            classification = self.classifier.classify(analysis)
            return TurnDetectionResult(
                utterance=utterance,
                analysis=analysis,
                classification=classification,
                score=0.0,
                is_turn_candidate=False,
                detection_latency_ms=detection_latency_ms,
            )

        analysis = self.analyzer.analyze(utterance.text)
        print(f"\nutterance.text: {utterance.text}")
        classification = self.classifier.classify(analysis)
        score = compute_turn_score(classification.features, self.config)
        is_candidate = decide_turn_candidate(
            score=score,
            classification=classification,
            is_valid=utterance.is_valid,
            config=self.config,
        )
        return TurnDetectionResult(
            utterance=utterance,
            analysis=analysis,
            classification=classification,
            score=score,
            is_turn_candidate=is_candidate,
            detection_latency_ms=detection_latency_ms,
        )
