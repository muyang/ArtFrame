"""Device agent (0.5): cache pruning never deletes media in use, unpair wipes everything, display spans are reported."""
import importlib.util
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('artframe_agent', ROOT / 'apps/device-agent/agent.py')
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)


def make(cache, name, size, age):
    path = cache / name
    path.write_bytes(b'x' * size)
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


def test_prune_keeps_referenced_files_and_removes_oldest_first(tmp_path):
    cache = tmp_path / 'cache'
    cache.mkdir()
    in_use = make(cache, 'a' * 64 + '.jpg', 400, age=1000)      # oldest, but on screen
    old = make(cache, 'b' * 64 + '.jpg', 400, age=900)
    newer = make(cache, 'c' * 64 + '.jpg', 400, age=10)
    stale_tmp = make(cache, 'd' * 64 + '.tmp', 10, age=7200)
    fresh_tmp = make(cache, 'e' * 64 + '.tmp', 10, age=5)       # download in progress
    manifest = {'artworks': [{'local_url': '/cache/' + in_use.name}]}
    removed = agent.prune_cache(cache, agent.cache_names(manifest, None), budget=900)
    assert removed == 1
    assert in_use.exists() and newer.exists() and not old.exists()
    assert not stale_tmp.exists() and fresh_tmp.exists()
    # Even a zero budget never removes what the current or prepared manifest needs.
    prepared = {'artworks': [{'local_url': '/cache/' + newer.name}]}
    agent.prune_cache(cache, agent.cache_names(manifest, prepared), budget=0)
    assert in_use.exists() and newer.exists()


def test_wipe_forgets_previous_workspace(tmp_path):
    cache = tmp_path / 'cache'
    cache.mkdir()
    make(cache, 'f' * 64 + '.jpg', 10, age=0)
    (tmp_path / 'manifest.json').write_text('{}')
    (tmp_path / 'prepared.json').write_text('{}')
    agent.STATE.update({'command_id': 'x', 'artworks': [{'id': 'art_01'}], 'device_id': 'DEV-1'})
    agent.wipe(tmp_path, cache)
    assert list(cache.iterdir()) == []
    assert not (tmp_path / 'manifest.json').exists() and not (tmp_path / 'prepared.json').exists()
    assert 'artworks' not in agent.STATE and agent.STATE['device_id'] == 'DEV-1'
    assert agent.current_artwork() is None


def test_agent_advertises_authenticated_media_and_unpair():
    assert agent.VERSION == '0.6.0'
    assert {'auth_media_v1', 'unpair_v1', 'playback_v1', 'settings_v1'} <= set(agent.CAPABILITIES)
    headers = agent.media_headers({'device_token': 'tok'}, 'DEV-1')
    assert headers['Authorization'] == 'Bearer tok' and headers['X-ArtFrame-Device'] == 'DEV-1'


def test_agent_turns_what_is_on_screen_into_display_spans(tmp_path, monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(agent.time, 'time', lambda: clock[0])
    monkeypatch.setattr(agent, 'SERVER_OFFSET', 0)
    monkeypatch.setitem(agent.PLAYS, 'file', tmp_path / 'plays.json')
    monkeypatch.setitem(agent.PLAYS, 'queue', [])
    monkeypatch.setitem(agent.PLAYS, 'span', None)
    agent.STATE.clear()
    agent.STATE.update({'command_id': 'cmd', 'started_at': clock[0], 'interval_seconds': 30,
                        'artworks': [{'id': 'a', 'media_type': 'image'}, {'id': 'b', 'media_type': 'image'}]})

    def run(seconds):
        for _ in range(seconds):
            agent.sample_playback()
            clock[0] += 1

    run(61)   # a (30 s), b (30 s), a again
    spans = [(e['artwork_id'], e['duration_seconds'], e['continues']) for e in agent.PLAYS['queue']]
    assert spans == [('a', 30, False), ('b', 30, False)]
    # A single work stays on screen: one play, reported in five-minute parts.
    agent.STATE['artworks'] = [{'id': 'a', 'media_type': 'image'}]
    agent.PLAYS['queue'].clear()
    run(700)
    assert [(e['duration_seconds'], e['continues']) for e in agent.PLAYS['queue']] == [(300, False), (300, True)]
    # Sleep (no samples for a while) ends the span where sampling stopped, and the queue survives a restart.
    clock[0] += 120
    agent.sample_playback()
    last = agent.PLAYS['queue'][-1]
    assert last['continues'] is True and last['duration_seconds'] == 100
    saved = agent.json.loads((tmp_path / 'plays.json').read_text())
    assert [e['event_id'] for e in saved] == [e['event_id'] for e in agent.PLAYS['queue']]
    agent.play_acknowledged(saved[0]['event_id'])
    assert len(agent.json.loads((tmp_path / 'plays.json').read_text())) == len(saved) - 1
    agent.STATE.clear()


# ---------------------------------------------------------------- display settings (0.6)

def at(hour, minute=0):
    """A moment at this local time of day."""
    return time.mktime((2026, 12, 19, hour, minute, 0, 0, 0, -1))


def playing(monkeypatch, clock, works=4, **state):
    monkeypatch.setattr(agent.time, 'time', lambda: clock[0])
    monkeypatch.setattr(agent, 'SERVER_OFFSET', 0)
    agent.STATE.clear()
    agent.STATE.update({'command_id': 'cmd', 'started_at': clock[0], 'interval_seconds': 30,
                        'artworks': [{'id': f'w{i}', 'media_type': 'image'} for i in range(works)], **state})


def test_settings_are_kept_and_survive_a_restart(tmp_path):
    agent.STATE.clear()
    file = tmp_path / 'settings.json'
    agent.apply_settings({'action': 'SETTINGS', 'version': 3, 'settings': {'brightness': 60, 'caption': True, 'made_up': 1}}, file)
    assert agent.STATE['settings'] == {'brightness': 60, 'caption': True} and agent.STATE['settings_version'] == 3
    assert agent.settings()['brightness'] == 60 and agent.settings()['transition'] == 'fade'       # the rest: defaults
    agent.apply_settings({'action': 'SETTINGS', 'version': 'x', 'settings': {'brightness': 10}}, file)   # malformed: ignored
    agent.apply_settings({'action': 'SETTINGS', 'version': 4, 'settings': 'no'}, file)
    assert agent.STATE['settings_version'] == 3
    agent.STATE.clear()
    agent.load_settings(file)
    assert agent.STATE['settings_version'] == 3 and agent.STATE['settings']['caption'] is True
    file.write_text('not json')
    agent.STATE.clear()
    agent.load_settings(file)
    assert 'settings' not in agent.STATE and agent.settings() == agent.DEFAULT_SETTINGS


def test_sleep_hours_darken_the_screen_and_stop_the_count(monkeypatch):
    clock = [at(12)]
    playing(monkeypatch, clock, settings={'sleep': {'enabled': True, 'start': '23:00', 'end': '07:00'}})
    assert agent.asleep() is False and agent.current_artwork()['id'] == 'w0'
    for hour, minute, expected in ((22, 59, False), (23, 0, True), (2, 30, True), (6, 59, True), (7, 0, False)):
        clock[0] = at(hour, minute)
        assert agent.asleep() is expected, (hour, minute)
    clock[0] = at(2)
    assert agent.current_artwork() is None                         # nothing is "on screen": no display time is reported
    agent.STATE['settings'] = {'sleep': {'enabled': True, 'start': '13:00', 'end': '15:00'}}        # a nap in the daytime
    assert [agent.asleep(at(h)) for h in (12, 13, 14, 15)] == [False, True, True, False]
    agent.STATE['settings'] = {'sleep': {'enabled': False, 'start': '00:00', 'end': '23:59'}}
    assert agent.asleep(at(3)) is False
    agent.STATE['settings'] = {'sleep': {'enabled': True, 'start': 'soon', 'end': '07:00'}}            # nonsense never blanks the screen
    assert agent.asleep(at(3)) is False


def test_own_pace_and_shuffle_but_not_on_a_wall(monkeypatch):
    clock = [at(12)]
    playing(monkeypatch, clock, settings={'interval_seconds': 100})
    start = clock[0]
    clock[0] = start + 99
    assert agent.current_artwork()['id'] == 'w0'                   # the frame's own pace (100 s), not the playlist's (30 s)
    clock[0] = start + 101
    assert agent.current_artwork()['id'] == 'w1'

    playing(monkeypatch, clock, works=6, settings={'shuffle': True})
    start, seen = clock[0], []
    for step in range(18):                                         # three passes of six works, 30 s each
        clock[0] = start + step * 30 + 1
        seen.append(agent.current_artwork()['id'])
    passes = [seen[0:6], seen[6:12], seen[12:18]]
    assert all(sorted(p) == [f'w{i}' for i in range(6)] for p in passes)      # every pass shows every work once
    assert len({tuple(p) for p in passes}) > 1                                 # in a different order
    assert all(a != b for a, b in zip(seen, seen[1:]))                         # never the same work twice in a row
    clock[0] = start + 1
    assert agent.current_artwork()['id'] == seen[0]                            # and the order is stable (a reload shows the same work)

    playing(monkeypatch, clock, works=6, deployment_id='wd_1', settings={'shuffle': True, 'interval_seconds': 100})
    start = clock[0]
    order = []
    for step in range(6):
        clock[0] = start + step * 30 + 1
        order.append(agent.current_artwork()['id'])
    assert order == [f'w{i}' for i in range(6)]                                # a wall keeps its screens in step
