"""Build an immutable, single-plugin Antigravity catalog entry."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

from distribution import EXECUTABLES

root = Path(__file__).resolve().parents[1]
plugin = root / 'plugins/viral-video'
sys.path.insert(0, str(plugin / 'skills/viral-video'))
from viral_video.core.version import VERSION  # noqa: E402

manifest = json.loads((plugin / '.antigravity-plugin/plugin.json').read_text(encoding='utf-8'))
version = manifest['version']
assert version == VERSION, f"plugin.json version {version!r} != core VERSION {VERSION!r}"

for agent in ['codex', 'claude', 'cursor']:
    other = json.loads((plugin / f'.{agent}-plugin/plugin.json').read_text(encoding='utf-8'))
    assert other['version'] == version and other['name'] == manifest['name'], f"{agent} manifest mismatch"

out = root / 'dist'
out.mkdir(exist_ok=True)
archive = out / f'viral-video-{version}.zip'
with zipfile.ZipFile(archive, 'w') as z:
    for folder in ['.antigravity-plugin', 'assets', 'skills']:
        base = plugin / folder
        if not base.exists():
            continue
        for f in sorted(base.rglob('*')):
            if f.is_symlink():
                raise ValueError(f)
            if not f.is_file() or '__pycache__' in f.parts or f.name == '.DS_Store':
                continue
            rel = f.relative_to(base)
            if folder == 'skills':
                if rel.parts[0] != 'viral-video' or rel.parts[1] not in (
                    'SKILL.md', 'NOTICE.md', 'viral_video', 'modes', 'scripts', 'config', 'references', 'styles'
                ):
                    continue
                if f.suffix not in ('.md', '.py', '.js', '.json', '.html', '.sh', '.mjs', '.css', '.svg', '.txt') and f.name not in ('viral',):
                    continue
                if any(part.startswith('.') for part in rel.parts):
                    continue
            elif folder == 'assets':
                if f.suffix.lower() not in ('.svg', '.png', '.jpg', '.jpeg', '.webp'):
                    continue
                if any(part.startswith('.') for part in rel.parts):
                    continue
            elif rel.as_posix() != 'plugin.json':
                continue
            item = zipfile.ZipInfo(f.relative_to(plugin).as_posix())
            item.create_system = 3
            item.external_attr = (
                0o100755 if folder == 'skills' and rel.as_posix().removeprefix('viral-video/') in EXECUTABLES else 0o100644
            ) << 16
            z.writestr(item, f.read_bytes())

entry = {
    'name': manifest['name'],
    'version': version,
    'description': manifest['description'],
    'source': {
        'url': 'https://raw.githubusercontent.com/wangwei1237/viral-video/main/dist/' + archive.name,
        'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
    },
}
(root / '.antigravity-plugin/marketplace.json').write_text(
    json.dumps({'name': 'viral-video-market', 'plugins': [entry]}, ensure_ascii=False, indent=2) + '\n',
    encoding='utf-8',
)
