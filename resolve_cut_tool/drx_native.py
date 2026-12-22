"""Preserve native Resolve Auto Color data; edit only serial placement/Temperature.

DRX parameter layout reference: samuelgursky/davinci-resolve-mcp drx-codec.
All generated files must be round-tripped through the installed Resolve.
"""
import json
import re
import struct
import ctypes
import sys
from pathlib import Path

TEMPERATURE = 0x86000115
AUTO_COLOR = 0x8600011B
HUE_ROTATE = 0x06000004
WORKFLOW_LABELS = (
    'Auto Balance', 'RGB 계조 복원', 'Temperature', 'Lift·Gamma·Gain·Offset',
    '화이트 밸런스 Temp-Tint', 'Contrast-Saturation',
    'Secondary balance', 'Secondary Color', 'look',
)
_library = None
# Captured from Resolve 21.2's actual Cleanup Node Graph command on the
# nine-node serial graph. Coordinates are sint32 (zigzag), NOT unsigned x/y.
# Six nodes on the first row, three on the second row; input 1, output 9.
NATIVE_CLEANUP_RAW = ((911, 104), (569, 104), (231, 104), (110, 104), (450, 104), (792, 104), (783, 704), (61, 704), (664, 704))


def signed_coordinate(raw):
    return (raw >> 1) ^ -(raw & 1)


def cleanup_positions():
    return [(i+1,signed_coordinate(x),signed_coordinate(y))
            for i,(x,y) in enumerate(NATIVE_CLEANUP_RAW)]


def zstd():
    global _library
    if _library is not None:
        return _library
    candidates = [Path(__file__).with_name('libzstd.dll'),
                  Path(__file__).resolve().parent.parent / 'bin/libzstd.dll']
    if getattr(sys, 'frozen', False):
        candidates.insert(0, Path(sys._MEIPASS) / 'bin/libzstd.dll')
    path = next((p for p in candidates if p.is_file()), None)
    if not path:
        raise RuntimeError('libzstd.dll이 없습니다. 결과 폴더의 파일을 함께 유지하세요.')
    lib = ctypes.CDLL(str(path))
    size = ctypes.c_size_t; ptr = ctypes.c_void_p
    lib.ZSTD_getFrameContentSize.argtypes = [ptr,size]; lib.ZSTD_getFrameContentSize.restype = ctypes.c_ulonglong
    lib.ZSTD_decompress.argtypes = [ptr,size,ptr,size]; lib.ZSTD_decompress.restype = size
    lib.ZSTD_compressBound.argtypes = [size]; lib.ZSTD_compressBound.restype = size
    lib.ZSTD_compress.argtypes = [ptr,size,ptr,size,ctypes.c_int]; lib.ZSTD_compress.restype = size
    lib.ZSTD_isError.argtypes = [size]; lib.ZSTD_isError.restype = ctypes.c_uint
    _library = lib
    return lib


def decompress(data):
    lib = zstd(); length = lib.ZSTD_getFrameContentSize(data,len(data))
    if length > 64*1024*1024:
        raise ValueError('Unsupported DRX decompressed size')
    out = ctypes.create_string_buffer(length)
    actual = lib.ZSTD_decompress(out,length,data,len(data))
    if lib.ZSTD_isError(actual):
        raise ValueError('DRX decompression failed')
    return out.raw[:actual]


def compress(data):
    lib = zstd(); length = lib.ZSTD_compressBound(len(data)); out = ctypes.create_string_buffer(length)
    actual = lib.ZSTD_compress(out,length,data,len(data),3)
    if lib.ZSTD_isError(actual):
        raise ValueError('DRX compression failed')
    return out.raw[:actual]


def fields(data):
    pos = 0
    def integer():
        nonlocal pos
        n = shift = 0
        for _ in range(10):
            b = data[pos]; pos += 1
            n |= (b & 127) << shift
            if not b & 128:
                return n
            shift += 7
        raise ValueError('Malformed protobuf varint')
    result = []
    while pos < len(data):
        tag = integer(); number, wire = tag >> 3, tag & 7
        if wire == 0:
            value = integer()
        else:
            size = integer() if wire == 2 else {1:8, 5:4}[wire]
            value = data[pos:pos+size]; pos += size
            if len(value) != size:
                raise ValueError('Truncated protobuf')
        result.append((number, wire, value))
    return result


def varint(n):
    data = bytearray()
    while n > 127:
        data.append((n & 127) | 128); n >>= 7
    data.append(n)
    return bytes(data)


def pack(items):
    result = bytearray()
    for number, wire, value in items:
        result += varint(number*8 + wire)
        if wire == 0:
            result += varint(value)
        else:
            if wire == 2:
                result += varint(len(value))
            result += value
    return bytes(result)


def get(items, number):
    return next(v for n,w,v in items if n == number)


def put(items, number, wire, value):
    return [f for f in items if f[0] != number] + [(number, wire, value)]


def load(xml):
    match = re.search(r'<pClipFullVer>[\s\S]*?<Body>([0-9a-fA-F]+)</Body>', xml)
    if not match:
        raise ValueError('Missing clip DRX body')
    body = bytes.fromhex(match[1])
    if body[0] != 0x81:
        raise ValueError('Unsupported DRX body')
    root = fields(decompress(body[1:]))
    return root


def save(xml, root):
    body = (b'\x81' + compress(pack(root))).hex()
    return re.sub(r'(<pClipFullVer>[\s\S]*?<Body>)[0-9a-fA-F]+(</Body>)',
                  lambda m:m[1]+body+m[2], xml, count=1)


def nodes(root):
    return [fields(v) for n,w,v in fields(get(root,1)) if n == 7]


def primary(node):
    for n,w,v in fields(get(node,9)):
        if n == 1:
            block = fields(v)
            if get(block,1) == 1:
                return block
    return [(1,0,1),(3,0,1),(6,2,pack([(2,2,pack([(1,0,1)]))]))]


def params(node):
    values = fields(get(fields(get(primary(node),6)),2))
    return [fields(v) for n,w,v in values if n == 3]


def auto_data(node):
    for entry in params(node):
        if get(entry,1) == AUTO_COLOR:
            return get(entry,2)
    return None


def temperature(node):
    for entry in params(node):
        if get(entry,1) == TEMPERATURE:
            return struct.unpack('<f',get(fields(get(entry,2)),1))[0]
    return 0.


def set_temperature(node, value):
    return set_primary_float(node,TEMPERATURE,value)


def set_primary_float(node, parameter, value):
    block = primary(node)
    outer = fields(get(block,6)); inner = fields(get(outer,2))
    inner = [f for f in inner if not (f[0] == 3 and get(fields(f[2]),1) == parameter)]
    entry = [(1,0,parameter),(2,2,pack([(1,5,struct.pack('<f',float(value)))]))]
    inner.append((3,2,pack(entry)))
    block = put(block,6,2,pack(put(outer,2,2,pack(inner))))
    correctors = fields(get(node,9))
    correctors = [f for f in correctors if not (f[0] == 1 and get(fields(f[2]),1) == 1)]
    correctors.append((1,2,pack(block)))
    return put(node,9,2,pack(correctors))


def hue_ui(node):
    for entry in params(node):
        if get(entry,1)==HUE_ROTATE:
            return 50+50*struct.unpack('<f',get(fields(get(entry,2)),1))[0]
    return 50.


def with_node_hue(xml, node_index, ui):
    if not 0<=ui<=100:raise ValueError('Hue 값은 0~100이어야 합니다.')
    root=load(xml);members=nodes(root)
    if [get(n,2) for n in members].count(node_index)!=1:raise ValueError('Hue 대상 노드 불일치')
    graph=fields(get(root,1));result=[]
    for number,wire,value in graph:
        if number==7 and get(fields(value),2)==node_index:
            value=pack(set_primary_float(fields(value),HUE_ROTATE,(ui-50)/50))
        result.append((number,wire,value))
    return save(xml,put(root,1,2,pack(result)))


def compose(auto_xml, neutral_xml, value):
    auto_root = load(auto_xml)
    auto_nodes = [n for n in nodes(auto_root) if auto_data(n)]
    if len(auto_nodes) != 1:
        raise ValueError('Resolve가 생성한 Auto Color 데이터가 정확히 한 노드에 있어야 합니다.')
    # Retain the actual clip's sizing, graph IDs, and keyframe metadata.
    # A prototype's resolution must never replace the source clip's graph.
    root = auto_root
    first, second = nodes(root)
    neutral_second = nodes(load(neutral_xml))[1]
    first = put(first,9,2,get(auto_nodes[0],9))
    first = put(first,6,2,b'01 Resolve Auto Balance')
    second = put(second,9,2,get(neutral_second,9))
    second = put(set_temperature(second,value),6,2,b'02 Temperature')
    graph = [f for f in fields(get(root,1)) if f[0] != 7]
    graph += [(7,2,pack(first)),(7,2,pack(second))]
    return save(auto_xml, put(root,1,2,pack(graph)))


def compose_workflow(auto_xml, neutral_first=False):
    """Native Auto Balance, recovery corrector, and seven neutral work nodes."""
    root = load(auto_xml)
    originals = nodes(root)
    sources = [node for node in originals if auto_data(node)]
    if not neutral_first and len(sources) != 1:
        raise ValueError('Resolve 자체 Auto Color 데이터가 정확히 한 노드에 있어야 합니다.')
    start_id = get(originals[0],1)
    generated = []
    for index,label in enumerate(workflow_labels(neutral_first)):
        node = list(originals[0])
        x,y = NATIVE_CLEANUP_RAW[index]
        for number,wire,value in ((1,0,start_id+index),(2,0,index+1),(4,0,x),
                                  (5,0,y),(6,2,label.encode('utf-8')),(7,0,1)):
            node = put(node,number,wire,value)
        # This is the untouched corrector representation exported by Resolve,
        # without identity CDL writes (which would still alter Lum Mix controls).
        correctors = get(sources[0],9) if index == 0 and not neutral_first else pack([(2,2,bytes((3,4,5,6,18)))])
        node = put(node,9,2,correctors)
        generated.append(node)
    graph = fields(get(root,1))
    graph = [f for f in graph if f[0] not in (7,8)]
    count = len(WORKFLOW_LABELS)
    graph = put(graph,1,0,start_id+count-1)
    for marker,target in ((9,start_id),(10,start_id+count-1)):
        outer = fields(get(graph,marker))
        connection = put(fields(get(outer,3)),4,0,target)
        graph = put(graph,marker,2,pack(put(outer,3,2,pack(connection))))
    graph += [(7,2,pack(node)) for node in generated]
    for index in range(count-1):
        graph.append((8,2,pack([(1,0,start_id+index),(3,0,start_id+index+1),
                               (5,0,64),(6,0,64),(7,0,index+3)])))
    return save(auto_xml,put(root,1,2,pack(graph)))


def workflow_labels(compatibility=False):
    return ('Balance (중립 · 호환)',)+WORKFLOW_LABELS[1:] if compatibility else WORKFLOW_LABELS


def serial_connections(xml):
    root = load(xml)
    indices = {get(node,1):get(node,2) for node in nodes(root)}
    return [(indices[get(fields(v),1)],indices[get(fields(v),3)])
            for n,w,v in fields(get(root,1)) if n == 8]


def layout_info(xml):
    root=load(xml); graph=fields(get(root,1)); members=nodes(root)
    indices={get(node,1):get(node,2) for node in members}
    def endpoint(marker):
        return indices[get(fields(get(fields(get(graph,marker)),3)),4)]
    return dict(positions=[(get(node,2),signed_coordinate(get(node,4)),signed_coordinate(get(node,5))) for node in members],
                raw_positions=[(get(node,2),get(node,4),get(node,5)) for node in members],
                input_node=endpoint(9),output_node=endpoint(10))


def relayout_workflow(xml):
    """Apply the layout captured from Resolve's native Cleanup Node Graph."""
    root=load(xml); members=sorted(nodes(root),key=lambda node:get(node,2))
    count=len(WORKFLOW_LABELS)
    if [get(node,2) for node in members]!=list(range(1,count+1)) or sorted(serial_connections(xml))!=[(i,i+1) for i in range(1,count)]:
        raise ValueError('정렬 대상은 1~9번 직렬 노드여야 합니다.')
    aligned=[put(put(node,4,0,x),5,0,y) for node,(x,y) in zip(members,NATIVE_CLEANUP_RAW)]
    graph=[f for f in fields(get(root,1)) if f[0]!=7]
    for marker,target in ((9,get(members[0],1)),(10,get(members[-1],1))):
        outer=fields(get(graph,marker)); connection=put(fields(get(outer,3)),4,0,target)
        graph=put(graph,marker,2,pack(put(outer,3,2,pack(connection))))
    graph += [(7,2,pack(node)) for node in aligned]
    return save(xml,put(root,1,2,pack(graph)))


def inspect(xml):
    result = []
    for node in nodes(load(xml)):
        data = auto_data(node)
        result.append(dict(index=get(node,2),label=get(node,6).decode('utf-8'),x=signed_coordinate(get(node,4)),y=signed_coordinate(get(node,5)),
                           auto_payload=data.hex() if data else None,temperature=temperature(node),hue_ui=hue_ui(node)))
    return result
