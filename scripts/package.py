#!/usr/bin/env python3
"""Create xapian-scws2-<upstream version>.tar.gz from a pristine release archive."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('archive', type=Path)
p.add_argument('--output-dir', type=Path, default=ROOT / 'dist')
a = p.parse_args()
a.output_dir.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix='xapian-scws2-package-') as work:
    source = Path(work) / 'source'
    subprocess.run([sys.executable, str(ROOT / 'scripts/prepare.py'),
                    str(a.archive.resolve()), str(source)], check=True)
    config = (source / 'configure.ac').read_text()
    match = re.search(r'AC_INIT\(\[xapian-scws2\],\s*\[([^]]+)\]', config)
    if not match:
        raise SystemExit('cannot read the upstream version from patched configure.ac')
    name = 'xapian-scws2-' + match[1]
    readme = (ROOT / 'README.md').read_text().replace('[UPSTREAM](UPSTREAM)', '[UPSTREAM.scws2](UPSTREAM.scws2)')
    (source / 'README.scws2.md').write_text(readme)
    shutil.copyfile(ROOT / 'UPSTREAM', source / 'UPSTREAM.scws2')
    checks = source / 'scws2-tests'
    shutil.copytree(ROOT / 'tests', checks / 'tests', ignore=shutil.ignore_patterns('__pycache__'))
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
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
with output.open('rb') as stream:
    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
checksum = output.with_suffix(output.suffix + '.sha256')
checksum.write_text(digest + '  ' + output.name + '\n')
print(output.resolve())
print(checksum.resolve())
