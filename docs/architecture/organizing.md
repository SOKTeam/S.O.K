---
title: The path of a rename
description:
  How S.O.K finds the online item of each file, decides whether it can be
  renamed as is, and moves it into the library.
---

Renaming happens on two kinds of pages:

All of them are **batch pages**, where every file (or group of files) gets its
own online item: Movies, TV shows (a row per series), Music (a row per album or
loose track), Books and Games.

The batch engine, `sok.core.batch`, has no Qt dependency: S.O.K Server will use
it as it is.

## Batch pages

| Page     | One row is                           | Organized by                                                    |
| -------- | ------------------------------------ | --------------------------------------------------------------- |
| Movies   | a video file                         | `VideoFileOperations.organize_movies_batch`                     |
| TV shows | the episodes of one series           | `VideoFileOperations.organize_files_list`, one series at a time |
| Books    | a book file                          | `BookFileOperations.organize_items_batch`                       |
| Games    | a ROM, or the .cue/.bin files of one | `GameFileOperations.organize_items_batch`                       |
| Music    | an album folder, or a loose track    | `MusicFileOperations.organize_items_batch`                      |

Each page is a subclass of `BatchPage` (`sok/ui/pages/batch_page.py`), which
holds the list, the scene, the workers and the buttons. A subclass only sets
class attributes (media type, content type, how to read a file name, how rows
are grouped, the `kind` of its texts and the `scene_shape` of its items).

The page has two screens: an empty one, centered (three empty places in the
shape of its items, a sentence, "Choose a folder" and "How it works", which
opens the guide of the website in the language of the app, and what S.O.K
recognizes: `known_tags()`, the accepted formats, or the consoles on the games
page),
and the work screen (a sentence such as "18 movies to sort.", the list of
`FileRow`s and the `Scene` of the selected item). The work screen also shows a
rename while it runs and once it is over (see [Renaming](#5-renaming)). The texts
of each kind are in `KIND_TEXTS`; sentences with a number use `trn()`, which
picks the plural form of the language (`sok.ui.i18n.plural_form`).

### 1. Adding files

Files dropped on the page, picked in the file dialog or sent from the home page
(`BatchPage.load_files`) go to the list, `MediaList`
(`sok/ui/components/organize/media_list.py`), which keeps an `Entry` per row
(files, query, results, chosen result, status). Its `group_files` function
makes the rows: one per file by default, one per game for games
(`group_game_files`: a .cue, .m3u or .gdi takes the files it lists). Files that
are already in the list are skipped.

### 2. Reading the file names

The `parse` function of the page reads the files of a row and returns a
`ParsedName`: the text to search, and what the results are compared with.

| Function       | Reads                                                                                                                                                                                                                                                                                                                                                               |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `parse_movie`  | Title and year: `Heat (1995).mkv`, `heat.1995.1080p.mkv`                                                                                                                                                                                                                                                                                                            |
| `parse_book`   | Title and author; the year is ignored (it is often the edition's)                                                                                                                                                                                                                                                                                                   |
| `parse_game`   | Title without the dump tags: `[SNES] Chrono Trigger (USA) (Rev 1).smc`                                                                                                                                                                                                                                                                                              |
| `parse_track`  | The tags of the file first, then `Artist - Title`; the album of its tags                                                                                                                                                                                                                                                                                            |
| `parse_series` | The series title the type detector gives the episodes (file name, or the folders above a season folder), and a year at its end: `Doctor.Who.2005.S01E01.mkv` → Doctor Who, 2005. Used by S.O.K Server, with `ContentType.TV_SERIES`                                                                                                                                 |
| `parse_album`  | The album and artist most tracks give in their tags (the album artist first), and their year; without tags, the folder: `Daft Punk - Discovery (2001)`, `Radiohead - 1997 - OK Computer`, above a `CD1` folder, without the tags of the release after the name (`[FLAC]`, `{Vinyl}`, `(320 kbps)`). Used by S.O.K Server, with `ContentType.ALBUM` and `same_album` |

Each of them calls `extract_info_from_filename` of the file operations, which
tries the **input patterns** of the settings first (`sok.core.name_patterns`),
then its own rules (`_parse_filename`). A pattern uses the variables of the
name formats: `{artist} - {year} - {album} - {track} - {title}`. In a pattern,
spaces, dots and underscores are the same separator, the spaces around a dash
are optional, `{year}` takes four digits, the numbers take digits, and
`{ignore}` skips any part of the name. The info of a name read by a pattern has
a `pattern` key. The tags of a track still come before its name.

**The series of a book or a comic** (`sok.file_operations.book_series`).
`BookFileOperations.series_info(path)` gives `series`, `series_number` and
`series_source`, read in this order, the first that knows winning:

1. The file name (`"name"`): `Author - [Dune 02] - Title.epub` for a book;
   for a comic (`is_comic`: `.cbz`, `.cbr`, `.cb7`, or a PDF the user said is
   a comic, see below), `parse_comic_name` reads
   the first volume key (`T101`, `Tome 2`, `Vol. 05`, `v01`, `#12`, `n° 3`),
   the series before it and the title after it. Names whose words are joined
   by dots, dashes or underscores are split first (`asterix-t38-…`). A bare
   number after the series (`Akira 01.cbz`) is a guess (`guessed`): the
   sheet of the file wins over it, so `scan_0034.cbz` is not series "scan".
2. The sheet inside the file: for an EPUB (`"epub"`), the EPUB 3 collection
   (`belongs-to-collection` of type series and its `group-position`), else
   the calibre fields (`calibre:series`, `calibre:series_index`); the package
   document is the one `META-INF/container.xml` names. For a CBZ
   (`"comicinfo"`), `read_comicinfo` reads `ComicInfo.xml`: `Number` is the
   volume (`Volume` only when `Number` is missing: in comics it is often the
   year of the run), `Writer` then `Penciller` the authors, plus `Title`,
   `Publisher`, `Year`, `LanguageISO`, `Summary` and `Manga`. A sheet over
   1 MB, a broken archive or bad XML gives nothing.
3. The folder (`"folder"`), for a name with only its number (`02 - Le Messie
   de Dune.epub` in a `Dune` folder, `numbered_title`): the name S.O.K gives a
   book filed by series, so a sorted library sorts again the same way.
4. Nothing: no series is guessed (`series_source` is `None`).

When the name gives the series without a number and the sheet agrees on the
series, the number comes from the sheet. A name and a sheet that disagree keep
the name. CBR and CB7 archives are read from their name only: opening them
needs tools S.O.K does not ship.

### 3. Searching

`BatchSearchWorker` runs `BatchMatcher.match_all` in a background thread. The
matcher searches 4 rows at a time with the API selected for the media type,
keeps the first 5 results of each, and gives each row a status with `evaluate`.

A failed search makes its row "Missing", except two errors that would fail every
row the same way and stop the batch: `APIAuthenticationError` (missing or wrong
key) and `APIRateLimitError` (quota used). The searches run in an
`asyncio.TaskGroup`: the ones still running stop before the error goes up, so the
worker never closes its event loop under them. The page then shows a message
written by `sok.ui.errors.error_message`.

### 4. The status of a row

`evaluate` follows a strict rule: a row is only **Ready** when S.O.K is sure.

| Status   | When                                                                                                                                      |
| -------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| Ready    | One result has the title of the file (or its original title) and, when the file gives them, its year, its author or artist, and its album |
| Pick one | Results were found, but none or several match exactly. The most likely one is selected                                                    |
| Missing  | The search found nothing                                                                                                                  |

Titles are compared after `normalize_title`: accents, case, punctuation and
spaces are ignored, and "&" counts as "and". Without a year in the file name,
the title must be unique among the results; a year that none of the results
with that title gives (Deezer gives none for albums) is left out. An author or
artist must be the same, except a last name alone ("Herbert", "F. Herbert"),
which matches "Frank Herbert": "Daft Punk" is not "Data Punk". Two results can
count as one work: the editions of a book (`same_book`), the versions of an
album with the same title and artist (`same_album`), or a track on an album and
on a compilation or a live album (`same_track`). A track found only on compilations,
live or remix releases is never Ready (`on_other_release`): the album it came
out on is still unknown.

**Comic services.** A comic (`is_comic`) is not searched with the book service
but by its series (`parse_comic`: "One Piece - T101.cbz" → One Piece, else the
title of a comic without a series) with `UniversalMediaManager.search_comics`:
AniList (`AniListApi`, GraphQL, no key: manga series with their English, romaji
and native titles and synonyms) and Comic Vine (`ComicVineApi`, only with a
`comicvine_api_key`: comic series, "volumes" in its words). AniList comes first
when `ComicInfo.xml` says `Manga: Yes`, else Comic Vine; the results of both
follow each other (`ComicAdapter` keeps `titles`, `publisher`, `comic_kind`,
`service`, `volume_count`, `volume_id`). A batch asks once per series
(`BatchMatcher._search_comic` shares the answer between its volumes): AniList
allows 90 requests a minute, Comic Vine 200 an hour per resource. A wrong key or
a used quota stops the search like for any service; Comic Vine answers HTTP 420
or `status_code` 107 at its limit and refuses generic clients, so S.O.K sends
its own `User-Agent`. The series is compared on all the titles of a result
(`title_matches` reads `titles`), and the results with the same title count as
one series (`same_comic`). The selected result takes as its title the one the
file names it by (`_title_as_named`: "L'Attaque des Titans" stays French), gets
the `series_number` of the file and, from Comic Vine, the cover of that issue
(`comic_issue`: the issues of a series are read once, `issues?filter=volume:`).
The names come from the file: the comic format only takes the case and accents
of the service when the name is the same (`same_name`: "one piece" →
One Piece), never a translation. AniList's terms ask for no credit; Comic
Vine's ask for one, with a link: the About section of both apps gives it.

A comic that no service knows exactly is Ready on its own file
when the file gives its series and its volume number for sure
(`BookFileOperations.comic_from_file`): a volume key in the name (`T38`,
`Vol. 5`), its `ComicInfo.xml`, or its number in a series folder. A bare number
(`scan_0034.cbz`) is a guess and does not count; a comic without a volume
(`Watchmen.cbz`) is searched as before. `BatchMatcher.match` then puts a result
`from_file` first and selects it (`series`, `series_number`, `series_source`,
the volume title, and from `ComicInfo.xml` the authors, publisher and year); the
results of the service stay after it, to pick instead. A typed search gives
only the results of the service. Such a row is Ready like any other: S.O.K
Server sorts it on its own, and the History undoes it. The comic format only
uses the series, the volume and its title, so no service is needed to name it.

**PDF comics** (`sok.file_operations.comic_pdfs`). A PDF is a book until the
user says otherwise: a comic in PDF looks like any other PDF from its name.
`images_only(path)` reads up to six pages spread over the file with PyPDF2: each
must draw an image (an image XObject, or a form that holds one) and have fewer
than 40 letters of text; a PDF with text (an OCR layer included), locked or
broken is not "only images". It is read once per file and version (path, size,
date). The user answers with "It's a comic" or "It's a book", once per file:
`ComicPdfs` keeps it in `comic-pdfs.json` of the data folder (the server's
folder for S.O.K Server, `use_folder`), keyed by the file name and size, so it
holds when the library moves. `is_comic` is then true for that PDF everywhere:
series key, `comic_from_file`, comic format, comics folder, library check. After
a move, `organize_items_batch` adds the new name (`ComicPdfs.renamed`) and keeps
the old one for the undo. A PDF of images with no answer yet
(`waits_for_choice`) is never Ready by itself: on the desktop its search result
becomes Pick one and its row shows the scene, not the results
(`BatchPage.asks_on_scene`); the scene says "Content: images only" and shows
both keys on a second row (`Scene.add_action(second_row=True)`). Any other PDF
shows "It's a comic", a PDF said to be a comic "It's a book". An answer
searches the row again as what it now is. Picking a result keeps it a book.

The five notches of a row show its status: 5 when Ready and the name gave the
year too, 4 when Ready from the title only, 3 when Ready from its own file alone
(a comic `from_file`), 2 for Pick one, 0 for Missing (`Entry.confidence`; the
same rule in the web interface of S.O.K Server).

A row to pick or missing opens the pick panel in place of the scene
(`PickPanel`), and so does "This is not it" on the scene of a Ready row: the
user picks another result or types another search (the row is searched again
with that text as its title, and its results must then be picked). The scene
shows what S.O.K knows without opening the files: quality read from the name
(movies), format, size, the service that found it, and the final path. A comic
read from its file says instead where its series was read ("Series read in":
file name, ComicInfo.xml, series folder), "Recognized via: no database", its
series and volume under the title, and a muted sentence (`SceneItem.note`): the
file is enough, check the title. The final path of a comic is under the comics
folder when one is set (`BooksPage.scene_destination`).

**Series rows (books).** On the books page (`groups_series`), two volumes or
more of one series share a row: `BooksPage.series_of` reads the series of each
file (`series_info`, once per file) and keys it by kind (books and comics apart)
and by `normalize_title` of the name (case, accents and punctuation ignored); a
volume alone stays a row of its own. The grouping is only shown: each volume
stays an item of the list, with its own search, status, name and history
(`MediaList` keeps the series in `_series`, under keys `/:series:/…` that
`is_series_key` tells apart). The series row (`BooksPage.series_row`) shows the
series name, its author, "Series · N volumes" and how many volumes wait for a
choice, and the gauge of its least sure volume; during a rename it shows the
state of the volume moving, else of one that failed, waits or stays, else sorted
when all are (`BatchPage._phased_series_row`). Open, it lists its volumes under
it (`VolumeLines`: number, title or "untitled", the file name, where the number
was read or "to pick"); a click on one opens its own scene, where "This is not
it" changes its result. The scene of a series stacks up to 4 covers
(`SceneItem.behind`), shows the volume numbers (`VolumeChips`), where the series
was read, the services, the format, files and size, and the path of the first
volume; its only button, "Leave this series", leaves all its volumes. "Sort"
renames the Ready volumes; a volume to pick stays where it is. The rule of a
series is `book_series` (`sok.core.batch`); S.O.K Server reads it once at the
scan and keeps it in `rows.series`, and its web interface gathers the rows the
same way (`groupSeries` in `web/src/lib/rows.ts`).

### 5. Renaming

The main key ("Sort the movies", with the count of Ready rows and Ctrl/Cmd+R)
only takes the Ready rows, and starts at once: no question is asked, since the
rename can be stopped and undone. The page builds a `sok.media` item for
each one (`create_media_item`) and starts `BatchOrganizeWorker` with
`(file, item)` pairs.

**While it runs** (`BatchPage._phase == "running"`), the worker emits
`file_started(name, number, total)` before each file, and the list follows it:
each row has a phase (`Entry.phase`: waiting, current, done, stays for the
items not ready, failed), the scene shows the item being moved, and the
bottom shows Stop and a line such as "6 / 17 · 64,3 GB moved · 48 MB/s ·
1 min 40 left", from the sizes of the files finished (S.O.K cannot see inside
one file). Stop (`request_stop()`) raises `StopRequested` from the progress
callback, so the rename ends between two files; what moved is taken from the
journal and stays in the history.

**Once it is over** (`"end"`), the list puts first what is left (items to pick,
with a Pick key; files that did not move, with their reason and a Retry key),
then the sorted items with their new path (status `STATUS_DONE`, never renamed
again). The right column becomes a `RenameSummary`: covers, a dotted sheet
(sorted, time, size moved, left in place, destination), Open the folder and
Undo the renaming. Dropping new files clears the sorted items and goes back to
`"idle"`.

### A copy the library already has

The Movies and TV shows pages (`compares_copies`), and the Music page with the
setting `music_better_version` (read again each time the page is shown),
compare each Ready item with the copy the library already has of it, with
[`sok.library.better_version`](/architecture/library-check/#a-better-version).
For each file, `planned_target()` gives where it goes in the destination (the
season folder on the disk for an episode), and
`sok.library.copies.compare_pairs()` finds the copy there and
compares the two from their names and the History, at once. When a name does
not tell the resolution and MKVToolNix is there, `CopiesWorker` reads the
files in the background and the verdicts are replaced. `Entry.copies` holds a
`Verdict` per file (`None` for a file the library lacks), `Entry.copies_for`
the destination and targets they were checked for: a new destination or a
new result checks again and forgets `Entry.replace`.

| State (`copies.state`) | Row                                                    | Sorted                         |
| ---------------------- | ------------------------------------------------------ | ------------------------------ |
| none                   | as usual                                               | yes                            |
| `better`               | "Better version · 1080p → 4K", "to replace"            | after Replace                  |
| `unsure`               | "Already in your library · quality unknown", "to pick" | after Replace                  |
| `left`                 | "Already in your library · in 4K", "left"              | never, unless "Replace anyway" |
| `partial` (a pack)     | "2 new · 1 already there"                              | the episodes the library lacks |

The rules (`state`, `files_to_sort`, `replacing`, `compare_pairs`) live in
`sok.library.copies`, without Qt: S.O.K Server uses them too (see
[A copy the library has](../server/overview.md#a-copy-the-library-has));
`components/organize/copies.py` applies them to an `Entry`.

A season pack is judged per episode: Replace sorts the better, unsure and new
episodes and leaves the ones already there as good. An item that waits counts
in "wait for your answer", not in the Ready count of the main key
(`sortable()`, `sort_count()`); `ready_plan()` (Sort all) takes the same
files.

The scene shows the before / after (`CompareTable`: each criterion, the
better side in the ink color, an unknown one in the caution color, the size
for information, where each quality was read) or the episodes of a pack
(`EpisodeVerdicts`), the trash path of the old copy and the subtitles kept,
and a Replace key ("Replace anyway" for an item left, "Keep the old one" to
take it back). The keys of a scene stay on one row while they fit; in a
narrow column a key added with `wraps_first` ("This is not it") goes to the
row under first, then the last keys (`Scene.fit_keys`). In a column too low
for the whole scene, `SceneScroll` pins the keys at its bottom, out of the
scroll, so they are always in view. The sort passes `replacing` (source file → old copy) to
`BatchOrganizeWorker` and the organize method, which sends each old copy to
the trash (`better_version.retire`) just before the new one takes its place,
in the same History operation.

On the Music page an album is judged per track, as a pack: the scene shows the
`CompareTable` of the album as a whole (format, then the quality read from
the headers, "16 bits · 44.1 kHz" or "320 kbit/s", and the sizes of all its
tracks) instead of its tracks, and counts tracks where a pack counts episodes
(`copies_count()`, `copy_code()`). A tile has room for a short line only
(`_tile_verdict()`): "MP3 → FLAC · to replace", "already there, FLAC"; the
grid gives every tile the height of the tallest one. The switch is in the
Music block of the settings (`MusicSection`).

With `find_suspect_flac` on, the page also reads the sound of the lossless
tracks of the Ready items not read yet (`_read_flac()`, a `FlacWorker`,
after each comparison), then compares them again: a FLAC that would replace
an MP3 waits until it is read, a suspect one never counts as a better
version (see
[The fake FLAC check](/architecture/library-check/#the-fake-flac-check)).
The tile says "Suspect FLAC · ready" or "· to pick" in the caution color
(`_flac_tile()`), the `CompareTable` adds a "Checked" line, and the scene
lists up to three suspect tracks with their clue (`_suspect_list()`, a
`TrackList` whose lines carry a `tone`) and says why (`scene_note()`).

The organize method of the file operations moves each file
where `batch_target(item, file, alone)` says:

| Type  | Destination                                                                                                                                          |
| ----- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Movie | `Title (Year).ext`, from the movie format setting                                                                                                    |
| Book  | `Author/Author - Title (Year)/`, then the name from the book format setting (`Author - Title (Year).ext` by default)                                 |
| Game  | One file: `Platform/`, then the name from the game format setting. Several files: `Platform/Title (Year)/`, names kept (a .cue names its .bin files) |
| Track | The music format setting, `{artist} - {album}/{track} - {title}` by default                                                                          |

The platform of a game comes from a `[SNES]` tag, the extension or the folder
name (`GameFileOperations.detect_platform`).

## TV shows

The TV shows page (`sok/ui/pages/series_page.py`, a `BatchPage`) groups the
dropped episodes by series with the type detector of the home page
(`group_by_series`) and searches each series with `parse_series`, like S.O.K
Server. Once a series is Ready, `DetailsWorker` loads its seasons and the titles
of its episodes, one series at a time; the list then shows the episodes under
the selected series, and the scene a square per episode of each season.
Renaming calls `organize_files_list` for each series:

- **TV shows** (`VideoFileOperations.organize_files_list`): the files go to
  `Series/Season N/`, or to a season folder that already exists in the
  destination (`episode_folder()`, which S.O.K Server also uses for its
  preview). A new season folder next to existing ones takes their style
  (`Season 05` next to `Season 01`, `S5` next to `S1`). The series folder is
  `Series.folder_name` when it is set: S.O.K Server sets it to the folder the
  series already has (`find_series_folders()` of `sok.core.series`). Each name comes from the episode format setting, with the episode
  title of the series: `{title} S{season}E{episode} {episode_title}`. The season
  folders and the episode titles come from `sok.core.series` (no Qt, shared with
  S.O.K Server): `season_folders(details, season_word)` names each season
  ("Season 2", or "Season 2 - The Return" when the season has a name of its
  own; a name that is only a word and the number, such as TMDB's "Series 2"
  for Doctor Who, is no name of its own), and `fetch_episode_titles()` reads the episodes of each season
  (`S01E01` → title); a season that fails is skipped.

## Music

The Music page (`sok/ui/pages/music_page.py`) groups the dropped audio files
with the type detector: the tracks of an album folder make one row, searched as
an album (`parse_album`, `same_album`); a track on its own is a row searched as
a track (`parse_track`, `same_track`). A page says how each row is searched with
`BatchPage.search_spec(files)`; the searches of each kind run one after the
other. The scene lists the tracks of the album with their length (from the
tags).

Each track of an album is named from the music format, with the artist, album
and year of the album found online, and the title and number of its tags (or of
its file name) (`MusicFileOperations.batch_target`).

### Tags of the tracks

With `music_write_tags` on (off by default; never in `link` mode, the file is
the one of the torrent), a sort writes the information of the album found
into each track it moves or copies, on the desktop (`BatchWorker._tagger`) and
on the server (`Renamer`). `sok/file_operations/music_tags.py` reads and writes
the tags with `mutagen` in MP3 (ID3), FLAC, M4A, OGG and Opus;
`sok/file_operations/album_tags.py` says what to write.

- **What.** The artist and the album artist, the album, the title, the track
  and disc numbers with their totals (`"2/13"`; FLAC, OGG and Opus keep the
  totals in `TRACKTOTAL` and `DISCTOTAL`), the year, one genre (the first the
  service gives, the most voted for MusicBrainz) and the cover. From
  MusicBrainz only, its identifiers: album, album artist, artist, release
  group (not in M4A) and recording (`musicbrainz_trackid`).
- **The details of the album.** Before the files move, `fetch_details()` asks
  the music service for the details of each album (`get_details(...,
  ContentType.ALBUM)`: one more request per album; for Deezer two, its own
  track list giving the discs). An album whose details fail gets the fields of
  its search result only. The id of an album is the id of the service
  (`create_media_item`).
- **Which track.** `match_track()` takes the only track of the album with the
  title of the file (its tags, else its name, accents and case ignored), else
  the one with its disc and number. A file matched to no track gets the fields
  of the album only and keeps its title and number.
- **Fill or replace.** `plan_tags()` fills only the empty fields; with
  `music_replace_tags` it also changes the ones the track has. A number without
  its total gets the total; a full date of the same year is kept. A field the
  service does not give, or that S.O.K does not know (a comment, the encoder),
  is never touched. A track with a cover keeps it; one without gets the cover
  of the album at the size the service serves (`embed_url()`: 1200 px from the
  Cover Art Archive, 1000 px from Deezer, 640 px from Spotify), downloaded once
  per album, a JPEG or a PNG of 2 MB at most. The `cover.jpg` of the album
  folder still follows `download_posters`.
- **The history** keeps on each move the fields written (`Move.tags`, with
  `cover`), what they were before (`Move.tags_before`, `None` for a field the
  track did not have) or why they could not be written (`Move.tags_error`).
  Undoing a moved track puts its old tags back (`restore_tags()`) and removes
  the cover S.O.K added; a copy written into is deleted while its original is
  there.
- **When it fails** (`TagsError`: not an audio file, a file that cannot be
  written), the track stays sorted with a warning: the result of the sort has
  `tags` (the tracks written) and `tags_warnings`.
- **The name follows the tags.** Before the files move,
  `AlbumTagger.name_tracks()` gives each album the title and number its tracks
  get (`final_tags()`: what they have, or what the sort writes), in
  `Album.final_tags`; `MusicFileOperations._album_target` names a track with
  them first. With "Replace the information already there", a track tagged
  "give life back to music" is named "01 - Give Life Back to Music.flac", as
  its new tags say. Without the tags written, the name comes from the tags of
  the file, else its name, as before.
- **On the scene** of an album (`MusicPage._tags_table`, setting on and not
  `link`): `TagsTable` (`ui/components/organize/tags_table.py`) shows each
  field with what the tracks have and what S.O.K writes, from
  `preview_tags()` (read only), summed up by `tag_summary()`
  (`file_operations/tags_summary.py`): one row per field, each value a `Cell`
  (none, one value, k of n, a range of numbers, n fixed…) that the desktop and
  the web put into words. A field kept repeats its value, faint; one
  written is in the ink color; the last line counts the tracks completed. The
  details of the album are asked once per album (`DetailsWorker`, one at a
  time); until they come, the table shows the album fields only. The before /
  after of a better version (`music_better_version`) comes first. The scene
  is fitted again once the table is laid out (`_fit_after_extra`).
- **In the settings**, the Music block (`MusicSection`) has "Write the
  information into the tracks" and, under it, "Replace the information
  already there", which needs the first. Both are greyed with hard links
  (`follow_mode`, from the file mode of the Behavior block), with a hint that
  says why. **In the history**, the detail of a sort says how many tracks got
  their information and how many could not (`tags_fields`), and, for moved
  tracks, that Undo puts the old information back.
- **S.O.K Server** gives the same table with `GET /api/rows/{id}/tags`
  (`Searcher.tags`, `{"tags": null}` when the tags are not written); the
  details of an album are asked once while the server runs (up to 200 albums
  kept). The web shows it on the scene of the album (`TagsTable.svelte`,
  `lib/tags.ts`) instead of its tracks, has a Music block in its settings
  (Replace an MP3 with a FLAC, the two switches of the tags, greyed with hard
  links), and its history counts the tracks written.

## From the home page

Files dropped on the home page are sorted by `MediaTypeDetector`
(`sok/file_operations/detection.py`), run by `DetectionWorker`. It gives one
group per batch page (movies, tracks, books, games) and one group per series and
per album. Files whose type is a guess (an `.iso` can be a movie or a game) are
listed for the user to confirm, as is a video without a year among the episodes
of one series (a bonus?); next to the episodes of several series, as in a
downloads folder, a video stays a movie. A video read by an episode pattern of the
settings is an episode, one read by a movie pattern is a movie. Each group goes
straight to the page of its type (`MainWindow._send_group` calls `load_files`),
which searches it; the home page stays open and shows a row per media type with
what its page has to sort (`BatchPage.summary()`), and the files to confirm
(`CheckRow`), each sent to the page of the type chosen. The home page also shows
the last rename, with Undo, and every disk of the computer (`DiskWorker`): the
disks of the default folders first, then the others from `system_volumes()`
(volumes under 1 GB left out); its right column scrolls when they do not fit.

### Sort all

When files are ready on some media page, "Sort all" is the main key of the home
page (⇧⌘R, Ctrl+Shift+R, from any page: `MainWindow._sort_all` opens the home
page and calls `HomePage.ask_sort_all`). Nothing moves at once: the home page
shows a confirm step, one row per media page with Ready items
(`BatchPage.ready_plan()`: count, files, size, destination folder), the file
mode, the operations the History will get, and what stays (the items to
check). The disks show what the files will add to each (`room_needed()`: a
copy, or a move to another disk, takes the size of the file; a move within one
disk and a hard link take none) and the room left, or what is missing.
"Sort" (⌘↩, Ctrl+Enter) starts each page in turn with
`BatchPage.sort_ready()`, the rename its own key runs: only the Ready items,
one operation of the History per page, so each can be undone on its own. The
home page follows `rename_progress` and `rename_finished`; Stop
(`stop_sort()`) ends after the file in progress and skips the pages left. A
page whose destination folder is not set or not there stays. A bar follows
all the pages together. At the end, "See History" and, when files still wait
for an answer, "See what waits" (the first page with some). Esc, or leaving
the home page, closes the confirm step and the result.

## Names and safety settings

The new names go through `format_name` (`sok.core.utils`), which removes the
characters that Windows does not accept in file names: `< > : " / \ | ? *`.
It also removes the dots and spaces at the end of a name, and before its
extension: an episode titled "Cat's in the Bag..." gives
`… Cat's in the Bag.mkv`, and a folder never ends with a dot, which Windows
refuses.

The formats can be changed in the settings:

| Setting        | Default                                       |
| -------------- | --------------------------------------------- |
| `movie_format` | `{title} ({year})`                            |
| `video_format` | `{title} S{season}E{episode} {episode_title}` |
| `music_format` | `{artist} - {album}/{track} - {title}`        |
| `book_format`  | `{author} - {title} ({year})`                 |
| `comic_format` | `{series}/{series} - T{volume} - {title}`     |
| `game_format`  | `{title} {tags}`                              |

**Books and comics** (`BookFileOperations.batch_target`). A `/` in
`book_format` makes a folder, as in `music_format`. Without one, a book gets
its own folder, `Author/Author - Title (Year)/`. A new install gets
`SERIES_BOOK_FORMAT`, `{author}/{series}/{series_number} - {title}`: a book of
a series goes to `Frank Herbert/Dune/02 - Le Messie de Dune.epub`, a book
without a series to `Andy Weir/Projet Dernière Chance.epub` (a folder left
empty is left out, `fill_parts`). An install that saved its settings keeps its
format. This layout is the one Komga, Kavita, Jellyfin (Bookshelf) all read:
the series is the folder for Komga and Jellyfin, and `01 -` gives the order.
The series and its number come from `series_info`; the author, title and year
from the book found online, else the file name.

A comic (`is_comic`) follows `comic_format`: `One Piece/One Piece - T101 - Les
stars entrent en scène.cbz`. Its title is the one of the volume, from the file
name when the name gave the series, from its number in a series folder
(`02 - Title.cbz`), else from `ComicInfo.xml`; never the title a book service
gives. A comic without
a series is its own series (`Watchmen/Watchmen.cbz`), and without a number
`T{volume}` is left out whole. The number has two digits (`volume_text`: `01`,
`103`, `01.5`). `organize_items_batch` moves the comics to `comics_path`, by
default the `default_comics_path` setting; empty, they go with the books.

**The series in the files.** With `book_write_series` on (off by default;
never in `link` mode, the file is the one of the torrent), a sort writes the
series of a book or a comic into the file it moves or copies, so that Komga,
Kavita or a reader file it in order, on the desktop
(`BatchOrganizeWorker._sheets`) and on the server (`Renamer`).
`sok/file_operations/book_sheets.py` does it:

- **What.** A CBZ gets `ComicInfo.xml`: `Series`, `Number` (never `Volume`:
  Komga reads the order from `Number`), `Title` of the volume, `Writer` and
  `Year`; not the summary nor the publisher. An EPUB gets its series and its
  number only, in its package document, both as EPUB 3
  (`belongs-to-collection` with `group-position`, id `sok-series`) and as
  calibre (`calibre:series`, `calibre:series_index`; an EPUB 2 gets these
  only); its title and author stay those of its publisher. A CBR, a CB7 or a
  PDF cannot be written into: it is sorted as before.
- **From where.** `wanted_sheet()` reads, before the files move, what named
  the file: `series_info` and the comic values (`_comic_values`); a book
  without a series has nothing to write.
- **Fill or replace.** The rules of the music tags (`plan_tags()`): only the
  empty fields, or with `book_replace_series` all of them. A field S.O.K does
  not write is never touched: the rest of `ComicInfo.xml` (its summary, its
  `Volume`) and of the package stays as it is, byte for byte.
- **How.** A CBZ without a sheet gets one added at the end of the archive
  (instant). Changing a sheet, or the package of an EPUB, writes the archive
  again entry by entry (`_rewrite`, through a temporary file in the same
  folder): 0.17 s for a CBZ of 100 MB on an SSD. The `mimetype` of an EPUB
  stays first and stored.
- **The history** keeps the fields written (`Move.tags`), the sheet the file
  had (`Move.tags_before`: `{"entry", "sheet"}`, the sheet in base64, `None`
  when there was none) or why it could not be written (`Move.tags_error`).
  Undoing a moved file puts its old sheet back (`restore_sheet()`) and takes
  out a sheet S.O.K added; a copy written into is deleted while its original
  is there. A file that cannot be written (`SheetError`) stays sorted with a
  warning, in the `tags_warnings` of the result of the sort.
- **On the scene** of a book or a comic (`BooksPage._sheet_table`, setting on
  and not `link`): `sheet_table()` (`ui/components/organize/tags_table.py`)
  shows each field with what the file has and what S.O.K writes, from
  `sheet_summary()` (read only); the last line says what happens to the sheet
  (added, completed, already complete). A CBR, a CB7 or a PDF has no table: a
  line of the sheet says it cannot be written. **In the settings**, the Books
  block (`BooksSection`) has the two switches, greyed with hard links. **In
  the history**, the detail of a sort counts the files written. S.O.K Server
  gives the same table with `GET /api/rows/{id}/sheet` (see the server
  overview).

The "Behavior" settings apply to every page:

| Setting                  | Effect                                                                            |
| ------------------------ | --------------------------------------------------------------------------------- |
| `file_mode`              | `move`, `link` (hard link) or `copy`: how the files reach their new place         |
| `create_folders`         | Creates the missing folders. When off, a file whose folder is missing is an error |
| `skip_duplicates`        | Leaves a file in place when its new name already exists (no desktop switch)       |
| `backup_before_rename`   | Keeps the replaced file as `<name>.backup`                                        |
| `log_operations`         | Writes each move to the log                                                       |
| `download_posters`       | Saves the poster or cover of each item next to its files (see below)              |
| `subtitles_follow_video` | Moves the subtitles of a video with it (see below)                                |

Files are moved by `move_file` (`sok.file_operations.base_operations`). It
replaces an existing file of the same name, unless `skip_duplicates` is on (by
default; the desktop no longer shows it: a movie or episode the library has is
compared first, see [A copy the library already has](#a-copy-the-library-already-has)). A
move to another drive is a copy followed by a deletion. If the move fails, the
backup it made is put back.

### File modes

`move_file(..., mode=...)` takes the `file_mode` of the settings (`MOVE`,
`LINK` or `COPY`, from `sok.core.history`):

| Mode   | The source         | The new file                                            |
| ------ | ------------------ | ------------------------------------------------------- |
| `move` | Leaves its place   | Is the file itself                                      |
| `link` | Stays, for seeding | A hard link: the same data under a second name, no copy |
| `copy` | Stays              | A copy                                                  |

A link or a copy is made under a temporary name next to the destination, then
put in place, so a failure leaves no half file. A hard link only works on one
drive (and one Docker mount), on a disk that supports it (not FAT, exFAT or most
network shares). When it fails, `move_file` raises `HardLinkError`: the file is
an error of the report, never copied instead. A file already at its destination
(the same file) is left as it is.

S.O.K Server can also convert the videos to MKV while renaming them, in
`move` or `copy` mode only (`to_mkv` of the video batches, see
[Conversion to MKV](/server/overview/#conversion-to-mkv)), and fill in the
languages of their audio and subtitle tracks once they are in place
(`sok.file_operations.track_languages`, see
[Track languages](/server/overview/#track-languages)).

Before a rename in `link` mode, the pages call `hard_link_blocked`
(`sok/ui/controllers/file_mode.py`): `can_hard_link` makes one test link per
drive of the files, and a failure stops the rename with a message that says how
to fix it.

### Posters and covers

With `download_posters` on, the rename workers call
`sok.file_operations.artwork.save_artwork` after the moves. The image of each
item (`poster_url`, kept by `create_media_item` from the search result) is saved
where Plex, Jellyfin and Kodi look for it:

| Type         | Image                                              |
| ------------ | -------------------------------------------------- |
| Movie        | `Title (Year)-poster.jpg` next to the file         |
| Series       | `poster.jpg` in the series folder                  |
| Album, track | `cover.jpg` in the album folder, when there is one |
| Book, comic  | `cover.jpg` in its own folder or its series folder |

A book filed by series has no folder of its own: the cover of its series goes
in the series folder, given by the first volume of the rename. A book never
puts one in the folder of its author (it would pass for a portrait), nor at the
root. An image already in place is kept, and a failed download is only logged. Games
get none: RAWG gives a wide picture of the game, not a cover, so its
`poster_path` is only shown on the screens (IGDB gives real covers). Like the
batch engine, the module has no Qt dependency.

### Subtitles

With `subtitles_follow_video` on (the default), each video moved by
`VideoFileOperations` takes its subtitles along
(`sok.file_operations.subtitles`, no Qt dependency). A subtitle is a `.srt`,
`.ass`, `.ssa`, `.sub`, `.idx` or `.vtt` file next to the video whose name
starts with the video's name and a dot. It gets the new name of the video and
keeps the rest of its own. When that rest says no language, the language read
from the text is added, only when it is sure:

| Before                           | After                       |
| -------------------------------- | --------------------------- |
| `dune.2021.mkv`                  | `Dune (2021).mkv`           |
| `dune.2021.fr.srt`               | `Dune (2021).fr.srt`        |
| `dune.2021.srt` (French text)    | `Dune (2021).fr.srt`        |
| `dune.2021.forced.srt` (English) | `Dune (2021).en.forced.srt` |
| `dune.2021.srt` (unsure)         | `Dune (2021).srt`           |
| `dune.2021.nfo`                  | Left where it is            |

A **`Subs` folder** (or `Subtitles`, any case) next to the video gives its
subtitles too: `Subs/<video name>/` for an episode of a pack, the files right
in `Subs/` only when the video is the only one of its folder (a movie). They
are named from the language of their name (`2_English.srt`) or else of their
text, then their flags (`forced`, `sdh`, `cc`, `hi`), in the order of their
leading number, numbered when a name comes twice:

| In `Subs/`          | After                       |
| ------------------- | --------------------------- |
| `2_English.srt`     | `Dune (2021).en.srt`        |
| `3_English.srt`     | `Dune (2021).en.2.srt`      |
| `4_English_SDH.srt` | `Dune (2021).en.sdh.srt`    |
| `10_French.srt`     | `Dune (2021).fr.srt`        |

`plan_subtitles` makes these names, so two subtitles never get the same one:
a guessed language that would take the name of another subtitle is left out.
A VobSub `.idx` and its `.sub` keep one name between them. The `Subs` folder
itself stays where it is.

**The language** (`sok.file_operations.subtitle_language`) is read from the
name first: a two- or three-letter code or an English name (`fr`, `fre`,
`French`, `VOSTFR`, `Brazilian`…), written as a two-letter code (`pt-BR` for
Brazilian Portuguese), the form Kodi, Jellyfin and Plex read. Otherwise
langdetect reads the dialogue, without numbers, timings and tags (the
`Dialogue:` lines of `.ass`/`.ssa`). The guess counts only with at least
`MIN_LINES` (30) lines and `MIN_LETTERS` (600) letters, a probability of
`MIN_PROBABILITY` (0.95) or more, and the same language in both halves of the
text. Files are read as UTF-8 or UTF-16; another encoding only as
Windows-1252 when nearly all its letters are ASCII, since an old Cyrillic or
Greek code page would come out as nonsense. A VobSub `.idx` says its language
on its `id:` line; its picture `.sub` cannot be read. The desktop build keeps
langdetect's profiles with `--include-package-data=langdetect`
(`scripts/build_sok.py`).

When two videos of a folder can claim a subtitle (`Movie.mkv` and
`Movie.Part2.mkv` for `Movie.Part2.srt`), the longest name wins.
`skip_duplicates` and `backup_before_rename` apply to subtitles as to videos.
The report lists them in `"subtitles"`, apart from `"moved"`, so the counts
and the posters stay those of the videos; a skipped or failed subtitle joins
`"skipped"` or `"errors"`. The rename workers pass their number on as
`"subtitles"`, and the History page counts the videos only ("6 movies
sorted").

:::tip
A rename can be undone: see [Rename history](#rename-history) below.
:::

## Rename history

Each rename can be undone, from its page once it is over ("Undo the
renaming"), from the
band of the home page (the last one), or from the History page. That page groups
the renames by day (today, yesterday, earlier this month; the older months fold
into one row each, the month of the last rename always shown) and shows the one
selected on a scene: where from, where to, how (moved, hard links, copied), its
size, and its files with what each one was and a key to put it back (the
first four; "and N other files" lists them all in a list that scrolls past
five, so any file can be put back alone). The
shortened paths of where from and where to show whole under the mouse. The
posters are read at the height they are drawn (`read_poster`, at most
`POSTER_HEIGHT`) and kept, so a long history opens fast.
`sok/core/history.py` keeps the history, without Qt.

**Recording.** `BatchOrganizeWorker` runs the rename and the
poster downloads inside `history.record(kind)`. While it runs, three functions
report what they do to the active journal (`current_journal()`):

| Function                           | Reports                                                 |
| ---------------------------------- | ------------------------------------------------------- |
| `move_file` (`base_operations`)    | Each file moved, and the `.backup` of a replaced file   |
| `convert_to_mkv` (`remux`)         | Each video converted to MKV (`Move.converted`)          |
| `make_folders` (`base_operations`) | Each folder created (use it instead of `os.makedirs`)   |
| `save_artwork` (`artwork`)         | Each poster or cover saved, and the files it belongs to |

At the end, a journal with moves becomes an `Operation` of `get_history()`,
saved in `history.json` next to `config.json`. The last 100 operations are
kept. The worker's report gives its id in `"operation"`.

**Undoing.** `HistoryStore.undo(operation_id, index=None)` puts back every file
of the operation, or the one at `index` with the files that follow it (its
subtitles, moved with `move_file(..., follows=video)` and saved as
`Move.follows`), last moved first. It never replaces a file: a file no longer
at its new place (`MISSING`) or whose old place is taken (`OCCUPIED`) is skipped
and listed in the `UndoReport`. A file renamed in `link` or `copy` mode
(`Move.mode`) is deleted when its source is still the original (the same file
for a link, the same size for a copy); with the source gone, it goes back in its
place, and with another file there, it stays (`OCCUPIED`). The `.backup` of a
replaced file is put back. A video converted to MKV (`Move.converted`, S.O.K
Server) is deleted when its original is still there, else goes back where it
was with the `.mkv` extension (`back_path()`). A copy whose track languages
were written (`Move.languages`, S.O.K Server), or a music track whose tags
were (`Move.tags`), is deleted the same way, its size no longer being the
original's; the languages of a moved file stay written, the old tags of a
moved track are put back (`Move.tags_before`). A
poster is deleted once all its files are back. The
folders the rename created are removed when they are empty (or hold only
`.DS_Store`, `Thumbs.db` or `desktop.ini`). The UI runs it in `UndoWorker`.

Tests get a history of their own (`tests/conftest.py`), never the user's one.

## Adding a batch page

1. Write a `parse_*` function in `sok.core.batch` that returns a `ParsedName`,
   and a `same_*` function if several results can be one work.
2. Give the file operations of the type a `batch_target` if its files do not
   simply go into `item.get_folder_structure()` under `generate_new_filename()`.
   Most types get `organize_items_batch` from `FileListOrganizerMixin`
   (`sok/file_operations/organize.py`).
3. Subclass `BatchPage`: set `media_type`, `content_type`, `factory_type` and
   `parse`, and write `make_ops`, `organize_method` and the texts.
4. Add the page to the window and its kind to `PAGE_BY_KIND` in
   `main_window.py`, so that the home page can open it.
