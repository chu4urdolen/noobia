"""Model the broker, including the SD snapshot that changes on RUN."""
import io
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
import iris_vm_write as v

ORIGINAL = bytes.fromhex((Path(__file__).resolve().parents[3] / 'iris/programs' /
                          ('vm_' + v.WATCH + '.hex')).read_text())
STEPS = [[32,12,2,2000], [2,8,32,2000], [0,0,2,1500]]


class Play(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = []
        self.loaded = self.runtime = v.EVENING
        self.files = {"prog_evening_breath.nvm": v.EVENING}
        self.fail = None
        self.state = 'HALTED'
        for obj, attr, fn in [
            (v.vm, 'broker_call', self.board),
            (v.vm, '_read_sd_path', lambda path, **k: self.runtime if "runtime_last" in path else self.files.get(Path(path).name)),
            (v.time, 'sleep', lambda t: None),
        ]:
            m = patch.object(obj, attr, fn)
            m.start()
            self.addCleanup(m.stop)

    def board(self, cmd, timeout):
        self.calls.append(cmd)
        if self.fail == cmd:
            return 'ERR disconnected'
        if cmd == 'STATUS':
            return f'OK state={self.state} pc={len(self.loaded)} bytes={len(self.loaded)} regs=0'
        if cmd == 'CALL SEQUENCE_STATUS':
            return 'OK detail=running=0 repeat=0'
        if cmd == 'CALL VM_LAST_STATUS':
            return 'OK detail=stored=1 autorun=1 state=stored'
        if cmd == 'CALL_TEXT VM_LIST_SAVED':
            return f"OK value={len(self.files)} detail=programs=" + ",".join(self.files)
        if cmd.startswith('CALL_TEXT VM_SAVE '):
            self.files['prog_' + cmd.split()[-1] + '.nvm'] = self.loaded
            return 'OK'
        if cmd == 'STOP':
            self.state = 'STOPPED'
        elif cmd.startswith('LOAD '):
            self.loaded = bytes.fromhex(cmd.split()[1])
            self.state = 'READY'
        elif cmd == 'RUN':
            self.runtime = self.loaded
            self.state = 'HALTED'
        else:
            self.assertEqual(cmd, 'CALL LED_RGB 0 0 0')
        return 'OK'

    def draft(self):
        return v.handle(dict(action='draft', name='wall', steps=STEPS, repeats=2), self.root)

    def test_silent_draft_and_round_trip(self):
        draft = self.draft()
        self.assertEqual(draft['ms'], 11000)
        self.assertEqual(self.calls, [])
        with patch.object(v.iris_sound, 'play') as sound:
            result = v.handle(dict(action='play', name='wall'), self.root)
            sound.assert_not_called()
        self.assertIn('LOAD ' + draft['hex'], self.calls)
        self.assertEqual(self.runtime, v.DARK)
        self.assertIn('HALTED', result['rest'])
        self.assertFalse((self.root/'pending').exists())

    def test_tap_once_and_early_stop(self):
        self.draft()
        def stop(t):
            if t == .25:
                v.handle({'action':'stop'}, self.root)
        def waiting(cmd, timeout):
            result = self.board(cmd, timeout)
            if cmd == 'RUN' and self.loaded != v.DARK:
                self.state = 'WAITING'
            return result
        with patch.object(v.iris_sound, 'play') as sound, patch.object(v.time, 'sleep', stop), \
                patch.object(v.vm, 'broker_call', waiting):
            result = v.handle(dict(action='play', name='wall', tap=True), self.root)
            sound.assert_called_once_with('tap')
        self.assertTrue(result['stopped_early'])
        self.assertEqual(self.runtime, v.DARK)

    def test_restore_after_load_error_or_light_failure(self):
        self.fail = 'LOAD ' + self.draft()['hex']
        for error in (self.fail, 'CALL LED_RGB 0 0 0'):
            self.fail = error
            with self.assertRaises(RuntimeError):
                v.handle(dict(action='play', name='wall'), self.root)
            self.assertEqual(self.runtime, v.DARK)
            self.assertEqual(self.state, 'HALTED')

    def test_refuse_before_borrow(self):
        self.draft()
        self.runtime = b'changed'
        with self.assertRaises(RuntimeError):
            v.handle(dict(action='play', name='wall'), self.root)
        self.assertNotIn('STOP', self.calls)

    def test_usb_loss_then_one_recovery_and_no_replay(self):
        self.draft()
        self.fail = 'CALL LED_RGB 0 0 0'
        def disconnect(cmd, timeout):
            if cmd == 'STOP' and self.calls.count('RUN') == 1:
                return 'ERR offline'
            return self.board(cmd, timeout)
        with patch.object(v.vm, 'broker_call', disconnect), self.assertRaisesRegex(RuntimeError,'UNCERTAIN'):
            v.handle(dict(action='play', name='wall'), self.root)
        self.fail = None
        self.assertEqual(self.state, 'HALTED')
        self.assertTrue(v.handle({'action':'check'}, self.root)['recovered'])
        v.handle({'action':'check'}, self.root)
        self.assertEqual(self.calls.count('RUN'), 2)
        self.assertEqual(self.state, 'HALTED')
        self.assertEqual(self.runtime, v.DARK)

    def test_foreign_vm_never_stopped(self):
        (self.root/'pending').write_text('123')
        self.runtime = b'new'
        self.state = 'HALTED'
        with self.assertRaises(RuntimeError):
            v.handle({'action':'check'}, self.root)
        self.assertNotIn('STOP', self.calls)

    def test_twenty_seconds_fresh_copy_and_second_choice(self):
        req = dict(action='play', name='night', save_as='new_night')
        code = v.handle(dict(action='draft', name='night', steps=[[2,3,4,5000]]*4), self.root)
        self.assertEqual(code['ms'], 20000)
        self.assertEqual(v.decode(bytes.fromhex(code['hex'])), code['steps'])
        v.handle(req, self.root)
        self.assertEqual(self.files['prog_new_night.nvm'].hex(), code['hex'])
        self.assertEqual(self.files['prog_evening_breath.nvm'], v.EVENING)
        self.assertEqual(self.runtime, v.DARK)
        v.handle(dict(action='play', name='night'), self.root)
        self.assertEqual(self.runtime, v.DARK)
        self.assertEqual(self.calls.count('RUN'), 4)
        self.assertNotIn('LOAD ' + ORIGINAL.hex(), self.calls)

    def test_no_overwrite_no_tap_on_refusal(self):
        self.draft()
        with patch.object(v.iris_sound, 'play') as sound:
            for name in ('EVENING_BREATH','prog_evening_breath','runtime_last','bad path'):
                with self.assertRaises(ValueError):
                    v.handle(dict(action='play', name='wall', save_as=name, tap=True), self.root)
            self.files.update({str(i)+'.nvm': b'x' for i in range(31)})
            with self.assertRaises(RuntimeError):
                v.handle(dict(action='play', name='wall', save_as='new', tap=True), self.root)
            sound.assert_not_called()
        self.assertNotIn('STOP', self.calls)

    def test_bad_copy_and_active_slot(self):
        self.draft()
        self.state = 'WAITING'
        with self.assertRaises(RuntimeError):
            v.handle(dict(action='play', name='wall'), self.root)
        self.assertNotIn('STOP', self.calls)
        self.state = 'HALTED'
        with patch.object(v.vm, '_read_sd_path', side_effect=[v.EVENING, b'wrong', v.DARK]), self.assertRaisesRegex(RuntimeError,'copy unverified'):
            v.handle(dict(action='play', name='wall', save_as='bad'), self.root)
        self.assertEqual(self.calls.count('RUN'), 1)
        self.assertEqual(self.runtime, v.DARK)

    def test_limits(self):
        with self.assertRaises(ValueError):
            v.assemble([[0,0,2,250]] * 9, 3)
        for row in ([True,0,0,500], [65,0,0,250], [1,2,3,200], [1,2,3,5000]):
            with self.assertRaises(ValueError):
                v.assemble([row, row], 3)
        with self.assertRaises(ValueError):
            v.handle(dict(action='draft', name='x', steps=STEPS, tap=True), self.root)

    def test_tap_level_and_delivery(self):
        data = v.iris_sound.effect('tap')
        with wave.open(io.BytesIO(data)) as w:
            self.assertEqual(w.getnframes(), w.getframerate()//4)
            self.assertLess(max(map(abs, struct.unpack('<6000h', w.readframes(6000)))), 3000)
        with patch.dict(v.iris_sound.os.environ, IRIS_SAY_LOCK=str(self.root/'lock')), \
                patch.object(v.iris_sound.subprocess, 'run') as player:
            v.iris_sound.play('tap')
            self.assertEqual(player.call_args.kwargs['input'], data)
            self.assertEqual(player.call_count, 1)

    def helper(self):
        code = v.assemble(STEPS, 2)[0]
        self.job = dict(ok=True, status='done', noob='iris', kind='vm', job_id='012345abcdef',
                        files=['air.hex','air.asm.txt','LOAD_PLAN.md'],
                        code={'air.hex':code.hex(),'air.asm.txt':'; quiet','LOAD_PLAN.md':'stop and check'})
        client = SimpleNamespace(resolve_config=lambda: ('iris', '', None),
                                 submit_code_task=Mock(return_value={'ok':True, 'job_id':self.job['job_id']}),
                                 get_job_status=Mock(return_value=self.job))
        fake = patch.dict(sys.modules, dushich_client=client)
        fake.start()
        self.addCleanup(fake.stop)
        return client

    def test_duet_through_simulated_broker(self):
        client = self.helper()
        reply = v.handle(dict(action='ask', task='evening'), self.root)
        client.submit_code_task.assert_called_once_with('evening', v.FORMAT, kind='vm')
        req = dict(action='preview', job_id=reply['job_id'], name='duet')
        preview = v.handle(req, self.root)
        self.assertEqual(preview['steps'], STEPS*2)
        self.assertEqual(preview['ms'], 11000)
        self.assertIn('stop and check', preview['helper_notes'])
        self.assertEqual(preview['calls'], ['130 LED_RGB'])
        with self.assertRaises(FileExistsError):
            v.handle(req, self.root)
        self.assertEqual(self.calls, [])
        self.job['code'].clear()
        result = v.handle(dict(action='play', name='duet'), self.root)
        self.assertIn('LOAD ' + preview['hex'], self.calls)
        self.assertIn('HALTED', result['rest'])
        self.assertEqual(self.runtime, v.DARK)

    def test_reject_foreign_incomplete_or_unbounded(self):
        self.helper()
        req = dict(action='preview', job_id=self.job['job_id'], name='unsafe')
        for change in (dict(noob='other'), dict(status='running'), dict(kind='tool'),
                       dict(files=['a.hex','b.hex']), dict(code={})):
            with patch.dict(self.job, change), self.assertRaises(ValueError):
                v.handle(req, self.root)
        code = v.assemble(STEPS, 1)[0]
        for program in (code + b'\0', ORIGINAL, code[:18]+b'\x20\x06'+code[20:], code[:2]+b'Z'+code[3:]):
            with patch.dict(self.job['code'], {'air.hex':program.hex()}), self.assertRaises(ValueError):
                v.handle(req, self.root)
        self.assertEqual(self.calls, [])
        self.assertEqual(v.handle({'action':'list'}, self.root)['names'], [])

    def test_compare_never_loads_or_recovers(self):
        (self.root/'pending').write_text('leave me')
        self.loaded = self.runtime = v.assemble(STEPS, 2)[0]
        self.state = 'HALTED'
        def read(name, **kwargs):
            return (self.loaded if name == 'runtime_last' else ORIGINAL, name)
        with patch.object(v.vm, 'read_saved_program', read):
            view = v.handle({'action':'compare'}, self.root)
        self.assertEqual([row['bytes'] for row in view['saved']], [189,138,138])
        self.assertIn('201', view['saved'][1]['refused'])
        self.assertEqual(self.calls, ['STATUS'])
        self.assertEqual((self.root/'pending').read_text(), 'leave me')
