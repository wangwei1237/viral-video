"""Read the director's decision, resolve video specs, and emit a valid production mode."""
if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import json, re, sys
from pathlib import Path

DEFAULT_RATIO = '9:16'
DEFAULT_RESOLUTION = '720P'
DEFAULT_MAX_DURATION = 60
_RES_SHORT = {'2K': 1440, '4K': 2160}


def _even(n):
    return max(2, int(round(n / 2)) * 2)


def normalise_ratio(raw):
    text = (DEFAULT_RATIO if raw is None else str(raw)).strip()
    if not text:
        text = DEFAULT_RATIO
    m = re.fullmatch(r'(\d+)\s*[:/]\s*(\d+)', text)
    if not m:
        raise ValueError(f'Invalid ratio: {raw!r}')
    rw, rh = int(m.group(1)), int(m.group(2))
    if rw <= 0 or rh <= 0:
        raise ValueError(f'Invalid ratio: {raw!r}')
    return f'{rw}:{rh}', rw, rh


def normalise_resolution(raw):
    text = (DEFAULT_RESOLUTION if raw is None else str(raw)).strip()
    if not text:
        text = DEFAULT_RESOLUTION
    m_wh = re.fullmatch(r'(\d+)\s*[xX×]\s*(\d+)', text)
    if m_wh:
        w, h = int(m_wh.group(1)), int(m_wh.group(2))
        if w < 16 or h < 16 or w % 2 or h % 2:
            raise ValueError(f'Invalid resolution dimensions: {raw!r}')
        short = min(w, h)
        return f'{short}P', (w, h)
    up = text.upper()
    if up in _RES_SHORT:
        return up, _RES_SHORT[up]
    m_p = re.fullmatch(r'(\d+)[pP]', text)
    if m_p:
        short = int(m_p.group(1))
        if not 144 <= short <= 4320:
            raise ValueError(f'Invalid resolution: {raw!r}')
        return f'{short}P', short
    raise ValueError(f'Invalid resolution: {raw!r}')


def video_spec(p):
    dur = p.get('duration')
    if type(dur) not in (int, float) or dur <= 0:
        raise ValueError('duration')
    max_dur = p.get('max_duration')
    if max_dur is not None:
        if type(max_dur) not in (int, float) or max_dur < dur:
            raise ValueError('max_duration')
        max_dur = float(max_dur)
    else:
        max_dur = float(DEFAULT_MAX_DURATION if dur <= DEFAULT_MAX_DURATION else round(max(dur * 1.15, dur + 5), 2))
    ratio, rw, rh = normalise_ratio(p.get('ratio'))
    res_label, res_val = normalise_resolution(p.get('resolution'))
    if isinstance(res_val, tuple):
        w, h = res_val
        if abs((w / h) - (rw / rh)) / (rw / rh) > 0.02:
            raise ValueError(f'resolution {w}x{h} conflicts with ratio {ratio}')
    else:
        short = res_val
        if rw <= rh:
            w, h = _even(short), _even(short * rh / rw)
        else:
            w, h = _even(short * rw / rh), _even(short)
    if rw <= rh:
        cw, ch = 720, _even(720 * rh / rw)
    else:
        cw, ch = _even(720 * rw / rh), 720
    return dict(
        ratio=ratio,
        ratio_w=rw,
        ratio_h=rh,
        resolution=res_label,
        width=w,
        height=h,
        canvas_w=cw,
        canvas_h=ch,
        duration=dur,
        max_duration=max_dur,
    )


def mode(p):
    modes = set('drama cinematic documentary educational commercial atmospheric'.split())
    main = p['primary']
    aux = p['secondary']
    if main not in modes or not isinstance(aux, list) or len(aux) > 2 or len(set(aux + [main])) != len(aux) + 1 or not set(aux) <= modes:
        raise ValueError('Invalid creative modes')
    for key in ['dialogue', 'narration', 'subtitles']:
        if type(p[key]) is not bool:
            raise ValueError(key)
    video_spec(p)
    actual = 'narration' if p['narration'] else 'drama'
    if p['production_mode'] != actual:
        raise ValueError('production_mode conflicts with narration')
    return actual


if __name__ == '__main__':
    plan = json.loads(Path(sys.argv[1]).read_text())
    actual = mode(plan)
    if len(sys.argv) == 2:
        print(actual)
    elif sys.argv[2] == '--spec':
        spec = video_spec(plan)
        spec['production_mode'] = actual
        print(json.dumps(spec, ensure_ascii=False))
    elif sys.argv[2] == '--field' and len(sys.argv) == 4:
        spec = video_spec(plan)
        spec['production_mode'] = actual
        print(spec[sys.argv[3]])
    else:
        raise SystemExit('Usage: plan.py <creative_plan.json> [--spec | --field <name>]')
