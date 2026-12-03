from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import filmdub as f
import probe_caption_failures as p


class CropProbeTests(unittest.TestCase):
    def test_plan_only_failed_finish_and_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = {'path': 'video.mp4', 'sha256': 'hash', 'width': 1920, 'height': 1080}
            data = {'source': source, 'lines': [{'id': 'line_001', 'original': '\u56e2\u56e2'}]}
            audit = root/'subtitle-regions/previous'; audit.mkdir(parents=True)
            f.atomic_json(audit/'regions.json', {'spec': {'source': source,
                'samples': [{'id': 'line_001', 'text': '\u56e2\u56e2', 'frame': 20}]},
                'issues': {'line_001': 'missing'}})
            f.atomic_json(audit/'ocr.json', {'detections': [
                {'frame': 20, 'text': '\u56e2\u56e2', 'confidence': .51,
                 'bbox': {'x': 900, 'y': 970, 'width': 100, 'height': 60}},
                {'frame': 20, 'text': '\u4e0d\u76f8\u5173', 'confidence': .99,
                 'bbox': {'x': 100, 'y': 100, 'width': 100, 'height': 60}}]})
            batch = root/'batch.json'
            f.atomic_json(batch, {'jobs': [
                {'job': 'a', 'status': 'failed', 'stopped_at': 'finish'},
                {'job': 'b', 'status': 'failed', 'stopped_at': 'prepare'},
                {'job': 'c', 'status': 'success'}]})
            hashes = {str(x): f.file_hash(x) for x in root.rglob('*.json')}
            with patch.object(f, 'load_job', return_value=(root, data)) as load:
                result = p.plan(batch)
                load.assert_called_once_with('a')
            self.assertEqual(len(result['tasks']), 1)
            self.assertEqual(result['tasks'][0]['candidate']['text'], '\u56e2\u56e2')
            self.assertEqual(result['tasks'][0]['rect'], [840, 910, 220, 170])
            self.assertEqual(hashes, {str(x): f.file_hash(x) for x in root.rglob('*.json')})


if __name__ == '__main__':
    unittest.main()
