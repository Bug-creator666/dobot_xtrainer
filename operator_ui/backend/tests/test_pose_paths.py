"""Dataset selection and pre-motion compatibility checks, with no hardware access."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import numpy as np
from safetensors.numpy import save_file

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'operator_ui/backend'), str(ROOT / 'Run_Inference')]
from core import RequestError
from pose_paths import resolve_start_pose
from start_pose import load_start_pose


class PoseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.model = self.root / 'model'
        self.model.mkdir()
        self.mean = np.arange(14, dtype=np.float32)
        self.std = np.ones(14, dtype=np.float32)
        save_file({'observation.state.mean': self.mean, 'observation.state.std': self.std,
                   'observation.state.count': np.array([10], dtype=np.int64)}, str(self.model / 'stats.safetensors'))
        (self.model / 'policy_preprocessor.json').write_text(json.dumps({'steps': [
            {'registry_name': 'normalizer_processor', 'state_file': 'stats.safetensors'}]}))

    def tearDown(self):
        self.temp.cleanup()

    def dataset(self, name):
        root = self.root / name
        (root / 'doc').mkdir(parents=True)
        (root / 'meta').mkdir()
        (root / 'doc/state_center.json').write_text(json.dumps({'state': [0.] * 14}))
        (root / 'meta/stats.json').write_text(json.dumps({'observation.state': {
            'mean': self.mean.tolist(), 'std': self.std.tolist(), 'count': [10]}}))
        return root

    def test_checkpoint_dataset_precedes_latest_conversion(self):
        trained = self.dataset('trained')
        latest = self.dataset('latest')
        (self.model / 'train_config.json').write_text(json.dumps({'dataset': {'root': str(trained)}}))
        result = resolve_start_pose(str(self.model), str(latest))
        self.assertEqual(result['path'], str(trained / 'doc/state_center.json'))
        self.assertEqual(result['source'], 'checkpoint')

    def test_moved_checkpoint_falls_back_to_conversion_and_saved_doc(self):
        root = self.dataset('converted')
        (self.model / 'train_config.json').write_text('{"dataset":{"root":"/missing-old-training-dataset"}}')
        self.assertEqual(resolve_start_pose(str(self.model), str(root))['source'], 'conversion')
        self.assertEqual(resolve_start_pose(str(self.model), '/missing', str(root / 'doc/state_center.json'))['source'], 'configured')
        with self.assertRaises(RequestError):
            resolve_start_pose(str(self.model), '/missing', str(ROOT / 'Run_Inference/act_start_pose.json'))

    def test_invalid_pose_blocks_automatic_selection(self):
        root = self.dataset('invalid')
        for value in ([0] * 13, [float('nan')] * 14, [2] * 14, []):
            (root / 'doc/state_center.json').write_text(json.dumps({'state': value}))
            with self.assertRaises(RequestError):
                resolve_start_pose(str(self.model), str(root))

    def test_matching_statistics_load_without_hardware(self):
        root = self.dataset('matching')
        state, _ = load_start_pose(root / 'doc/state_center.json', self.model)
        self.assertEqual(state.shape, (14,))

    def test_mismatched_statistics_or_missing_metadata_rejected(self):
        root = self.dataset('mismatch')
        stats = root / 'meta/stats.json'
        for field in ('mean', 'std', 'count'):
            data = {'mean': self.mean.tolist(), 'std': self.std.tolist(), 'count': [10]}
            data[field][0] += 1
            stats.write_text(json.dumps({'observation.state': data}))
            with self.assertRaisesRegex(ValueError, '不匹配'):
                load_start_pose(root / 'doc/state_center.json', self.model)
        stats.unlink()
        with self.assertRaisesRegex(ValueError, '无法校验'):
            load_start_pose(root / 'doc/state_center.json', self.model)

    def test_legacy_bound_pose_remains_supported(self):
        path = self.root / 'act_start_pose.json'
        digest = hashlib.sha256((self.model / 'stats.safetensors').read_bytes()).hexdigest()
        path.write_text(json.dumps({'state': [0] * 14, 'normalizer_sha256': digest}))
        load_start_pose(path, self.model)
        path.write_text(json.dumps({'state': [0] * 14, 'normalizer_sha256': 'wrong'}))
        with self.assertRaises(ValueError):
            load_start_pose(path, self.model)

if __name__ == '__main__':
    unittest.main()
