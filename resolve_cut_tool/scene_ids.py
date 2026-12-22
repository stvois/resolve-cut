"""Canonical scene IDs: retain integer keys; keep suffix scenes distinct."""
import re

SUFFIX=r'[a-z]*(?:_[0-9]+[a-z]*)*'
SCENE=re.compile(r'^(?:s#?\s*|씬\s*)?([0-9]{1,4})('+SUFFIX+r')(?:\s*씬)?$',re.I)
VIDEO=re.compile(r'^S#?([0-9]+'+SUFFIX+r')_2D_(2K|4K)\.(mov|mp4)$',re.I)
NON_SCENE_FOLDERS={'2d','3d','2k','4k','8k'}


def parse(value):
    if isinstance(value,bool):return None
    text=str(value).strip()
    if len(text)>64:return None
    match=SCENE.fullmatch(text)
    if not match:return None
    base=int(match[1]);suffix=match[2].lower()
    suffix=re.sub(r'_([0-9]+)',lambda m:'_'+str(int(m[1])),suffix)
    return str(base)+suffix if suffix else base


def require(value):
    result=parse(value)
    if result is None:raise ValueError('씬 형식: S12 / S#83a / s96_1')
    return result


def folder(value):
    return None if str(value).strip().casefold() in NON_SCENE_FOLDERS else parse(value)


def base_number(value):
    return int(re.match(r'[0-9]+',str(require(value)))[0])


def label(value):
    value=require(value)
    return f'S{value:02d}' if isinstance(value,int) else 'S'+value


def sort_key(value):
    text=str(require(value));match=re.fullmatch(r'([0-9]+)(.*)',text)
    parts=tuple((1,int(token[1:])) if token.startswith('_') else (0,token)
                for token in re.findall(r'_[0-9]+|[a-z]+',match[2]))
    return int(match[1]),parts
