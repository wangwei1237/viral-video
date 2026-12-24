"""Read the director's decision and emit only a valid Spark mode."""
import json,sys
from pathlib import Path
def mode(p):
    modes=set('drama cinematic documentary educational commercial atmospheric'.split())
    main=p['primary']
    aux=p['secondary']
    if main not in modes or not isinstance(aux,list) or len(aux)>2 or len(set(aux+[main]))!=len(aux)+1 or not set(aux)<=modes:
        raise ValueError('Invalid creative modes')
    for key in ['dialogue','narration','subtitles']:
        if type(p[key]) is not bool: raise ValueError(key)
    if not 0<p['duration']<=60: raise ValueError('duration')
    actual='narration' if p['narration'] else 'drama'
    if p['production_mode']!=actual: raise ValueError('production_mode conflicts with narration')
    return actual
if __name__=='__main__':
    print(mode(json.loads(Path(sys.argv[1]).read_text())))
