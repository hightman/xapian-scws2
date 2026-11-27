"""Shared release identity, archive integrity and patch selection helpers."""
import hashlib
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import urljoin, urlparse
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DOWNLOAD_PAGE = 'https://xapian.org/download'
KNOWN_SHA256 = {
    '2.1.0': '8e1259586d342e3d12b5e1f772e9185a10f2ba16e541566b5c3c239f71b8aacc',
}


def version_tuple(value):
    if not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value):
        raise ValueError('version must be a release number such as 2.1.0')
    version = tuple(map(int, value.split('.')))
    if version < (2, 0, 0):
        raise ValueError('Xapian Core 2.0.0 or newer is required')
    return version


def source_url(version):
    version_tuple(version)
    return f'https://oligarchy.co.uk/xapian/{version}/xapian-core-{version}.tar.xz'


class ReleaseLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.releases = []

    def handle_starttag(self, tag, attrs):
        if tag != 'a':
            return
        url = urljoin(DOWNLOAD_PAGE, dict(attrs).get('href', ''))
        parsed = urlparse(url)
        match = re.fullmatch(r'/xapian/([0-9]+\.[0-9]+\.[0-9]+)/xapian-core-\1\.tar\.xz', parsed.path)
        if parsed.scheme == 'https' and parsed.hostname in {'oligarchy.co.uk', 'xapian.org'} and match:
            self.releases.append(match[1])


def latest_version():
    with urlopen(DOWNLOAD_PAGE, timeout=60) as response:
        page = response.read().decode('utf-8')
    links = ReleaseLinks()
    links.feed(page)
    if not links.releases:
        raise ValueError('no stable xapian-core release link on the official download page')
    # The primary stable release precedes previous stable branches on this page.
    version = links.releases[0]
    version_tuple(version)
    return version


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def archive_version(path):
    match = re.fullmatch(r'xapian-core-([0-9]+\.[0-9]+\.[0-9]+)\.tar\.xz', Path(path).name)
    if not match:
        raise ValueError('archive must be named xapian-core-X.Y.Z.tar.xz')
    version_tuple(match[1])
    return match[1]


def verify_archive(path, version, expected=None):
    digest = sha256(path)
    known = KNOWN_SHA256.get(version)
    if known and digest != known:
        raise ValueError(f'archive SHA256 differs from the recorded official release {version}')
    if expected and digest != expected.lower():
        raise ValueError('archive SHA256 differs from --sha256')
    if not known and not expected:
        raise ValueError('this release has no recorded SHA256; supply --sha256 explicitly')
    return digest


def select_patch(version):
    target = version_tuple(version)
    candidates = []
    for path in (ROOT / 'patches').glob('xapian-core-*-scws2.patch'):
        match = re.fullmatch(r'xapian-core-([0-9]+\.[0-9]+\.[0-9]+)-scws2\.patch', path.name)
        if match:
            base = version_tuple(match[1])
            if base[0] == target[0]:
                candidates.append((base, path))
    if not candidates:
        raise ValueError(f'no maintained patch for Xapian major version {target[0]}')
    earlier = [item for item in candidates if item[0] <= target]
    return max(earlier) if earlier else min(candidates)


def release_patch(path, version):
    # Adapt only AC_INIT's version; never relax patch matching or alter code.
    text, count = re.subn(
        r'(^[-+]AC_INIT\(\[xapian-(?:core|scws2)\], \[)[^]]+(\])',
        lambda m: m[1] + version + m[2], path.read_text(), flags=re.M)
    if count != 2:
        raise ValueError(f'expected exactly two AC_INIT version lines in {path}')
    return text
