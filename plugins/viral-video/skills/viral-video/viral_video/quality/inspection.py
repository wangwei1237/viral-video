"""Evidence-bound quality gates. The host agent handles creative decisions by default."""
import hashlib,json,os,subprocess as sp,sys,time,uuid
from pathlib import Path
from viral_video.storage.registry import lock,read,write,sha
from viral_video.storage import ledger
from viral_video.quality import approval
from viral_video.adapters import routing
from viral_video.core.settings import preferences_file
from viral_video.domain.style import resolve
from viral_video.core.inputs import plan_hash

ROOT=Path(__file__).resolve().parents[2]
from viral_video.core.context import current
EP=current().episode
PROJECT=EP.parent
PLAN=PROJECT/'creative_plan.json'
RULES=read(ROOT/'config/quality.json')
DIR=EP/'quality'
ENTRY=[ROOT/'scripts/viral',PROJECT.name]
LIMIT=2
SUBTITLE_STAGES={'subtitle','quality','delivery'}
SHARED_EXTS={'.mp4','.mov','.mkv'}
SHARED_NAMES={'creative_plan.json','storyboard.json','timeline.json','resolved_style.json'}

def _mode_rule(mode):
    pack=ROOT/'modes'/mode/'quality.json'
    if pack.is_file():
        data=read(pack,{})
        if isinstance(data,dict) and data.get('default'): return data['default']
    return RULES['modes'][mode]

def criteria(stage):
    p=read(PLAN)
    style=resolve(p)
    rules={'stage':RULES['stages'][stage]}
    for mode in [p['primary'],*p['secondary']]:
        rules['mode.'+mode]=_mode_rule(mode)
    pack=read(ROOT/'styles'/style['id']/'quality.json',{})
    rules['style.'+style['id']]=pack.get(stage,pack.get('default') or p.get('style_brief') or '按选题检查视听风格和主体一致性')
    if stage in ('storyboard','compile'):
        rules.update(continuity='完整阅读剧本和镜头原文，逐镜检查时空、因果、视线、180度轴线、动作和台词',
                     timing='核对语速、镜头运动、动作时长与模型限制，说明每条预警的处理依据')
    return rules

def _file_digest(stage,path):
    p=Path(path).resolve()
    if p==PLAN.resolve():
        return plan_hash(p,include_subtitles=stage in SUBTITLE_STAGES)
    return sha(p)

def signature(stage,parents,current,files):
    pf=plan_hash(PLAN,include_subtitles=stage in SUBTITLE_STAGES)
    ordered=sorted({str(Path(f).resolve()) for f in files})
    payload=[RULES['revision'],stage,criteria(stage),pf,[(k,current[k]['signature']) for k in parents],
             {f:_file_digest(stage,f) for f in ordered}]
    return hashlib.sha256(ledger.encode(EP,payload).encode()).hexdigest()

def history(stage=None):
    sql='SELECT body FROM inspections WHERE episode=?'
    params=[EP.name]
    if stage:
        sql+=' AND stage=?'
        params.append(stage)
    with ledger.connect(EP) as db:
        return [ledger.decode(EP,b) for b, in db.execute(sql+' ORDER BY seq',params)]

def record(ticket,status,decision=None):
    stage=ticket['stage']
    row=dict(ticket,status=status,decision=decision,at=time.time())
    with ledger.connect(EP) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT INTO inspections(episode,stage,signature,status,body,created) VALUES(?,?,?,?,?,?)',
                   (EP.name,stage,row['signature'],status,ledger.encode(EP,row),row['at']))
        db.execute('DELETE FROM receipts WHERE episode=? AND stage=?',(EP.name,stage))
        if status=='PASS':
            receipt={k:row[k] for k in ('signature','files','id') if k in row}
            if 'non_implicit' in row: receipt['non_implicit']=row['non_implicit']
            if 'explicit' in row: receipt['explicit']=row['explicit']
            db.execute('INSERT INTO receipts VALUES(?,?,?)',(EP.name,stage,ledger.encode(EP,receipt)))
    write(DIR/(stage+'.json'),row)
    return row

def implicit(stage):
    files=[]
    if stage=='creative' and PLAN.is_file():
        files.append(PLAN.resolve())
    if stage=='storyboard':
        files.extend(sorted(f.resolve() for f in (EP/'scenes').glob('scene-*.json')))
    if stage=='compile':
        files.extend(p.resolve() for p in [EP/n for n in ('storyboard.json','continuity.json','continuity_prompt.txt','cast.json','movie_set.json','props.json')] if p.is_file())
        files.extend(p.resolve() for p in (EP/'production_plan.json',PROJECT/'lore.md',PROJECT/'media_sources.json') if p.is_file())
    if stage=='animatic' and (EP/'storyboard-panels/CONFIRMED').is_file():
        files.append((EP/'storyboard-panels/CONFIRMED').resolve())
        manifest=EP/'storyboard-panels/panels.json'
        if manifest.is_file():
            files.append(manifest.resolve())
            files.extend(Path(x).resolve() for panel in read(manifest)['panels'] for x in panel.get('images',[]) if Path(x).is_file())
    if stage=='assets':
        for name in ('cast.json','movie_set.json','props.json'):
            if (EP/name).is_file(): files.append((EP/name).resolve())
        for folder in (PROJECT,EP):
            for group in ('cast','movie-set','props'):
                if (folder/group).is_dir():
                    files.extend(sorted(x.resolve() for x in (folder/group).rglob('*') if x.is_file() and not x.name.startswith('.')))
    if stage=='review':
        for name in ('shot_registry.json','shots_state.json'):
            if (EP/name).is_file(): files.append((EP/name).resolve())
    if stage=='delivery':
        for name in ('final.mp4','final_clean.mp4'):
            p=Path(name).resolve()
            if p.is_file(): files.append(p)
    return list(dict.fromkeys(files))

def resolve_files(stage,row):
    base=row.get('non_implicit')
    if base is None:
        return list(dict.fromkeys([*map(Path,row['files']),*implicit(stage)]))
    return list(dict.fromkeys([*map(Path,base),*implicit(stage)]))

def sources(stage,args):
    explicit=[Path(x).resolve(strict=True) for x in args]
    imp=implicit(stage)
    if stage=='storyboard' and not imp:
        raise ValueError('Missing scene scripts')
    if stage=='compile':
        for name in ('storyboard.json','continuity.json','continuity_prompt.txt'):
            if not (EP/name).is_file(): raise ValueError('Invalid production artifact '+str(EP/name))
    if stage=='delivery':
        by_name={f.name:f for f in explicit}
        deliv_dir=next((f.parent for f in explicit if f.name in ('final.mp4','final_clean.mp4')),Path.cwd())
        for name in ('final.mp4','final_clean.mp4'):
            target=by_name.get(name) or (deliv_dir/name).resolve()
            if not target.is_file(): raise ValueError('Invalid production artifact '+str(target))
            if target not in imp and target not in explicit: imp.append(target)
    files=list(dict.fromkeys([*explicit,*imp]))
    if not files or (stage!='creative' and files==[PLAN.resolve()]): raise ValueError('Supply stage-specific evidence')
    for file in files:
        if not file.is_file() or not file.stat().st_size or file.name=='production.db' or file.is_relative_to(DIR):
            raise ValueError('Invalid production artifact '+str(file))
    return files,explicit,imp

def _prior_receipts(exclude_stage):
    with ledger.connect(EP) as db:
        rows={k:ledger.decode(EP,v) for k,v in db.execute('SELECT stage,data FROM receipts WHERE episode=?',(EP.name,))}
    return {k:v for k,v in rows.items() if k!=exclude_stage}

def checks(stage,files,explicit=None):
    warnings=[]
    issues=[]
    for f in files:
        if f.suffix in ('.md','.txt','.json','.srt'):
            text=f.read_text().strip()
            if not text: issues.append('Empty artifact '+f.name)
            elif f.suffix in ('.md','.txt') and len(text)<5:
                issues.append('Placeholder text artifact '+f.name)
        if f.suffix=='.json': read(f)
    if explicit:
        reusable=lambda p: p.suffix.lower() in SHARED_EXTS or p.name in SHARED_NAMES or p.resolve()==PLAN.resolve()
        strict_explicit=[p.resolve() for p in explicit if not reusable(p)]
        if strict_explicit:
            for other_stage,rec in _prior_receipts(stage).items():
                other_exp=[Path(x).resolve() for x in rec.get('explicit',[]) if not reusable(Path(x))]
                if other_exp and set(strict_explicit)==set(other_exp):
                    issues.append(f'Duplicate artifact reused from {other_stage}: {strict_explicit[0].name}')
    if stage=='assets':
        from viral_video.quality.asset_check import check_project
        errors,notes,_=check_project(PROJECT,episode=EP.name,stage='compile')
        issues.extend(errors)
        warnings.extend(notes)
    if stage=='storyboard':
        seen=set()
        for scene in sorted((EP/'scenes').glob('scene-*.json')):
            shots=read(scene).get('shots',[])
            if not shots: issues.append('No shots in '+scene.name)
            for shot in shots:
                sid=shot.get('id')
                if not sid or sid in seen or not str(shot.get('prompt','')).strip() or float(shot.get('duration',0))<=0:
                    issues.append(f'{sid} invalid shot in {scene.name}')
                seen.add(sid)
    if stage=='compile':
        from viral_video.core import inputs as orchestrator
        from viral_video.quality.asset_check import check_project
        asset_errors,asset_notes,_=check_project(PROJECT,episode=EP.name,stage='compile')
        issues.extend(asset_errors)
        state=ledger.restore(EP/'production_state.json')
        if state.get('inputs')!=orchestrator.inputs(): issues.append('Source changed. Recompile')
        data=read(EP/'continuity.json')
        warnings=list(dict.fromkeys([*asset_notes,*data.get('warnings',[])]))
        if data.get('storyboard')!=sha(EP/'storyboard.json'): issues.append('Stale continuity report, recompile')
        if data.get('status')=='PENDING':
            warnings.append('宿主须逐镜阅读 continuity_prompt.txt，把时空与行为的复核依据写入本条回复')
        if data['status']=='ERROR': raise ValueError('Continuity unavailable. Retry compile or configure host review')
        if data['status']=='REWORK': issues.extend(data['issues'] or ['Continuity rejected'])
        if data['status'] not in ('PASS','PENDING','REWORK'): raise ValueError('Invalid continuity report')
    if stage in ('animatic','render','review'):
        report=json.loads(sp.check_output([*ENTRY,'status']))
        targets=[r['id'] for r in report['shots'] if r['method']=='video' and r['status']!='ACCEPT']
        if stage=='animatic' and targets and not approval.ready(EP,targets): issues.append('Unapproved panels '+str(targets))
        if stage in ('render','review'):
            for row in report['shots']:
                allowed=('ACCEPT','RETRY_REVIEW') if stage=='render' else ('ACCEPT',)
                if row['status'] not in allowed: issues.append(row['id']+' '+row['status'])
                if row['status']=='ACCEPT': files.append(Path(row['path']).resolve())
    if stage=='timeline':
        tf=next((f for f in files if f.name=='timeline.json'),Path('timeline.json'))
        timeline=read(tf,{})
        shots=timeline.get('shots',[])
        if not shots: issues.append('Missing timeline shots')
        else:
            files.append(tf.resolve())
            expected=[s['id'] for s in read(EP/'storyboard.json')['shots']]
            if [s['shot'] for s in shots]!=expected: issues.append('Timeline does not match storyboard order')
            last=0
            for item in shots:
                if not 0<=item['start']<=last+.05 or not item['start']<item['end'] or item['end']<=last:
                    issues.append('Invalid cut '+item['shot'])
                last=item['end']
            if abs(last-timeline['duration'])>.15: issues.append('Timeline duration drift')
            for seg in timeline.get('segments',[]):
                if seg.get('shot') not in expected or not 0<=seg['s']<seg['e']<=timeline['duration']+.03:
                    issues.append('Check speech cue '+str(seg.get('id')))
    if stage in ('editing','quality'):
        if not any(f.suffix.lower() in SHARED_EXTS for f in files):
            issues.append('Supply the current video master')
        else:
            from viral_video.storage.registry import probe
            for f in files:
                if f.suffix.lower() in SHARED_EXTS:
                    meta=probe(f)
                    if not meta['audio']: issues.append('Missing master audio stream')
    if stage=='subtitle' and resolve(read(PLAN))['subtitle']['renderer']!='none':
        cues=next((f for f in files if f.name=='speech.srt'),Path('speech.srt')).resolve()
        if not cues.is_file() or not cues.read_text().strip(): issues.append('Missing captions')
        else: files.append(cues)
    if stage=='delivery':
        by_name={f.name:f for f in files}
        for name in ('final.mp4','final_clean.mp4'):
            target=by_name.get(name,Path(name))
            sp.run([sys.executable,ROOT/'viral_video/quality/verify.py',str(target),PLAN],check=True,stdout=sp.DEVNULL)
    return warnings,issues

def _rework_state(previous):
    tail=[]
    for row in previous:
        if row.get('status')=='PASS': tail=[]
        else: tail.append(row)
    reworks=sum(1 for row in tail if row.get('status') in ('REWORK','ESCALATED'))
    rev_id=next((row.get('revision_id') for row in tail if row.get('revision_id')),None)
    return reworks,rev_id

def open_gate(stage,args,graph,progress):
    if stage not in graph: raise ValueError('Unknown workflow stage')
    files,explicit,imp=sources(stage,args)
    current=progress()
    if current[stage]['status']=='BLOCKED': raise ValueError('Unfinished prerequisite')
    initial=signature(stage,graph[stage],current,files)
    initial_files=files.copy()
    try: warnings,issues=checks(stage,files,explicit=explicit)
    except (OSError,ValueError,KeyError,TypeError,sp.SubprocessError) as exc:
        warnings,issues=[],[str(exc)]
        state='ERROR'
    else: state='REWORK' if issues else 'PENDING'
    files=list(dict.fromkeys(files))
    imp_set=set(imp)
    non_implicit=[str(f) for f in files if f not in imp_set]
    with lock(EP/'workflow'):
        current=progress()
        if current[stage]['status']=='BLOCKED' or initial!=signature(stage,graph[stage],current,initial_files):
            raise ValueError('Prerequisite changed during inspection')
        sig=signature(stage,graph[stage],current,files)
        previous=history(stage)
        last=previous[-1] if previous else {}
        if last.get('signature')==sig and last['status']=='PASS' and current[stage]['status']!='DONE':
            last={}
        if last.get('signature')==sig and last['status'] in ('PASS','PENDING','REWORK','ESCALATED') and (state=='PENDING' or state==last['status']):
            return last
        prior_reworks,rev_id=_rework_state(previous)
        attempt=prior_reworks+1
        if state=='REWORK' and attempt>LIMIT: state='ESCALATED'
        if state in ('REWORK','ESCALATED') and not rev_id:
            rev_id=uuid.uuid4().hex
        ticket=dict(id=uuid.uuid4().hex,stage=stage,signature=sig,files=list(map(str,files)),
                    explicit=list(map(str,explicit)),non_implicit=non_implicit,
                    criteria=criteria(stage),warnings=warnings,issues=issues,attempt=attempt)
        if rev_id: ticket['revision_id']=rev_id
        if state in ('REWORK','ERROR','ESCALATED'):
            ticket['next']={'stage':stage,'action':'repair and inspect again' if state=='REWORK' else 'diagnose before proceeding',
                            'targets':issues}
        if stage=='compile': ticket['continuity']=read(EP/'continuity.json').get('status')
        return record(ticket,state)

def _valid_evidence(text):
    if not isinstance(text,str): return False
    s=text.strip()
    if len(s)<5: return False
    compact=''.join(s.split())
    if len(set(compact))<2: return False
    if compact.isascii() and len(set(compact.lower()))<3: return False
    return True

def decide(stage,result,graph,progress):
    with lock(EP/'workflow'):
        rows=history(stage)
        if not rows or rows[-1]['status']!='PENDING': raise ValueError('No pending inspection')
        ticket=rows[-1]
        current=progress()
        if result.get('id')!=ticket['id'] or current[stage]['status']=='BLOCKED' or signature(
            stage,graph[stage],current,list(map(Path,ticket['files'])))!=ticket['signature']:
            raise ValueError('Stale inspection. Inspect current artifacts again')
        evidence=result.get('evidence',{})
        if not isinstance(evidence,dict) or any(not _valid_evidence(evidence.get(k)) for k in ticket['criteria']):
            raise ValueError('Provide concrete evidence for each criterion')
        if len(ticket['criteria'])>=2 and len({evidence[k].strip() for k in ticket['criteria']})==1:
            raise ValueError('Provide distinct evidence for each criterion')
        verdict=result.get('verdict')
        if verdict not in ('PASS','REWORK'): raise ValueError('Invalid verdict')
        if ticket['warnings'] and (not isinstance(result.get('responses'),list) or len(result['responses'])!=len(ticket['warnings'])
            or any(not _valid_evidence(s) for s in result['responses'])):
            raise ValueError('Address each warning')
        if verdict=='REWORK':
            fixes=result.get('fixes')
            if not isinstance(fixes,list) or not fixes or any(not isinstance(x,dict) or
                any(not isinstance(x.get(k),str) or not x[k].strip() for k in ('target','problem','change')) for x in fixes):
                raise ValueError('Specify target, problem and change')
            if not ticket.get('revision_id'):
                ticket['revision_id']=uuid.uuid4().hex
            if ticket['attempt']>LIMIT: verdict='ESCALATED'
            ticket['next']=dict(stage=stage,targets=fixes,action='repair sources and inspect again' if verdict=='REWORK' else 'stop automatic edits')
        elif result.get('fixes'): raise ValueError('Cannot pass unresolved fixes')
        return record(ticket,verdict,result)

def cycle(stage,args,graph,progress,assessment=None):
    """Optional trusted local reviewers or one-shot host assessment (--assess). No bypass on warnings/issues."""
    settings=read(preferences_file(),{}).get('quality',{})
    reviewer=settings.get('reviewer')
    repair=settings.get('repair')
    for _ in range(LIMIT+1):
        ticket=open_gate(stage,args,graph,progress)
        if ticket['status']=='PENDING' and assessment is not None:
            payload=dict(assessment)
            if not payload.get('id'): payload['id']=ticket['id']
            warns=ticket.get('warnings') or []
            resps=payload.get('responses')
            if warns and (not isinstance(resps,list) or len(resps)!=len(warns) or any(not _valid_evidence(s) for s in resps)):
                return dict(ticket,hint='Unaddressed warnings surfaced during finish; review warnings and submit via assess')
            return decide(stage,payload,graph,progress)
        if ticket['status']=='PENDING' and reviewer and ticket.get('continuity')!='PENDING':
            try:
                result=routing.invoke(reviewer,'quality',ticket)
                ticket=decide(stage,result,graph,progress)
            except (ValueError,RuntimeError,KeyError,OSError,sp.SubprocessError) as exc:
                with lock(EP/'workflow'):
                    last=history(stage)[-1]
                    if last['id']!=ticket['id'] or last['status']!='PENDING': raise
                    return record(ticket,'ERROR',dict(error=type(exc).__name__))
        if ticket['status']!='REWORK' or not repair or stage not in ('script','storyboard','research','facts','creative'):
            return ticket
        # Restrict automatic changes to one exact match in an inspected project source.
        if ticket['attempt']>LIMIT: return ticket
        edit=routing.invoke(repair,'repair',ticket)
        path=Path(edit['file']).resolve(strict=True)
        if str(path) not in ticket['files'] or not path.is_relative_to(PROJECT) or path.suffix not in ('.md','.txt','.json'):
            raise ValueError('Repair outside approved sources')
        if path.suffix=='.json' and path!=PLAN and path.parent!=EP/'scenes': raise ValueError('Edit source documents only')
        old,new=edit['before'],edit['after']
        with lock(EP/'workflow'):
            if history(stage)[-1]['id']!=ticket['id'] or signature(stage,graph[stage],progress(),list(map(Path,ticket['files'])))!=ticket['signature']:
                raise ValueError('Source changed during repair')
            body=path.read_text()
            if not old or old==new or body.count(old)!=1: raise ValueError('Ambiguous or empty repair')
            updated=body.replace(old,new)
            if path.suffix=='.json': json.loads(updated)
            backup=DIR/'backups'/ticket['id']
            backup.parent.mkdir(parents=True,exist_ok=True)
            backup.write_text(body)
            tmp=path.with_name('.'+ticket['id']+'.tmp')
            tmp.write_text(updated)
            tmp.replace(path)
    return ticket
