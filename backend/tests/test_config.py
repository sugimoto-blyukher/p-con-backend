import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import DispatcherConfig, load_config
from app.main import create_app


def test_config_override(tmp_path: Path) -> None:
    path = tmp_path / "custom.toml"
    path.write_text(
        '[server]\nhost = "127.0.0.1"\nport = 9001\n'
        '[logging]\nlevel = "DEBUG"\n'
        "[coordination]\nenabled = true\n",
        encoding="utf-8",
    )

    config = create_app(path).state.config
    assert config.server.host == "127.0.0.1"
    assert config.server.port == 9001
    assert config.logging.level == "DEBUG"
    assert config.coordination.enabled is True
    assert config.dispatcher == DispatcherConfig()
    assert not config.fusion.enabled
    assert not config.decision.enabled
    assert not config.control.enabled


def test_dispatcher_config_override(tmp_path: Path) -> None:
    path = tmp_path / "dispatcher.toml"
    path.write_text(
        "[dispatcher]\nsubscriber_queue_size = 5\n"
        "[dispatcher.audio_bridge]\npoll_interval_ms = 2\nmax_batch_size = 3\n",
        encoding="utf-8",
    )
    config = load_config(path).dispatcher
    assert config.subscriber_queue_size == 5
    assert config.audio_bridge.poll_interval_ms == 2
    assert config.audio_bridge.max_batch_size == 3


def test_default_config_is_independent_of_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    config = create_app().state.config
    assert config.server.port == 8000
    assert config.coordination.enabled is False


def test_missing_config(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        create_app(tmp_path / "missing.toml")


@pytest.mark.parametrize(
    ("contents", "error"),
    [
        ("[server", tomllib.TOMLDecodeError),
        ("[server]\nport = 0", ValidationError),
        ("[server]\nport = 65536", ValidationError),
        ('[server]\nport = "8000"', ValidationError),
        ('[logging]\nlevel = "INVALID"', ValidationError),
        ('[coordination]\nenabled = "false"', ValidationError),
        ("[dispatcher]\nsubscriber_queue_size = 0", ValidationError),
        ('[dispatcher]\noverflow_policy = "drop_newest"', ValidationError),
        ("[dispatcher.audio_bridge]\npoll_interval_ms = 0", ValidationError),
        ("[dispatcher.audio_bridge]\nmax_batch_size = true", ValidationError),
        ("[fusion]\nenabled = 1", ValidationError),
        ("[decision]\nturn_score_threshold = 1.01", ValidationError),
        ("[decision]\nturn_score_threshold = nan", ValidationError),
        ("[decision]\ncooldown_ms = -1", ValidationError),
        ('[control]\ntarget_hat_id = ""', ValidationError),
        ('[control]\ntarget_hat_id = "a/b"', ValidationError),
    ],
)
def test_invalid_config(tmp_path: Path, contents: str, error: type[Exception]) -> None:
    path = tmp_path / "invalid.toml"
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(error):
        load_config(path)
