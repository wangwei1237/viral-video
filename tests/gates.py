"""Simulate a host agent evaluating controlled fixtures. No production bypass."""
import json

def accept(call,ep,stage,path):
    ticket=json.loads(call('finish',stage,path))
    if ticket['status']=='PASS': return
    assert ticket['status']=='PENDING',ticket
    result=ep/'fixture-result.json'
    result.write_text(json.dumps(dict(id=ticket['id'],verdict='PASS',
        evidence={k:'Fixture checked '+k for k in ticket['criteria']},
        responses=['Verified synthetic fixture '+x for x in ticket['warnings']])))
    assert json.loads(call('assess',stage,result))['status']=='PASS'

def advance(call,ep,plan,target):
    for _ in range(35):
        state=json.loads(call('resume'))
        if state['stages'][target]['status']!='BLOCKED': return
        for stage in state['ready']:
            path=ep/(stage+'-fixture.md')
            path.write_text('Controlled test evidence for '+stage)
            accept(call,ep,stage,plan if stage=='creative' else path)
    raise AssertionError('workflow blocked')
