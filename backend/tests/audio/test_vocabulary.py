import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from audio.turn_taking import classifier
from audio.turn_taking.analyzer import MorphologicalAnalyzer
from audio.turn_taking.models import FEATURE_FINAL_PARTICLE
from audio.turn_taking.vocabulary import (
    DEFAULT_VOCABULARY_PATH,
    REQUIRED_CATEGORIES,
    load_vocabulary,
)


def test_load_vocabulary_from_another_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    vocabulary = load_vocabulary()

    assert set(vocabulary) == set(REQUIRED_CATEGORIES)
    assert "どう" in vocabulary["interrogative_words"]


@pytest.mark.parametrize(
    ("content", "error", "reason"),
    [
        ("extra = 1\n[vocabulary]", ValueError, "extra"),
        ("[vocabulary]\ninterrogative_word = []", ValueError, "interrogative_word"),
        ('[vocabulary]\nfinal_particle_surfaces = [" ね"]', ValueError, "whitespace"),
        ('[vocabulary]\nfinal_particle_surfaces = ["ね "]', ValueError, "whitespace"),
        (None, FileNotFoundError, "No such file"),
        ("[vocabulary", tomllib.TOMLDecodeError, "table declaration"),
        ("vocabulary = []", ValueError, "table is required"),
        ("[vocabulary]", ValueError, "final_particle_surfaces is required"),
        ('[vocabulary]\nfinal_particle_surfaces = "ね"', ValueError, "array"),
        ("[vocabulary]\nfinal_particle_surfaces = [1]", ValueError, "array"),
        ('[vocabulary]\nfinal_particle_surfaces = [" "]', ValueError, "nonblank"),
        (
            '[vocabulary]\nfinal_particle_surfaces = ["ね", "ね"]',
            ValueError,
            "duplicate",
        ),
    ],
)
def test_invalid_vocabulary_is_logged(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    content: str | None,
    error: type[Exception],
    reason: str,
) -> None:
    path = tmp_path / DEFAULT_VOCABULARY_PATH.name
    if content is not None:
        path.write_text(content, encoding="utf-8")

    with pytest.raises(error):
        load_vocabulary(path)

    assert str(path) in caplog.text
    assert reason in caplog.text


def test_unreadable_vocabulary_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(OSError):
        load_vocabulary(tmp_path)

    assert str(tmp_path) in caplog.text


def test_import_does_not_load_vocabulary() -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from unittest.mock import patch; "
            "from audio.turn_taking import vocabulary; "
            "guard = patch.object(vocabulary, 'load_vocabulary', "
            "side_effect=AssertionError); "
            "guard.start(); import audio.service",
        ],
        check=True,
    )


def test_default_cache_and_injected_vocabularies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vocabulary = load_vocabulary()
    reads = 0

    def load() -> dict[str, frozenset[str]]:
        nonlocal reads
        reads += 1
        return vocabulary

    monkeypatch.setattr(classifier, "_default_vocabulary", None)
    monkeypatch.setattr(classifier, "load_vocabulary", load)
    analysis = MorphologicalAnalyzer().analyze("ねえ")
    assert "ねえ" in vocabulary["colloquial_final_particle_surfaces"]
    assert "ねえ" in vocabulary["final_particle_surfaces"]
    modified = {**vocabulary, "colloquial_final_particle_surfaces": frozenset()}
    injected = classifier.UtteranceClassifier(vocabulary=modified)
    assert FEATURE_FINAL_PARTICLE not in injected.classify(analysis).features
    assert reads == 0
    for _ in range(2):
        default = classifier.UtteranceClassifier()
        assert FEATURE_FINAL_PARTICLE in default.classify(analysis).features
    assert reads == 1
