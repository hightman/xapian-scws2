#!/usr/bin/env python3
"""Create xapian-scws2-<upstream version>.tar.gz from a pristine release archive."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('archive', type=Path, nargs='?')
p.add_argument('--prepared-source', type=Path,
               help='package an already prepared and validated source tree')
p.add_argument('--sha256', help='expected upstream digest, passed to prepare.py')
p.add_argument('--output-dir', type=Path, default=ROOT / 'dist')
a = p.parse_args()
if (a.archive is None) == (a.prepared_source is None):
    p.error('provide either an archive or --prepared-source')
if a.prepared_source and a.sha256:
    p.error('--sha256 is only valid with an archive')
a.output_dir.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix='xapian-scws2-package-') as work:
    if a.prepared_source:
        # Copy so packaging never modifies the caller's tested source tree.
        source = Path(work) / 'source'
        shutil.copytree(a.prepared_source.resolve(), source)
    else:
        source = Path(work) / 'source'
        command = [sys.executable, str(ROOT / 'scripts/prepare.py'),
                   str(a.archive.resolve()), str(source)]
        if a.sha256:
            command += ['--sha256', a.sha256]
        subprocess.run(command, check=True)
    config = (source / 'configure.ac').read_text()
    match = re.search(r'AC_INIT\(\[xapian-scws2\],\s*\[([^]]+)\]', config)
    if not match:
        raise SystemExit('cannot read the upstream version from patched configure.ac')
    provenance = json.loads((source / 'SCWS2_SOURCE.json').read_text())
    if provenance['version'] != match[1]:
        raise SystemExit('prepared source version differs from SCWS2_SOURCE.json')
    name = 'xapian-scws2-' + match[1]
    shutil.copyfile(ROOT / 'README.md', source / 'README.scws2.md')
    checks = source / 'scws2-tests'
    shutil.copytree(ROOT / 'tests', checks / 'tests',
                    ignore=shutil.ignore_patterns('__pycache__', 'test_release.py'))
    (checks / 'scripts').mkdir()
    shutil.copyfile(ROOT / 'scripts/check.py', checks / 'scripts/check.py')
    output = a.output_dir / (name + '.tar.gz')
    # Do not distribute local Autotools caches, backups or the host Lemon binary.
    def keep(info):
        relative = Path(info.name).relative_to(name)
        if any(part in {'autom4te.cache', '__pycache__', '.git', '.DS_Store'} for part in relative.parts):
            return None
        if info.name.endswith(('~', '.orig', '.rej', '.bak')) or relative == Path('queryparser/lemon'):
            return None
        return info
    temporary = output.with_suffix(output.suffix + '.tmp')
    try:
        with tarfile.open(temporary, 'w:gz', format=tarfile.PAX_FORMAT) as archive:
            archive.add(source, arcname=name, filter=keep)
        # A direct repack must not retain a validation record for different bytes.
        output.with_suffix('.validation.json').unlink(missing_ok=True)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
with output.open('rb') as stream:
    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
checksum = output.with_suffix(output.suffix + '.sha256')
checksum.write_text(digest + '  ' + output.name + '\n')
print(output.resolve())
print(checksum.resolve())
