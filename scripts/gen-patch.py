#!/usr/bin/env python3
"""Generate the integration patch from a pristine release and edited source."""
import argparse
import difflib
from pathlib import Path
import re

from upstream import version_tuple

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    'configure.ac',
    'include/xapian/query.h', 'api/query.cc', 'api/queryinternal.h', 'api/queryinternal.cc',
    'include/xapian/queryparser.h', 'include/xapian/termgenerator.h',
    'queryparser/Makefile.mk', 'queryparser/scws2-tokenizer.h',
    'queryparser/queryparser_internal.h', 'queryparser/termgenerator_internal.h',
    'queryparser/queryparser.cc', 'queryparser/termgenerator.cc',
    'queryparser/queryparser.lemony', 'queryparser/termgenerator_internal.cc',
    'tests/api_queryparser.cc',
]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('pristine', type=Path)
p.add_argument('modified', type=Path)
p.add_argument('--output', type=Path, help='default: patches/xapian-core-<version>-scws2.patch')
a = p.parse_args()
match = re.search(r'AC_INIT\(\[xapian-scws2\],\s*\[([^]]+)\]',
                  (a.modified / 'configure.ac').read_text())
if not match:
    p.error('cannot read the patched source version from configure.ac')
try:
    version_tuple(match[1])
except ValueError as error:
    p.error(str(error))
a.output = a.output or ROOT / f'patches/xapian-core-{match[1]}-scws2.patch'
patch = []
for name in FILES:
    original, modified = a.pristine / name, a.modified / name
    before = original.read_text().splitlines(keepends=True) if original.exists() else []
    after = modified.read_text().splitlines(keepends=True)
    patch.extend(difflib.unified_diff(before, after,
        fromfile='a/' + name if original.exists() else '/dev/null', tofile='b/' + name))
a.output.write_text(''.join(patch))
print(a.output)
