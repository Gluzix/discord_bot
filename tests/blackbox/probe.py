"""The test audio, and stream_probe run on it, as plain data. No pytest in here.

The contract read here is stream_probe's (tests/blackbox/stream_probe.cpp):
    stream_probe <url> <out.pcm> [--fresh=<url> | --fresh-empty] [--seek=<seconds>]
It decodes url with the bot's PcmResampler and ChunkedSource and writes the
PCM to out.pcm. On stdout, every line the reader logs as "log: <text>",
"fresh url asked" each time the fresh url callback runs, and last
    open=<Ok|OpenFailed|ReadFailed|NoAudio> run=<EndOfStream|ReadError|Stopped|none> bytes=<n> asked=<n>
Exit code 0 whatever the stream did, 2 for a bad command line; anything else
is the tool dying.
"""

from __future__ import annotations

import random
import re
import subprocess
import sys
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

# The format the reader produces (48 kHz stereo 16-bit), so nothing is
# resampled and its PCM can be compared with the samples byte for byte.
RATE = 48000
CHANNELS = 2
SAMPLE_BYTES = 2
BYTES_PER_SECOND = RATE * CHANNELS * SAMPLE_BYTES

# What Python's wave module writes before the samples.
WAV_HEADER_BYTES = 44

# A run that takes longer is stuck: a whole song takes about a second.
TIMEOUT_SECONDS = 60.0

_SEM_FAILCRITICALERRORS = 0x0001
_SEM_NOGPFAULTERRORBOX = 0x0002
_SEM_NOOPENFILEERRORBOX = 0x8000

_LAST_LINE = re.compile(r'open=(\w+) run=(\w+) bytes=(\d+) asked=(\d+)')


def noise(seconds: int, seed: int) -> bytes:
    """seconds of 48 kHz stereo 16-bit noise, the same for the same seed."""
    return random.Random(seed).randbytes(seconds * BYTES_PER_SECOND)


def write_wav(path: Path, samples: bytes) -> None:
    with wave.open(str(path), 'wb') as file:
        file.setnchannels(CHANNELS)
        file.setsampwidth(SAMPLE_BYTES)
        file.setframerate(RATE)
        file.writeframes(samples)


@dataclass(frozen=True, repr=False)  # megabytes: not for pytest's report of a failing assertion
class Audio:
    samples: bytes  # what the song decodes to
    song: bytes  # the WAV file of those samples
    other: bytes  # another WAV, of another size


class ProbeFailed(Exception):
    """stream_probe did not get to its last line: it died, hung or was used wrongly."""


@dataclass(frozen=True)
class Run:
    """What one run of stream_probe said and wrote."""
    open: str
    run: str
    bytes: int
    asked: int
    logs: List[str]  # the reader's log lines, without "log: "
    fresh_asked: int  # "fresh url asked" lines
    pcm: bytes = field(repr=False)  # pytest shows the repr of what a failing assertion touched

    def logged(self, text: str) -> bool:
        """True when a log line holds text."""
        return any(text in line for line in self.logs)


def quiet_crashes() -> None:
    """On Windows, no program this process starts may show a window.

    A child inherits its parent's error mode. With these flags a tool that
    cannot load a DLL fails with 0xC0000135, and one that crashes ends with
    an exit code, instead of a window on the owner's screen.
    """
    if sys.platform != 'win32':
        return
    import ctypes
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    wanted = _SEM_FAILCRITICALERRORS | _SEM_NOGPFAULTERRORBOX | _SEM_NOOPENFILEERRORBOX
    kernel32.SetErrorMode(kernel32.GetErrorMode() | wanted)


def run_probe(probe: Path, url: str, out: Path, fresh: Optional[str] = None, fresh_empty: bool = False,
              seek: Optional[float] = None) -> Run:
    """Runs stream_probe on url, writing its PCM to out, and reads what it said."""
    quiet_crashes()
    command = [str(probe), url, str(out)]
    if fresh is not None:
        command.append(f'--fresh={fresh}')
    if fresh_empty:
        command.append('--fresh-empty')
    if seek is not None:
        command.append(f'--seek={seek}')
    try:
        # On a timeout, subprocess.run kills the tool; it starts no program of its own.
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as expired:
        raise ProbeFailed(f'stream_probe ran over {TIMEOUT_SECONDS:.0f} s and was killed; it printed:\n'
                          f'{_text(expired.stdout)}{_text(expired.stderr)}') from None
    stdout, stderr = _text(done.stdout), _text(done.stderr)
    if done.returncode != 0:
        raise ProbeFailed(f'stream_probe ended with exit code {done.returncode & 0xFFFFFFFF:#x}; it printed:\n'
                          f'{stdout}{stderr}')
    lines = stdout.split('\n')
    while lines and not lines[-1]:
        lines.pop()
    last = _LAST_LINE.fullmatch(lines[-1]) if lines else None
    if last is None:
        raise ProbeFailed(f'stream_probe ended without its last line; it printed:\n{stdout}{stderr}')
    pcm = out.read_bytes()
    if int(last.group(3)) != len(pcm):
        raise ProbeFailed(f'stream_probe says bytes={last.group(3)} but wrote {len(pcm)}')
    return Run(open=last.group(1), run=last.group(2), bytes=len(pcm), asked=int(last.group(4)),
               logs=[line[len('log: '):] for line in lines if line.startswith('log: ')],
               fresh_asked=lines.count('fresh url asked'), pcm=pcm)


def _text(output: Optional[bytes]) -> str:
    # Windows' text-mode stdout writes \r\n.
    return (output or b'').decode('utf-8', 'replace').replace('\r\n', '\n')
