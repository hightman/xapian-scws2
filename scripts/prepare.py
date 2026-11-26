#!/usr/bin/env python3
"""Verify, patch and regenerate Xapian 2.1.0 sources without overwriting."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tarfile
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHA256 = '8e1259586d342e3d12b5e1f772e9185a10f2ba16e541566b5c3c239f71b8aacc'
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('archive', type=Path)
p.add_argument('destination', type=Path, nargs='?', default=ROOT / 'build/xapian-scws2-2.1.0')
a = p.parse_args()
if hashlib.sha256(a.archive.read_bytes()).hexdigest() != SHA256:
    p.error('archive SHA256 differs from the researched official release')
destination = a.destination.resolve()
if destination.exists():
    p.error(f'destination exists: {destination}')
destination.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix='xapian-prepare-', dir=destination.parent) as temp:
    with tarfile.open(a.archive) as archive:
        # Python 3.12+ safe extraction; never extract outside the temporary root.
        archive.extractall(temp, filter='data')
    source = Path(temp) / 'xapian-core-2.1.0'
    subprocess.run(['patch', '-p1', '-f', '-F0', '-i',
                    str(ROOT / 'patches/xapian-core-2.1.0-scws2.patch')], cwd=source, check=True)
    subprocess.run([sys.executable, str(ROOT / 'scripts/regenerate.py'), str(source)], check=True)
    shutil.move(str(source), destination)
print(destination)
