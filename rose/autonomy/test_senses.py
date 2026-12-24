"""Rose's body senses and patterns: change detection and the full chain to her inbox."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(HERE), str(NOOBIA), str(NOOBIA / 'common/autonomy'), str(NOOBIA / 'rose/chatbot')]
os.environ.setdefault('NOOBIA_VIEWS_SINK', 'null')

import senses  # noqa: E402  (first: common/autonomy has a package of the same name, and autonomyd puts it in front)
import autonomyd  # noqa: E402
import ranker  # noqa: E402
from inbox import Inbox  # noqa: E402
from rose_aigel_adapter import RoseAdapter  # noqa: E402
import quiet_time  # noqa: E402
import radio_senses  # noqa: E402
from sense import parse_line  # noqa: E402

PATTERNS = HERE / 'patterns.json'


def events(sense, prev, obs):
    found, state = sense.detect(prev, obs, 1000.0)
    return [(e.event, e.priority, e.fields) for e in found], state


class BodyTests(unittest.TestCase):
    def test_first_pass_only_records_state(self):
        found, state = events(senses.Body(), {}, {'temp_c': 50.0, 'throttled': '0x0', 'free_pct': 90.0})
        self.assertEqual(found, [])
        self.assertEqual(state['level'], 'normal')

    def test_hot_then_cool_with_hysteresis(self):
        body = senses.Body()
        _, s = events(body, {}, {'temp_c': 50.0, 'throttled': '0x0', 'free_pct': 90.0})
        found, s = events(body, s, {'temp_c': 76.0, 'throttled': '0x0', 'free_pct': 90.0})
        self.assertEqual(found[0][:2], ('thermal.hot', 1))
        found, s = events(body, s, {'temp_c': 74.0, 'throttled': '0x0', 'free_pct': 90.0})
        self.assertEqual(found, [])             # within 2 C hysteresis: still hot
        found, s = events(body, s, {'temp_c': 60.0, 'throttled': '0x0', 'free_pct': 90.0})
        self.assertEqual(found[0][:2], ('thermal.normal', 1))

    def test_throttle_uses_current_bits_only(self):
        body = senses.Body()
        _, s = events(body, {}, {'temp_c': 50.0, 'throttled': '0x50000', 'free_pct': 90.0})
        found, s = events(body, s, {'temp_c': 50.0, 'throttled': '0x50000', 'free_pct': 90.0})
        self.assertEqual(found, [])             # only past-event bits set: not throttling now
        found, s = events(body, s, {'temp_c': 50.0, 'throttled': '0x4', 'free_pct': 90.0})
        self.assertEqual(found[0][:2], ('throttle.on', 1))

    def test_disk_low(self):
        body = senses.Body()
        _, s = events(body, {}, {'temp_c': 50.0, 'throttled': 'unknown', 'free_pct': 40.0})
        found, _ = events(body, s, {'temp_c': 50.0, 'throttled': 'unknown', 'free_pct': 5.0})
        self.assertEqual(found[0][:2], ('disk.low', 1))

    def test_reads_real_files(self):
        with tempfile.TemporaryDirectory() as td:
            zone = Path(td) / 'temp'
            zone.write_text('48812\n')
            obs = senses.Body(zone=zone, home=Path(td)).observe()
            self.assertEqual(obs['temp_c'], 48.8)
            self.assertGreater(obs['free_pct'], 0)


class UsbNetServiceTests(unittest.TestCase):
    def test_usb_attach_detach(self):
        with tempfile.TemporaryDirectory() as td:
            dev = Path(td) / '1-1.4'
            dev.mkdir()
            (dev / 'idVendor').write_text('2886\n')
            (dev / 'idProduct').write_text('001a\n')
            usb = senses.Usb(root=Path(td))
            self.assertEqual(usb.observe()['present'], ['microphone'])
        usb = senses.Usb()
        found, _ = events(usb, {'present': ['microphone', 'receiver']}, {'present': ['receiver', 'lolth_wifi']})
        self.assertEqual(found, [('device.attached', 1, {'device': 'lolth_wifi'}),
                                 ('device.detached', 1, {'device': 'microphone'})])

    def test_net_changes(self):
        net = senses.Net()
        found, _ = events(net, {'link': 'up', 'nexus': True}, {'link': 'down', 'nexus': False})
        self.assertEqual([f[0] for f in found], ['wifi.down', 'nexus.unreachable'])
        found, _ = events(net, {'link': 'up', 'nexus': True}, {'link': 'up', 'nexus': True})
        self.assertEqual(found, [])

    def test_service_changes(self):
        svc = senses.Services(units=('a', 'b'))
        found, _ = events(svc, {'states': {'a': 'active', 'b': 'active'}},
                          {'states': {'a': 'failed', 'b': 'active'}})
        self.assertEqual(found, [('unit.failed', 1, {'unit': 'a'})])
        found, _ = events(svc, {'states': {'a': 'failed', 'b': 'active'}},
                          {'states': {'a': 'active', 'b': 'activating'}})
        self.assertEqual(found, [('unit.active', 1, {'unit': 'a'})])

    def test_run_formats_lines_and_keeps_state(self):
        with tempfile.TemporaryDirectory() as td:
            state = str(Path(td) / 's.json')

            class Fake(senses.Net):
                obs = {'link': 'up', 'nexus': True}

                def observe(self):
                    return dict(self.obs)
            fake = Fake()
            fake.run(state_file=state)
            fake.obs = {'link': 'down', 'nexus': True}
            result, code = fake.run(state_file=state)
            self.assertEqual(code, 0)
            self.assertEqual(result['emitted'], ['NOOBIA P1 net wifi.down state=down | Wi-Fi link is down'])


class QuietTests(unittest.TestCase):
    def test_off_without_her_choice_and_offered_once_per_silence(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            noon = time.mktime((2026, 12, 24, 12, 0, 0, 0, 0, -1))
            clock = {'now': noon, 'last': noon - 95 * 60}
            quiet = senses.Quiet(d / 'q.json', (d / 'pause').exists, lambda: clock['last'], lambda: clock['now'])
            self.assertEqual(quiet.observe(), {'due': False})
            (d / 'q.json').write_text('{"minutes": 90, "from": "09:00", "to": "22:00"}')
            (d / 'pause').touch()
            self.assertEqual(quiet.observe(), {'due': False})
            (d / 'pause').unlink()
            found, state = quiet.detect({}, quiet.observe(), clock['now'])
            self.assertEqual([(e.event, e.fields) for e in found], [('time', {'minutes': 95})])
            clock['now'] += 600           # not delivered: no second offer before another 90 minutes
            self.assertEqual(quiet.detect(state, quiet.observe(), clock['now'])[0], [])
            clock['now'] = noon + 11 * 3600           # 23:00 is outside her hours
            self.assertFalse(quiet.observe()['due'])

    def test_her_own_stop_and_only_her_own(self):
        import contextlib, io
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td, patch.object(quiet_time, 'CONFIG', Path(td)), \
                patch.object(quiet_time, 'PAUSE', Path(td) / 'autonomy.disable'), patch.object(quiet_time, 'REST', Path(td) / 'autonomy.rest'):
            def ask(action):
                out = io.StringIO()
                with patch('sys.stdin', io.StringIO(json.dumps({'action': action}))), contextlib.redirect_stdout(out):
                    quiet_time.main()
                return json.loads(out.getvalue())['autonomy_paused_by']
            self.assertEqual(ask('rest'), ['you'])
            self.assertEqual(ask('resume'), [])
            ask('rest')
            unlink = Path.unlink
            def meanwhile(path, **more):                    # somebody pauses her in the middle of her resume (Aria's case)
                quiet_time.PAUSE.touch()
                unlink(path, **more)
            with patch.object(Path, 'unlink', meanwhile):
                self.assertEqual(ask('resume'), ['somebody else'])
            self.assertTrue(quiet_time.PAUSE.exists())
            before = quiet_time.PAUSE.stat().st_mtime_ns
            self.assertEqual(ask('rest'), ['you', 'somebody else'])
            self.assertEqual(ask('resume'), ['somebody else'])
            self.assertEqual(quiet_time.PAUSE.stat().st_mtime_ns, before)

    def test_hours_may_cross_midnight(self):
        inside = [t for t in ('21:00', '23:00', '01:00', '03:00') if quiet_time.within(t, '22:00', '02:00')]
        self.assertEqual(inside, ['23:00', '01:00'])


class RadioTests(unittest.TestCase):
    def test_a_newly_known_device_is_not_told_as_plugged_in(self):
        usb = senses.Usb()
        now = {'present': ['microphone', 'ubertooth'], 'known': ['microphone', 'ubertooth']}
        self.assertEqual(events(usb, {'present': ['microphone']}, now)[0], [])
        gone = events(usb, now, {**now, 'present': ['microphone']})[0]
        self.assertEqual(gone, [('device.detached', 1, {'device': 'ubertooth'})])

    def test_a_hung_receiver_is_told_once_and_again_when_it_is_back(self):
        health, state, said = radio_senses.Receivers(lambda: 3), {}, []
        for ok in (False, False, False, False, True, True):
            health.note('Ubertooth', ok)
            found, state = events(health, state, health.observe())
            said.append([f[0] for f in found])
        self.assertEqual(said, [[], [], ['receiver.silent'], [], ['receiver.back'], []])


    def test_how_many_misses_mean_silent_is_her_own_rule(self):
        with tempfile.TemporaryDirectory() as td:
            rule = Path(td) / 'radio.json'
            self.assertEqual(radio_senses.misses(rule), 3)
            rule.write_text('{"misses": 5}')
            self.assertEqual(radio_senses.misses(rule), 5)
            rule.write_text('{"misses": "many"}')
            self.assertEqual(radio_senses.misses(rule), 3)


class PatternTests(unittest.TestCase):
    def setUp(self):
        self.store = json.loads(PATTERNS.read_text())['store']

    def test_every_pattern_is_valid(self):
        corpus = [l for p in self.store for l in p['examples']['must'] + p['examples']['must_not']]
        for p in self.store:
            ranker.validate_pattern(p, corpus)

    def test_every_rose_bound_event_has_a_pattern_and_is_p1(self):
        matched = {(p['match']['sense'], p['match']['event']) for p in self.store}
        for p in self.store:
            line = parse_line(p['examples']['must'][0])
            self.assertEqual(line['p'], 1, p['id'])
        self.assertNotIn(('body', 'thermal.warm'), matched)   # P3, stays out of Rose's inbox


class ChainTests(unittest.TestCase):
    """Sense lines -> real autonomyd -> Rose's patterns -> her durable inbox."""

    def test_unplugged_microphone_reaches_rose_and_warm_does_not(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            store = d / 'patterns.json'
            store.write_text(PATTERNS.read_text())

            class Reader:
                lines = ['NOOBIA P1 usb device.detached device=microphone | microphone was unplugged',
                         'NOOBIA P3 body thermal.warm temp_c=70.1 | Syra is warm at 70.1 C']

                def read_new(self):
                    out, self.lines = self.lines, []
                    return out

            config = {'host': 'rose', 'view': {'backend': 'file', 'log_file': str(d / 'x')},
                      'aigel': {'url': 'http://127.0.0.1:9/none', 'enabled': False},
                      'adapter': {'spec': 'rose_aigel_adapter:RoseAdapter', 'state_dir': str(d / 'a')},
                      'events': {'db_path': str(d / 'events.db')},
                      'ranker': {'store_file': str(store)},
                      'prioritizer': {'enabled': False},
                      'trigger': {'window_s': 60, 'max_lines': 15},
                      'kill_switch': str(d / 'off')}
            adapter = RoseAdapter(d / 'a', inbox_path=d / 'inbox.db', kill_switch=d / 'off',
                                  log=lambda line: None)
            daemon = autonomyd.Daemon(config, reader=Reader(), adapter=adapter,
                                      emit=lambda *a, **k: None, log=lambda line: None)
            daemon.step()
            inbox = Inbox(d / 'inbox.db')
            item = inbox.next()
            self.assertEqual(item.kind, 'sense')
            self.assertTrue(item.text.startswith('Your microphone was unplugged.'))
            self.assertIsNone(inbox.next())


if __name__ == '__main__':
    unittest.main()
