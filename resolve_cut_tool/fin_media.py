"""Read-only fin media inventory, separate from approval-worthy 4K results."""
import json
import re
from pathlib import Path
from . import scene_ids

GENERATED=re.compile(r'^(.*)_preview(?:_[0-9]+)?\.mp4$',re.I)


def signature(path):
    path=Path(path);stat=path.stat()
    return dict(name=path.name,bytes=stat.st_size,mtime_ns=stat.st_mtime_ns)


def folders_for(directory):
    directory=Path(directory)
    if directory.name.casefold()=='fin':return [directory]
    try:return [p for p in directory.iterdir() if p.is_dir() and p.name.casefold()=='fin']
    except OSError:return []


def inventory(root,number,folders):
    from .web_catalog import asset
    movies={};previews={};root=Path(root).resolve()
    for folder in folders:
        folder=Path(folder)
        if not folder.resolve().is_relative_to(root):continue
        try:files=list(folder.iterdir())
        except OSError:continue
        for path in files:
            if path.name.startswith('.') or path.suffix.lower() not in ('.mov','.mp4') or not path.is_file():continue
            generated=GENERATED.fullmatch(path.name)
            check_name=generated[1]+'.mp4' if generated else path.name
            match=scene_ids.VIDEO.fullmatch(check_name)
            if match and scene_ids.parse(match[1])!=number:continue
            try:
                item=asset(path,root)
                if item['bytes']<=0:continue
                item['mtime_ns']=path.stat().st_mtime_ns
                item['generated_preview']=bool(generated);item['stale']=False
                if generated:
                    sidecar=path.with_suffix('.resolve-cut.json')
                    if sidecar.is_file() and sidecar.stat().st_size<32768:
                        record=json.loads(sidecar.read_text(encoding='utf-8'))
                        source=folder/record['source']['name']
                        if source.parent!=folder or not source.resolve().is_relative_to(root):continue
                        item['stale']=not source.is_file() or signature(source)!=record['source']
                (movies if path.suffix.lower()=='.mov' else previews)[item['id']]=item
            except (OSError,ValueError,KeyError,TypeError):continue
    ordered=sorted(previews.values(),key=lambda x:(x['stale'],not x['generated_preview'],-x['mtime_ns'],x['name'].casefold()))
    return dict(fin_movies=sorted(movies.values(),key=lambda x:x['name'].casefold()),fin_mp4s=ordered,
                preview_videos=[v for v in ordered if v['generated_preview']])
