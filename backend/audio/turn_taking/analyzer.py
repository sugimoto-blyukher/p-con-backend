from __future__ import annotations

import time
from typing import Any

from sudachipy import Dictionary, SplitMode

from .models import AnalysisResult, TokenInfo

_SPLIT_MODE_MAP: dict[str, Any] = {
    "A": SplitMode.A,
    "B": SplitMode.B,
    "C": SplitMode.C,
}

_QUESTION_MARKS = frozenset({"?", "？"})
_TERMINAL_PUNCTUATION = frozenset({"。", ".", "！", "!", "？", "?"})


class MorphologicalAnalyzer:
    """SudachiPyを用いた日本語形態素解析器（セッション開始時に1度のみ初期化）"""

    def __init__(self, split_mode: str = "C") -> None:
        mode_key = split_mode.strip().upper()
        if mode_key not in _SPLIT_MODE_MAP:
            raise ValueError(
                f"Invalid split_mode: {split_mode!r}. Expected 'A', 'B', or 'C'."
            )
        self.split_mode_name = mode_key
        self._split_mode = _SPLIT_MODE_MAP[mode_key]
        self._dictionary = Dictionary()
        # Use the tokenizer API when present and retain compatibility with create().
        if hasattr(self._dictionary, "tokenizer"):
            self._tokenizer = self._dictionary.tokenizer()
        else:
            self._tokenizer = self._dictionary.create()

    def analyze(self, text: str | None) -> AnalysisResult:
        t0 = time.perf_counter_ns()
        raw_text = "" if text is None else str(text)
        stripped = raw_text.strip()

        if not stripped:
            elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
            return AnalysisResult(
                raw_text=raw_text,
                tokens=[],
                meaningful_tokens=[],
                last_token=None,
                has_question_mark=False,
                has_terminal_punctuation=False,
                analysis_ms=elapsed_ms,
            )

        morphemes = self._tokenizer.tokenize(stripped, self._split_mode)
        tokens: list[TokenInfo] = []
        for m in morphemes:
            pos = m.part_of_speech()
            # SudachiPy returns a 6-tuple: (pos1, pos2, pos3, pos4, cType, cForm)
            pos_padded = tuple(pos) + ("*",) * max(0, 6 - len(pos))
            tokens.append(
                TokenInfo(
                    surface=m.surface(),
                    dictionary_form=m.dictionary_form(),
                    normalized_form=m.normalized_form(),
                    pos=pos_padded[0],
                    pos_detail1=pos_padded[1],
                    pos_detail2=pos_padded[2],
                    pos_detail3=pos_padded[3],
                    conjugation_type=pos_padded[4],
                    conjugation_form=pos_padded[5],
                )
            )

        meaningful_tokens = [t for t in tokens if not t.is_punctuation_or_space]
        last_token = meaningful_tokens[-1] if meaningful_tokens else None

        # 末尾の補助記号群から疑問符・終端句読点の有無を判定（句読点自体は補助情報扱い）
        trailing_punct_chars: set[str] = set()
        for t in reversed(tokens):
            if t.is_punctuation_or_space:
                trailing_punct_chars.update(t.surface)
                trailing_punct_chars.update(t.dictionary_form)
            else:
                break

        has_question_mark = bool(trailing_punct_chars & _QUESTION_MARKS) or (
            stripped[-1] in _QUESTION_MARKS
        )
        has_terminal_punctuation = bool(
            trailing_punct_chars & _TERMINAL_PUNCTUATION
        ) or (stripped[-1] in _TERMINAL_PUNCTUATION)

        elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
        return AnalysisResult(
            raw_text=raw_text,
            tokens=tokens,
            meaningful_tokens=meaningful_tokens,
            last_token=last_token,
            has_question_mark=has_question_mark,
            has_terminal_punctuation=has_terminal_punctuation,
            analysis_ms=elapsed_ms,
        )
