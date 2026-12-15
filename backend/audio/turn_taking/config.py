from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from .models import (
    FEATURE_ADJECTIVE_END,
    FEATURE_AUXILIARY_END,
    FEATURE_BACKCHANNEL,
    FEATURE_CONTINUATION,
    FEATURE_FILLER,
    FEATURE_FINAL_PARTICLE,
    FEATURE_NOUN_END,
    FEATURE_POLITE_END,
    FEATURE_QUESTION,
    FEATURE_VERB_END,
)


@dataclass
class DetectorConfig:
    threshold: float = 0.60
    exclude_fillers: bool = True
    exclude_backchannels: bool = True


class FeatureWeights(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    noun_end: float = Field(default=0.60, ge=-1, le=1)
    verb_end: float = Field(default=0.70, ge=-1, le=1)
    adjective_end: float = Field(default=0.70, ge=-1, le=1)
    auxiliary_end: float = Field(default=0.70, ge=-1, le=1)
    polite_end: float = Field(default=0.80, ge=-1, le=1)
    final_particle: float = Field(default=0.20, ge=-1, le=1)
    question: float = Field(default=0.30, ge=-1, le=1)
    continuation: float = Field(default=-0.40, ge=-1, le=1)
    backchannel: float = Field(default=-0.50, ge=-1, le=1)
    filler: float = Field(default=-0.60, ge=-1, le=1)

    def weight_for(self, feature: str) -> float:
        mapping = {
            FEATURE_NOUN_END: self.noun_end,
            FEATURE_VERB_END: self.verb_end,
            FEATURE_ADJECTIVE_END: self.adjective_end,
            FEATURE_AUXILIARY_END: self.auxiliary_end,
            FEATURE_POLITE_END: self.polite_end,
            FEATURE_FINAL_PARTICLE: self.final_particle,
            FEATURE_QUESTION: self.question,
            FEATURE_CONTINUATION: self.continuation,
            FEATURE_BACKCHANNEL: self.backchannel,
            FEATURE_FILLER: self.filler,
        }
        return float(mapping.get(feature, 0.0))


@dataclass
class FilterScores:
    """ハルシネーションとして発現しやすいワードのスコアリスト"""

    threshold: float = 1.0
    scores: dict[str, float] = field(
        default_factory=lambda: {
            "視聴": 0.5,
            "ご視聴": 0.7,
            "ご清聴": 0.7,
            "チャンネル登録": 0.8,
            "高評価": 0.6,
            "おやすみなさい": 0.65,
            "ありがとうございました": 0.5,
            "ありがとうございます": 0.5,
            "お疲れ様でした": 0.4,
            "お疲れ様です。": 0.4,
            "お疲れ様です": 0.4,
            "お疲れ様。": 0.3,
            "お疲れ様": 0.2,
        }
    )

    def normalize(self, text: str) -> str:
        """句点や空白などの表記ゆれを揃える"""
        return re.sub(r"[\s\u3000、。・！!？?…ー～〜]+", "", text).strip()

    def score_text(self, text: str | None) -> float:
        """含まれるワードのスコアを合計する"""
        if not text:
            return 0.0

        normalized = self.normalize(text)
        total = 0.0
        for word, weight in self.scores.items():
            if not word:
                continue
            target = self.normalize(word)
            if target and target in normalized:
                total += weight
        return total

    def is_hallucination(self, text: str | None) -> bool:
        """合計スコアが閾値以上ならハルシネーションと判定する"""
        return self.score_text(text) >= self.threshold


@dataclass
class LinguisticsConfig:
    split_mode: str = "C"

    def __post_init__(self) -> None:
        self.split_mode = self.split_mode.strip().upper()
        if self.split_mode not in ("A", "B", "C"):
            raise ValueError(
                f"Invalid split_mode: {self.split_mode!r}. Expected 'A', 'B', or 'C'."
            )


@dataclass
class TurnConfig:
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    weights: FeatureWeights = field(default_factory=FeatureWeights)
    linguistics: LinguisticsConfig = field(default_factory=LinguisticsConfig)
