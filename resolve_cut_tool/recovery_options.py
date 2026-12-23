"""Independent recovery versions. Never reinterpret an old saved job as version 2."""
LABELS={'current':'ai애니노드버전1','balanced':'ai애니노드버전2'}
DEFAULT='balanced'


def require(value=DEFAULT):
    if value not in LABELS:raise ValueError('계산방식을 확인하세요: current(버전1) / balanced(버전2).')
    return value
