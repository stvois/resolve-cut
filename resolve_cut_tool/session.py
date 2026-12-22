"""User-local CLI discovery and scene context. No Resolve calls."""
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from . import scene_ids


def config_path():
    return Path(os.environ.get('RESOLVE_CUT_CONFIG') or
                Path(os.environ.get('LOCALAPPDATA', Path.home() / '.local/share')) / 'ResolveCut/settings.json')


def load():
    path = config_path()
    if not path.exists():
        return {'schema': 1, 'libraries': []}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('schema') != 1:
        raise ValueError('Resolve Cut 로컬 설정 형식을 확인하세요: ' + str(path))
    return data


def save(data):
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
        temporary = Path(stream.name)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def scene_number(value):
    return scene_ids.parse(value)


def set_root(folder):
    root = Path(folder).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError('씬 저장소 폴더를 지정하세요.')
    data = load()
    data['active_root'] = str(root)
    data['libraries'] = list(dict.fromkeys([*data.get('libraries', []), str(root)]))
    save(data)
    return data


def remember_source(source):
    source = Path(source).resolve(strict=True)
    if not source.is_file():
        raise ValueError('원본 영상 파일을 지정하세요.')
    data = load()
    scene = next((p for p in source.parents if scene_ids.folder(p.name) is not None), None)
    if scene:
        data = set_root(scene.parent)
    elif not data.get('active_root') or not source.is_relative_to(Path(data['active_root']).resolve()):
        data['active_root'] = None
    data['last_source'] = str(source)
    save(data)
    return data


def resolve_scene(value):
    number = scene_number(value)
    if number is None:
        raise ValueError('씬 번호 형식: s21 / 21 / 21씬')
    root_value = load().get('active_root')
    if not root_value:
        raise ValueError('씬 저장소가 없습니다. 첫 영상 경로 또는 context set <씬 저장소>를 지정하세요.')
    root = Path(root_value).resolve(strict=True)
    folders = [p for p in root.iterdir() if p.is_dir() and scene_ids.folder(p.name) == number]
    if len(folders) != 1:
        raise ValueError('씬 폴더가 없거나 여러 개입니다: ' + str(root) + '\n' + '\n'.join(map(str, folders)))
    folder = folders[0].resolve()
    if not folder.is_relative_to(root):
        raise ValueError('씬 폴더가 저장소 밖을 가리킵니다.')
    excluded = {'drt', 'drx', 'output', 'outputs', 'render', 'renders', 'cache', 'gallery', '.git'}
    files = sorted(p.resolve() for p in folder.rglob('*') if p.is_file()
                   and p.suffix.lower() in ('.mov', '.mp4')
                   and not any(part.casefold() in excluded for part in p.relative_to(folder).parts[:-1]))
    files = list(dict.fromkeys(files))
    structured=[p for p in files if scene_ids.VIDEO.fullmatch(p.name)]
    if structured:
        files=[p for p in structured if (m:=scene_ids.VIDEO.fullmatch(p.name))
               and m[2].upper()=='2K' and scene_ids.parse(m[1])==number]
    if any(not p.is_relative_to(root) for p in files):
        raise ValueError('영상이 저장소 밖을 가리킵니다.')
    if len(files) != 1:
        raise ValueError('원본 영상을 하나로 정할 수 없습니다. 파일 경로를 지정하세요:\n' +
                         ('\n'.join(map(str, files)) or str(folder)))
    return files[0]


def install_agent(skills_dir=None):
    assets = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
    text = (assets / 'skills/resolve-cut/SKILL.md').read_text(encoding='utf-8')
    base = Path(skills_dir) if skills_dir else Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'skills'
    target = base / 'resolve-cut/SKILL.md'
    if target.exists() and 'Resolve Cut managed skill' not in target.read_text(encoding='utf-8'):
        raise ValueError('기존 사용자 스킬을 덮어쓰지 않습니다: ' + str(target))
    data = load()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
    frozen = bool(getattr(sys, 'frozen', False))
    data['cli_command'] = [str(Path(sys.executable).resolve())] + ([] if frozen else ['-m', 'resolve_cut_tool'])
    data['cli_workdir'] = str(Path(sys.executable).resolve().parent if frozen else assets)
    data['docs_dir'] = data['cli_workdir']
    data['skill'] = str(target.resolve())
    save(data)
    from . import lut_profiles
    try:lut_install=lut_profiles.install()
    except OSError as exc:lut_install=dict(status='needs_install',error=str(exc))
    return dict(lut_install=lut_install,skill=str(target), config=str(config_path()), cli_command=data['cli_command'],
                note='새 채팅에서 리졸브컷 사용해줘 / Use Resolve Cut. 스킬이 안 보이면 앱을 다시 시작하세요.')
