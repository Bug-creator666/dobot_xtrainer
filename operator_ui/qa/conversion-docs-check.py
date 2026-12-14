"""Convert an isolated dataset using UI argv and verify both default doc artifacts."""
import json
import os
from pathlib import Path
import pickle
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'operator_ui/backend'))
from commands import conversion_argv

with tempfile.TemporaryDirectory(prefix='xtrainer-conversion-docs-') as directory:
    base = Path(directory)
    source, output = base / 'collect_data', base / 'converted'
    expected_states = {}
    for episode, brightness in enumerate((20, 120, 220)):
        path = source / f'episode_{episode:03d}'
        (path / 'observation').mkdir(parents=True)
        for view in ('topImg', 'leftImg', 'rightImg'):
            (path / view).mkdir()
        for frame in range(3):
            state = np.arange(14, dtype=np.float32)*.02 + episode*.1 + frame*.01
            state[[6, 13]] = [.3, .8]
            expected_states[episode, frame] = state
            with (path / 'observation' / f'{frame}.pkl').open('wb') as handle:
                pickle.dump({'joint_positions': state}, handle)
            for view in ('topImg', 'leftImg', 'rightImg'):
                Image.new('RGB', (640, 480), (brightness+frame,)*3).save(path / view / f'{frame}.jpg')
    argv = conversion_argv({'source': str(source), 'destination': str(output),
                            'prompt': 'default doc artifacts test', 'fps': 25, 'actionMode': 'abs'}, sys.executable)
    assert '--with-state-center' not in argv and '--with-replay' not in argv
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
    result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert {p.name for p in (output / 'doc').iterdir()} == {'tasks.jsonl', 'state_center.json', 'replay.jsonl'}
    center = json.loads((output / 'doc/state_center.json').read_text())
    assert center['method'] == 'euclidean_medoid_first_rgb_three_views'
    assert center['state_dim'] == 14 and center['num_episodes'] == 3
    assert center['medoid_row_episode_index'] == 1 and center['medoid_row_frame_index'] == 0
    np.testing.assert_array_equal(np.asarray(center['state'], dtype=np.float32), expected_states[1, 0])
    replay = [json.loads(line) for line in (output / 'doc/replay.jsonl').read_text().splitlines()]
    expected_keys = [(episode, frame) for episode in range(3) for frame in range(3)]
    assert [(row['episode_index'], row['frame_index']) for row in replay] == expected_keys
    for key, record in zip(expected_keys, replay):
        assert set(record) == {'episode_index', 'frame_index', 'state'}
        np.testing.assert_array_equal(np.asarray(record['state'], dtype=np.float32), expected_states[key])
    data = pd.read_parquet(output / 'data/chunk-000/file-000.parquet')
    assert len(data) == len(replay) == 9
    for index, key in enumerate(expected_keys):
        episode, frame = key
        np.testing.assert_array_equal(data.iloc[index]['action'], expected_states[episode, min(frame+1, 2)])
    assert len(list((output / 'videos').rglob('*.mp4'))) == 9
    print(json.dumps({'status': 'passed', 'defaultDocFiles': ['tasks.jsonl', 'state_center.json', 'replay.jsonl'],
                      'representativeEpisode': 1, 'representativeFrame': 0, 'stateDimensions': 14,
                      'replayFrames': 9, 'videos': 9, 'actionSemanticsUnchanged': True,
                      'usesUiArgvWithoutExtraFlags': True}, indent=2))
