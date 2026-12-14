"""Maintenance commands, exclusivity and replay telemetry; all motion is simulated."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import pickle
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
import core
from commands import replay_payload, replay_argv, reset_argv
from server import Application
from scripts import replay_trajectory as replay


class RobotToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.episode = self.root / 'episode with spaces'
        (self.episode / 'observation').mkdir(parents=True)
        for i in range(3):
            state = np.zeros(14, dtype=np.float32)
            state[0], state[6], state[13] = i * .01, .25, .75
            with (self.episode / 'observation' / f'{i}.pkl').open('wb') as handle:
                pickle.dump({'joint_positions': state, 'control': state}, handle)
        self.body = {'episode': str(self.episode), 'source': 'state', 'fps': None}
        self.app = Application(self.root / 'runtime')
        self.app.settings['hardware_python'] = sys.executable

    def tearDown(self):
        # Resource-only fixtures below never contain a child process.
        self.app.manager.tasks = {k:v for k,v in self.app.manager.tasks.items() if 'process' in v}
        self.app.manager.shutdown()
        self.temp.cleanup()

    def test_replay_argv_preserves_spaces_without_shell(self):
        payload = replay_payload(self.body)
        argv = replay_argv(payload, sys.executable, 4444)
        self.assertIn(str(self.episode), argv)
        self.assertNotIn('--fps', argv)
        self.assertEqual(argv[-2:], ['--ui-port', '4444'])
        payload['fps'] = 20.5
        self.assertEqual(replay_argv(payload, sys.executable)[-2:], ['--fps', '20.5'])

    def test_invalid_replay_inputs_rejected(self):
        for update in ({'episode': str(self.root)}, {'source':'bad'}, {'fps':0}, {'fps':61}, {'fps':float('nan')}, {'fps':'bad'}):
            with self.subTest(update=update), self.assertRaises(core.RequestError):
                replay_payload({**self.body, **update})

    def test_reset_speed_validation_and_script(self):
        self.assertEqual(reset_argv({},sys.executable)[-2:], ['--speed', '100'])
        for speed in (0, 101, 20.5, 'bad'):
            with self.assertRaises(core.RequestError):
                reset_argv({'speed':speed}, sys.executable)

    def test_ui_endpoints_reserve_robot_and_serial(self):
        with patch.object(self.app.manager, 'start', return_value={'state':'running'}) as start:
            self.app.action('/api/replay/start', self.body)
            self.assertEqual(start.call_args.kwargs['resources'], ['robot','serial'])
            self.assertEqual(start.call_args.args[0], 'replay')
            self.assertIn('replay_trajectory.py', ' '.join(start.call_args.args[1]))
            with patch('server.socket.socket') as socket:
                socket.return_value.__enter__.return_value.connect_ex.return_value = 111
                self.app.action('/api/robot/reset', {'speed':20})
            self.assertEqual(start.call_args.args[0], 'reset')
            self.assertEqual(start.call_args.kwargs['resources'], ['robot','serial'])

    def test_active_controller_blocks_both_tools_before_spawn(self):
        for kind in ('collection','inference','reset','replay','calibration','debug'):
            self.app.manager.tasks = {kind:{'state':'paused','resources':['robot','serial'],'kind':kind}}
            for endpoint, body in (('/api/replay/start',self.body),('/api/robot/reset',{'speed':20})):
                with self.subTest(kind=kind,endpoint=endpoint), patch('server.socket.socket') as socket, patch('core.subprocess.Popen') as spawn:
                    socket.return_value.__enter__.return_value.connect_ex.return_value = 111
                    with self.assertRaises(core.RequestError):
                        self.app.action(endpoint, body)
                    spawn.assert_not_called()

    def test_external_server_blocks_direct_reset(self):
        with patch('server.socket.socket') as socket, patch.object(self.app.manager, 'start') as start:
            socket.return_value.__enter__.return_value.connect_ex.return_value = 0
            with self.assertRaisesRegex(core.RequestError, '6001'):
                self.app.action('/api/robot/reset', {'speed':20})
            start.assert_not_called()

    def test_inspect_worker_reads_complete_fixture_without_hardware(self):
        self.app.action('/api/replay/inspect', self.body)
        deadline = time.monotonic() + 5
        while self.app.manager.active('replay_inspect') and time.monotonic() < deadline:
            time.sleep(.02)
        task = self.app.manager.snapshot()['replay_inspect']
        self.assertEqual(task['state'], 'done')
        self.assertEqual(task['resources'], [])
        self.assertEqual(task['result']['frames'], 3)
        self.assertEqual(task['result']['fps'], 25)
        self.assertAlmostEqual(task['result']['duration'], .12)
        self.assertEqual(task['result']['first_grippers'], [.25,.75])
        self.assertEqual(set(self.app.manager.tasks), {'replay_inspect'})

    def test_replay_does_not_block_its_own_ui_task_but_blocks_other_reset(self):
        directory = str(self.root/'own-task')
        tasks = {'replay':{'state':'running','directory':directory}}
        response = Mock()
        response.headers = {'X-Xtrainer-Service':'1'}
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        with patch.object(replay,'urlopen',return_value=response), patch.dict(os.environ,{'XTRAINER_UI_TASK':directory}):
            response.read.return_value = json.dumps({'tasks':tasks}).encode()
            replay.assert_ui_idle()
            tasks['reset'] = {'state':'running','directory':str(self.root/'other-task')}
            response.read.return_value = json.dumps({'tasks':tasks}).encode()
            with self.assertRaisesRegex(RuntimeError, 'reset'):
                replay.assert_ui_idle()

    def test_telemetry_counts_commands_and_marks_complete_only_after_arrival(self):
        trajectory = replay.load_trajectory(self.episode)
        class Stop:
            now = 0.
            def is_set(self):return False
            def wait(self, seconds):self.now += seconds
        stop = Stop()
        class Env:
            commands = []
            terminal = 0
            def step(self, target, flags):
                self.commands.append(target.copy())
                measured = target.copy()
                if np.array_equal(target, trajectory.targets[-1]):
                    self.terminal += 1
                    if self.terminal <= 3:measured[0] += .1
                return {'joint_positions':measured}
        env = Env()
        output = io.StringIO()
        with patch.dict(os.environ,{'XTRAINER_UI_TASK':'/tmp/mock-ui-task'}), patch.object(replay,'reset_to_start',return_value=trajectory.targets[0]), redirect_stdout(output):
            self.assertTrue(replay.play_trajectory(env,trajectory,trajectory.targets[0],stop,clock=lambda:stop.now))
        events = [json.loads(line[10:])['data'] for line in output.getvalue().splitlines() if line.startswith('@xtrainer:')]
        self.assertEqual(events[0]['phase'],'aligning')
        self.assertEqual(events[-1]['phase'],'complete')
        self.assertEqual(events[-1]['completed_frames'],3)
        self.assertTrue(any(event['phase']=='waiting' for event in events))
        self.assertGreaterEqual(env.terminal,6)
        np.testing.assert_array_equal(env.commands[:3],trajectory.targets)

if __name__ == '__main__':
    unittest.main()
