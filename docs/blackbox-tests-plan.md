# Black-box tests for the stream reader

Branch `blackbox-tests`, on top of `stream-recovery` (the tests drive its
`open(url, freshUrl)`). The work happens in the session's worktree; this
plan is an untracked file there, and the brief names it by its full path.

The owner asked on 2026-11-28 for Python tests like the resolver's
(`C:\workspace\yt-dlp-resolver\tests\blackbox`). They are an addition: the
tests in `tests/` that `ctest` runs stay as they are.

## What they test, and what they cannot

`ChunkedSource` and `PcmResampler` are the bot's way onto the network for
audio, and no test reaches them today. The suite drives the two real classes
from outside, through a small command-line tool, against a server it runs
itself on 127.0.0.1. Nothing leaves the machine.

It replaces the harness that proved `stream-recovery`, which lives in a
scratch folder a cleanup can delete.

Out of reach, and left to the owner's runtime pass: Discord (a bot cannot
call another bot's slash commands), `DecoderWorker` and everything above it,
and YouTube itself. There is no live part.

## The reference is generated, so it is exact

The suite writes its own audio: 30 seconds of 48 kHz stereo 16-bit noise from
a fixed seed, as a WAV file, with Python's standard library. That is the
format the reader produces, so nothing is resampled and the PCM that comes
out can be compared with the samples that went in, byte for byte. No media
file enters the repository.

Checked on 2026-11-28 with the scratch harness, on the code of
`stream-recovery`:

- the whole file came back equal to the generated samples, in four requests:
  `0-262143`, `262144-2359295`, `2359296-4456447`, `4456448-5760043`. The
  second request starts at byte 262144, as the refused one in the bot's logs;
- a jump to 15 s came back as exactly the samples from 15.0000 s on;
- a stream lost after its first request gave 262,100 bytes, an exact prefix
  (262,144 less the WAV's 44-byte header);
- a refused range read on with a fresh url gave the whole file, exact.

## Files

1. `tests/blackbox/stream_probe.cpp`, new: the two classes behind a command
   line.
   ```
   stream_probe <url> <out.pcm> [--fresh=<url> | --fresh-empty] [--seek=<seconds>]
   ```
   - It opens `<url>` with `PcmResampler` (packets of 11520 bytes, dpp's
     size), asks for the jump before the run when told to, runs to the end
     and writes the PCM to `<out.pcm>`.
   - `--fresh=<url>` gives `open()` a `freshUrl` that answers that url;
     `--fresh-empty` one that answers nothing; neither gives none.
   - stdout: every log line of the reader as `log: <text>` (its own Qt
     message handler), `fresh url asked` each time the callback runs, and
     last one line
     `open=<Ok|OpenFailed|ReadFailed|NoAudio> run=<EndOfStream|ReadError|Stopped|none> bytes=<n> asked=<n>`.
   - Exit code 0 when it got that far, whatever the stream did; 2 for a bad
     command line. Anything else is the tool dying.

2. `tests/CMakeLists.txt`: the tool is built with the tests and is not a
   `ctest` test.
   ```cmake
   # What tests/blackbox drives: the stream reader behind a command line.
   add_executable(stream_probe QuietFailures.cpp blackbox/stream_probe.cpp
       ../Playback/PcmResampler.cpp ../Playback/ChunkedSource.cpp)
   target_include_directories(stream_probe PRIVATE "${CMAKE_SOURCE_DIR}/Playback"
       ${FFMPEG_INCLUDE_DIRS} "C:/vcpkg/installed/x64-windows/include")
   target_compile_options(stream_probe PRIVATE /utf-8 /we4715)
   target_link_libraries(stream_probe PRIVATE Qt${QT_VERSION_MAJOR}::Core
       FFmpeg::avcodec FFmpeg::avformat FFmpeg::avutil swresample)
   # Beside it, so that the suite can start it with no Qt on PATH.
   add_custom_command(TARGET stream_probe POST_BUILD
       COMMAND ${CMAKE_COMMAND} -E copy_if_different
           "$<TARGET_FILE:Qt${QT_VERSION_MAJOR}::Core>" "$<TARGET_FILE_DIR:stream_probe>")
   ```
   `QuietFailures.cpp` stands first, as in every test. vcpkg's own step puts
   the four FFmpeg DLLs beside it. Checked: with those and Qt's one DLL the
   harness starts with nothing but `System32` on `PATH`.

3. `tests/blackbox/`, the suite, laid out as the resolver's:
   - `server.py`, no pytest in it: a `ThreadingHTTPServer` on 127.0.0.1 and
     a port the system picks, in a thread of the test process. It serves the
     generated file with `Range` (206, `Content-Range`, `Content-Length`),
     keeps every request it got per path, and misbehaves by the path it is
     asked for: serve always; refuse always; refuse every request after the
     first K; refuse ranges that start in [A, B); end a range early N times;
     answer 500 for ranges in [A, B); serve another file of another size.
   - `probe.py`, no pytest in it: writes the WAV, runs the tool and reads
     its last line. A run gets 60 seconds and is killed after that; an exit
     code other than 0 fails the test with what the tool printed. Before the
     first run it sets the process's error mode
     (`SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX`),
     which the tool inherits: a tool that cannot load a DLL then fails with
     0xC0000135 instead of opening a window. Checked.
   - `conftest.py`: `--probe=PATH` (default `$BOT_STREAM_PROBE`); without
     one, or with a path that is no file, the run stops at once with one
     line saying where the build puts it. Session fixtures for the audio and
     the server.
   - `test_stream.py`: the cases below.
   - `requirements.txt`: `pytest>=7`.
   - `pytest.ini` at the repository's root, with the resolver's comment: it
     pins the rootdir, or `--probe=C:\...` moves it to the drive root.
   - `.gitignore` gains `.venv/`, `.pytest_cache/` and `__pycache__/`.

4. `README.md`, "Development": a paragraph after the one on `tests/`. What
   the black-box tests are, that `ctest` does not run them, and how to run
   them:
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r tests/blackbox/requirements.txt
   .venv\Scripts\python -m pytest tests/blackbox --probe=<build dir>\tests\stream_probe.exe
   ```

## The cases

Every case compares the PCM with the generated samples, and looks at the
requests the server got.

A stream that is never refused:

1. the whole file: `Ok`, `EndOfStream`, the PCM the samples; the first
   request asks for 256 KB, every later one starts where the one before
   ended and asks for at most 2 MB, and each names its end;
2. a jump to 15 s: the PCM the samples from 15 s on;
3. with a fresh url on offer: as case 1, the callback never runs and the
   fresh url gets no request.

A refusal that is read on:

4. the url serves its first request and refuses the rest, as YouTube does:
   the PCM the samples, asked once, the log says
   `Refused at byte 262144 - reading on with a fresh url`;
5. a range deep in the file refused: the same, at its byte;
6. the range a jump lands in refused: the PCM of case 2, asked once.

A refusal that stays a loss:

7. the fresh url refused too: `ReadError`, asked once, the PCM the first
   262,100 bytes of the samples;
8. the fresh url another file: the same, and the log says
   `The fresh url is another file`;
9. the callback answers nothing: the same, and the log says `No fresh url`;
10. no callback: `ReadError`, the same PCM, as before `stream-recovery`;
11. the very first range refused: `OpenFailed`, never asked;
12. once a song: the fresh url serves the refused range and refuses the
    next: `ReadError`, asked once, the PCM up to that second refusal;
16. the fresh url is the same file but its answer names no size:
    `ReadError`, asked once, the PCM the first 262,100 bytes, and the log
    says `The fresh url is another file`. Added on 2026-11-28, after the
    review of `stream-recovery` proposed trusting such a url: a fresh url is
    read only once it has shown itself to be the same file, and an answer
    without a size shows nothing. A copy of the tool that trusts it must
    fail this case alone.

What the reader did before, pinned now:

13. a range that ends early once: fetched again, the PCM the samples, the
    log says `ended early, retrying`;
14. a range that ends early every time: `ReadError`, the PCM what came
    before it, and the range was asked for three times or more;
15. a server error that is no 403: `ReadError`, the callback never runs.

A case that does not behave as written here is reported, not bent.

## Known, and left as it is

- WAV is not what YouTube serves. The ranges, the retries and the fresh url
  do not depend on the format; a WebM's index and its seeking are not
  exercised.
- `DecoderWorker::freshUrl()` stays untested: its 10 seconds, the stop and
  the write into the song need a voice session.
- The suite is run by hand. The bot has no build on GitHub.
- The tool copies Qt's debug DLL into the tests' folder of the build tree,
  about as the build copies `dpp.dll` beside the bot.

## Rules

Comments only where really necessary and really short (the why, never the
what); code that reads like its surroundings; C++17. The Python reads like
the resolver's suite: a module docstring that says what the file is for,
type hints, nothing outside the standard library but pytest. Commit messages
= short header + `*` bullets, one line each, ending with the coding model's
co-author trailer. Files staged by name. Nothing pushed. Nothing added or
changed under `docs/`. `token.json` is never read, printed, copied or
touched. The bot is never started, stopped or killed. FFmpeg, DPP and the
ytres checkout untouched. Zero warnings. History is linear: no merge commits.

No program opens a window on this PC, and nothing listens on any address but
127.0.0.1. pytest is not installed into the machine's Python: the suite is
run with the resolver's virtual environment
(`C:\workspace\yt-dlp-resolver\.venv\Scripts\python.exe`), in which nothing
is installed or changed.

Commits, each building with all 15 `ctest` tests passing: (1) the tool and
its build; (2) the suite, `pytest.ini`, `.gitignore` and the README.

## Checks

- Build everything, zero warnings; `ctest`: 15 pass, and `stream_probe` is
  not among them.
- The suite: all cases pass, twice in a row, in well under a minute. No
  process is left afterwards.
- The suite has teeth. Outside the repository, a copy of the tool built
  from a `ChunkedSource.cpp` with the 403 branch taken out must fail every
  case that needs the fresh url asked for (4 to 9 and 12) and pass the
  rest; one with the size check taken out must fail case 8 alone. (This
  plan first named only 4, 5, 6 and 12 for the first copy; 7, 8 and 9
  require the callback to have run once, so they fail with it too.)
- The tool alone: started with nothing but `System32` on `PATH`, it prints
  its usage and exits with 2.
- Result, 2026-11-28: the build has 135 steps and no warning, `ctest` passes
  15, and the suite passes 16 of 16 twice, in about 3 seconds. The copy
  without the 403 branch fails cases 4 to 9 and 12, the copy without the
  size check fails case 8 alone, and a copy that trusts a url without a
  size fails case 16 alone.
- Case 16 first asked for an answer with no size header at all. FFmpeg
  refuses an answer at an offset that has no `Content-Range` before the
  reader's check is reached, so the real tool and the trusting copy failed
  alike. The server's `no-size` rule therefore names the range and leaves
  out only the total.
