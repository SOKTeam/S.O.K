---
title: The check of the library
description:
  How S.O.K looks over the destination folders for duplicates, badly named
  files, episodes in the wrong season and empty folders.
---

The check of the library looks over the destination folders, where S.O.K
puts what it renames, and lists what to look at. It is the core of the
"Check the library" screens of the desktop app and of S.O.K Server.

`sok.library` has no Qt dependency: both use it as it is.

| Module                     | Contents                                                                         |
| -------------------------- | -------------------------------------------------------------------------------- |
| `sok/library/checks.py`    | `check_library()`: the inventory of each folder, then the checks                 |
| `sok/library/inventory.py` | `take_inventory()`: the files and folders of one destination folder              |
| `sok/library/names.py`     | `follows_format()`: whether a name follows the name format of the settings       |
| `sok/library/report.py`    | `LibraryReport` and its `Finding`s, `Counts`, `RootStatus`; `to_dict()` for JSON |

## What it never does

The check **reads names, sizes and dates only** (`os.scandir` and `stat`):
it never opens a file and never writes, moves or deletes anything. It
returns a report, and the user decides what to do with each finding.

- Links (symbolic links, junctions) are not followed, so the check never
  leaves the library.
- Hidden folders are left out, the S.O.K trash folder (`.sok-trash`, see
  `TRASH_FOLDER`) among them.
- A destination folder that is gone (a disk unplugged) is `available: false`
  in the report: nothing of it is counted or reported, so an unplugged disk
  never looks like a library where everything is missing.
- A folder that cannot be read is listed in `unreadable` of its destination
  folder, and the report is then not `complete`.

## Calling it

```python
from sok.library import check_library

report = check_library(
    {"movies": ["/media/Movies"], "tv": ["/media/TV"], "music": [...]},
    settings,  # the name formats: movie_format, video_format…
    progress=on_folder,  # called with each folder; may raise to stop
)
```

The media types are the folder roles of S.O.K Server: `movies`, `tv`,
`music`, `books`, `games`. One folder can be the destination of several
(the desktop app uses the movies folder for the series until a series folder
is set): a video there is an episode when its name has an episode number
(`S01E02`, `1x02`) or when it lies in a season folder. A destination folder
inside another one is checked on its own, once.

## The inventory

`take_inventory()` sorts each file of a folder by its extension, for the
media types of that folder (`media_extensions()`, from the file operations;
comics `.cbz`, `.cbr`, `.cb7` are books):

| A file        | Is                                                                            |
| ------------- | ----------------------------------------------------------------------------- |
| A media file  | A `LibraryFile`: path, media type, size, time, `(device, inode)`              |
| An extra      | A media file with `extra` set: not counted, not compared (see below)          |
| A side file   | A poster or picture, a `.nfo`, subtitles, `.sfv`, `.md5`, `.nzb`, `.url`      |
| A junk file   | `.DS_Store`, `Thumbs.db`, `desktop.ini`                                       |
| Anything else | A file of another kind, a link, a hidden folder, a folder that cannot be read |

The extras of a movie or a series are the videos in a folder such as
`Extras`, `Featurettes`, `Trailers` or `Behind The Scenes`, or named with the
suffix Plex, Jellyfin and Kodi read (`-trailer`, `-featurette`…), and the
samples.

## The findings

Each `Finding` has a `kind`, a `media_type`, a `title` for the screens, the
`files` concerned with their size and time (to notice later that they
changed), and for some a `folder`, a `target` and `details`. Its `id` is
the same in the next check while the same files are concerned.

| Kind                  | When                                                                                                                                                |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `duplicate`           | Several files are one item; `details.items` lists them, `details.same_data` says when some are hard links of one file (removing one frees no space) |
| `formats`             | One book in several formats (EPUB and PDF): shown, no choice asked                                                                                  |
| `name_format`         | A name does not follow the name format of the settings; `details.format` is the format                                                              |
| `wrong_season_folder` | An episode in the folder of another season; `target` is where it belongs                                                                            |
| `empty_folder`        | A folder with nothing in it, or only junk files                                                                                                     |
| `no_media_folder`     | A folder with side files (a poster, a `.nfo`) but no media file                                                                                     |

**Duplicates.** The items are compared by what their names say, with
`normalize_title`:

| Media type | Same item when                                                                                                                    | Kept apart                     |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------- | ------------------------------ |
| Movies     | Same title and year                                                                                                               | Parts: `CD1`, `Part 2`         |
| TV shows   | Same series (the folder under the destination, without its year) and same season and episode                                      |                                |
| Music      | Same album folder (above a `CD1` folder), disc, number and title: `01 - Song.mp3` and `.flac`                                     | The same song on another album |
| Books      | Same author, title and volume; all in different formats gives `formats` instead                                                   |                                |
| Games      | Same platform folder, title, region, revision, languages and tags; the `.cue` and `.bin` of one game, and its discs, are one item | Another region or revision     |

**Names.** `follows_format()` checks that a name has the shape of the format,
not that its title is right: the check asks no online service. A value S.O.K
leaves out when it does not know it may be missing (the year of a movie, the
title of an episode: `FORMATS` in `names.py`). A name with release tags
(`1080p`, `x264`, `WEB-DL`) that the format does not ask for, or with dots
or underscores in place of spaces (`The.Office.S01E01`), does not follow it.
Movies, episodes, books and games compare their file name; tracks their
file name and album folder, without the `CD1` folders. Comics are not
compared yet.

**Season folders.** An episode whose season (`S02E01`) is not the one of its
folder (`Season 1`) gets the folder of its season next to it as `target`, or
a new one in the same style (`Season 02` next to `Season 01`).

**Folders.** Only the highest such folder is reported (a series folder whose
seasons are all empty is one finding), never the destination folder itself,
and never a folder that holds anything else: a game save next to an old ROM
keeps its folder.

## Counts

`report.counts` is what the library holds, for the "Your library" block of
the home pages: `movies`, `series` and `episodes`, `tracks`, `books` and
among them `comics`, `games` (the files of one game count once). Extras are
not counted, nor the folders that are not available.
