from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse
ROOT=Path(__file__).resolve().parent.parent
errors=[]
class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for key,value in attrs:
            if key not in ('href','src') or not value: continue
            url=urlparse(value)
            if url.scheme or url.netloc or not url.path: continue
            target=(self.file.parent / unquote(url.path)).resolve()
            if not target.exists(): errors.append(f'{self.file.relative_to(ROOT)}: {value}')
for file in ROOT.rglob('*.html'):
    parser=Links(); parser.file=file; parser.feed(file.read_text())
assert not errors, '\n'.join(errors)
print('Local HTML links: OK')
