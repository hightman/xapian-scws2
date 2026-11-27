#!/usr/bin/env python3
"""Reuse or build and validate a versioned Xapian/scws2 source release."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen

from upstream import (ROOT, KNOWN_SHA256, latest_version, select_patch, sha256,
                      source_url, verify_archive, version_tuple)


def cached_release(output, version):
    """Never reuse an incomplete, corrupt or mislabelled local artifact."""
    checksum = Path(str(output) + '.sha256')
    if not output.is_file() or not checksum.is_file():
        return False
    try:
        if checksum.read_text().split() != [sha256(output), output.name]:
            return False
        name = f'xapian-scws2-{version}'
        with tarfile.open(output) as archive:
            config = archive.extractfile(name + '/configure.ac').read().decode()
        return f'AC_INIT([xapian-scws2], [{version}]' in config
    except (OSError, ValueError, KeyError, AttributeError, tarfile.TarError):
        return False


def download(version, directory):
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / f'xapian-core-{version}.tar.xz'
    record = Path(str(archive) + '.sha256')
    if archive.exists():
        # Unrecorded manually supplied caches must not become trusted silently.
        expected = KNOWN_SHA256.get(version)
        if not expected:
            if not record.exists():
                raise ValueError(f'unrecorded cached archive: {archive}; remove it to download officially')
            fields = record.read_text().split()
            if len(fields) != 2 or fields[1] != archive.name:
                raise ValueError(f'invalid download checksum record: {record}')
            expected = fields[0]
        digest = verify_archive(archive, version, expected)
        print(f'Using upstream cache: {archive}', flush=True)
        return archive, digest
    print(f'Downloading {source_url(version)}', flush=True)
    fd, temporary = tempfile.mkstemp(prefix=archive.name + '.', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as output, urlopen(source_url(version), timeout=60) as response:
            shutil.copyfileobj(response, output)
        digest = sha256(temporary)
        verify_archive(temporary, version, digest)
        Path(temporary).replace(archive)
        record.write_text(digest + '  ' + archive.name + '\n')
    finally:
        Path(temporary).unlink(missing_ok=True)
    return archive, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version', nargs='?', help='X.Y.Z >= 2.0.0; default: latest official stable release')
    parser.add_argument('--force', action='store_true', help='rebuild even if dist already has this version')
    parser.add_argument('--jobs', '-j', type=int, default=min(os.cpu_count() or 1, 8))
    parser.add_argument('--scws2-prefix', type=Path, default=Path('/usr/local/scws2'))
    parser.add_argument('--scws2-source', type=Path, default=ROOT.parent / 'scws2')
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    work = None
    try:
        version = args.version or latest_version()
        version_tuple(version)
        print(f'Xapian Core {version}', flush=True)
        output = ROOT / f'dist/xapian-scws2-{version}.tar.gz'
        if not args.force and cached_release(output, version):
            print(f'Using existing release (SHA256 verified): {output}')
            return 0
        _, patch = select_patch(version)
        archive, digest = download(version, ROOT / 'research/downloads')
        for required in (args.scws2_prefix / 'include/scws2.h',
                         args.scws2_prefix / 'etc/dict.xdb',
                         args.scws2_source / 'tools/scws2-dict.c'):
            if not required.is_file():
                raise ValueError(f'required SCWS2 dependency not found: {required}')
        (ROOT / 'build').mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=f'release-{version}-', dir=ROOT / 'build'))
        source, build, install = (work / name for name in ('source', 'build', 'install'))
        build.mkdir()
        environment = os.environ.copy()
        if sys.platform == 'darwin':
            environment.setdefault('lt_cv_sys_max_cmd_len', '196608')
        steps = []

        def run(label, command, cwd=ROOT):
            log = work / (label + '.log')
            print(f'{label}: {shlex.join(map(str, command))}\n  log: {log}', flush=True)
            with log.open('w') as stream:
                subprocess.run(list(map(str, command)), cwd=cwd, env=environment,
                               stdout=stream, stderr=subprocess.STDOUT, check=True)
            steps.append(label)

        run('prepare', [sys.executable, ROOT / 'scripts/prepare.py', archive, source, '--sha256', digest])
        run('configure', [source / 'configure', f'--prefix={install}',
                         f'--with-scws2={args.scws2_prefix.resolve()}',
                         '--disable-documentation', '--enable-static'], build)
        run('build', ['make', f'-j{args.jobs}'], build)
        run('install', ['make', 'install'], build)
        run('integration', [sys.executable, ROOT / 'scripts/check.py',
                            '--xapian-prefix', install, '--scws2-prefix', args.scws2_prefix.resolve(),
                            '--scws2-source', args.scws2_source.resolve()])
        tests = build / 'tests'
        run('test-build', ['make', f'-j{args.jobs}', 'apitest', 'internaltest', 'stemtest', 'unittest'], tests)
        for backend in ('none', 'inmemory', 'glass'):
            run('api-' + backend, ['./runtest', './apitest', '-b', backend], tests)
        for program in ('internaltest', 'stemtest', 'unittest'):
            run(program, ['./runtest', './' + program], tests)
        # Publish only after every required check has succeeded.
        run('package', [sys.executable, ROOT / 'scripts/package.py', '--prepared-source', source])
        if not cached_release(output, version):
            raise ValueError('packaged artifact failed its version/SHA256 check')
        report = {
            'version': version, 'validated_at': datetime.now(timezone.utc).isoformat(),
            'platform': platform.platform(), 'archive': output.name, 'sha256': sha256(output),
            'source_url': source_url(version), 'source_sha256': digest,
            'patch': patch.name, 'patch_sha256': sha256(patch),
            'scws2_prefix': str(args.scws2_prefix.resolve()),
            'steps': steps, 'work_directory': str(work),
            'scope': 'SCWS2 integration/compatibility; API none/inmemory/glass; internal/stem/unit',
        }
        output.with_suffix('.validation.json').write_text(json.dumps(report, indent=2) + '\n')
        print(f'Validated release: {output}\nLogs and build: {work}')
        return 0
    except (ValueError, OSError, subprocess.CalledProcessError, tarfile.TarError) as error:
        print(f'Release failed: {error}', file=sys.stderr)
        if work:
            print(f'Logs and failed sources retained: {work}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
