from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import filmdub as f
import voice_quality as q
from test_filmdub import fixture


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = fixture()
        row = self.data['lines'][0]
        row['chosen_take'] = 'original'
        self.data['approved_audition'] = f.script_signature(self.data)
        f.atomic_json(self.root/'dialogue.json', self.data)
        (self.root/'old.wav').write_bytes(b'original audio')
        self.original = {'line_id': row['id'], 'spec': f.synthesis_spec(row, 'vieneu', 'preset_a', 1),
                         'path': 'old.wav', 'sha256': f.file_hash(self.root/'old.wav'), 'duration': 1}
        f.atomic_json(self.root/'takes.json', {'original': self.original})
        self.args = SimpleNamespace(job='test', ids=['line_001'], name='trial_v1')
        loader = patch.object(f, 'load_job', return_value=(self.root, self.data))
        loader.start()
        self.addCleanup(loader.stop)

    def worker(self, engine, action, request, response):
        items = f.read_json(request)['items']
        for item in items:
            Path(item['output']).write_bytes(str(item['spec']).encode())
        f.atomic_json(response, {'items': items})

    def test_one_alternative_cache_seed_and_manual_selection(self):
        before = (self.root/'dialogue.json').read_bytes()
        with patch.object(f, 'worker', side_effect=self.worker) as worker, \
                patch.object(f, 'duration', return_value=1), patch.object(f, 'review'):
            folder = q.regenerate(self.args)
            item = f.read_json(folder/'retry.json')['items'][0]
            self.assertEqual(item['take'], 2)
            self.assertEqual(item['spec']['seed'], self.original['spec']['seed']+1)
            self.assertEqual(item['spec']['voice'], self.original['spec']['voice'])
            self.assertEqual(item['spec']['text'], self.original['spec']['text'])
            q.regenerate(self.args)
            self.assertEqual(worker.call_count, 1)
            self.args.name = 'trial_v2'
            newer = q.regenerate(self.args)
            self.assertEqual(f.read_json(newer/'retry.json')['items'][0]['take'], 3)
        self.assertEqual((self.root/'dialogue.json').read_bytes(), before)
        self.assertEqual(f.records(self.root)['original'], self.original)
        self.assertEqual((self.root/'old.wav').read_bytes(), b'original audio')
        self.assertEqual(self.data['lines'][0]['chosen_take'], 'original')
        f.choose(SimpleNamespace(job='test', line='line_001', take=item['key'], for_review=True))
        self.assertEqual(f.read_json(self.root/'dialogue.json')['lines'][0]['chosen_take'], item['key'])

    def test_stale_session_rejected_and_failed_session_reserves_seed(self):
        with patch.object(f, 'worker', side_effect=ValueError('interrupted')), patch.object(f, 'review'):
            with self.assertRaisesRegex(ValueError, 'interrupted'):
                q.regenerate(self.args)
        self.args.name = 'new_trial'
        with patch.object(f, 'worker', side_effect=self.worker), patch.object(f, 'duration', return_value=1), \
                patch.object(f, 'review'):
            folder = q.regenerate(self.args)
        self.assertEqual(f.read_json(folder/'retry.json')['items'][0]['take'], 3)
        self.data['cast']['a']['voice'] = 'other'
        with patch.object(f, 'synthesize') as synth:
            with self.assertRaisesRegex(ValueError, 'stale'):
                q.regenerate(self.args)
            synth.assert_not_called()

    def test_invalid_ids_and_missing_approval_do_not_start_tts(self):
        for ids in ([], ['line_001', 'line_001'], ['line_999']):
            with self.assertRaises(ValueError):
                q.selected_rows(self.data, ids)
        self.data.pop('approved_audition')
        with patch.object(f, 'synthesize') as synth:
            with self.assertRaisesRegex(ValueError, 'approve-audition'):
                q.regenerate(self.args)
            synth.assert_not_called()


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class ComparisonTests(unittest.TestCase):
    def test_listening_copies_bounded_by_next_turn_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = fixture()
            row = data['lines'][0]
            render = root/'renders/old'
            render.mkdir(parents=True)
            wav = root/'old.wav'
            f.ffmpeg('-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                     '-t', '3', '-c:a', 'pcm_s24le', wav)
            for target in (render/'dialogue.vi.wav', render/'mix.vi.wav', root/'background.wav'):
                shutil.copy2(wav, target)
            sha = f.file_hash(wav)
            f.atomic_json(root/'takes.json', {'original': {'line_id': row['id'],
                'spec': f.synthesis_spec(row, 'vieneu', 'preset_a', 1),
                'path': 'old.wav', 'sha256': sha, 'duration': 3}})
            f.atomic_json(root/'dialogue.json', data)
            before = (root/'dialogue.json').read_bytes()
            manifest = {'source': data['source'], 'script': f.script_signature(data), 'mix_sha256': sha,
                'background': {'path': 'background.wav', 'sha256': sha},
                'fits': [{'id': 'line_001', 'take': 'original', 'start': .2, 'end': 1.2,
                          'original_slot_end': 1.2, 'tempo': 2.5},
                         {'id': 'line_002', 'start': 1.25}]}
            f.atomic_json(render/'render.json', manifest)
            args = SimpleNamespace(job='test', ids=['line_001'], render='old', name='listen_v1')
            with patch.object(f, 'load_job', return_value=(root, data)):
                folder = q.compare(args)
                for label in ('fitted', 'mix', 'background'):
                    self.assertAlmostEqual(f.duration(folder/('line_001-'+label+'.wav')), 1.05, places=3)
                self.assertEqual(f.file_hash(folder/'line_001-original.wav'), sha)
                self.assertIn('line_001-mix.wav', (folder/'listen.html').read_text())
                with self.assertRaisesRegex(ValueError, 'exists'):
                    q.compare(args)
                (render/'mix.vi.wav').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'mix changed'):
                    q.compare(args)
            self.assertEqual((root/'dialogue.json').read_bytes(), before)
            self.assertEqual(f.file_hash(wav), sha)


if __name__ == '__main__':
    unittest.main()
