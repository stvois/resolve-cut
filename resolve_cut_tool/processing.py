"""Shared processing choices; level 1 is the default."""
LABELS={1:'1단계 빠르게',2:'2단계 밸런스',3:'3단계 꼼꼼히'}


def require_level(value):
    if value is None:
        return 1
    if isinstance(value,bool) or str(value) not in ('1','2','3'):
        raise ValueError('처리 단계를 먼저 선택하세요: 1 빠르게 / 2 밸런스 / 3 꼼꼼히 (--level 1/2/3).')
    return int(value)


def settings(value):
    level=require_level(value)
    return dict(level=level,label=LABELS[level],
        skin_positions=(.25,.5,.75) if level<3 else (.1,.25,.5,.75,.9),
        rgb_steps={1:(.01,.04,.08,.16,.24,.32,.40),
                   2:(.005,.01,.02,.04,.08,.12,.16,.24,.32,.40),
                   3:(.005,.01,.02,.04,.08,.12,.16,.20,.24,.28,.32,.36,.40)}[level],
        hue_iterations={1:4,2:8,3:12}[level],body_fallback=level>=2,profile_fallback=level>=3,
        headroom_trials={1:((1.,0.),(.96,0.),(.92,0.)),
                         2:((1.,0.),(.99,0.),(.96,0.),(.92,0.),(.96,.005)),
                         3:((1.,0.),(.99,0.),(.98,0.),(.96,0.),(.92,0.),(.99,.005),(.96,.005),(.92,.005))}[level],
        final_positions=(.1,.25,.5,.75,.9))
