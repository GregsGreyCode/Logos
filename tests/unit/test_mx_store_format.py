"""The chat's sync kept between openings (gateway/ui/mx-store.js) is dropped when the chat library changes: its FORMAT
names the library's version, which must be the one vendored (gateway/ui/vendor/matrix/MANIFEST). A new library with
the old FORMAT would read a copy made by the old one."""
import re
from pathlib import Path

UI = Path(__file__).resolve().parents[2] / 'gateway' / 'ui'


def test_format_names_the_vendored_library():
    manifest = (UI / 'vendor' / 'matrix' / 'MANIFEST').read_text()
    version = re.search(r'matrix-js-sdk (\d+\.\d+\.\d+)', manifest).group(1)
    fmt = re.search(r"export const FORMAT = '([^']+)'", (UI / 'mx-store.js').read_text()).group(1)
    assert fmt.startswith(f'matrix-js-sdk {version}/'), (fmt, version)
