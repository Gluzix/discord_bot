# ytres resolves by default, yt-dlp stays

Branch `ytres-resolver` off origin/master (e3aef18). The work happens in the
session's worktree; this plan is an untracked file there, and the brief names
it by its full path.

The bot gets a second resolver behind `IMediaResolver`: the ytres library
(`C:\workspace\yt-dlp-resolver`, master 22cb7e7), which asks YouTube from
inside the bot's process. yt-dlp is not replaced. By default ytres resolves,
and what it has no answer for goes to yt-dlp. Started with
`BOT_YT_DLP_ONLY=1`, the bot resolves with yt-dlp alone, exactly as today.

## Decided by the owner, 2026-11-28

1. **ytres by default, a flag for yt-dlp instead**, and in the default mode
   a question ytres has no answer for goes on to yt-dlp. ytres refuses by
   design some things the bot does today. A mix (`list=RD...`) is the plain
   case: `/playlist` on a mix link would answer "empty" without the
   hand-over.
2. **The flag is an environment variable**, `BOT_YT_DLP_ONLY=1`, as the
   bot's other switches are (`BOT_STAY_WHEN_ALONE`, `YT_DLP_PATH`).
3. **The library arrives as DPP does**: its checkout sits next to this
   repository and the CMake file points there. It is built with the bot, and
   there is no option to build without it. Its two dependencies come from
   the vcpkg that already provides FFmpeg (see Prerequisites).

## After

```
IMediaResolver
 ├─ FallbackResolver      asks the first, then the second       (default)
 │    ├─ YtresResolver    the ytres library, in this process
 │    └─ YtDlpResolver    as today
 └─ YtDlpResolver         alone, with BOT_YT_DLP_ONLY=1
```

No caller changes: `PlaybackController`, `ResolverWorker`, `DecoderWorker`
and `PlaylistCommand` keep asking an `IMediaResolver`.

## Prerequisites, on the owner's machine

- `C:\workspace\yt-dlp-resolver` checked out, on master.
- Once: `vcpkg install "curl[core,ssl]:x64-windows" nlohmann-json:x64-windows`.
  Done on 2026-11-28, from vcpkg's cache: the resolver's own build keeps
  its packages inside its build folder, and the bot's build reads
  `C:\vcpkg\installed`, where they were missing. On Windows this curl uses
  Windows' own TLS (Schannel), so no second OpenSSL arrives next to DPP's.

## Files

1. `CMakeLists.txt`, after the `dpp` target:
   ```cmake
   # ytres resolves YouTube in this process. It is built from its checkout
   # next to this repository, as dpp is taken from its package there.
   function(add_ytres)
       # No Qt code in there, and its tests are not this build's.
       set(CMAKE_AUTOMOC OFF)
       set(CMAKE_AUTOUIC OFF)
       set(CMAKE_AUTORCC OFF)
       set(YTRES_TESTS OFF)
       # It asks for /W4 itself; beside CMake's /W3, cl warns on every file.
       string(REPLACE "/W3" "" CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS}")
       add_subdirectory("${CMAKE_SOURCE_DIR}/../yt-dlp-resolver" ytres EXCLUDE_FROM_ALL)
   endfunction()
   add_ytres()
   ```
   The block is used exactly as it stands: the plan's check built it (see
   Checks). The function keeps all five settings to the library; the bot's
   own targets keep `/W3` and AUTOMOC. `ytres` joins
   `target_link_libraries(discord_bot ...)`, and the four new files join the
   list after `Resolver/YtDlpResolver`. `EXCLUDE_FROM_ALL` keeps `ytres_cli`
   out of the build; vcpkg's own step copies `libcurl-d.dll` and
   `zlibd1.dll` beside the executables.

2. `Resolver/FallbackResolver.h/.cpp`, new. No Qt, no logging.
   ```cpp
   // Asks one resolver and hands what it cannot answer to another.
   // =======================================================
   // Rules:
   // - No answer means no direct url, or no playlist entry: resolveMedia()
   //   and listPlaylist() then return what the second resolver says,
   //   timedOut included.
   // - A cancelled resolve is no failure: resolveMedia() asks the second
   //   resolver only while the caller still wants the result.
   // =======================================================
   class FallbackResolver : public IMediaResolver
   {
   public:
       FallbackResolver(std::shared_ptr<IMediaResolver> first_, std::shared_ptr<IMediaResolver> second_);

       ResolvedMedia resolveMedia(const std::string &target, const CancelCheck &cancelled) override;
       PlaylistListing listPlaylist(const std::string &playlistUrl, size_t maxEntries) override;

   private:
       std::shared_ptr<IMediaResolver> first;
       std::shared_ptr<IMediaResolver> second;
   };
   ```
   - `resolveMedia()`: the first resolver's answer when it has a direct url,
     or when `cancelled` is set and says true; else the second's, asked with
     the same target and the same check.
   - `listPlaylist()`: the first resolver's listing when it has an entry;
     else the second's, whole.

3. `Resolver/YtresResolver.h/.cpp`, new. The only files that include
   `<ytres/ytres.h>` and `<ytres/http.h>`.
   ```cpp
   // Resolves with the ytres library: YouTube is asked from this process.
   // =======================================================
   // Rules:
   // - Anything the library reports but Ok is no answer here (no direct url,
   //   no entries), in resolveMedia() and listPlaylist(): FallbackResolver
   //   hands such a question to yt-dlp.
   // - The library resolves neither a live stream nor a scheduled one, so a
   //   search plays its first result that is neither (firstVideoId()).
   // =======================================================
   class YtresResolver : public IMediaResolver
   {
   public:
       // http carries the library's requests; null means its own libcurl.
       explicit YtresResolver(std::shared_ptr<ytres::HttpClient> http = nullptr);

       ResolvedMedia resolveMedia(const std::string &target, const CancelCheck &cancelled) override;
       PlaylistListing listPlaylist(const std::string &playlistUrl, size_t maxEntries) override;

   private:
       // The id of the first search result that can be played; empty when
       // there is none.
       std::string firstVideoId(const std::string &query, const CancelCheck &cancelled);

       ytres::Resolver resolver;

       static constexpr size_t SEARCH_RESULTS = 5;
       static const std::string SEARCH_PREFIX; // "ytsearch1:", as YtDlpResolver's
   };
   ```
   - The constructor builds `ytres::Resolver::Options` with `http` and a
     `log` callback, everything else the library's default (the `visionos`
     client, English, 10 s a request, 30 s a call). The callback prints each
     line as `ytres: <text>` with `noquote()`: Debug through `qDebug()`, Info
     `qInfo()`, Warning `qWarning()`, Error `qCritical()`. It runs on
     whichever thread resolves; Qt's logging takes that.
   - `resolveMedia()`: a target that starts with `SEARCH_PREFIX` first
     becomes a video id through `firstVideoId()` (empty: no answer). Then
     `resolver.resolve(video, request)` with the caller's check in
     `request.cancelled`. Ok and `bestAudio()` present: title, page url and
     that format's url. Ok without an audio-only format: no answer, logged
     as `ytres found no audio-only format for <target>`.
   - `firstVideoId()`: `resolver.search(query, SEARCH_RESULTS, request)`, the
     same check; the first result with neither `isLive` nor `isUpcoming`.
     None: `ytres search found no video to play`.
   - `listPlaylist()`: `resolver.playlist(playlistUrl, maxEntries)`. Ok: the
     title, `totalCount` and one entry per video, `ytres::watchUrl(videoId)`
     and its title. Not Ok: no entries, and `timedOut` when the code is
     `Timeout`. A mix comes back `BadInput` from the library without a
     request; that is the hand-over's plainest case.
   - A failure is logged once, through `qDebug().noquote()`:
     `ytres could not resolve <target>: <Code>: <message>` (`search for
     <query>`, `list <url>` for the other two). `<Code>` is the enum's name,
     from a local table as in the library's `cli/main.cpp`. `Cancelled` logs
     nothing.

4. `Commands/CommandHandler.cpp`, `prepare()`:
   ```cpp
   auto ytDlp = std::make_shared<YtDlpResolver>(std::make_shared<WindowsProcessRunner>(), YtDlpResolver::programFromEnvironment());
   if (qEnvironmentVariable("BOT_YT_DLP_ONLY") == QLatin1String("1")) {
       qDebug() << "BOT_YT_DLP_ONLY=1 - yt-dlp alone resolves the songs";
       resolver = ytDlp;
   } else {
       resolver = std::make_shared<FallbackResolver>(std::make_shared<YtresResolver>(), ytDlp);
   }
   ```
   Read once, at startup, as `BOT_STAY_WHEN_ALONE` is. Nothing else in the
   class changes.

5. Tests, in `tests/CMakeLists.txt`:
   ```cmake
   add_bot_test(FallbackResolverTest FallbackResolverTest.cpp Check.h ../Resolver/FallbackResolver.cpp)
   add_bot_test(YtresResolverTest YtresResolverTest.cpp Check.h ../Resolver/YtresResolver.cpp)
   target_link_libraries(YtresResolverTest PRIVATE ytres Qt${QT_VERSION_MAJOR}::Core)
   target_compile_definitions(YtresResolverTest PRIVATE
       YTRES_FIXTURES="${CMAKE_SOURCE_DIR}/../yt-dlp-resolver/tests/fixtures")
   # after set(QT_PATH ...)
   set_tests_properties(YtresResolverTest PROPERTIES ENVIRONMENT_MODIFICATION "${QT_PATH}")
   ```
   - `tests/FallbackResolverTest.cpp` (two scripted `IMediaResolver`s that
     record what they were asked): an answer from the first, the second not
     asked; no answer, the second asked with the same target and check, its
     answer returned; no answer and cancelled, the second not asked; a
     listing from the first; an empty one, the second's returned; an empty
     one that timed out, the second still asked and its `timedOut` kept.
   - `tests/YtresResolverTest.cpp`: offline. A small `ytres::HttpClient` of
     its own answers by url (`/youtubei/v1/player`, `/search`, `/browse`,
     anything else the watch page) from the library's recorded fixtures and
     keeps the requests. A link (`player_dQw4w9WgXcQ.json`): the title, the
     page url, a direct url that carries `itag=251`. A cancelled resolve:
     nothing, no request, no `ytres could not` line. A video that does not
     exist (`player_unavailable.json`): nothing, and the log line names
     `Unavailable`. A search (`search_videos.json`): the player is asked for
     `MxWXAIWsppY`, the first video past the channel; only that request is
     checked, because the library refuses a recorded answer about another
     video. A search of live streams only (`search_live.json`): nothing, and
     no player request. A search that found nothing (`search_empty.json`):
     nothing. A playlist (`playlist_small.json`): its title, 7 as the count,
     7 entries with watch urls and titles. A playlist that does not exist
     (`playlist_missing.json`): no entries, no timeout. A mix link: no
     entries and no request. A browse request that times out: `timedOut`.

6. `README.md`: the opening line and "How it works" (diagram and the
   resolver bullet) say that ytres resolves in-process and yt-dlp takes what
   it cannot; Requirements gain the ytres checkout next to the repository
   and the vcpkg line above, and keep yt-dlp, now as the second resolver;
   the behaviours list gains `BOT_YT_DLP_ONLY=1`; the test sentence lists
   the two new tests.

## What changes for the running bot

With `BOT_YT_DLP_ONLY=1`: nothing. In the default mode:

- A song that ytres resolves starts no yt-dlp process. The library's README
  gives about 150 ms for a resolve once it is warm; that is not measured in
  the bot.
- A title search asks YouTube's search directly. Its first video is usually
  yt-dlp's, not always.
- `/playlist` takes the first 100 videos that can be listed. yt-dlp takes
  the first 100 places and then drops the private and deleted ones.
- What ytres has no answer for takes the time ytres spent, then goes the
  way it goes today. The log shows why in one `ytres could not ...` line.
- Two more DLLs sit beside the exe: `libcurl-d.dll` and `zlibd1.dll`.

Replies, error messages and the queue are untouched.

## Known, and left as it is

- A stream url the library hands out but YouTube then refuses is not caught:
  the song fails on opening, as a bad url from yt-dlp does today.
  `BOT_YT_DLP_ONLY=1` is the way out until the library is fixed.
- No pause after a bot check: each song costs one failed try while YouTube
  keeps checking. The same flag ends it.
- The library's error codes stay in the log. Users still read "Couldn't get
  the audio from that link :(".
- `VideoInfo::expiresAtUnix` is not used; the bot's own freshness window
  stays.
- When the network is down, the failure message comes later than today by
  the library's 30 s a call at most.
- The bot builds against whatever is checked out in `..\yt-dlp-resolver`;
  nothing pins a version.
- A Release build would bring vcpkg's `zlib1.dll` beside DPP's file of the
  same name; not looked at.

## Rules

Comments only where really necessary and really short (the why, never the
what); a fact the code cannot show goes into the rules block at the top of
the class header, each bullet naming the function that enforces it. Code
that reads like its surroundings. C++17. Commit messages = short header +
`*` bullets, one line each, ending with the coding model's co-author
trailer. Files staged by name. Nothing pushed. Nothing added or changed under
`docs/`. `token.json` is never read, printed, copied or touched. The bot is
never started, stopped or killed. DPP and the ytres checkout untouched.
Zero warnings. History is linear: no merge commits.

Commits, each building and passing on its own: (1) `FallbackResolver` with
its test; (2) the library in the build, `YtresResolver` with its test; (3)
the wiring in `CommandHandler`, the flag, the README.

## Checks

- Done before the code was written, by the plan's check, in a scratch
  project outside the repository with the bot's toolchain settings (Ninja,
  Debug, Qt 6.10.2, vcpkg, AUTOMOC on at the top): item 1's block
  configured without a warning and found curl and nlohmann-json in
  `C:\vcpkg\installed`; the library's ten sources compiled; `ytres_cli` and
  the library's tests were not built; there was no `ytres_autogen`; the two
  DLLs landed beside an executable at the top and beside one in a `tests`
  subdirectory; and that one passed under `ctest` with only Qt's `bin`
  added to `PATH`. In it the library answered a mix link with `BadInput`
  and a cancelled resolve with `Cancelled`, each without a request.
- What the check changed: without the `/W3` line, cl gave warning D9025 for
  every source of the library. With it there is none, and a target outside
  the function keeps `/W3`.
- Not checked: the block inside the bot's own build, and anything against
  live YouTube. The first comes with commit (2), the second is the owner's.
- A test that reads log lines installs its own Qt message handler, as
  `YtDlpResolverTest` does: with stderr on a pipe Qt writes nowhere a test
  can see.
- Build everything after each commit (bot and tests), zero warnings.
- `ctest`: all tests pass, the two new ones included.
- Owner's runtime pass, default mode: `/play` with a link; `/play` with a
  two-word title and one with Polish letters; a queued song that starts
  without a pause; a skip while "Looking for your song..." shows;
  `/playlist` with a playlist; `/playlist` with a mix link (the log shows
  `ytres could not list ...: BadInput`, and the mix is queued by yt-dlp).
  Then once with `BOT_YT_DLP_ONLY=1`: the start-up line shows, `/play`
  works, and the log has no `ytres` line.
