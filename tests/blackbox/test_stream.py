"""The stream reader, from outside: the sixteen cases of docs/blackbox-tests-plan.md.

Each case runs stream_probe on a url of the local server (server.py), with
or without a fresh url on offer, compares the PCM it wrote with the samples
the song was made of, and looks at the requests the server got. The reader
asks for a first range of 256 KB and then for ranges of 2 MB, each a
complete bounded request (ChunkedSource.h), so the song's ranges start at
bytes 0, 262144, 2359296 and 4456448.
"""

from __future__ import annotations

from typing import Callable, List

import pytest

import probe
from server import Request, Server

Run = Callable[..., probe.Run]

FIRST_RANGE_BYTES = 256 * 1024
RANGE_BYTES = 2 * 1024 * 1024
SECOND_RANGE = FIRST_RANGE_BYTES
THIRD_RANGE = FIRST_RANGE_BYTES + RANGE_BYTES

# Where the samples of the song's first range end: a stream lost after it
# gave this much PCM.
FIRST_RANGE_SAMPLES = FIRST_RANGE_BYTES - probe.WAV_HEADER_BYTES

JUMP_SECONDS = 15
JUMP_SAMPLES = JUMP_SECONDS * probe.BYTES_PER_SECOND
JUMP_BYTE = probe.WAV_HEADER_BYTES + JUMP_SAMPLES

# The ranges a fetch that ends early is asked for: ChunkedSource's attempts.
FETCH_ATTEMPTS = 3


def assert_pcm(pcm: bytes, expected: bytes, what: str) -> None:
    """Fails with where pcm first differs from expected (pytest's own diff of megabytes would take minutes)."""
    if pcm == expected:
        return
    first = next((i for i, (a, b) in enumerate(zip(pcm, expected)) if a != b), min(len(pcm), len(expected)))
    pytest.fail(f'the PCM is not {what}: {len(pcm)} bytes against {len(expected)}, the first difference at byte {first}')


def assert_read_in_order(requests: List[Request], file_size: int) -> None:
    """The whole file asked for in bounded ranges, each served: 256 KB, then each where the last ended, 2 MB at most."""
    assert requests, 'the server got no request'
    assert all(request.status == 206 for request in requests), f'a range was not served: {requests}'
    assert all(request.end is not None for request in requests), f'a range names no end: {requests}'
    assert requests[0].range == f'bytes=0-{FIRST_RANGE_BYTES - 1}', f'the first range is not 256 KB: {requests[0]}'
    for before, after in zip(requests, requests[1:]):
        assert after.start == before.end + 1, f'{after} does not start where {before} ended'
        assert after.end - after.start + 1 <= RANGE_BYTES, f'{after} asks for more than 2 MB'
    assert requests[-1].end == file_size - 1, f'the last range does not end at the end of the file: {requests[-1]}'


# --- A stream that is never refused ------------------------------------------

def test_case_1_the_whole_file(server: Server, audio: probe.Audio, run: Run) -> None:
    url = server.url('ok')
    result = run(url)
    assert (result.open, result.run) == ('Ok', 'EndOfStream')
    assert_pcm(result.pcm, audio.samples, 'the samples')
    assert_read_in_order(server.requests(url), len(audio.song))


def test_case_2_a_jump_to_15_s(server: Server, audio: probe.Audio, run: Run) -> None:
    url = server.url('ok')
    result = run(url, seek=JUMP_SECONDS)
    assert (result.open, result.run) == ('Ok', 'EndOfStream')
    assert_pcm(result.pcm, audio.samples[JUMP_SAMPLES:], 'the samples from 15 s on')
    requests = server.requests(url)
    assert all(request.status == 206 for request in requests), f'a range was not served: {requests}'
    assert JUMP_BYTE in [request.start for request in requests], f'no range starts at the jump: {requests}'


def test_case_3_a_fresh_url_on_offer_and_never_needed(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url('ok'), server.url('ok')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'EndOfStream')
    assert_pcm(result.pcm, audio.samples, 'the samples')
    assert_read_in_order(server.requests(url), len(audio.song))
    assert (result.asked, result.fresh_asked) == (0, 0), 'the fresh url callback ran'
    assert server.requests(fresh) == [], 'the fresh url got a request'


# --- A refusal that is read on -----------------------------------------------

def test_case_4_served_once_then_refused_as_youtube_does(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url('refuse-after-1'), server.url('ok')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'EndOfStream')
    assert_pcm(result.pcm, audio.samples, 'the samples')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert result.logged(f'Refused at byte {SECOND_RANGE} - reading on with a fresh url'), result.logs
    assert [request.status for request in server.requests(url)] == [206, 403]
    fresh_requests = server.requests(fresh)
    assert fresh_requests[0].start == SECOND_RANGE, 'the fresh url was not asked for the refused range'
    assert all(request.status == 206 for request in fresh_requests)


def test_case_5_a_range_deep_in_the_file_refused(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url(f'refuse-in-{THIRD_RANGE}-{THIRD_RANGE + 1}'), server.url('ok')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'EndOfStream')
    assert_pcm(result.pcm, audio.samples, 'the samples')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert result.logged(f'Refused at byte {THIRD_RANGE} - reading on with a fresh url'), result.logs
    assert [request.status for request in server.requests(url)] == [206, 206, 403]
    fresh_requests = server.requests(fresh)
    assert fresh_requests[0].start == THIRD_RANGE, 'the fresh url was not asked for the refused range'
    assert all(request.status == 206 for request in fresh_requests)


def test_case_6_the_range_a_jump_lands_in_refused(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url(f'refuse-in-{JUMP_BYTE}-{JUMP_BYTE + 1}'), server.url('ok')
    result = run(url, fresh=fresh, seek=JUMP_SECONDS)
    assert (result.open, result.run) == ('Ok', 'EndOfStream')
    assert_pcm(result.pcm, audio.samples[JUMP_SAMPLES:], 'the samples from 15 s on')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert result.logged(f'Refused at byte {JUMP_BYTE} - reading on with a fresh url'), result.logs
    # Opening the song reads its first two ranges, before the jump.
    assert [(request.start, request.status) for request in server.requests(url)] == [
        (0, 206), (SECOND_RANGE, 206), (JUMP_BYTE, 403)]
    fresh_requests = server.requests(fresh)
    assert fresh_requests[0].start == JUMP_BYTE, 'the fresh url was not asked for the refused range'
    assert all(request.status == 206 for request in fresh_requests)


# --- A refusal that stays a loss ---------------------------------------------

def test_case_7_the_fresh_url_refused_too(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url('refuse-after-1'), server.url('refuse')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:FIRST_RANGE_SAMPLES], 'the samples of the first range')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert [(request.start, request.status) for request in server.requests(fresh)] == [(SECOND_RANGE, 403)]


def test_case_8_the_fresh_url_another_file(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url('refuse-after-1'), server.url('ok', 'other')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:FIRST_RANGE_SAMPLES], 'the samples of the first range')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert result.logged('The fresh url is another file'), result.logs
    assert [(request.start, request.status) for request in server.requests(fresh)] == [(SECOND_RANGE, 206)]


def test_case_9_the_callback_answers_nothing(server: Server, audio: probe.Audio, run: Run) -> None:
    url = server.url('refuse-after-1')
    result = run(url, fresh_empty=True)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:FIRST_RANGE_SAMPLES], 'the samples of the first range')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert result.logged('No fresh url'), result.logs
    assert [request.status for request in server.requests(url)] == [206, 403]


def test_case_10_no_callback_as_before_stream_recovery(server: Server, audio: probe.Audio, run: Run) -> None:
    url = server.url('refuse-after-1')
    result = run(url)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:FIRST_RANGE_SAMPLES], 'the samples of the first range')
    assert (result.asked, result.fresh_asked) == (0, 0)
    assert [request.status for request in server.requests(url)] == [206, 403]


def test_case_11_the_very_first_range_refused(server: Server, run: Run) -> None:
    url, fresh = server.url('refuse'), server.url('ok')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('OpenFailed', 'none')
    assert result.pcm == b''
    assert (result.asked, result.fresh_asked) == (0, 0), 'the fresh url callback ran'
    assert server.requests(fresh) == [], 'the fresh url got a request'
    requests = server.requests(url)
    assert requests and all(request.status == 403 for request in requests), requests


def test_case_12_once_a_song(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url('refuse-after-1'), server.url('refuse-after-1')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:THIRD_RANGE - probe.WAV_HEADER_BYTES],
               'the samples up to the second refusal')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert [(request.start, request.status) for request in server.requests(fresh)] == [
        (SECOND_RANGE, 206), (THIRD_RANGE, 403)]


def test_case_16_the_fresh_url_names_no_size(server: Server, audio: probe.Audio, run: Run) -> None:
    # The same file, but an answer without a size cannot show that it is.
    url, fresh = server.url('refuse-after-1'), server.url('no-size')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:FIRST_RANGE_SAMPLES], 'the samples of the first range')
    assert (result.asked, result.fresh_asked) == (1, 1), 'the fresh url was not asked for once'
    assert result.logged('The fresh url is another file'), result.logs
    assert [(request.start, request.status) for request in server.requests(fresh)] == [(SECOND_RANGE, 206)]


# --- What the reader did before, pinned now ----------------------------------

def test_case_13_a_range_that_ends_early_once(server: Server, audio: probe.Audio, run: Run) -> None:
    url = server.url(f'end-early-{SECOND_RANGE}-1')
    result = run(url)
    assert (result.open, result.run) == ('Ok', 'EndOfStream')
    assert_pcm(result.pcm, audio.samples, 'the samples')
    assert result.logged('ended early, retrying'), result.logs
    asked = [request for request in server.requests(url) if request.start == SECOND_RANGE]
    assert [request.ended_early for request in asked] == [True, False], 'the range was not fetched again'


def test_case_14_a_range_that_ends_early_every_time(server: Server, audio: probe.Audio, run: Run) -> None:
    url = server.url(f'end-early-{SECOND_RANGE}-1000')
    result = run(url)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:FIRST_RANGE_SAMPLES], 'the samples before the range')
    asked = [request for request in server.requests(url) if request.start == SECOND_RANGE]
    assert len(asked) >= FETCH_ATTEMPTS, f'the range was asked for {len(asked)} times'


def test_case_15_a_server_error_that_is_no_403(server: Server, audio: probe.Audio, run: Run) -> None:
    url, fresh = server.url(f'fail-in-{SECOND_RANGE}-{len(audio.song)}'), server.url('ok')
    result = run(url, fresh=fresh)
    assert (result.open, result.run) == ('Ok', 'ReadError')
    assert_pcm(result.pcm, audio.samples[:FIRST_RANGE_SAMPLES], 'the samples of the first range')
    assert (result.asked, result.fresh_asked) == (0, 0), 'the fresh url callback ran'
    assert server.requests(fresh) == [], 'the fresh url got a request'
    assert [request.status for request in server.requests(url)] == [206, 500]
