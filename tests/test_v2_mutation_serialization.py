"""Same-process callers serialize while foreign workspace leases stay authoritative."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import unittest

from framzia.v2.store import mutation_lock, output_path


class MutationSerializationTests(unittest.TestCase):
    def test_same_workspace_threads_wait_for_long_local_transaction_without_false_conflict(self):
        with tempfile.TemporaryDirectory(prefix='framzia-local-serialization-') as temporary:
            root = Path(temporary)
            entered = threading.Event()
            release = threading.Event()
            attempting = threading.Event()
            finished = threading.Event()
            errors = []
            def first():
                with mutation_lock(root):
                    entered.set()
                    if not release.wait(10):
                        errors.append('Owner release was not observed.')
            def second():
                attempting.set()
                try:
                    with mutation_lock(root):
                        (root / 'SYNTHETIC_ONLY.txt').write_text('serialized', encoding='utf-8')
                except Exception as error:
                    errors.append(str(error))
                finally:
                    finished.set()
            owner = threading.Thread(target=first)
            waiter = threading.Thread(target=second)
            owner.start()
            self.assertTrue(entered.wait(5))
            waiter.start()
            self.assertTrue(attempting.wait(5))
            try:
                self.assertFalse(finished.wait(4.3), 'A local waiter must not time out as a foreign filesystem lease.')
            finally:
                release.set()
                owner.join(10)
                waiter.join(10)
            self.assertTrue(finished.is_set())
            self.assertFalse(errors)
            self.assertEqual((root / 'SYNTHETIC_ONLY.txt').read_text(encoding='utf-8'), 'serialized')
            self.assertFalse(output_path(root, '.lock').exists())

    def test_nested_other_workspace_cannot_bypass_real_foreign_process_lease(self):
        with tempfile.TemporaryDirectory(prefix='framzia-root-bound-lock-') as temporary:
            parent = Path(temporary)
            owner_root, foreign_root = parent / 'first', parent / 'second'
            environment = os.environ.copy()
            environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])
            child_source = ('import sys; from pathlib import Path; from framzia.v2.store import mutation_lock; '
                'scope=mutation_lock(Path(sys.argv[1])); scope.__enter__(); '
                'print("SYNTHETIC ONLY lease acquired",flush=True); sys.stdin.readline(); scope.__exit__(None,None,None)')
            child = subprocess.Popen([sys.executable, '-u', '-c', child_source, str(foreign_root)],
                                     env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True)
            try:
                self.assertIn('lease acquired', child.stdout.readline())
                foreign_lock = output_path(foreign_root, '.lock')
                original = foreign_lock.read_bytes()
                with mutation_lock(owner_root):
                    with mutation_lock(owner_root):
                        self.assertTrue(output_path(owner_root, '.lock').exists())
                    with self.assertRaisesRegex(ValueError, 'busy'):
                        with mutation_lock(foreign_root):
                            self.fail('Nested workspace must acquire its own filesystem lease.')
                    self.assertEqual(foreign_lock.read_bytes(), original)
                self.assertEqual(foreign_lock.read_bytes(), original)
            finally:
                stdout, stderr = child.communicate('SYNTHETIC ONLY release\n', timeout=10)
                self.assertEqual(child.returncode, 0, stdout + stderr)
            self.assertFalse(output_path(foreign_root, '.lock').exists())


if __name__ == '__main__':
    unittest.main()
