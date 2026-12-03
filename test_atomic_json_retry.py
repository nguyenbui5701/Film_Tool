import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import filmdub as f


def locked(code=5):
    exc = PermissionError('File locked')
    exc.winerror = code
    return exc


class AtomicJsonRetryTests(unittest.TestCase):
    def test_transient_windows_lock_retries_and_keeps_old_json_until_success(self):
        for code in (5, 32, 33):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/'report.json'
                f.atomic_json(path, {'old': True})
                original = f.os.replace
                attempts = []

                def replace(source, destination):
                    self.assertEqual(f.read_json(path), {'old': True})
                    self.assertEqual(f.read_json(source), {'complete': False, 'items': [1]})
                    attempts.append(source)
                    if len(attempts) < 3:
                        raise locked(code)
                    original(source, destination)

                with patch.object(f.os, 'replace', side_effect=replace), patch.object(f.time, 'sleep') as sleep:
                    f.atomic_json(path, {'complete': False, 'items': [1]})
                self.assertEqual(len(set(attempts)), 1)
                self.assertEqual(sleep.call_count, 2)
                self.assertEqual(f.read_json(path), {'complete': False, 'items': [1]})
                self.assertEqual(list(Path(tmp).glob('*.tmp')), [])

    def test_persistent_lock_is_bounded_preserves_report_and_propagates_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'report.json'
            f.atomic_json(path, {'old': True})
            with patch.object(f.os, 'replace', side_effect=locked()) as replace, \
                    patch.object(f.time, 'sleep') as sleep:
                with self.assertRaises(PermissionError):
                    f.atomic_json(path, {'new': True})
            self.assertEqual(replace.call_count, 8)
            self.assertEqual(sleep.call_count, 7)
            self.assertLessEqual(sum(c.args[0] for c in sleep.call_args_list), 4)
            self.assertEqual(f.read_json(path), {'old': True})
            self.assertEqual(list(Path(tmp).glob('*.tmp')), [])

    def test_other_errors_are_not_retried(self):
        for error in (PermissionError('Denied'), locked(87), OSError('Disk full')):
            with tempfile.TemporaryDirectory() as tmp:
                with patch.object(f.os, 'replace', side_effect=error) as replace, \
                        patch.object(f.time, 'sleep') as sleep:
                    with self.assertRaises(OSError):
                        f.atomic_json(Path(tmp)/'report.json', {'value': 1})
                self.assertEqual(replace.call_count, 1)
                sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
