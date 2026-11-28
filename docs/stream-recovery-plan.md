# A refused stream is read on with a fresh url

Branch `stream-recovery`, on top of `ytres-resolver` (both add a line to the
README's behaviour list; no code overlaps). The work happens in the session's
worktree; this plan is an untracked file there, and the brief names it by its
full path.

It replaces the decision of `docs/stream-refresh-plan.md` ("no retry, no url
refresh"): the owner asked on 2026-11-28 that a lost song be picked up where
it was lost, and that the change touch nothing else, because the case is too
rare to be tested by use.

## The problem, from the logs

YouTube refuses a song's second range request with 403 Forbidden. In the logs
that count songs it happened to 7 of 103 (2026-09-23 to 2026-11-20), every
time the same way:

```
[decoder] Playing <title> - <page>
[decoder] Chunk fetch at 262144 failed: Server returned 403 Forbidden (access denied)
```

- The refusal comes 0.1 s after the song starts. The first 256 KB are in
  hand by then, about 14 seconds of audio, and that is what the listener
  hears before "Lost the audio stream for that song - moving on!".
- It is always the second request, never deeper into a song. A jump on such
  a song is refused too (2026-09-22, byte 551384).
- deno has been installed since 2026-09-19; the refusals went on.
- A fresh url works: on 2026-09-23 a lost song was asked for again nine
  seconds later, got a new url and played through, jumps past the 14
  seconds included.

A live probe on 2026-11-28 resolved 24 songs from those logs with yt-dlp
(2026.08.19) and 8 of them with `ytres_cli` too, and asked each url for the
bot's two ranges:

- None of the 32 urls was refused, so the refusal cannot be provoked on
  demand and its cause stays unknown.
- Every url was YouTube's `VISIONOS` client and itag 251, from yt-dlp and
  from ytres alike. The suspicion in `docs/stream-refresh-plan.md`, a
  fallback client of yt-dlp's, found no support, and resolving with ytres
  is no reason to expect fewer refusals.
- For all 8 songs resolved both ways the two urls named the same file: the
  same size and the same modification stamp.

## The change

The bot learns of the loss while it still holds 14 seconds of audio, so it
does not replay anything. `ChunkedSource` asks for a fresh url at the moment
a range is refused and fetches the same range again. The demuxer never sees
an error; the listener hears nothing.

## What keeps it away from everything else

1. **It only runs where the song is lost today.** The new code is reached by
   one condition: the server answered 403 to a stream that had already
   given data. Today that state always ends the song.
2. **A healthy song runs one new statement while it plays**:
   `if (urlUnproven)`, false, once per attempt of a chunk fetch. Once per
   song, when the stream is opened, the callback is made and handed down to
   the source, which stores it and never calls it. No other line a healthy
   song executes is new or changed.
3. **Whatever goes wrong in the new code ends in today's path**: no fresh
   url, another file, a second refusal or a stop all return through the
   same `return false` as now.
4. **Once per song, and at most 10 seconds.** The audio in hand covers that,
   so the worst case still sounds like today: the song ends with the
   message.
5. **Only the same file is read on**: the fresh url's first answer must
   report the total size the old url reported.
6. **A refusal of the very first range stays as it is** (`OpenFailed`, the
   failure streak): nothing of that song was heard, and nothing is in hand
   to compare a fresh url with.

## Files

1. `Playback/ChunkedSource.h/.cpp`:
   ```cpp
   // Returns a fresh url for the same media; empty when there is none.
   using FreshUrl = std::function<std::string()>;

   explicit ChunkedSource(std::string url_, FreshUrl freshUrl_ = {});
   ```
   ```cpp
   private:
       // True when url was replaced and the refused fetch is worth repeating.
       bool takeFreshUrl(int64_t offset);

       FreshUrl freshUrl;
       bool refreshed{false};   // once a song
       bool urlUnproven{false}; // fresh, and not yet seen to be the same file
   ```
   - `fetchChunkAt()`, where `avio_open2()` fails, after the existing log
     line and before the `return false`:
     ```cpp
     if (errorCode == AVERROR_HTTP_FORBIDDEN && takeFreshUrl(offset)) {
         attempt = -1; // the fetch starts over, with all its attempts
         continue;
     }
     ```
   - `fetchChunkAt()`, after the block that sets `fileSize`:
     ```cpp
     if (urlUnproven) {
         const int64_t reported = avio_size(http);
         if (reported != fileSize) {
             qDebug() << "The fresh url is another file (" << reported << "bytes, not" << fileSize
                      << ") - the stream is lost";
             avio_closep(&http);
             return false;
         }
         urlUnproven = false;
     }
     ```
     A url that failed this stays unproven, so no later call reads from it.
   - `takeFreshUrl()`:
     ```cpp
     bool ChunkedSource::takeFreshUrl(int64_t offset)
     {
         if (!freshUrl || refreshed || fileSize < 0) {
             return false;
         }
         refreshed = true;
         std::string fresh = freshUrl();
         if (fresh.empty()) {
             qDebug() << "No fresh url - the stream is lost";
             return false;
         }
         url = std::move(fresh);
         urlUnproven = true;
         qDebug() << "Refused at byte" << offset << "- reading on with a fresh url";
         return true;
     }
     ```
   - Rules block, one more bullet: a range refused with 403 is fetched again
     with a fresh url, once a song and only on a stream that has given data
     (`takeFreshUrl()`), and the fresh url is read only once it reports the
     old one's total size, because the demuxer must get the same file's
     bytes (`fetchChunkAt()`).
   - `<functional>` joins the header's includes.

2. `Playback/PcmResampler.h/.cpp`: `open()` takes the callback and hands it
   to the source, and does nothing else with it.
   ```cpp
   using FreshUrl = std::function<std::string()>;
   Result open(const std::string &directUrl, FreshUrl freshUrl = {});
   ```
   `source = std::make_unique<ChunkedSource>(directUrl, std::move(freshUrl));`
   The comment above `open()` gains one sentence: freshUrl is asked, from
   inside a read, when the server refuses a stream it had been serving.

3. `Playback/DecoderWorker.h/.cpp`:
   - `run()`: `resampler.open(media.directUrl, [this] { return freshUrl(); })`.
   - New private `std::string freshUrl();`, with
     `constexpr std::chrono::seconds REFRESH_WITHIN(10);` beside
     `FRESH_FOR_SECONDS`:
     ```cpp
     std::string DecoderWorker::freshUrl()
     {
         const std::string again = song.webpageUrl.empty() ? song.target : song.webpageUrl;
         const auto giveUpAt = std::chrono::steady_clock::now() + REFRESH_WITHIN;
         ResolvedMedia media = resolver.resolveMedia(again, [this, giveUpAt] {
             return !buffer.running() || std::chrono::steady_clock::now() >= giveUpAt;
         });
         if (media.directUrl.empty()) {
             return {};
         }
         song.directUrl = media.directUrl;
         song.resolvedAtSeconds = static_cast<int64_t>(time(nullptr));
         return media.directUrl;
     }
     ```
   - `decode()`: the lost-stream announcement gets one more condition,
     `buffer.running()`, after the `ReadError` test. A song stopped while
     `freshUrl()` was resolving ends in a read error too, and that one is
     not a lost stream.
   - Rules block, two bullets: `freshUrl()` runs on the decoder thread from
     inside a read of the stream, holds no lock, resolves by the song's
     page (a search could find another video the second time) and gives up
     after `REFRESH_WITHIN`, which the audio in hand covers; and `decode()`
     announces no lost stream for a song that is no longer running.

4. `README.md`, behaviour list, after "A network outage doesn't eat the
   queue": **A refused stream is read on.** When YouTube refuses a part of a
   song that is already playing, the bot gets a fresh stream url and carries
   on from the same byte, so nothing is heard. If that fails, it says so and
   moves on.

Nothing else changes: not `PcmBuffer`, the sender, the queue, seeking or
`Messages.h`.

## What changes for the running bot

- A song whose stream is refused after it started plays on. The log shows
  the refusal, the resolve and `Refused at byte <n> - reading on with a
  fresh url`.
- The resolve takes what a resolve takes (ytres about 0.2 s, yt-dlp 2 to 3
  s), and never more than 10 s.
- A url that expired while a song was paused for hours is refused with 403
  as well, and is read on the same way.
- A loop replay of such a song starts from the fresh url: `freshUrl()`
  writes it into the song, as `mediaToPlay()` does after its own resolve.
- A song skipped or stopped at the very moment its stream fails gets no
  "Lost the audio stream" message any more.
- No fresh url within 10 s, another file, or a refusal of the fresh url:
  the message, as today.

## Known, and left as it is

- The cause of the refusals stays unknown.
- Whether YouTube takes the fresh url cannot be forced; only the logs of
  normal use will show how often the song is saved.
- The fresh url comes from the same resolvers, and both pose as the same
  YouTube client. Should fresh urls be refused as well, the song is lost as
  today, and no switch changes that.
- Only 403 is answered this way. A network failure ends the stream as today.
- Same file means same total size. Two different files of one size would be
  spliced; for two encodings of one song that is not a real risk.
- No test in `tests/`: `ChunkedSource` needs FFmpeg and a server. The check
  below is a harness outside the repository, as for `stream-lost-message`.

## Rules

Comments only where really necessary and really short (the why, never the
what); a fact the code cannot show goes into the rules block at the top of
the class header, each bullet naming the function that enforces it. Code
that reads like its surroundings. C++17. Commit messages = short header +
`*` bullets, one line each, ending with the coding model's co-author
trailer. Files staged by name. Nothing pushed. Nothing added or changed under
`docs/`. `token.json` is never read, printed, copied or touched. The bot is
never started, stopped or killed. FFmpeg, DPP and the ytres checkout
untouched. Zero warnings. History is linear: no merge commits.

No program opens a window on this PC: every program built for the check
switches the debug runtime's dialogs off first (the calls of
`tests/QuietFailures.cpp`, plus `SetErrorMode`), runs with a time limit, and
the local server listens on 127.0.0.1 only and is ended when the check is
over.

One commit: the three classes and the README.

## Checks

- Build everything (bot and tests), zero warnings; `ctest`: all 15 pass.
- A harness in the scratchpad, never in the repository. A small local HTTP
  server honours `Range`, refuses on command and writes down every request
  it gets. The harness decodes `C:\workspace\wash-it-all-away.mp3` from it
  through the real `Playback/PcmResampler.cpp` and
  `Playback/ChunkedSource.cpp` (FFmpeg, Qt), and is built twice: from the
  sources of `ytres-resolver` (old) and of this branch (new).
- **Nothing else is affected**, old against new on a stream that is never
  refused:
  1. the whole file: the same PCM byte for byte, and the same requests in
     the same order;
  2. with a jump to the middle requested before the run: the same again;
  3. new, with a `freshUrl` given: the same once more, and it is never
     asked.
- **The refusal**, new only:
  4. the url serves its first request and refuses every later one, the
     fresh url good: `EndOfStream`, the PCM of the straight decode byte for
     byte, `freshUrl` asked once;
  5. a range deep in the file refused: the same;
  6. the range a jump lands in refused: the PCM of case 2;
  7. the fresh url refused too: `ReadError`, asked once, the PCM what old
     gives for the same loss;
  8. the fresh url another file (another size): `ReadError`, asked once,
     the PCM what old gives for the same loss, so no byte of the other file
     reached the decoder;
  9. `freshUrl` answers empty: `ReadError`, asked once, the same PCM;
  10. no `freshUrl` given: `ReadError`, PCM and requests as old;
  11. the very first range refused: `open()` fails as old does, `freshUrl`
      never asked.
- Result, 2026-11-28: all eleven pass, run by the coder and again by the
  orchestrator (`python run_all.py` in the harness folder). In cases 1 and
  2 old and new gave the same 44,468,192 and 22,234,228 bytes of PCM and the
  same seven requests in the same order.
- Two things the cases showed. A lost stream's PCM is not a byte-exact
  prefix of the straight decode, in old as in new: the last 42 bytes are
  the resampler's drain. And on this mp3 the second request is FFmpeg's
  read of the tag at the file's end, inside `open()`, so case 4 takes its
  fresh url there and case 5 inside `run()`.
- Not covered by the harness: `DecoderWorker::freshUrl()` itself (its 10
  second limit, the stop, the write into the song). It needs a voice
  session; it was reviewed line by line instead.
- Owner's part: nothing can provoke the refusal on demand. Over the next
  weeks the log should show `Refused at byte ...` lines where it showed
  `The audio stream died mid-song` before.
