# ===----------------------------------------------------------------------=== #
#
# This source file is part of the S.O.K open source project
#
# Copyright (c) 2026 S.O.K Team
# Licensed under the MIT License
#
# See LICENSE for license information
#
# ===----------------------------------------------------------------------=== #
"""The Windows app keeps its data in the user folders, not next to the .exe.

Installed for every user, S.O.K sat in Program Files, where it could not
write its settings and history without administrator rights.
"""

from pathlib import Path

import pytest

from sok.config import config_manager


@pytest.fixture
def windows_app(monkeypatch, tmp_path):
    monkeypatch.setattr(config_manager, "IS_COMPILED", True)
    monkeypatch.setattr(config_manager.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.delenv("SOK_CONFIG_DIR", raising=False)
    return tmp_path


def test_the_windows_app_uses_the_user_folders(windows_app):
    assert config_manager.get_base_path() == windows_app / "Roaming" / "S.O.K"
    assert config_manager.log_dir() == windows_app / "Local" / "S.O.K" / "logs"


def test_a_missing_variable_falls_back_on_the_home_folder(windows_app, monkeypatch):
    monkeypatch.delenv("APPDATA")
    expected = Path.home() / "AppData/Roaming" / "S.O.K"
    assert config_manager.windows_dir("APPDATA", "AppData/Roaming") == expected


def _old_data(folder: Path) -> Path:
    old = folder / "Program Files" / "S.O.K" / "data"
    (old / "posters").mkdir(parents=True)
    (old / "config.json").write_text('{"language": "fr"}')
    (old / ".local.key").write_bytes(b"key")
    (old / "history.json").write_text("[]")
    (old / "posters" / "1.jpg").write_bytes(b"jpg")
    return old


def test_the_old_data_is_copied_once_and_kept(tmp_path):
    old = _old_data(tmp_path)
    new = tmp_path / "Roaming" / "S.O.K" / "data"

    assert config_manager.copy_old_windows_data(old, new) is True
    assert (new / "config.json").read_text() == '{"language": "fr"}'
    assert (new / ".local.key").read_bytes() == b"key"
    assert (new / "posters" / "1.jpg").exists()
    assert (old / "config.json").exists()
    assert not new.with_name("data.copying").exists()

    # Changed since: never overwritten by the old data.
    (new / "config.json").write_text('{"language": "en"}')
    assert config_manager.copy_old_windows_data(old, new) is False
    assert (new / "config.json").read_text() == '{"language": "en"}'


def test_nothing_to_copy_without_old_data(tmp_path):
    new = tmp_path / "Roaming" / "S.O.K" / "data"
    assert config_manager.copy_old_windows_data(tmp_path / "none", new) is False
    assert not new.exists()


def test_a_copy_cut_short_is_made_again(tmp_path, monkeypatch):
    old = _old_data(tmp_path)
    new = tmp_path / "Roaming" / "S.O.K" / "data"
    real_copytree = config_manager.shutil.copytree

    def cut_short(src, dst, **kwargs):
        Path(dst).mkdir(parents=True)
        (Path(dst) / "config.json").write_text("{")
        raise OSError("disk full")

    monkeypatch.setattr(config_manager.shutil, "copytree", cut_short)
    assert config_manager.copy_old_windows_data(old, new) is False
    assert not new.exists()
    assert not new.with_name("data.copying").exists()

    monkeypatch.setattr(config_manager.shutil, "copytree", real_copytree)
    assert config_manager.copy_old_windows_data(old, new) is True
    assert (new / "config.json").read_text() == '{"language": "fr"}'


def test_the_copy_waits_for_the_windows_app(tmp_path, monkeypatch):
    monkeypatch.setattr(config_manager, "IS_COMPILED", False)
    assert config_manager.move_old_windows_data() is False


def test_sok_config_dir_is_left_alone(windows_app, monkeypatch):
    monkeypatch.setenv("SOK_CONFIG_DIR", str(windows_app / "config"))
    assert config_manager.move_old_windows_data() is False
