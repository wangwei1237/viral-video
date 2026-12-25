"""Provider-independent service boundary."""
from viral_video.ports.contracts import ServiceRequest
from viral_video.adapters.routing import external, invoke, resolve, service
from viral_video.adapters.catalog import service_call

def execute(stage,payload,name=None):
    req=ServiceRequest(stage,payload)
    req.validate()
    key=resolve(stage,name) if name else service(stage)
    if key=='agent': return {'delegate':'agent','request':payload}
    before=req.snapshot()
    data=invoke(key,stage,payload) if key in external() else service_call(key,stage,payload)
    return req.verify(data,before=before)

def review_clip(**kwargs):
    key=service('review')
    if key=='agent': return dict(verdict='PENDING',score=None)
    data=execute('review',kwargs,key)
    return data if data.get('verdict') in ('PENDING','ERROR') else reviewed(data)

def reviewed(data):
    score=float(data['score'])
    if not 0<=score<=10 or not str(data.get('critique','')).strip():
        raise ValueError('Review requires evidence and score 0–10')
    return dict(data,score=score,verdict='ACCEPT' if score>=7 and data.get('verdict','ACCEPT')=='ACCEPT' else 'REJECT')
