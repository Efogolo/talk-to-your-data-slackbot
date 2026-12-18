"""Keep tests away from the real cache directory."""
import pytest

from slackbot import cache, event_log


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")


@pytest.fixture(autouse=True)
def _isolated_log(tmp_path, monkeypatch):
    monkeypatch.setattr(event_log, "LOG_DIR", tmp_path)
