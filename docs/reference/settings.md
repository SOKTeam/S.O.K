---
title: Settings and environment
description:
  Every key of config.json, the environment variables S.O.K reads, where the API
  keys come from and how they are protected.
---

## The settings file

The settings are saved in `config.json`: `data/config.json` in the repository
when S.O.K runs from source, and the folders given in
[Set up](/getting-started/setup/#run-the-app) for the installed app. The file is
written each time a setting changes (`ConfigManager.set()`), and created with
the default values when it is missing. With `SOK_CONFIG_DIR` set, it is in that
folder, with its key, the rename history and the log (`data_dir()` and
`log_dir()` in `sok.config.config_manager`).

| Key                                                                                                           | Default                                       | In the settings    | Effect                                                                                                                                                           |
| ------------------------------------------------------------------------------------------------------------- | --------------------------------------------- | ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `language`                                                                                                    | `en`                                          | Appearance         | Language of the interface and of the folder names (`Season`, `Saison`…)                                                                                          |
| `theme`                                                                                                       | `system`                                      | Appearance         | `light`, `dark`, or `system` to follow the system                                                                                                                |
| `default_video_path`, `default_series_path`, `default_music_path`, `default_books_path`, `default_games_path` | empty                                         | Destinations       | Destination folder filled in on the pages of that type. TV shows use `default_video_path` while `default_series_path` is empty                                   |
| `default_comics_path`                                                                                         | empty                                         | Destinations       | Destination of the comics and manga of the Books page; empty, they go with the books                                                                             |
| `movie_format`                                                                                                | `{title} ({year})`                            | File names         | Name of a movie. Also `{quality}`                                                                                                                                |
| `video_format`                                                                                                | `{title} S{season}E{episode} {episode_title}` | File names         | Name of an episode. Also `{season_num}`, `{episode_num}` (not padded)                                                                                            |
| `music_format`                                                                                                | `{artist} - {album}/{track} - {title}`        | File names         | Folders and name of a track: one part per folder, the name last. Also `{year}`                                                                                   |
| `book_format`                                                                                                 | `{author} - {title} ({year})`                 | File names         | Name of a book found online; a `/` makes a folder (without one, the book gets its own folder). A new install gets `{author}/{series}/{series_number} - {title}`. "Book layout" (By author, By series) sets one of the two ready-made models |
| `comic_format`                                                                                                | `{series}/{series} - T{volume} - {title}`     | File names         | Folders and name of a comic or a manga. `{volume}` and `{series_number}` are the same number                                                                     |
| `game_format`                                                                                                 | `{title} {tags}`                              | File names         | Name of a one-file game found online. Also `{year}`, `{platform}`; `{tags}` are those of the dump                                                                |
| `input_patterns`                                                                                              | `{}`                                          | Input Formats      | Patterns of the file names, per kind: `episode`, `movie`, `music`, `book`, `game` ([Reading the file names](/architecture/organizing/#2-reading-the-file-names)) |
| `create_folders`                                                                                              | `true`                                        | Behavior           | Creates the missing folders; when off, a file whose folder is missing is an error                                                                                |
| `backup_before_rename`                                                                                        | `true`                                        | Behavior           | Keeps a replaced file as `<name>.backup`                                                                                                                         |
| `skip_duplicates`                                                                                             | `true`                                        | Behavior           | Leaves a file in place when its new name already exists; no switch in the desktop app nor the web interface, which compare a movie or episode first                                   |
| `file_mode`                                                                                                   | `move`                                        | Behavior           | `move`, `link` (hard link, the source stays) or `copy` ([File modes](/architecture/organizing/#file-modes))                                                      |
| `subtitles_follow_video`                                                                                      | `true`                                        | Behavior           | Moves the subtitles of a video (beside it and in `Subs/`) with it, adding their language ([Subtitles](/architecture/organizing/#subtitles))                      |
| `log_operations`                                                                                              | `true`                                        | Behavior           | Writes each move to the log                                                                                                                                      |
| `download_posters`                                                                                            | `false`                                       | Behavior           | Saves the poster or cover of each item after a rename ([Posters and covers](/architecture/organizing/#posters-and-covers))                                       |
| `library_trash_days`                                                                                          | `30`                                          | Library            | Days a file stays in the S.O.K trash after a fix of the library: `7`, `30` or `90` ([The trash](/architecture/library-check/#fixing))                            |
| `use_mkvtoolnix`                                                                                              | `true`                                        | Tools              | Uses MKVToolNix when it is found, to read the resolution and codec of a video ([A better version](/architecture/library-check/#a-better-version))                |
| `mkvtoolnix_path`                                                                                             | `""`                                          | Tools              | The `mkvmerge` the user chose when it was not found; empty: S.O.K looks for it                                                                                   |
| `music_better_version`                                                                                        | `false`                                       | Music              | A track in a lossless format (FLAC) replaces the same track in a lossy one (MP3); off, both stay ([A better version](/architecture/library-check/#a-better-version)) |
| `find_suspect_flac`                                                                                           | `true`                                        | Music              | The library check and the analysis of new music read the sound of each FLAC, WAV and AIFF with trueflac and flag the albums made from a lossy file; a suspect FLAC never replaces another copy on its own ([The fake FLAC check](/architecture/library-check/#the-fake-flac-check)) |
| `music_write_tags`                                                                                            | `false`                                       | Music              | Write the artist, album, title, numbers, year, genre, cover and MusicBrainz ids of the album found into the tracks sorted, never with hard links ([Tags of the tracks](/architecture/organizing/#tags-of-the-tracks)) |
| `music_replace_tags`                                                                                          | `false`                                       | Music              | With `music_write_tags`, also change the fields a track has; off, only the empty ones are filled |
| `book_write_series`                                                                                           | `false`                                       | Books              | Write the series, number, title, author and year into the ComicInfo.xml of a CBZ, the series and number into an EPUB, never with hard links ([Books and comics](/architecture/organizing/#names-and-safety-settings)) |
| `book_replace_series`                                                                                         | `false`                                       | Books              | With `book_write_series`, also change the fields a sheet has; off, only the empty ones are filled                                                                                                                     |
| `library_check_at_launch`                                                                                     | `false`                                       | Library            | Checks the library at startup when the last check is over a week old ([In the desktop app](/architecture/library-check/#in-the-desktop-app))                     |
| `preferred_api_video`, `preferred_api_music`, `preferred_api_books`, `preferred_api_games`                    | `tmdb`, `deezer`, `google_books`, `igdb`      | Sources            | Service searched for that type, when its key is available ([Choosing the API](/architecture/overview/#choosing-the-api))                                         |
| `check_updates`                                                                                               | `true`                                        | About              | Looks for a new release at startup ([Updates](/architecture/updates/))                                                                                           |
| `use_discord_rpc`                                                                                             | `false`                                       | About              | Shows the activity of S.O.K in Discord                                                                                                                           |
| `api_key_*`, `spotify_*`, `igdb_*`, `google_books_api_key`, `comicvine_api_key`, `client_id_discord`          | empty                                         | Sources            | The user's own keys (see below)                                                                                                                                  |

In the formats, a value that a file does not have is left out with the text
around it: without a year, `{title} ({year})` gives `Title`. Folder and file
names then lose the characters that Windows does not accept:
`< > : " / \ | ? *`.

In Settings › File names, a model is saved when its field loses the focus or
its line is closed, and only if it can be used: closed braces and only the
variables of its type (the renaming of movies and TV shows stops on an unknown
one). Under Books, "Book layout" (By author, By series) saves one of the two
ready-made book models (`BOOK_FORMAT`, `SERIES_BOOK_FORMAT`); the word chosen
follows the model typed (by series when it has a `/`). Comics have their own
line. The live preview next to it fills the model of an example file with
`fill_format()` and `format_name()`, as the renaming does
(`sok.ui.components.settings.preview`): a book by author shows its own
folder, a model with a `/` its folders. In Settings › Destinations, "Comics"
shows "Same as books" while it is empty.

In Settings › Sources, each type of media starts with a "Searched first" line
whose words are its services: a click sets `preferred_api_*`
(`ApiSection._prefer`). Then each service is a line with its state: free,
built-in key, the user's key, connected, or to set up, in the caution color
when it is the one searched first and lacks its key.

Read a setting with `get_config_manager().get(key, default)`, and change it with
`set(key, value)`, which saves the file.

## Where an API key comes from

For each service, `get()` returns the first key it finds:

1. **The user's key**, typed in Settings › Sources and saved in `config.json`.
2. **The key of the build**, in the `Constants` class (`sok/core/constants.py`)
   of a compiled app. See [Building](/guides/building/#before-building).
3. **The environment**: the variables of `.env` at the repository root, or of
   the shell.

With `SOK_ENV_KEYS_WIN` set to `1`, `true`, `yes` or `on` (the S.O.K Server
image sets it), a key of the environment comes first: the key given to the
container is the one used. The user's key stays saved, and the build keys never
come before it. `env_locked(key)` says whether a key is taken from the
environment that way, for the settings to show it locked.

The Sources section only shows the user's keys (`get_user_value()`), never
those of the build or of `.env`. A key typed in its field is saved on Enter or
when the field loses the focus (`ApiSection._save_key`), without the spaces
around it; an emptied field removes the key. The media manager is then built
again, so the next search uses the new key.

### Protection

- **In `config.json`**, the user's keys are encrypted with
  [Fernet](https://cryptography.io/en/latest/fernet/) and saved as `ENC:…`. The
  encryption key is `.local.key`, next to `config.json`, created at the
  first start (hidden on Windows). A `config.json` copied to another computer
  without its `.local.key` loses its keys: S.O.K logs the failure and leaves
  them empty.
- **In a build**, the keys of `.env` are encrypted into `Constants` by
  `scripts/build_sok.py`, and decrypted when they are read (`Constants.get()`).
  This keeps them out of a plain reading of the executable; it does not make
  them secret from someone who takes the app apart.

### Debugger check

At startup, `sok.core.security.check_security()` quits S.O.K, on Windows only,
when a native debugger is attached (Visual Studio, WinDbg, x64dbg…). This also
applies when S.O.K runs from source. Python debuggers, such as the ones of VS
Code and PyCharm, are not native debuggers and are not detected.

## Environment variables

| Variable                                                       | Effect                                                                                                                        |
| -------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `API_KEY_TMDB_V4`, `API_KEY_TVDB`, `API_KEY_OMDB`              | Keys of the video services (TMDB: the v4 read token)                                                                          |
| `API_KEY_LASTFM`, `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | Keys of the music services                                                                                                    |
| `GOOGLE_BOOKS_API_KEY`                                         | Key of Google Books                                                                                                           |
| `COMICVINE_API_KEY`                                            | Key of Comic Vine (comics; AniList, for the manga, needs none)                                                                |
| `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET`, `API_KEY_RAWG`         | Keys of the game services                                                                                                     |
| `API_KEY_FANART`                                               | Key of Fanart.tv                                                                                                              |
| `CLIENT_ID_DISCORD`                                            | Application of the Discord activity                                                                                           |
| `SOK_LOG_LEVEL`                                                | Level of the log: `DEBUG`, `INFO` (default), `WARNING`…                                                                       |
| `SOK_ENV_KEYS_WIN`                                             | `1`: the keys of the environment win over those of the settings ([Where an API key comes from](#where-an-api-key-comes-from)) |
| `SOK_CONFIG_DIR`                                               | Folder of `config.json`, `.local.key`, `history.json` and `logs/` (`/config` in the Docker image)                             |

`.env.example` lists the keys with the page where each one is created. Deezer,
MusicBrainz and Open Library need none.

The installed app also uses variables set by the system: `APPIMAGE` and `APPDIR`
(Linux, set by the AppImage), `XDG_DATA_HOME` and `XDG_STATE_HOME` (Linux
folders).
