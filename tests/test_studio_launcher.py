"""The Studio launcher must read the installed service's real data root."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parents[1] / "packaging" / "studio.py"


def _load():
    spec = importlib.util.spec_from_file_location("mpp_studio_entry", LAUNCHER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_frozen_build_prefers_the_installed_service_root(tmp_path, monkeypatch):
    launcher = _load()
    local = tmp_path / "Local"
    service = local / "MultiPlatformPublisher"
    (service / "config").mkdir(parents=True)
    (service / "config" / "settings.toml").write_text("[database]\n", encoding="utf-8")
    portable = local / "MPP-Studio"
    portable.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("MPP_ROOT", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(portable / "MPP-Studio.exe"))
    assert launcher.app_root() == service


def test_portable_build_falls_back_to_its_own_folder(tmp_path, monkeypatch):
    launcher = _load()
    local = tmp_path / "Local"
    portable = local / "MPP-Studio"
    portable.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.delenv("MPP_ROOT", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(portable / "MPP-Studio.exe"))
    assert launcher.app_root() == portable


def test_explicit_mpp_root_wins(tmp_path, monkeypatch):
    launcher = _load()
    chosen = tmp_path / "custom-root"
    chosen.mkdir()
    monkeypatch.setenv("MPP_ROOT", str(chosen))
    assert launcher.app_root() == chosen.resolve()


def test_source_checkout_uses_the_repository(tmp_path, monkeypatch):
    launcher = _load()
    monkeypatch.delenv("MPP_ROOT", raising=False)
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert launcher.app_root() == LAUNCHER.parents[1]
