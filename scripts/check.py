#!/usr/bin/env python3
"""Compile and run retrieval checks against an installed Xapian/SCWS2 pair."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--xapian-prefix', type=Path, default=Path('/usr/local/xapian2'))
p.add_argument('--scws2-prefix', type=Path, default=Path('/usr/local/scws2'))
p.add_argument('--scws2-source', type=Path, default=ROOT.parent / 'scws2',
               help='SCWS2 sources containing tools/scws2-dict.c (test fixture compiler)')
a = p.parse_args()
compiler_source = a.scws2_source / 'tools/scws2-dict.c'
if not compiler_source.is_file():
    p.error('test fixture compiler source not found; pass --scws2-source=DIR')
config = str(a.xapian_prefix / 'bin/xapian-config')
flags = shlex.split(subprocess.check_output([config, '--cxxflags', '--libs'], text=True))
with tempfile.TemporaryDirectory(prefix='xapian-scws2-check-') as temp:
    temp = Path(temp)
    fixture = temp / 'fixture.xdb'
    fixture_compiler = temp / 'scws2-dict'
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + ['-std=c11', '-O2', str(compiler_source), '-o', str(fixture_compiler)], check=True)
    subprocess.run([str(fixture_compiler), str(ROOT / 'tests/fixture.tsv'), str(fixture)], check=True)
    for program in ['integration', 'compatibility']:
        command = shlex.split(os.environ.get('CXX', 'c++'))
        command += ['-std=c++17', '-Wall', '-Wextra', str(ROOT / ('tests/' + program + '.cc')),
                    '-I' + str(a.scws2_prefix / 'include'), '-L' + str(a.scws2_prefix / 'lib'),
                    '-Wl,-rpath,' + str(a.scws2_prefix / 'lib'),
                    '-Wl,-rpath,' + str(a.xapian_prefix / 'lib')]
        dependencies = [] if '-lscws2' in flags else ['-lscws2']
        binary = temp / program
        subprocess.run(command + flags + dependencies + ['-o', str(binary)], check=True)
        arguments = [str(binary), str(fixture)]
        if program == 'compatibility':
            arguments.append(str(temp / 'databases'))
        subprocess.run(arguments, check=True)
