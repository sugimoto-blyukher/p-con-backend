from __future__ import annotations

from dataclasses import dataclass

# 言語的特徴の分類ID
FEATURE_NOUN_END = "NOUN_END"
FEATURE_VERB_END = "VERB_END"
FEATURE_ADJECTIVE_END = "ADJECTIVE_END"
FEATURE_AUXILIARY_END = "AUXILIARY_END"
FEATURE_POLITE_END = "POLITE_END"
FEATURE_FINAL_PARTICLE = "FINAL_PARTICLE"
FEATURE_QUESTION = "QUESTION"
FEATURE_CONTINUATION = "CONTINUATION"
FEATURE_BACKCHANNEL = "BACKCHANNEL"
FEATURE_FILLER = "FILLER"
FEATURE_UNKNOWN = "UNKNOWN"

ALL_FEATURES: tuple[str, ...] = (
    FEATURE_NOUN_END,
    FEATURE_VERB_END,
    FEATURE_ADJECTIVE_END,
    FEATURE_AUXILIARY_END,
    FEATURE_POLITE_END,
    FEATURE_FINAL_PARTICLE,
    FEATURE_QUESTION,
    FEATURE_CONTINUATION,
    FEATURE_BACKCHANNEL,
    FEATURE_FILLER,
    FEATURE_UNKNOWN,
)

# 基礎スコア対象（同一発話内で重複加算せず最大値を採用する特徴群）
BASE_ENDING_FEATURES: frozenset[str] = frozenset(
    {
        FEATURE_NOUN_END,
        FEATURE_VERB_END,
        FEATURE_ADJECTIVE_END,
        FEATURE_AUXILIARY_END,
        FEATURE_POLITE_END,
    }
)

# 加減点対象（基礎スコアに対して加算・減算する特徴群）
MODIFIER_FEATURES: frozenset[str] = frozenset(
    {
        FEATURE_FINAL_PARTICLE,
        FEATURE_QUESTION,
        FEATURE_CONTINUATION,
        FEATURE_BACKCHANNEL,
        FEATURE_FILLER,
    }
)


@dataclass
class Utterance:
    utterance_id: str
    speaker_id: str | None
    cluster_key: str | None
    start_s: float
    end_s: float
    text: str
    model_name: str
    is_valid: bool


@dataclass(frozen=True)
class TokenInfo:
    surface: str
    dictionary_form: str
    normalized_form: str
    pos: str
    pos_detail1: str
    pos_detail2: str
    pos_detail3: str
    conjugation_type: str
    conjugation_form: str

    @property
    def is_punctuation_or_space(self) -> bool:
        return self.pos in ("補助記号", "空白")

    @property
    def is_terminal_conjugation(self) -> bool:
        return self.conjugation_form.startswith("終止形")

    @property
    def pos_label(self) -> str:
        if self.pos_detail1 and self.pos_detail1 != "*":
            return f"{self.pos}-{self.pos_detail1}"
        return self.pos


@dataclass
class AnalysisResult:
    raw_text: str
    tokens: list[TokenInfo]
    meaningful_tokens: list[TokenInfo]
    last_token: TokenInfo | None
    has_question_mark: bool
    has_terminal_punctuation: bool
    analysis_ms: float


@dataclass
class ClassificationResult:
    features: list[str]
    is_backchannel: bool
    is_filler: bool
    last_surface: str
    last_pos: str
    last_conjugation: str


@dataclass
class TurnDetectionResult:
    utterance: Utterance
    analysis: AnalysisResult
    classification: ClassificationResult
    score: float
    is_turn_candidate: bool
    detection_latency_ms: float | None = None
