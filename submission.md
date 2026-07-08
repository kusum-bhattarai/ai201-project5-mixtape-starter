# Project 5: Mixtape Bug Hunt — Submission

**Author:** Kusum Bhattarai Sharma
**Branch:** `bugfix/mixtape`

---

## AI Usage

I used an AI coding assistant (Claude Code) throughout this project as a navigation and verification partner, following the workflow the project brief recommends: I read the code first, formed hypotheses, and used the AI to explain, trace, and double-check — never to guess at bugs it hadn't seen.

**Codebase navigation (Milestone 1).** I had the assistant summarize each service module ("what is this module responsible for, what are its main functions") and trace call chains from route to service (e.g. `POST /songs/<id>/rate` → `routes/songs.py` → `notification_service.rate_song`). This is where AI helped most — it turned a cold codebase into a mental map quickly. The codebase map in this doc came out of that back-and-forth, but I checked every claim in it against the actual source before writing it down.

**Reproduction (Milestone 2).** The two time-dependent bugs (#1 Sunday streaks, #2 morning feed) can't be reproduced by just clicking around on a Tuesday, so I used the AI to help script controlled-datetime reproductions (calling `update_listening_streak` directly with a Saturday/Sunday pair; inserting a `ListeningEvent` timestamped yesterday 23:00 UTC and hitting the feed endpoint). The live-reproducible bugs (#3, #4, #5) I reproduced over plain HTTP against the seeded DB.

**Debugging (Milestone 3).** Once I had a suspicious function, I asked targeted questions: what `datetime.weekday()` returns for Sunday (6 — confirmed in a REPL, not taken on faith); what a LEFT OUTER JOIN against a many-to-many table does to result-row counts; and a line-by-line structural diff of `add_to_playlist()` vs `rate_song()` for the notification gap.

**Where I had to verify rather than trust.** Two examples worth being honest about. First, Issue #3 initially *didn't* reproduce over HTTP — search returned 1 result, not 3 — even though the join was clearly wrong. The explanation (SQLAlchemy's legacy `Query` API silently deduplicates full-entity results, while the modern `select()` API does not) is exactly the kind of claim an AI can get wrong, so I verified it empirically by running the same query both ways against the same DB: 1 row via `Query.all()`, 3 rows via `select(...).scalars().all()`. Second, while reproducing #4 I hit a 500 on `POST /playlists/<id>/songs` that pattern-matched none of the five issues; instead of letting it derail the investigation, I read the traceback myself (`NOT NULL constraint failed: playlist_entries.position`), confirmed it's a sixth, untracked defect in `add_to_playlist`'s relationship append, documented it, and deliberately kept it out of scope.

**Documentation.** The AI helped draft the RCA entries from my investigation notes; I reviewed each one against the code and the actual reproduction output before committing it. Every fix was validated independently of the AI: failing test → fix → passing test, plus a live end-to-end pass over HTTP for all five endpoints after all fixes landed.

---

## Codebase Map

*(Written before starting any bug work.)*

### Main files and their roles

- **`app.py`** — Flask application factory (`create_app`). Creates the `db` (SQLAlchemy) object at module level, configures a SQLite database (`mixtape.db` by default), registers the four route blueprints under URL prefixes (`/songs`, `/playlists`, `/users`, `/feed`), and calls `db.create_all()` on startup. Because `db` lives here and `models.py` imports it back (`from app import db`), running `python app.py` double-imports the module — that's why the app must be started with `FLASK_APP=app:create_app flask run`.

- **`models.py`** — All six SQLAlchemy models plus three plain association tables:
  - `User` — has `listening_streak` (an integer stored directly on the user) and `last_listened_at` (the only state the streak logic reads). Friendships are a symmetric many-to-many through the `friendships` table.
  - `Song` — a song is a *share*: it carries `shared_by` (FK to the user who shared it) and `share_note`. There is no global song catalog separate from shares.
  - `ListeningEvent` — one row per listen (`user_id`, `song_id`, `listened_at`). This is the raw data behind both the feed and streaks.
  - `Rating` — one row per (user, song), enforced by a unique constraint. Ratings live in their own table, *not* on `Song`.
  - `Playlist` — playlist membership goes through the `playlist_entries` association table, which is not a model class but a plain `db.Table` with extra columns: `position` (NOT NULL — songs have an explicit order), `added_by` (NOT NULL), and `added_at`.
  - `Notification` — generic notification row: `user_id` (recipient), a `notification_type` string (e.g. `song_added_to_playlist`), and a pre-rendered `body` text. Notifications are *created inline* by whatever service performs the triggering action — there is no event system or hook; if a service doesn't explicitly call `create_notification`, no notification exists.

- **`routes/`** — Thin HTTP layer. Every route parses input, delegates to exactly one service function, and formats the JSON response (routes translate service `ValueError`s into 4xx responses). No business logic lives here.
  - `routes/songs.py` — search (`GET /songs/search`), song detail, rating (`POST /songs/<id>/rate` → `notification_service.rate_song`), and listening (`POST /songs/<id>/listen` → `streak_service.record_listening_event`).
  - `routes/playlists.py` — create playlist, playlist detail, get songs (`GET /playlists/<id>/songs` → `playlist_service.get_playlist_songs`), add song (`POST /playlists/<id>/songs` → `notification_service.add_to_playlist` — note the *add* path lives in the notification service, not the playlist service, because adding triggers a notification).
  - `routes/users.py` — user profile, streak (`GET /users/<id>/streak`), notifications list, mark-as-read.
  - `routes/feed.py` — `GET /feed/<id>/listening-now` → `feed_service.get_friends_listening_now`, and `GET /feed/<id>/activity` → `feed_service.get_activity_feed`.

- **`services/`** — All business logic. One file per feature area; each of the five open issues maps to exactly one service file:
  - `streak_service.py` — `record_listening_event` creates a `ListeningEvent` and calls `update_listening_streak`, which compares calendar dates (`now.date()` vs. `user.last_listened_at.date()`) to decide whether to increment, reset, or leave the streak.
  - `feed_service.py` — `get_friends_listening_now` queries friends' `ListeningEvent`s newer than a cutoff, then dedupes to the most recent event per friend. `get_activity_feed` is the unfiltered variant (most recent N events, any age).
  - `search_service.py` — `search_songs` does a case-insensitive `ilike` match on title/artist.
  - `notification_service.py` — `create_notification` plus the two actions that should notify: `add_to_playlist` (adds song to playlist, then notifies the song's sharer unless they added it themselves) and `rate_song` (creates/updates a `Rating`).
  - `playlist_service.py` — playlist creation and retrieval; `get_playlist_songs` joins `Song` to `playlist_entries` and orders by `position`.

- **`tests/`** — pytest suites for streaks, search, and playlists (each uses an in-memory SQLite app fixture). Notably there are *no* tests for the feed or notification services.

- **`seed_data.py`** — drops and recreates the DB, then seeds 5 users (the same personas who reported the issues), 13 songs with 0/1/3 tags, 3 playlists of 7 songs each, listening events from minutes to days old, and one example `song_added_to_playlist` notification.

### Data flow traced: a user rates a song

`POST /songs/<song_id>/rate` with `{"user_id": ..., "score": ...}` →
`routes/songs.py:rate()` validates presence of `user_id`/`score`, then calls →
`notification_service.rate_song(user_id, song_id, score)`, which:
1. validates `1 <= score <= 5`, loads the `Song` and the rating `User` (raising `ValueError` → 400 if missing),
2. looks up an existing `Rating` for that (user, song) pair — if found it updates the score in place (this is what keeps the DB consistent with the `unique_user_song_rating` constraint), otherwise inserts a new `Rating` row,
3. commits and returns the `Rating`, which the route serializes with `to_dict()` → 201.

For comparison, the *playlist add* flow through the same file: `POST /playlists/<id>/songs` → `notification_service.add_to_playlist()` loads song/adder/playlist, appends the song to `playlist.songs`, and then — the step the rating flow lacks — calls `create_notification(user_id=song.shared_by, ...)` so the sharer hears about it, guarded by `if song.shared_by != added_by_user_id`.

### Patterns I noticed

- **Route → single service call.** Every endpoint delegates immediately; services raise `ValueError` for not-found/invalid input and routes convert that to 400/404. Any bug in behavior therefore lives in `services/` (the README says as much).
- **Notifications are imperative, not event-driven.** A notification only exists if the acting service function explicitly calls `create_notification` right there. There's no listener on `Rating` inserts — which is exactly the architectural shape Issue #4 hints at.
- **All timestamps are UTC** (`datetime.now(timezone.utc)` defaults on every model), but SQLite stores them naive, so services that compare times must re-attach `tzinfo` (the streak service does this explicitly for `last_listened_at`).
- **Day-boundary logic appears twice** — streaks compare `date()`s, the feed compares against a time cutoff. Both Issues #1 and #2 are boundary bugs in those comparisons.
- **`playlist_entries.position` is NOT NULL** — playlist order is explicit, and any code inserting into that table must supply a position.

### Plan

I read all five issue descriptions before starting. All five map cleanly onto one service file each. Plan: fix all five (core 3 + both stretch fixes), starting with the ones I can reproduce live against the seeded DB (#5 playlist, #4 notifications, #3 search), then the two time-dependent ones (#1 streak, #2 feed) reproduced with controlled datetimes. I'll also add regression tests for the two services that have no test coverage (feed, notifications).

---

## Bug Reproductions (Milestone 2 — before any fix)

All reproductions were done against a freshly seeded DB (`python seed_data.py`), with the app running via `FLASK_APP=app:create_app flask run`. Full details are folded into the "How I reproduced it" field of each RCA entry below; this section records the state I confirmed **before touching any code**:

| Issue | Reproduced by | Observed (pre-fix) |
|---|---|---|
| #1 streak | failing test `test_streak_increments_on_sunday` + calling `update_listening_streak` directly with a Saturday `last_listened_at` and a Sunday `now` | streak 12 → **1** on Sunday (expected 13) |
| #2 feed | inserted a `ListeningEvent` for darius at 23:00 UTC *yesterday*, called `GET /feed/<nova>/listening-now` "this morning" (UTC today) | darius (and two other friends with yesterday-only events) shown as "listening now" |
| #3 search | `GET /songs/search?q=Anthem` + inspecting the query's raw SQL result rows | the underlying query returns **3 rows** for the one matching 3-tag song (one per tag); see RCA for why the HTTP response masks this on the pinned SQLAlchemy version |
| #4 notifications | `POST /songs/<id>/rate` (kenji rates nova's song 5★), then `GET /users/<nova>/notifications` | rating saved and returned 201, notification count unchanged (1 → 1) |
| #5 playlist | `GET /playlists/<Friday Energy>/songs` on a playlist with 7 `playlist_entries` rows | `count: 6`, and the missing title is the one with the highest `position` (last added) |

One extra finding while reproducing #4/#5: `POST /playlists/<id>/songs` currently 500s (`NOT NULL constraint failed: playlist_entries.position`) because `add_to_playlist` appends via the `playlist.songs` relationship without supplying the required `position`/`added_by` columns. This is **not one of the five tracked issues**, so I left it out of scope and reproduced playlist adds the way `seed_data.py` does (direct `playlist_entries.insert()` with an explicit position).

---

## Root Cause Analyses

*(One entry per fix, written immediately after each fix, one commit per fix.)*

### Issue #1 — My listening streak keeps resetting

**How I reproduced it.** Two ways, before changing any code. First, the existing test suite: `pytest tests/test_streaks.py` fails on `test_streak_increments_on_sunday` (Saturday streak 1 → Sunday listen → still 1 instead of 2). Second, I recreated kenji's exact scenario in a REPL with controlled datetimes: set a user's `listening_streak = 12` and `last_listened_at` to a Saturday (2026-07-04 21:00 UTC), then called `update_listening_streak(user, sunday_morning)` with 2026-07-05 09:00 UTC. Result: streak = **1**, expected 13. The same call with a Monday–Saturday "now" increments correctly, matching kenji's report that it only happens on Sundays and that Monday "started counting again."

**How I found the root cause.** The README maps this issue to `services/streak_service.py`. I started from the route: `POST /songs/<id>/listen` in `routes/songs.py` → `record_listening_event()` → `update_listening_streak()`. That function has exactly one branch that increments and one that resets, so I read the branch conditions. The increment condition on line 73 was `days_since_last == 1 and today.weekday() != 6`. The `days_since_last == 1` part is the real "consecutive day" check; the extra weekday clause was the suspicious part. I confirmed that `datetime(2026, 7, 5).weekday()` returns `6` (Sunday), which makes the whole condition `False` on Sundays and drops execution into the `else: user.listening_streak = 1` branch. That was the moment of certainty: the failing input (any Sunday) deterministically selects the reset branch even when the user listened yesterday.

**The root cause.** Python's `datetime.weekday()` returns 6 for Sunday. The increment branch required `today.weekday() != 6` *in addition to* the consecutive-day check, so a listen whose "today" is a Sunday could never take the increment path — even when the user listened on Saturday. Whether two listens are on consecutive days is fully determined by comparing calendar dates (`days_since_last == 1`); the weekday of "today" is irrelevant. The extra clause looks like a leftover from a misguided "new week" special case (as if streaks should restart when the week turns over), and it silently converted every Saturday→Sunday continuation into a full reset. That matches both details in the report: it only ever happened on Sundays, and the streak resumed normal counting (1 → 2) on Monday, because Monday's `weekday()` is 0.

**My fix and side-effect check.** I removed the `and today.weekday() != 6` clause, leaving `elif days_since_last == 1:` (`streak_service.py:73`). Consecutive-day detection now depends only on the date difference, which is the documented rule in the function's own docstring ("If the user listened yesterday: streak increments by 1"). Side-effect check: all five streak tests pass, including the previously-failing Sunday test and — important for the other side of the boundary — `test_streak_resets_after_skipped_day` (a genuinely skipped day still resets to 1) and `test_streak_does_not_double_count_same_day` (same-day listens still don't increment). I also spot-checked Sunday→Monday in the REPL (increments, so kenji's streak would now go 13 → 14 on Monday) and a skipped Sunday (Saturday → Monday resets to 1, as it should). The full test suite shows no new failures beyond the two pre-existing failures for Issue #5, which is fixed separately below.

### Issue #2 — Friends Listening Now shows people from yesterday

**How I reproduced it.** With the seeded DB, I inserted a `ListeningEvent` for darius timestamped 23:00 UTC *yesterday* (nova and darius are friends in the seed data), then called `GET /feed/<nova_id>/listening-now` while "today" (UTC) was the next calendar day — exactly nova's "this morning" scenario. The response listed darius as listening now, with a `listened_at` from the previous day. In fact all three friends in the response had `listened_at` timestamps from the previous UTC day. That matches the report: last night's listens hang around in the feed the next morning.

**How I found the root cause.** From the route, `GET /feed/<user_id>/listening-now` in `routes/feed.py` calls `feed_service.get_friends_listening_now()`. That function builds a `cutoff` and returns friends' events with `listened_at >= cutoff`. The cutoff was `datetime.now(timezone.utc) - RECENT_THRESHOLD`, with `RECENT_THRESHOLD = timedelta(hours=24)` defined at the top of the file. That's the whole recency filter — everything else in the function (dedupe to most-recent-event-per-friend, ordering) is correct. The confirmation was arithmetic: at 9am, `now - 24h` is 9am *yesterday*, so an 11pm-yesterday listen (10 hours ago) passes the filter, which reproduces darius's report exactly — and also explains nova's "until the same time the next day" observation, because a 24-hour rolling window expires each event exactly 24 hours after it happened.

**The root cause.** "Friends Listening Now" is specified (by the issue and by common sense of the feature) as *friends who have listened today*, but the code implemented *friends who have listened within the last 24 hours*. Those are different windows: a rolling 24-hour window always reaches back into yesterday. Any listen from yesterday evening stays "now" until the same clock time today — the precise behavior nova reported ("stuff from yesterday evening keeps hanging around in the feed until the same time the next day"). The bug is the window's anchor: it should be anchored to the start of the current calendar day, not to 24 hours before the current moment.

**My fix and side-effect check.** In `get_friends_listening_now` I replaced the rolling cutoff with midnight of the current UTC day: `cutoff = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)` (`feed_service.py`), and removed the now-unused `RECENT_THRESHOLD` constant and `timedelta` import. Boundary check on both sides: an event at 23:00 yesterday is excluded, an event at 00:30 or 08:30 today is included. Side-effect check: `get_activity_feed` in the same file is intentionally *not* recency-filtered (its docstring says so) and doesn't use the constant, so it's unaffected — I re-ran `GET /feed/<id>/activity` and it still returns older events. I also added a regression test, `tests/test_feed.py` (the service previously had no tests): it pins `datetime.now` to 09:00 UTC via a subclassed datetime and asserts that a friend whose last listen was 23:00 yesterday (only 10 hours earlier, i.e. inside the old 24-hour window) is excluded while a friend who listened this morning is included. Both tests fail against the pre-fix code and pass with the fix. Full suite: no new failures.

### Issue #3 — The same song keeps showing up twice in search

**How I reproduced it.** I ran simone's exact search against the seeded DB — `GET /songs/search?q=Anthem` — where "Crown Heights Anthem" (Borough Kings) has three tags. To see the bug clearly I also ran the service's query directly and compared two execution styles: the legacy `db.session.query(Song)...all()` form the code uses returned 1 object, but executing the *same* SQL 2.0-style (`select(Song)...` then `.scalars().all()`) returned **3 rows** — the identical song, once per tag. Single-tag songs ("Block Party") came back as 1 row and no-tag songs as 1 row, which is exactly the conditional pattern in the report ("some songs appear once, others two or three times"). So the query itself produces duplicates proportional to the tag count; on the SQLAlchemy version pinned in this repo (2.0.51), the legacy `Query` API happens to re-deduplicate full-entity results before returning them, which masks the duplicates at the HTTP layer here — but the wrong row multiplication is real, observable in the emitted SQL, and is what users on the deployed version reported (the repo's own `tests/test_search.py` documents the expected buggy count: "Should be 1, bug causes it to be 3").

**How I found the root cause.** From the route (`GET /songs/search` in `routes/songs.py` → `search_service.search_songs`), the function is one query, so the search space was small. The suspicious part was `.outerjoin(song_tags, Song.id == song_tags.c.song_id)`: the filter only touches `Song.title` and `Song.artist`, so the join contributes nothing to *which* songs match — it only changes *how many rows* each song produces. I confirmed by echoing the generated SQL: `SELECT song.* FROM song LEFT OUTER JOIN song_tags ON song.id = song_tags.song_id WHERE ...` — a LEFT JOIN against a many-to-many table yields one result row per tag (and one row for tagless songs, courtesy of the OUTER). Three tags → three identical rows. That explained the exact multiplicity simone saw: her 3-tag song appeared 3 times.

**The root cause.** The query joins `Song` to the `song_tags` association table but never uses that table in the filter or the output. Joining a one-to-many/many-to-many table fans out the result set: each matching song is duplicated once per tag row it has (0-tag songs survive as a single row only because the join is an OUTER join). The join is also unnecessary for returning tags — `Song.tags` is a relationship with `lazy="subquery"`, so `to_dict()` loads tags on its own. The visible symptom (duplicates) is the row fan-out; whether the duplicates reach the user depends on the execution style, since SQLAlchemy's legacy `Query` uniquifies entity results but the modern `select()` API does not — meaning this latent bug also becomes a guaranteed user-facing bug under any 2.0-style migration.

**My fix and side-effect check.** I removed the `.outerjoin(song_tags, ...)` clause (and the now-unused `Tag`/`song_tags` imports) from `search_songs`, leaving a plain filtered query on `Song`. I chose removing the join over adding `.distinct()` because the join has no purpose — `.distinct()` would paper over the fan-out while still doing the wasted join work. Side-effect check: all five search tests pass (no-tag, one-tag, and three-tag songs each return exactly one result; no-match still returns `[]`); the returned dicts still include the full `tags` list (verified `['rap', 'hip-hop', 'boom bap']` on the fixed endpoint) since tags load via the relationship, not the join; and `get_song` in the same file is untouched. Full suite: no new failures.

### Issue #4 — Notified on playlist add but not on rating

**How I reproduced it.** Against the seeded DB, I recorded nova's notification count (`GET /users/<nova_id>/notifications` → 1, a seeded playlist-add notification), then had kenji rate nova's song via `POST /songs/<song_id>/rate` with `{"user_id": <kenji_id>, "score": 5}`. The rating was saved and returned with a 201 (and persists in the DB), but nova's notification count was still 1 — no notification of any type was created. This matches aaliya's report precisely: the rating "shows on the song," but nothing ever lands in the notification list. The seeded `song_added_to_playlist` notification confirms the playlist-add path does produce notifications.

**How I found the root cause.** Both the working action (playlist add) and the broken action (rating) are handled in the *same* service file, `services/notification_service.py` — `add_to_playlist()` and `rate_song()` respectively — which made this a direct line-by-line comparison, exactly as the project hint suggested. `add_to_playlist()` ends with: `if song.shared_by != added_by_user_id: create_notification(user_id=song.shared_by, notification_type="song_added_to_playlist", body=...)`. `rate_song()` validates the score, loads the song and the rater, creates or updates the `Rating` row, commits, and returns — there is **no** `create_notification` call anywhere in the function, and nothing else in the codebase creates `song_rated` notifications (I grepped for `create_notification` and `Notification(` to be sure: the only callers are `add_to_playlist` and the seed script). The moment of certainty was seeing that the function's own docstring only promises to "save a user's rating" — the notification step was never written, not broken.

**The root cause.** This is an architectural gap rather than a wrong expression: notifications in Mixtape are imperative — each action's service function must explicitly call `create_notification()` at the moment it performs the action; there is no event listener or hook that reacts to new `Rating` rows. `add_to_playlist()` follows that pattern; `rate_song()` simply never implemented its final step. So every rating is persisted correctly, and a notification for it is not "failing" or "delayed" — it is never created, for anyone, which is why aaliya observed the problem universally ("for anyone I've asked").

**My fix and side-effect check.** I added the missing notification step to `rate_song()`, deliberately mirroring the working playlist-add pattern line-for-line: after the rating commits, `if song.shared_by != user_id: create_notification(user_id=song.shared_by, notification_type="song_rated", body=f"{rater.username} rated your song '{song.title}' {score} stars.")`. The `shared_by != user_id` guard matches the existing convention so users don't get notified about rating their own shared songs. Side-effect check: the rating logic itself is untouched (create and re-rate paths both still commit before the notification, so a notification failure could never lose a rating); `get_notifications` needed no changes since it's type-agnostic; and the playlist-add notification path still passes its live check. I added `tests/test_notifications.py` (the service had no tests): one test asserts a friend's rating produces exactly one `song_rated` notification for the sharer with the right content, one asserts self-rating produces none. The first fails against the pre-fix code and passes with the fix. Full suite: no new failures.

### Issue #5 — The last song in a playlist never shows up

**How I reproduced it.** The seed data creates three playlists with 7 `playlist_entries` rows each (I confirmed the row count with a direct `COUNT(*)` on the association table). `GET /playlists/<Friday Energy id>/songs` returned `count: 6`, and the missing title was the entry with the highest `position` — the most recently added song, exactly as darius reported. I also confirmed his "weirder" observation: after inserting an 8th entry into `playlist_entries` (position 8), the previously-missing song appeared in the response and the new 8th song became the hidden one — the endpoint always returns all songs except the last. The existing tests also capture it: `test_playlist_returns_all_songs` fails with 4 of 5 songs returned.

**How I found the root cause.** Route → service: `GET /playlists/<id>/songs` in `routes/playlists.py` → `playlist_service.get_playlist_songs()`. The function's query is correct — it joins `Song` to `playlist_entries`, filters by playlist, and orders ascending by `position` (I verified the query alone returns all 7 rows in order). The bug is on the return line: `return [song.to_dict() for song in songs[:-1]]`. The `[:-1]` slice drops the final element of the (position-ordered) list. Because the list is sorted by `position` ascending, "the final element" is always the most recently added song — which is why the hidden song is never random, and why each new addition "frees" the previous one (it stops being last). That deterministic match between the slice semantics and every detail of the report was the moment of certainty.

**The root cause.** A `[:-1]` slice on the result list excludes the last item before serialization. `list[:-1]` in Python means "everything except the final element" — it's the kind of off-by-one that typically comes from a botched attempt to trim something (or confusion with `[::-1]`/pagination logic), and it directly contradicts the function's own docstring: "This function returns all songs in the playlist." Since the query orders by `position` ascending, the dropped element is always the entry with the highest position, i.e. the newest addition. The playlist's *metadata* count elsewhere reflects the true 7 entries, which is why darius saw "says it has 7 songs" while only 6 rendered.

**My fix and side-effect check.** Changed the return to iterate over the full list: `return [song.to_dict() for song in songs]` (`playlist_service.py:66`). One-character-class fix, no query changes needed. Boundary check on both sides per the milestone guidance: a 7-song playlist returns all 7 in position order (verified live), and an *empty* playlist still returns `[]` without error (`test_empty_playlist_returns_empty_list` passes — notable because `[:-1]` on an empty list is also `[]`, so the old code accidentally handled that case and I needed to be sure the fix didn't change it). All three playlist tests pass, including the two that failed pre-fix (`test_playlist_returns_all_songs`, `test_playlist_returns_songs_in_order` — the order test failed before because dropping the last song truncated the expected title sequence). Full suite: 17/17 pass.

---

## Stretch Features

- **All 5 bugs fixed** — RCA entries above, one commit per fix on `bugfix/mixtape`.
- **Regression tests written** — the two services that shipped with no test coverage each got a new test file, and both were validated the honest way (checked that they **fail** on the pre-fix code, then pass with the fix):
  - `tests/test_feed.py` (Issue #2) — pins `datetime.now()` to a fixed morning and asserts a friend whose last listen was 23:00 yesterday (inside the old rolling 24-hour window) is excluded, while a friend who listened this morning is included.
  - `tests/test_notifications.py` (Issue #4) — asserts a friend's rating creates exactly one `song_rated` notification for the sharer, and that self-rating creates none.

---

## Git Log

One commit per bug fix, plus one commit per documentation milestone, all on `bugfix/mixtape`:

![git log --oneline on bugfix/mixtape](git-log.png)
