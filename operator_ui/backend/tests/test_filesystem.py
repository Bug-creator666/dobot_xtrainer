import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from filesystem import browse_paths


class FilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / '相机数据').mkdir()
        (self.root / '.hidden').mkdir()
        (self.root / 'pose.json').write_text('{}')
        (self.root / 'image.jpg').write_bytes(b'')

    def tearDown(self):
        self.temp.cleanup()

    def test_directory_and_json_filter(self):
        self.assertEqual([x['name'] for x in browse_paths(str(self.root))['entries']], ['相机数据'])
        data = browse_paths(str(self.root / 'pose.json'), kind='file', suffix='.json')
        self.assertEqual(data['path'], str(self.root))
        self.assertEqual([x['name'] for x in data['entries']], ['相机数据', 'pose.json'])

    def test_hidden_search_and_pagination(self):
        self.assertEqual(browse_paths(str(self.root), hidden=True, search='.hidden')['total'], 1)
        for i in range(205):
            (self.root / f'episode{i:03}').mkdir()
        first = browse_paths(str(self.root), search='episode')
        second = browse_paths(str(self.root), search='episode', offset=first['next_offset'])
        self.assertEqual((len(first['entries']), len(second['entries'])), (200, 5))
        self.assertEqual(len({x['path'] for x in first['entries'] + second['entries']}), 205)
        self.assertIsNone(second['next_offset'])

    def test_missing_output_only_finds_parent_and_never_creates(self):
        new = self.root / 'new' / 'output'
        data = browse_paths(str(new))
        self.assertFalse(data['requested_exists'])
        self.assertEqual(data['path'], str(self.root))
        self.assertFalse((self.root / 'new').exists())

    def test_environment_executable_symlink_keeps_environment_path(self):
        env_bin = self.root / 'env' / 'bin'
        env_bin.mkdir(parents=True)
        (env_bin / 'python').symlink_to(sys.executable)
        data = browse_paths(str(env_bin / 'python'), kind='file')
        self.assertEqual(data['path'], str(env_bin))
        self.assertIn(str(env_bin / 'python'), [x['path'] for x in data['entries']])

    def test_invalid_arguments(self):
        for arguments in ({'value': 'relative/path'}, {'kind': 'bad'}, {'suffix': '.exe'}, {'offset': -1}):
            with self.assertRaises(ValueError):
                browse_paths(**arguments)


if __name__ == '__main__':
    unittest.main()
