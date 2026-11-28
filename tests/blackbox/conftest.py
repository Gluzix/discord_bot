"""The --probe option and the session's fixtures: the test audio and the local server.

    pytest tests/blackbox --probe=PATH      PATH: stream_probe(.exe), default $BOT_STREAM_PROBE

Write it with "=": pytest settles its rootdir before this file registers the
option, so a separate PATH reads as a path to test. The repository's
pytest.ini keeps the rootdir there either way.

Nothing leaves the machine: the server listens on 127.0.0.1 only, and every
url stream_probe is given is one of the server's.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Iterator, Optional

import pytest

import probe
from server import Server

# The song: long enough for four ranges, the last a short one.
SONG_SECONDS = 30
SONG_SEED = 1

# Another file of another size, for a fresh url that is not the same file.
OTHER_SECONDS = 20
OTHER_SEED = 2

PROBE_PATH = pytest.StashKey[Path]()


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup('stream reader black-box tests')
    group.addoption('--probe', default=None, metavar='PATH',
                    help='stream_probe to test (default: $BOT_STREAM_PROBE)')


def pytest_configure(config: pytest.Config) -> None:
    given = config.getoption('probe') or os.environ.get('BOT_STREAM_PROBE')
    if not given or not Path(given).is_file():
        # The whole run stops here: every test needs it.
        raise pytest.UsageError(f'stream_probe not found{f" at {given}" if given else ""}: the build puts it at '
                                r'<build dir>\tests\stream_probe.exe; pass --probe=PATH or set BOT_STREAM_PROBE')
    config.stash[PROBE_PATH] = Path(given).resolve()


@pytest.fixture(scope='session')
def audio(tmp_path_factory: pytest.TempPathFactory) -> probe.Audio:
    folder = tmp_path_factory.mktemp('audio')
    samples = probe.noise(SONG_SECONDS, SONG_SEED)
    probe.write_wav(folder / 'song.wav', samples)
    probe.write_wav(folder / 'other.wav', probe.noise(OTHER_SECONDS, OTHER_SEED))
    return probe.Audio(samples, (folder / 'song.wav').read_bytes(), (folder / 'other.wav').read_bytes())


@pytest.fixture(scope='session')
def server(audio: probe.Audio) -> Iterator[Server]:
    running = Server({'song': audio.song, 'other': audio.other})
    yield running
    running.close()


@pytest.fixture
def run(pytestconfig: pytest.Config, tmp_path: Path) -> Callable[..., probe.Run]:
    """run(url, fresh=None, fresh_empty=False, seek=None): stream_probe on url, its PCM in this test's folder."""
    path = pytestconfig.stash[PROBE_PATH]

    def started(url: str, fresh: Optional[str] = None, fresh_empty: bool = False,
                seek: Optional[float] = None) -> probe.Run:
        return probe.run_probe(path, url, tmp_path / 'out.pcm', fresh, fresh_empty, seek)
    return started
