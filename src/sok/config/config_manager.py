# ===----------------------------------------------------------------------=== #
#
# This source file is part of the S.O.K open source project
#
# Copyright (c) 2026 Opale
# Licensed under the MIT License
#
# See LICENSE for license information
#
# ===----------------------------------------------------------------------=== #
"""
Configuration Manager for S.O.K
"""

import json
import shutil
import sys
import os
import threading
import logging
from cryptography.fernet import Fernet, InvalidToken
from pathlib import Path
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict, field as dataclass_field
from sok.core.constants import (
    Constants,
    SERVICE_TMDB,
    SERVICE_DEEZER,
    SERVICE_GOOGLE_BOOKS,
    SERVICE_IGDB,
)
from dotenv import load_dotenv
import ctypes

logger = logging.getLogger(__name__)

IS_COMPILED = "__compiled__" in globals()


def xdg_base(variable: str, fallback: str) -> Path:
    """Return an XDG base directory (Linux).

    Args:
        variable: XDG variable, e.g. "XDG_DATA_HOME".
        fallback: Default relative to the home folder, e.g. ".local/share".
            Used when the variable is unset or not an absolute path, as the
            XDG Base Directory specification requires.
    """
    value = os.environ.get(variable, "")
    return Path(value) if os.path.isabs(value) else Path.home() / fallback


def xdg_dir(variable: str, fallback: str) -> Path:
    """Return the S.O.K folder inside an XDG base directory (Linux).

    Args:
        variable: XDG variable, e.g. "XDG_DATA_HOME".
        fallback: Default relative to the home folder, e.g. ".local/share".
    """
    return xdg_base(variable, fallback) / "S.O.K"


def windows_dir(variable: str, fallback: str) -> Path:
    """Return the S.O.K folder inside a Windows user folder.

    Args:
        variable: Environment variable, "APPDATA" or "LOCALAPPDATA".
        fallback: Default relative to the home folder, e.g. "AppData/Roaming".
            Used when the variable is unset or not an absolute path.
    """
    value = os.environ.get(variable, "")
    base = Path(value) if os.path.isabs(value) else Path.home() / fallback
    return base / "S.O.K"


def install_dir() -> Path:
    """Return the folder of the executable (compiled builds).

    Resolved: Windows may give the short form of the folder
    (C:\\PROGRA~1\\SOED4C~1.K), which the history page then showed.
    """
    return Path(sys.executable).resolve().parent


def get_base_path() -> Path:
    """Get the base path for the application.

    Returns:
        The user folder of the application if compiled (Application Support
        on macOS, the XDG data folder on Linux, %APPDATA% on Windows), or
        project root directory if running from source.
    """
    if IS_COMPILED and sys.platform == "darwin":
        # The .app bundle is read-only and replaced by updates.
        return Path.home() / "Library" / "Application Support" / "S.O.K"
    if IS_COMPILED and sys.platform.startswith("linux"):
        # The AppImage is mounted read-only and replaced by updates.
        return xdg_dir("XDG_DATA_HOME", ".local/share")
    if IS_COMPILED and sys.platform == "win32":
        # Program Files is read-only without administrator rights, and its
        # settings would be shared by every account.
        return windows_dir("APPDATA", "AppData/Roaming")
    if IS_COMPILED:
        return install_dir()
    return Path(__file__).resolve().parents[3]


BASE_PATH = get_base_path()


def config_dir_override() -> Optional[Path]:
    """The folder given by SOK_CONFIG_DIR (/config in the Docker image), if set."""
    value = os.environ.get("SOK_CONFIG_DIR", "").strip()
    return Path(value).expanduser().absolute() if value else None


def env_keys_win() -> bool:
    """Whether the keys of the environment win over those of the settings.

    SOK_ENV_KEYS_WIN set to 1, true, yes or on (the Docker image sets it):
    a key given to the container is the one used. Without it, a key typed
    in the settings wins, as in the desktop app.
    """
    value = os.environ.get("SOK_ENV_KEYS_WIN", "").strip().lower()
    return value in ("1", "true", "yes", "on")


def data_dir() -> Path:
    """Return the folder of the settings, their key and the rename history.

    SOK_CONFIG_DIR when it is set, the data folder of the installation
    otherwise.
    """
    return config_dir_override() or BASE_PATH / "data"


def log_dir() -> Path:
    """Return the folder of the log.

    "logs" in SOK_CONFIG_DIR when it is set; otherwise ~/Library/Logs/S.O.K
    for the macOS app (its bundle is read-only), the XDG state folder for
    the Linux AppImage (read-only too), %LOCALAPPDATA%\\S.O.K\\logs for the
    Windows app, and "logs" in the repository.
    """
    override = config_dir_override()
    if override:
        return override / "logs"
    if IS_COMPILED and sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "S.O.K"
    if IS_COMPILED and sys.platform.startswith("linux"):
        return xdg_dir("XDG_STATE_HOME", ".local/state") / "logs"
    if IS_COMPILED and sys.platform == "win32":
        return windows_dir("LOCALAPPDATA", "AppData/Local") / "logs"
    return BASE_PATH / "logs"


def copy_old_windows_data(old: Path, new: Path) -> bool:
    """Copy the data folder of S.O.K 1.6 and before to its new place.

    Up to 1.6, the Windows app kept its settings, their key and the rename
    history in a data folder next to the executable. The folder is copied
    once, while the new one does not exist; the old one is left as it was.
    The copy is made under another name first, so a copy cut short is
    started again at the next launch instead of being taken for the data.

    Args:
        old: Data folder next to the executable.
        new: Data folder of today (data_dir()).

    Returns:
        True if the data was copied.
    """
    if new.exists() or not old.is_dir():
        return False
    partial = new.with_name(new.name + ".copying")
    try:
        shutil.rmtree(partial, ignore_errors=True)
        shutil.copytree(old, partial)
        partial.rename(new)
    except OSError:
        logger.warning("Could not copy the data of %s to %s", old, new, exc_info=True)
        shutil.rmtree(partial, ignore_errors=True)
        return False
    return True


def move_old_windows_data() -> bool:
    """Bring the data of the Windows app of 1.6 and before (see
    copy_old_windows_data) to data_dir(). Does nothing elsewhere, or with
    SOK_CONFIG_DIR set."""
    if not (IS_COMPILED and sys.platform == "win32") or config_dir_override():
        return False
    return copy_old_windows_data(install_dir() / "data", data_dir())


# At import, before anything reads the settings: the translator of the
# interface reads them as soon as it is imported, and would otherwise
# create new, empty settings first. main() logs it once the log is set up.
OLD_WINDOWS_DATA_COPIED = move_old_windows_data()


def resources_dir() -> Path:
    """Return the folder of the bundled resources (assets, translations).

    Returns:
        Contents/Resources/resources in the macOS app bundle, where the
        bundle signature seals them; the resources folder next to the
        executable in other compiled builds; the package folder otherwise.
    """
    if IS_COMPILED and sys.platform == "darwin":
        return Path(sys.executable).parents[1] / "Resources" / "resources"
    if IS_COMPILED:
        return Path(sys.executable).parent / "resources"
    return Path(__file__).resolve().parent.parent / "resources"


try:
    HAS_SECURE_CONSTANTS = True
except ImportError:
    HAS_SECURE_CONSTANTS = False
    SERVICE_TMDB = "tmdb"
    SERVICE_DEEZER = "deezer"
    SERVICE_GOOGLE_BOOKS = "google_books"
    SERVICE_IGDB = "igdb"

    class Constants:  # type: ignore[no-redef]
        """Stub class when constants module is not available."""

        @classmethod
        def get(cls, attr: str) -> None:
            """Get a constant value.

            Args:
                attr: Attribute name.

            Returns:
                Always returns None in stub.
            """
            return None

        @classmethod
        def has(cls, attr: str) -> bool:
            """Check if constant exists.

            Args:
                attr: Attribute name.

            Returns:
                Always returns False in stub.
            """
            return False


if not HAS_SECURE_CONSTANTS:
    try:
        env_path = BASE_PATH / ".env"
        if env_path.exists():
            load_dotenv(env_path)
    except ImportError:
        pass


def get_local_key() -> bytes:
    """Retrieve or generate an encryption key specific to this installation.

    The key is stored in .local.key next to config.json (data_dir()) and is
    hidden on Windows.
    If no key exists, a new one is generated using Fernet.

    Returns:
        The local encryption key as bytes.
    """
    key_file = data_dir() / ".local.key"
    if key_file.exists():
        return key_file.read_bytes()

    new_key = Fernet.generate_key()
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_bytes(new_key)
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetFileAttributesW(str(key_file), 2)
    return new_key


# The book formats. A "/" makes a folder, as in the music format. Without one,
# a book gets its own folder, Author/Author - Title (Year)/. "By series" files
# a book in Author/Series/, and a book without a series in Author/: what
# Komga, Kavita and Jellyfin read alike. New installs get it; an install that
# saved its settings keeps its format.
BOOK_FORMAT = "{author} - {title} ({year})"
SERIES_BOOK_FORMAT = "{author}/{series}/{series_number} - {title}"
# Comics and manga: a folder per series, the volume in every file name.
COMIC_FORMAT = "{series}/{series} - T{volume} - {title}"


@dataclass
class AppConfig:
    """
    Application configuration data class.

    Attributes:
        language: UI language code
        theme: UI theme (dark, light, or system to follow the OS)
        is_prod: Whether the app is running in production (compiled) mode
    """

    language: str = "en"
    theme: str = "system"
    is_prod: bool = HAS_SECURE_CONSTANTS

    api_key_tmdb_v4: str = ""
    api_key_tvdb: str = ""
    api_key_omdb: str = ""

    api_key_lastfm: str = ""
    spotify_client_id: str = ""
    spotify_client_secret: str = ""

    google_books_api_key: str = ""

    igdb_client_id: str = ""
    igdb_client_secret: str = ""
    api_key_rawg: str = ""

    api_key_fanart: str = ""

    # Comic Vine, the comics (AniList, the manga, needs no key).
    comicvine_api_key: str = ""

    client_id_discord: str = ""

    default_video_path: str = ""
    # The TV shows go with the movies while it is empty.
    default_series_path: str = ""
    default_music_path: str = ""
    default_books_path: str = ""
    # The comics and manga go with the books while it is empty.
    default_comics_path: str = ""
    default_games_path: str = ""

    create_folders: bool = True
    download_posters: bool = False
    use_discord_rpc: bool = False
    check_updates: bool = True

    video_format: str = "{title} S{season}E{episode} {episode_title}"
    movie_format: str = "{title} ({year})"
    music_format: str = "{artist} - {album}/{track} - {title}"
    book_format: str = BOOK_FORMAT
    comic_format: str = COMIC_FORMAT
    game_format: str = "{title} {tags}"
    # Input patterns per kind of name (see sok.core.name_patterns).
    input_patterns: Dict[str, List[str]] = dataclass_field(default_factory=dict)

    backup_before_rename: bool = True
    skip_duplicates: bool = True
    subtitles_follow_video: bool = True
    # move, link (hard link) or copy
    file_mode: str = "move"
    log_operations: bool = True
    # The check of the library: days a file stays in the S.O.K trash, and
    # whether the app checks the library at launch when the last check is
    # over a week old.
    library_trash_days: int = 30
    library_check_at_launch: bool = False
    # MKVToolNix (mkvmerge): used when found, to read what a video holds;
    # the path the user chose when it was not found ("" = look for it).
    use_mkvtoolnix: bool = True
    mkvtoolnix_path: str = ""
    # Music: a track in a lossless format (FLAC) replaces the same track in
    # a lossy one (MP3) the library has; off, both stay side by side.
    music_better_version: bool = False
    # Music: read the sound of each FLAC, WAV and AIFF with trueflac
    # (library/flac_check.py), at the analysis and at the library check; a
    # suspect one (likely made from a lossy file) is flagged, never a better
    # version.
    find_suspect_flac: bool = True
    # Music: write the tags of the album found into the tracks sorted (never
    # with hard links): the empty fields, or all of them with
    # music_replace_tags (file_operations/album_tags.py).
    music_write_tags: bool = False
    music_replace_tags: bool = False
    # Books: write the series and the number of a book or a comic into the
    # file sorted, ComicInfo.xml of a CBZ or the package of an EPUB (never
    # with hard links): the empty fields, or all of them with
    # book_replace_series (file_operations/book_sheets.py).
    book_write_series: bool = False
    book_replace_series: bool = False

    preferred_api_video: str = SERVICE_TMDB
    preferred_api_music: str = SERVICE_DEEZER
    preferred_api_books: str = SERVICE_GOOGLE_BOOKS
    preferred_api_games: str = SERVICE_IGDB

    def to_dict(self) -> Dict[str, Any]:
        """Convert config to dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        """Create config from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__annotations__})


class ConfigManager:
    """Configuration manager for S.O.K application.

    Handles loading, saving, and accessing application configuration.
    Supports encrypted storage for sensitive fields (API keys) and
    runtime overrides from environment variables or constants.

    Attributes:
        config_path: Path to the configuration JSON file.
        config: Current AppConfig instance.
        fernet: Fernet instance for encryption/decryption.
        SENSITIVE_FIELDS: List of field names that are encrypted.

    Example:
        >>> config = get_config_manager()
        >>> theme = config.get('theme', 'dark')
        >>> config.set('language', 'en')
    """

    SENSITIVE_FIELDS = [
        "api_key_tmdb_v4",
        "api_key_tvdb",
        "api_key_omdb",
        "api_key_lastfm",
        "api_key_rawg",
        "spotify_client_id",
        "spotify_client_secret",
        "igdb_client_id",
        "igdb_client_secret",
        "google_books_api_key",
        "api_key_fanart",
        "comicvine_api_key",
    ]

    def __init__(self, config_path: Optional[Path] = None):
        """
        Initialize configuration manager.

        Args:
            config_path: Path to configuration file
        """
        if config_path is None:
            config_path = data_dir() / "config.json"

        self.config_path = Path(config_path)
        self.config = AppConfig()
        self._runtime_values: Dict[str, Any] = {}
        # The keys given by environment variables (not the build constants).
        self._env_values: Dict[str, Any] = {}
        self.fernet = Fernet(get_local_key())
        self.load()

    def load(self) -> None:
        """Load configuration from file, constants, or environment variables.

        Priority for values:
        1. User configuration file (config.json)
        2. Compile-time constants (in production builds)
        3. Environment variables (.env file)

        With SOK_ENV_KEYS_WIN set, the environment variables come first.

        Sensitive fields are automatically decrypted if prefixed with 'ENC:'.
        """
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                    for field in self.SENSITIVE_FIELDS:
                        val = data.get(field, "")
                        if val.startswith("ENC:"):
                            try:
                                raw_val = val.replace("ENC:", "")
                                data[field] = self.fernet.decrypt(
                                    raw_val.encode()
                                ).decode()
                            except (InvalidToken, ValueError) as exc:
                                logger.exception(
                                    "Decryption failed for %s", field, exc_info=exc
                                )
                                data[field] = ""

                    self.config = AppConfig.from_dict(data)
            except (OSError, json.JSONDecodeError) as exc:
                logger.exception("Configuration loading failed", exc_info=exc)
                self.config = AppConfig()
        else:
            # A new install files its books by series.
            self.config.book_format = SERIES_BOOK_FORMAT
            self.save()

        self.config.is_prod = HAS_SECURE_CONSTANTS

        env_mapping = {
            "api_key_tmdb_v4": "API_KEY_TMDB_V4",
            "api_key_tvdb": "API_KEY_TVDB",
            "api_key_lastfm": "API_KEY_LASTFM",
            "api_key_omdb": "API_KEY_OMDB",
            "api_key_rawg": "API_KEY_RAWG",
            "spotify_client_id": "SPOTIFY_CLIENT_ID",
            "spotify_client_secret": "SPOTIFY_CLIENT_SECRET",
            "google_books_api_key": "GOOGLE_BOOKS_API_KEY",
            "comicvine_api_key": "COMICVINE_API_KEY",
            "igdb_client_id": "IGDB_CLIENT_ID",
            "igdb_client_secret": "IGDB_CLIENT_SECRET",
            "client_id_discord": "CLIENT_ID_DISCORD",
        }

        try:
            load_dotenv(BASE_PATH / ".env")
        except ImportError:
            pass

        if HAS_SECURE_CONSTANTS:
            for config_key, const_key in env_mapping.items():
                val = None
                if hasattr(Constants, const_key):
                    val = Constants.get(const_key)

                if not val:
                    val = os.getenv(env_mapping[config_key])

                if val:
                    self._runtime_values[config_key] = val
        else:
            for config_key, env_key in env_mapping.items():
                val = os.getenv(env_key)
                if val:
                    self._runtime_values[config_key] = val

        for config_key, env_key in env_mapping.items():
            val = os.getenv(env_key)
            if val:
                self._env_values[config_key] = val

    def save(self) -> None:
        """Save configuration to file.

        Sensitive fields are automatically encrypted with 'ENC:' prefix
        before being written to the JSON file.
        """
        self.config_path.parent.mkdir(parents=True, exist_ok=True)

        data = self.config.to_dict()

        for field in self.SENSITIVE_FIELDS:
            if data.get(field):
                encrypted = self.fernet.encrypt(data[field].encode()).decode()
                data[field] = f"ENC:{encrypted}"

        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except OSError as exc:
            logger.exception("Configuration saving failed", exc_info=exc)

    def get(self, key: str, default: Any = None) -> Any:
        """
        Get configuration value (Effective value).
        Priority: User Config > Runtime Overrides (Env/Constants), or
        Env > User Config > Constants when SOK_ENV_KEYS_WIN is set.

        Args:
            key: Configuration key
            default: Default value if key doesn't exist

        Returns:
            Configuration value
        """
        if self.env_locked(key):
            return self._env_values[key]

        val = getattr(self.config, key, None)
        if val not in (None, ""):
            return val

        if key in self._runtime_values:
            return self._runtime_values[key]

        return default

    def from_env(self, key: str) -> bool:
        """Whether an environment variable gives this key (not a build key)."""
        return key in self._env_values

    def env_locked(self, key: str) -> bool:
        """Whether a key comes from the environment and wins over the settings.

        The settings of the server show such a key as locked.
        """
        return env_keys_win() and self.from_env(key)

    def get_user_value(self, key: str, default: Any = None) -> Any:
        """
        Get value strictly from user configuration (no overrides).
        Used for UI display to avoid showing Dev keys.

        Args:
            key: Configuration key
            default: Default value

        Returns:
            User saved value
        """
        return getattr(self.config, key, default)

    def set(self, key: str, value: Any) -> None:
        """
        Set configuration value.

        Args:
            key: Configuration key
            value: New value
        """
        if hasattr(self.config, key):
            setattr(self.config, key, value)
            self.save()

    def update(self, **kwargs: Any) -> None:
        """
        Update multiple configuration values.

        Args:
            **kwargs: Key-value pairs to update
        """
        for key, value in kwargs.items():
            if hasattr(self.config, key):
                setattr(self.config, key, value)
        self.save()

    def reset(self) -> None:
        """Reset configuration to default values.

        Creates a new AppConfig with default values and saves it,
        effectively clearing all user customizations.
        """
        self.config = AppConfig()
        self.save()

    def _get_i18n_dir(self) -> Path:
        """Get the translations directory path.

        Returns:
            Path to the i18n directory containing language JSON files.
        """
        return resources_dir() / "i18n"

    def get_language_file(self) -> Path:
        """
        Get path to current language file.

        Returns:
            Path to language JSON file
        """
        return self._get_i18n_dir() / f"{self.config.language}.json"

    def load_language(self, language: Optional[str] = None) -> Dict[str, str]:
        """
        Load translations for a language.

        Args:
            language: Language code; the one of the settings by default.

        Returns:
            Dictionary of translations
        """
        lang_file = (
            self._get_i18n_dir() / f"{language}.json"
            if language
            else self.get_language_file()
        )

        if lang_file.exists():
            try:
                with open(lang_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, json.JSONDecodeError) as exc:
                logger.exception(
                    "Language loading failed for %s", lang_file, exc_info=exc
                )

        return {}

    def get_available_languages(self) -> list[str]:
        """
        Get list of available languages.

        Returns:
            List of language codes
        """
        lang_dir = self._get_i18n_dir()

        if not lang_dir.exists():
            return ["fr", "en"]

        languages = []
        for file in lang_dir.glob("*.json"):
            languages.append(file.stem)

        return sorted(languages)

    def migrate_from_old_config(self, old_config_path: Path) -> None:
        """
        Migrate old configuration (meta.json) to new format.

        Args:
            old_config_path: Path to old meta.json file
        """
        if not old_config_path.exists():
            return

        try:
            with open(old_config_path, "r", encoding="utf-8") as f:
                old_data = json.load(f)

            if "language" in old_data:
                self.config.language = old_data["language"]

            if "affichage" in old_data:
                self.config.theme = old_data["affichage"]

            self.save()

        except (OSError, json.JSONDecodeError) as exc:
            logger.exception("Failed to migrate old configuration", exc_info=exc)


_config_manager: Optional[ConfigManager] = None
_config_lock = threading.Lock()


def get_config_manager() -> ConfigManager:
    """
    Get global configuration manager instance.

    Returns:
        ConfigManager instance
    """
    global _config_manager
    with _config_lock:
        if _config_manager is None:
            _config_manager = ConfigManager()
    return _config_manager


def reset_config_manager() -> None:
    """Reset global configuration manager instance."""
    global _config_manager
    _config_manager = None
