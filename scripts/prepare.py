#!/usr/bin/env python3
"""Verify, patch and regenerate a Xapian release without overwriting."""
import argparse
import json
from pathlib import Path
import shutil
import re
import subprocess
import tarfile
import sys
import tempfile

from upstream import (ROOT, archive_version, release_patch, select_patch,
                      sha256, source_url, verify_archive)

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('archive', type=Path)
p.add_argument('destination', type=Path, nargs='?')
p.add_argument('--sha256', help='expected archive digest (required for unrecorded releases)')
a = p.parse_args()
try:
    version = archive_version(a.archive)
    digest = verify_archive(a.archive, version, a.sha256)
    base, patch = select_patch(version)
except (ValueError, OSError) as error:
    p.error(str(error))
destination = (a.destination or ROOT / f'build/xapian-scws2-{version}').resolve()
if destination.exists():
    p.error(f'destination exists: {destination}')
destination.parent.mkdir(parents=True, exist_ok=True)
# Preserve rejected hunks on failure, including for direct use.
temp = Path(tempfile.mkdtemp(prefix='xapian-prepare-', dir=destination.parent))
try:
    with tarfile.open(a.archive) as archive:
        # Python 3.12+ safe extraction; never extract outside the temporary root.
        archive.extractall(temp, filter='data')
    source = temp / f'xapian-core-{version}'
    match = re.search(r'AC_INIT\(\[xapian-core\],\s*\[([^]]+)\]', (source / 'configure.ac').read_text())
    if not match or match[1] != version:
        raise ValueError('archive configure.ac does not match the requested release')
    adapted = temp / 'integration.patch'
    adapted.write_text(release_patch(patch, version))
    print(f'Applying {patch.name} to Xapian {version} (zero fuzz)', flush=True)
    subprocess.run(['patch', '-p1', '-f', '-F0', '-i', str(adapted)], cwd=source, check=True)
    subprocess.run([sys.executable, str(ROOT / 'scripts/regenerate.py'), str(source)], check=True)
    (source / 'SCWS2_SOURCE.json').write_text(json.dumps({
        'version': version, 'source_url': source_url(version), 'source_sha256': digest,
        'patch': patch.name, 'patch_sha256': sha256(patch),
        'patch_base_version': '.'.join(map(str, base)),
    }, indent=2) + '\n')
    shutil.move(str(source), destination)
except Exception:
    print(f'Preparation failed; diagnostics retained in {temp}', file=sys.stderr)
    raise
else:
    shutil.rmtree(temp)
print(destination)
