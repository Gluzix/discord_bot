# Discord music bot written in C++

A Discord music bot in C++ that streams YouTube audio into a voice channel. Paste a link, a playlist, or just a song title, and it plays.

Built on [D++ (DPP)](https://dpp.dev) for Discord, FFmpeg for decoding, the [ytres](https://github.com/Gluzix/yt-dlp-resolver) library for resolving YouTube inside the bot's own process, [yt-dlp](https://github.com/yt-dlp/yt-dlp) for what ytres cannot resolve, and Qt Core for the small amount of plumbing. Windows only for now.

## Commands

| Command | What it does |
| --- | --- |
| `/play song:<link or title>` | Plays a YouTube link, or searches YouTube for a title and plays the first hit. Queues it if something is already playing. |
| `/playlist link:<playlist link>` | Queues every video of a YouTube playlist (the first 100). |
| `/queue` | Shows what's playing and the first 15 waiting songs, fewer when their titles are long. |
| `/shuffle` | Puts the waiting songs in a random order; the current song plays on. |
| `/remove position:<n>` | Takes the song numbered `n` in `/queue` out of the queue. |
| `/nowplaying` | Shows the current song and how far into it playback is, with the "Playing:" buttons under it. A click on them brings the song and position up to date. |
| `/skip [count]` | Skips the current song, or the current one plus the next `count-1`. |
| `/replay` | Starts the current song over. |
| `/stop` | Stops playback and clears the queue. |
| `/pause` / `/resume` | What they say. |
| `/loop mode:<song\|queue\|off>` | Repeat the current song, rotate the whole queue, or stop looping. |
| `/forward [seconds]` | Jumps ahead in the current song (default 10, up to 600). |
| `/rewind [seconds]` | Jumps back in the current song (default 10, up to 600). |
| `/seek position:<90 \| 1:30 \| 1:02:03>` | Jumps to a position in the current song. |
| `/join` / `/leave` | Summon the bot to your voice channel, or send it away. |
| `/ping` | Replies "ping test"; a quick check that the bot is up. |

Every "Playing:" message carries a row of buttons: rewind 10 s, play/pause, forward 10 s and skip. They do what the matching commands do, to whatever is playing now and under the same rules. A click's answer becomes a status line under the song's title for everyone to see; a refusal is shown only to whoever clicked. On a `/nowplaying` reply the click also shows the song and position as they are now. A "Playing:" message loses its buttons a few seconds after its song ends, a looping song's when the loop ends; a `/nowplaying` reply keeps them for whatever plays next.

A few behaviours worth knowing:

- **The audience is in charge.** Once the bot is playing for people, only users in its voice channel can control it or call it to another channel. An idle bot follows anyone.
- **It never listens.** The bot joins deafened, so Discord sends it nobody's audio.
- **It leaves when unused.** After five minutes with nothing playing and an empty queue, or five minutes alone in its voice channel whatever it is doing, the bot leaves the channel. `BOT_STAY_WHEN_ALONE=1` in its environment keeps it in an empty channel; the idle timeout still applies.
- **Long sessions are fine.** Queued songs are resolved a few ahead of time so transitions are gapless, and a looping song re-resolves itself before its stream URL expires.
- **A network outage doesn't eat the queue.** One failed song is dropped with a message, but when the next one fails too, the bot keeps that one, says so once, and retries it every 30 seconds, up to 5 times, before moving on. `/skip` moves past a held song at once.
- **A refused stream is read on.** When YouTube refuses a part of a song that is already playing, the bot gets a fresh stream url and carries on from the same byte, so nothing is heard. If that fails, it says so and moves on.
- **A dropped voice connection comes back.** If it dies mid-song, the bot leaves and rejoins its channel on its own (up to 5 tries, at least 30 seconds apart) and starts that song again. The connection is also checked before every song, so one that died while idle is rebuilt first.
- **yt-dlp is the second resolver.** ytres resolves songs inside the bot's process, and what it cannot resolve, a mix for one, goes to yt-dlp. `BOT_YT_DLP_ONLY=1` in its environment makes the bot resolve with yt-dlp alone.
- **Ctrl+C is graceful.** The bot shuts down its threads and disconnects cleanly.

## How it works

```
slash command ──► Commands/*Command ──► PlaybackController
                                             │  song queue + worker thread
           ytres in-process, else yt-dlp ◄───┤  resolver thread: title + direct url
                                             ▼  SongPlayer: one song at a time
                      decoder thread: PcmResampler (FFmpeg) ──► PcmBuffer ──► sender thread ──► DPP ──► Discord
```

- `Commands/` holds one small class per slash command. `CommandHandler` wires them up, registers them with Discord, and starts the leave timer. `QueueText` writes the `/queue` answer, with as many waiting songs as fit in one message.
- `ButtonRouter` takes a click on a "Playing:" button to the command behind it, and `PlaybackButtons` builds that row and reads its ids. Those commands reply through `Interactions`, which puts a click's answer on the clicked message itself and shows a refusal to the clicker alone. `NowPlayingLine` writes the first line of a `/nowplaying` reply, and a click there writes it anew. `PlayingPanel` takes the buttons off a "Playing:" message once its song is over.
- `PlaybackController` owns the queue and the worker thread, which hands songs to `SongPlayer` one after another; `ResolverWorker` resolves songs ahead of time on its own thread so the next song starts without a pause.
- `SongPlayer` commands one song. `DecoderWorker` resolves, announces and decodes it on one thread, `SenderWorker` paces the packets into the voice client on another, and `PcmBuffer` sits between them: the bounded PCM queue plus the seek handshake.
- `PcmResampler` turns a media URL into 48 kHz 16-bit stereo PCM using FFmpeg, in packets of exactly the size DPP wants. It knows nothing about threads or Discord.
- `ChunkedSource` fetches the stream for FFmpeg in bounded ranges: googlevideo serves those at full speed but throttles an open-ended read to about twice the audio bitrate.
- `YtresResolver` resolves with the ytres library inside the bot's process, and `FallbackResolver` hands what it cannot resolve to `YtDlpResolver`, which builds yt-dlp's command lines and reads its answers; all three sit behind `IMediaResolver`, and `WindowsProcessRunner` runs yt-dlp's process behind `IProcessRunner`. `VoiceConnector` handles joining channels and the audience rule. `Labels` and `Messages` hold every reply the user sees.
- `VoiceDrainWatchdog` spots a voice client that stopped draining, and `VoiceRejoiner` replaces a lost voice session by leaving and rejoining the channel. `VoiceLeaver` leaves the voice channel once the bot has been idle or alone for too long, and `EmptyRoomClock` tells it when alone has lasted long enough. `FailureStreak` tells a broken song from a broken network: one failure drops the song, failures back to back keep it for a retry. `QueueEdit` is what `/shuffle` and `/remove` do to the waiting songs; a song about to play, or held for a retry, stays at the front.
- `CtrlMainServer` starts the bot with the token `TokenReader` reads from `token.json`, and shuts it down on Ctrl+C. `Log` writes the log files, `TimeText` reads and prints song positions, and `YoutubeInput` keeps user input to plain YouTube links and tame search text before it reaches the yt-dlp command line.

## Requirements

- Windows 10 or 11, Visual Studio 2022 (MSVC), CMake 3.22+, Ninja (Qt Creator provides one).
- Qt 6 (only `Core` is used).
- FFmpeg via [vcpkg](https://vcpkg.io): `vcpkg install ffmpeg:x64-windows`.
- curl and nlohmann-json for ytres, from the same vcpkg: `vcpkg install "curl[core,ssl]:x64-windows" nlohmann-json:x64-windows`.
- [DPP 10.1.6](https://github.com/brainboxdotcc/DPP/releases) prebuilt package for Windows, unpacked **next to** this repository as `libdpp-10.1.6-win64-debug-vs2022` (the CMake file points there).
- The [ytres](https://github.com/Gluzix/yt-dlp-resolver) library checked out **next to** this repository as `yt-dlp-resolver`; it is built with the bot.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp/releases), the second resolver, on your `PATH` (or point `YT_DLP_PATH` at the binary), kept up to date. An outdated yt-dlp is the usual reason for a sudden "Couldn't get the audio" on every song.

## Building

Open `CMakeLists.txt` in Qt Creator with the MSVC 2022 kit and build, or from a Developer Command Prompt:

```bash
cmake -S . -B build -G Ninja -DCMAKE_TOOLCHAIN_FILE=C:/vcpkg/scripts/buildsystems/vcpkg.cmake
```

```bash
cmake --build build
```

The build copies `dpp.dll` and `cacert.pem` next to the executable. The bot looks for `cacert.pem` there, wherever it is started from, unless `SSL_CERT_FILE` names another CA bundle. The CA bundle matters: DPP verifies TLS certificates through OpenSSL, which has no CA store on Windows by default, so without it every connection fails with "Malformed HTTP response".

## Configuration

Create a Discord application with a bot user, enable it for your server with the `applications.commands` scope and voice permissions, and put its token in a file named `token.json` in the directory the bot is started from (the build directory when launched from Qt Creator):

```json
{ "discord_token": "your-bot-token" }
```

`token.json` is ignored by git. Keep it that way; this is a public repository.

Slash commands are registered globally on startup, so they appear in every server the bot is in after a short delay.

## Logs

The bot logs to the console and to `logs/discord_bot-<date>-<time>.log` in the directory it is started from, a new file for every start. DPP's websocket trace goes to the file only. A file that reaches 10 MB is closed and a fresh one opened, and the oldest files are deleted once all of them together pass 50 MB.

## Development

Pull requests are reviewed automatically by a Claude workflow in `.github/workflows/claude-review.yml`; it comments on the whole diff when a PR is opened, then on just the new commits after every push to it. Feature work happens on branches and lands through PRs.

The tests in `tests/` cover the PCM protocol the decoder and sender share, the failure streak, the voice drain watchdog, the empty-room clock, the time text, the playback buttons, the interaction replies, the `/nowplaying` line, the `/queue` text, the Windows command line quoting, the log files, the yt-dlp resolver, the ytres resolver, the hand-over from one resolver to the other and the queue edits behind `/shuffle` and `/remove`. They build with the bot; run them with `ctest --test-dir <build dir> --output-on-failure`, or `ninja test` in the build directory.

The black-box tests in `tests/blackbox/` drive the stream reader (`ChunkedSource` and `PcmResampler`) from outside, through `stream_probe`, a small tool the build puts beside the tests. They generate their own audio, serve it from a local server on 127.0.0.1 that refuses, fails or cuts ranges short on request, and compare the PCM that comes out with the samples that went in, byte for byte; nothing leaves the machine. `ctest` does not run them. They want Python 3.9 or later and pytest, in a virtual environment of their own (`.venv/`, git-ignored):

```
python -m venv .venv
.venv\Scripts\python -m pip install -r tests/blackbox/requirements.txt
.venv\Scripts\python -m pytest tests/blackbox --probe=<build dir>\tests\stream_probe.exe
```

The codebase carries a few hard-won rules that are easy to break by accident:

- Audio packets handed to DPP must be exactly `dpp::send_audio_raw_max_length` bytes; DPP silently drops the tail of anything larger.
- Never call into DPP while holding one of the bot's own mutexes, and never touch the voice client from a thread other than the one that owns it at that moment.
- Bugs that live in DPP itself are documented in commit messages and worked around in this repo, not patched in DPP.

Rules that belong to one class or namespace live in a rules block at the top of its header.

## Known limitations

- One voice session at a time. The bot is built for a single server.
- Playlists are capped at 100 entries.

## License

No license has been chosen yet. Until one is added, all rights are reserved by the author.
