"""Offline checks for release selection, cache integrity and failure handling."""
import contextlib
import ast
import io
from pathlib import Path
import subprocess
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import release
import upstream


class ReleaseTests(unittest.TestCase):
    def test_version_boundary(self):
        self.assertEqual(upstream.version_tuple('2.0.0'), (2, 0, 0))
        for value in ('1.4.32', '2.1', '2.1.0-rc1', '../2.1.0', '02.1.0'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                upstream.version_tuple(value)

    def test_latest_uses_primary_stable_link(self):
        html = b'''<a href="https://example.com/xapian/9.0.0/xapian-core-9.0.0.tar.xz">fake</a>
        <a href="https://oligarchy.co.uk/xapian/2.10.0/xapian-core-2.10.0.tar.xz">stable</a>
        <a href="https://oligarchy.co.uk/xapian/1.4.32/xapian-core-1.4.32.tar.xz">previous</a>'''
        with patch.object(upstream, 'urlopen', return_value=io.BytesIO(html)):
            self.assertEqual(upstream.latest_version(), '2.10.0')
        with patch.object(upstream, 'urlopen', return_value=io.BytesIO(b'layout changed')):
            with self.assertRaises(ValueError):
                upstream.latest_version()

    def test_patch_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'patches').mkdir()
            for version in ('2.1.0', '2.2.0', '2.10.0'):
                (root / f'patches/xapian-core-{version}-scws2.patch').touch()
            with patch.object(upstream, 'ROOT', root):
                self.assertEqual(upstream.select_patch('2.2.0')[0], (2, 2, 0))
                self.assertEqual(upstream.select_patch('2.3.0')[0], (2, 2, 0))
                self.assertEqual(upstream.select_patch('2.11.0')[0], (2, 10, 0))
                self.assertEqual(upstream.select_patch('2.0.0')[0], (2, 1, 0))
                with self.assertRaises(ValueError):
                    upstream.select_patch('3.0.0')

    def test_only_ac_init_version_is_adapted(self):
        path = upstream.select_patch('2.1.0')[1]
        original = path.read_text()
        adapted = upstream.release_patch(path, '2.2.0')
        before, after = original.splitlines(), adapted.splitlines()
        changes = [(a, b) for a, b in zip(before, after) if a != b]
        self.assertEqual(len(before), len(after))
        self.assertEqual(len(changes), 2)
        self.assertTrue(all('AC_INIT' in a and '2.2.0' in b for a, b in changes))

    def test_unknown_archive_requires_explicit_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / 'xapian-core-2.2.0.tar.xz'
            archive.write_bytes(b'fixture')
            with self.assertRaises(ValueError):
                upstream.verify_archive(archive, '2.2.0')
            digest = upstream.sha256(archive)
            self.assertEqual(upstream.verify_archive(archive, '2.2.0', digest), digest)
            with self.assertRaises(ValueError):
                upstream.verify_archive(archive, '2.2.0', '0' * 64)
            with self.assertRaises(ValueError):
                upstream.verify_archive(archive, '2.1.0', digest)

    def make_release(self, directory):
        directory.mkdir(exist_ok=True)
        output = directory / 'xapian-scws2-2.1.0.tar.gz'
        content = b'AC_INIT([xapian-scws2], [2.1.0], [bugs])\n'
        with tarfile.open(output, 'w:gz') as archive:
            info = tarfile.TarInfo('xapian-scws2-2.1.0/configure.ac')
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
        Path(str(output) + '.sha256').write_text(upstream.sha256(output) + '  ' + output.name + '\n')
        return output

    def test_cache_requires_digest_and_correct_version(self):
        with tempfile.TemporaryDirectory() as temp:
            output = self.make_release(Path(temp))
            self.assertTrue(release.cached_release(output, '2.1.0'))
            self.assertFalse(release.cached_release(output, '2.2.0'))
            checksum = Path(str(output) + '.sha256')
            checksum.unlink()
            self.assertFalse(release.cached_release(output, '2.1.0'))
            checksum.write_text('0' * 64 + '  ' + output.name + '\n')
            self.assertFalse(release.cached_release(output, '2.1.0'))

    def test_download_records_and_rechecks_digest(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            with patch.object(release, 'urlopen', return_value=io.BytesIO(b'archive fixture')) as request:
                archive, digest = release.download('2.2.0', Path(temp))
                self.assertEqual(digest, upstream.sha256(archive))
                release.download('2.2.0', Path(temp))
                self.assertEqual(request.call_count, 1)
            archive.write_bytes(b'corrupt')
            with self.assertRaises(ValueError):
                release.download('2.2.0', Path(temp))

    def test_cache_hit_skips_build(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_release(root / 'dist')
            with patch.object(release, 'ROOT', root), patch.object(sys, 'argv', ['release.py', '2.1.0']), \
                    patch.object(release, 'download') as download, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(release.main(), 0)
                download.assert_not_called()

    def test_failure_preserves_previous_release_and_diagnostics(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = self.make_release(root / 'dist')
            original = output.read_bytes()
            for name in ('include/scws2.h', 'etc/dict.xdb', 'tools/scws2-dict.c'):
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.touch()
            commands = []

            def command(argv, **kwargs):
                commands.append(list(map(str, argv)))
                if argv[0] == 'make':
                    raise subprocess.CalledProcessError(1, argv)

            argv = ['release.py', '2.1.0', '--force', '--scws2-prefix', temp, '--scws2-source', temp]
            with patch.object(release, 'ROOT', root), patch.object(sys, 'argv', argv), \
                    patch.object(release, 'download', return_value=(root / 'upstream.tar.xz', 'digest')), \
                    patch.object(release.subprocess, 'run', side_effect=command), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(release.main(), 1)
            self.assertEqual(output.read_bytes(), original)
            self.assertFalse(any('package.py' in item for argv in commands for item in argv))
            self.assertTrue(list((root / 'build').glob('release-*/build.log')))

    def test_real_patch_conflict_preserves_rejected_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scripts = root / 'scripts'
            scripts.mkdir()
            (root / 'patches').mkdir()
            for name in ('prepare.py', 'upstream.py'):
                shutil.copyfile(upstream.ROOT / 'scripts' / name, scripts / name)
            baseline = upstream.select_patch('2.1.0')[1]
            shutil.copyfile(baseline, root / 'patches' / baseline.name)
            archive = root / 'xapian-core-2.2.0.tar.xz'
            # A future source whose configure context is incompatible.
            content = b'AC_INIT([xapian-core], [2.2.0], [bugs])\n'
            with tarfile.open(archive, 'w:xz') as output:
                info = tarfile.TarInfo('xapian-core-2.2.0/configure.ac')
                info.size = len(content)
                output.addfile(info, io.BytesIO(content))
            result = subprocess.run([sys.executable, str(scripts / 'prepare.py'),
                                     str(archive), str(root / 'source'),
                                     '--sha256', upstream.sha256(archive)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('diagnostics retained', result.stderr)
            self.assertFalse((root / 'source').exists())
            self.assertTrue(list(root.glob('xapian-prepare-*/xapian-core-2.2.0/configure.ac.rej')))

    def test_gen_patch_defaults_to_target_version_filename(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            scripts = root / 'scripts'
            scripts.mkdir()
            (root / 'patches').mkdir()
            for name in ('gen-patch.py', 'upstream.py'):
                shutil.copyfile(upstream.ROOT / 'scripts' / name, scripts / name)
            module = ast.parse((scripts / 'gen-patch.py').read_text())
            names = next(ast.literal_eval(node.value) for node in module.body
                         if isinstance(node, ast.Assign) and any(
                             isinstance(target, ast.Name) and target.id == 'FILES' for target in node.targets))
            for tree, project in [('pristine', 'xapian-core'), ('modified', 'xapian-scws2')]:
                for name in names:
                    path = root / tree / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(f'AC_INIT([{project}], [2.2.0], [bugs])\n' if name == 'configure.ac' else '')
            subprocess.run([sys.executable, str(scripts / 'gen-patch.py'),
                            str(root / 'pristine'), str(root / 'modified')], check=True, capture_output=True)
            self.assertTrue((root / 'patches/xapian-core-2.2.0-scws2.patch').is_file())
            self.assertFalse((root / 'patches/xapian-core-2.1.0-scws2.patch').exists())


if __name__ == '__main__':
    unittest.main()
