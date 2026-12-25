"""Standalone production coordinator."""
if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import argparse, hashlib, json, os, subprocess as sp, sys
from pathlib import Path
from viral_video.storage.registry import lock, read, review, sha, valid, write
from viral_video.domain.plan import mode, video_spec
from viral_video.domain.style import resolve
from viral_video.quality.asset_check import check_project


from viral_video.core.context import current
from viral_video.migrations.legacy import routes
project=current().project
ep=current().episode
root=Path(__file__).resolve().parents[2]
from viral_video.storage import ledger
from viral_video.adapters import routing as models
from viral_video.adapters import services
from viral_video.core.version import VERSION
from viral_video.core.env import load_pwd_dotenv
load_pwd_dotenv()
state=ep/'production_state.json'
compiled=ep/'storyboard.json'
def capabilities():
    return dict(root=str(root),version=VERSION,providers=models.catalog())
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True).encode()).hexdigest()
from viral_video.core.inputs import inputs
def gate(stage):
    errors,warnings,_=check_project(project,episode=ep.name,stage=stage)
    for warning in warnings: print(warning,file=sys.stderr)
    if errors: raise ValueError('\n'.join(errors))

def run(script,*args):
    sp.run(['uv','run',str(root/'viral_video'/dict(storyboard='creation',stitch='media',collect='adapters')[script]/(script+'.py')),*args],check=True)

def sync(action,argv):
    if action=='review': valid(argv[0])
    p=read(project/'creative_plan.json')
    spec=video_spec(p)
    resolve(p)
    plan=read(ep/'production_plan.json',{})
    os.environ['VIRAL_SERVICES']=json.dumps(plan.get('services',{}))
    st=ledger.restore(state)
    jobs=st.setdefault('jobs',{})
    if action=='select':
        sid,name=argv
        valid(sid)
        if name!='auto': models.resolve('video',name,check=False)
        if not compiled.exists() or sid not in {x['id'] for x in read(compiled)['shots']}:
            raise ValueError('Compile and choose an existing shot')
        if jobs.get(sid,{}).get('pending'): raise ValueError('Reconcile unresolved job first')
        plan.setdefault('models',{})[sid]=name
        write(ep/'production_plan.json',plan)
        return dict(shot=sid,model=name,next='compile')
    if action=='compile':
        gate('compile')
        opt=argparse.ArgumentParser(allow_abbrev=False)
        opt.add_argument('--narrator-voice')
        opt.parse_args(argv)
        before=inputs()
        if (compiled.is_file() and read(ep/'continuity.json',{}).get('status') in ('PASS','PENDING')
                and read(ep/'continuity.json',{}).get('storyboard')==sha(compiled) and before==st.get('inputs') and st.get('compile_args')==argv
                and sha(compiled)==st.get('storyboard') and st.get('compiler')==sha(root/'viral_video/creation/storyboard.py')):
            gate('render')
            return dict(reused=str(compiled))
        run('storyboard','compile','--mode',mode(p),'--ratio',spec['ratio'],'--resolution',spec['resolution'],*argv)
        if before!=inputs(): raise ValueError('Inputs changed during compile')
        gate('render')
        st.update(inputs=before,storyboard=sha(compiled),compile_args=argv,compiler=sha(root/"viral_video/creation/storyboard.py"))
        ledger.commit(state,st)
        return dict(compiled=str(compiled),sha256=st['storyboard'])
    if action=='resolve-task':
        sid,reason=argv
        job=jobs[valid(sid)]
        if not reason.strip() or not job.get('pending'): raise ValueError('Expected unresolved job and evidence')
        # Keep prior winner quarantined if the last attempt failed.
        record=ledger.artifacts(ep/'shots_state.json').get(sid,{})
        item=ledger.attempt(ep,sid,job['task']) or {}
        success=item.get('status')=='SUCCEEDED'
        ok=success and item.get('review',{}).get('verdict')=='ACCEPT'
        if success:
            src=Path(item['video_path'])
            if not item.get('sha256') or sha(src)!=item['sha256']: raise ValueError('Unverified candidate')
            job['candidate']=item['sha256']
        if ok:
            if record.get('winner_version')!=item['version']: raise ValueError('Winner mismatch')
            dst=ep/'clips'/(sid+'.mp4')
            tmp=dst.with_suffix('.recovering')
            __import__('shutil').copyfile(src,tmp)
            tmp.replace(dst)
            job['winner_hash']=item['sha256']
        job.update(failed=not success,pending=False,verification=reason,needs_review=success and not ok)
        ledger.commit(state,st)
        return job
    gate('render')
    if (st.get('inputs')!=inputs() or st.get('storyboard')!=sha(compiled)
            or st.get('compiler')!=sha(root/'viral_video/creation/storyboard.py')):
        raise ValueError('Stale or missing compile fingerprint; compile first')
    sb=read(compiled)
    local=ledger.artifacts(ep/'shot_registry.json')
    native=ledger.artifacts(ep/'shots_state.json')
    routing=routes(plan)
    choices=plan.get('models',{})
    requested={}
    by_shot={x['id']:x for x in sb['shots']}
    if set(choices)-set(by_shot): raise ValueError('Unknown model target')
    rows=[]
    previous=None
    for shot in sb['shots']:
        sid=valid(shot['id'])
        if any(r['id']==sid for r in rows): raise ValueError('Duplicate '+sid)
        method=routing.get(sid,'local' if sid in local else 'video')
        row=dict(id=sid,method=method,role=shot.get('role'),duration=shot['duration'])
        requirements=sorted(set(plan.get('requirements',{}).get(sid,[])))
        scene=next((x for x in sb['scenes'] if x['id']==shot['scene']),None)
        if method!='video':
            if method not in ('local','real_video','real_photo_motion','user_clip','motion_graphics','composite'):
                raise ValueError('Unknown route '+method)
            item=local.get(sid,[None])[-1]
            row['status']='MISSING'
            if item:
                if sha(item['path'])!=item['sha256']: raise ValueError('Modified clip '+sid)
                binding=digest([shot,scene,method,requirements,item['sha256'],spec['ratio'],spec['resolution']])
                verdict=item['review']['verdict']
                if verdict=='ACCEPT' and item['review'].get('binding')!=binding: verdict='STALE'
                row.update(path=item['path'],status=verdict,version=item['version'],binding=binding)
            row['key']=item['sha256'] if item else None
        else:
            entry=native.get(sid,{})
            version=entry.get('winner_version')
            path=ep/'clips'/(sid+'.mp4')
            attempt=next((a for a in entry.get('attempts',[]) if a.get('version')==version),{})
            job=jobs.get(sid,{})
            chain=bool(previous and shot.get('use_prev_last_frame_as_first'))
            if chain: row['predecessor']=previous['id']
            refs={}
            for key in ('ref_videos','ref_audios'):
                for name in shot.get(key,[]):
                    for base in (ep,project,Path.cwd()):
                        f=base/name
                        if f.is_file():
                            refs[name]=sha(f)
                            break
            assets={k:v for k,v in st['inputs'].items() if k.split('/')[0] in ('cast','movie-set','props') or '/cast/' in k or '/props/' in k or '/movie-set/' in k}
            scene=next((x for x in sb['scenes'] if x['id']==shot['scene']),None)
            for key in ('cast.json','movie_set.json','props.json'):
                assets[key]=st['inputs'].get(ep.name+'/'+key)
            panel=ep/'storyboard-panels'
            if panel.is_dir():
                for f in panel.rglob('*'):
                    if f.is_file() and sid in f.name: assets[str(f.relative_to(ep))]=sha(f)
            requested[sid]=choices.get(sid,plan.get('video'))
            row['model']=requested[sid] or 'auto'
            row['kind']=plan.get('kinds',{}).get(sid,'r2v')
            if row['kind'] not in ('t2v','i2v','r2v'): raise ValueError('Unsupported kind')
            if row['kind']!='r2v' and (shot.get('ref_videos') or shot.get('ref_audios')):
                raise ValueError('Reference media requires r2v')
            if job.get('task'):
                _,phase,remote,_=ledger.task(ep,job['task'])
                row.update(task=job['task'],phase=phase,remote_id=remote)
            row['rendered_by']=job.get('model') or attempt.get('provider')
            fingerprint=digest([requirements,row['model'],row['kind'],shot,scene,spec['ratio'],spec['resolution'],assets,refs,previous['key'] if chain else None])
            row.update(key=fingerprint,path=str(path),version=version,attempts=len(entry.get('attempts',[])))
            known=job.get('key')==fingerprint
            if job.get('pending'): status='UNRESOLVED'
            elif job.get('failed'): status='FAILED'
            elif job.get('needs_review'): status='RETRY_REVIEW'
            elif version and not known: status='UNTRACKED' if not job else 'STALE'
            elif version and path.is_file() and job.get('winner_hash')!=sha(path): status='STALE'
            elif version and path.is_file() and (attempt.get('review') or {}).get('verdict')=='ACCEPT': status='ACCEPT'
            elif version: status='CHECK_WINNER'
            elif entry.get('attempts'): status='RETRY_REVIEW'
            else: status='NEW'
            row['status']=status
            row['key']=fingerprint
            row['input']=fingerprint
        row['scene']=shot['scene']
        rows.append(row)
        previous=row
    by_id={r['id']:r for r in rows}
    if not rows or (set(routing)|set(plan.get('kinds',{}))|set(plan.get('requirements',{})))-set(by_id): raise ValueError('Invalid routing IDs')
    if action=='recover':
        sid,=argv
        job=jobs[valid(sid)]
        if not job.get('pending') or job['key']!=by_id[sid].get('input'):
            raise ValueError('No matching unresolved submission')
        task=job['task']
        frozen,phase,remote,details=ledger.task(ep,task)
        if frozen['input']!=job['key'] or frozen['id']!=sid: raise ValueError('Task mismatch')
        entry=native.setdefault(sid,dict(attempts=[]))
        attempts=entry['attempts']
        last=attempts[-1] if attempts else {}
        if last.get('task')==task and last.get('status')=='SUCCEEDED':
            return sync('resolve-task',[sid,'Recovered completed local worker'])
        if phase!='SUBMITTED' or not remote: raise ValueError('No remote ID. Verify before resolve-task')
        version=max([int(a.get('version') or 0) for a in attempts]+[0])+1
        clips=ep/'clips'
        clips.mkdir(exist_ok=True)
        src=clips/f'{sid}-ver{version}.mp4'
        if src.exists(): raise ValueError('Inspect existing file before recovery')
        run('collect',task,str(src))
        attempts.append(dict(version=version,task=task,task_id=remote,status='SUCCEEDED',provider=job['model'],
                             prompt=frozen['prompt'],sha256=sha(src),video_path=str(src),review=dict(verdict='PENDING')))
        job.update(pending=False,failed=False,needs_review=True,candidate=sha(src))
        ledger.commit(state,st,candidates=native)
        return dict(shot=sid,version=version,review='PENDING',submitted=False)
    if action=='review':
        sid,v,score,note=argv
        if 'binding' not in by_id[sid]: raise ValueError('No local candidate')
        return review(ep,sid,int(v),float(score),note,by_id[sid]['binding'])
    if action=='judge':
        sid,version,score,note=argv
        row=by_id[sid]
        entry=native[sid]
        job=jobs[sid]
        attempt=next(a for a in entry['attempts'] if a.get('task')==job['task'] and a.get('version')==int(version))
        if (row['status']!='RETRY_REVIEW' or job.get('key')!=row['input'] or
            attempt.get('status')!='SUCCEEDED' or attempt.get('version')!=int(version)):
            raise ValueError('Stale or invalid candidate')
        src=ep/'clips'/f'{sid}-ver{int(version)}.mp4'
        if job.get('candidate')!=sha(src): raise ValueError('Changed candidate')
        if (attempt.get('review') or {}).get('verdict')=='REJECT':
            raise ValueError('Rejected attempt requires a rewrite')
        review_result=services.reviewed(dict(score=score,critique=note))
        attempt['review']=review_result
        write(ep/'reviews'/f'{sid}-ver{int(version)}.json',review_result)
        if review_result['verdict']=='ACCEPT':
            import shutil
            dst=ep/'clips'/f'{sid}.mp4'
            tmp=dst.with_suffix('.promoting')
            shutil.copyfile(src,tmp)
            tmp.replace(dst)
            entry.update(winner_version=int(version),winner_path=str(dst))
            job.update(winner_hash=sha(dst),needs_review=False)
        ledger.commit(state,st,candidates=native)
        return review_result
    if action=='adopt':
        sid,reason=argv
        row=by_id[sid]
        if row['status'] not in ('UNTRACKED','STALE') or not reason.strip(): raise ValueError('Review existing winner and supply evidence')
        entry=native[sid]
        winner=next((a for a in entry.get('attempts',[]) if a.get('version')==row['version']),{})
        if (winner.get('review') or {}).get('verdict')!='ACCEPT':
            raise ValueError('Winner lacks an accepted review')
        jobs[sid]=dict(key=row['input'],adopted=reason,count=row['attempts'],winner_hash=sha(row['path']))
        ledger.commit(state,st)
        return jobs[sid]
    log=ep/'logs/model_calls.jsonl'
    lines=log.read_text().splitlines() if log.exists() else []
    kinds={}
    for line in lines:
        try: kind=json.loads(line).get('kind') or 'unspecified'
        except ValueError: kind='unparsed'
        kinds[kind]=kinds.get(kind,0)+1
    report=dict(shots=rows,events=ledger.events(ep),model_log_lines=len(lines),calls_by_kind=kinds,fees=None,
                reserved_seconds=sum(x['seconds'] for x in st.get('submissions',[])), ai_seconds_due=sum(r['duration'] for r in rows if r['status']=='NEW'))
    write(ep/'production_report.json',report)
    if action=='status': return report
    if action=='stitch':
        bad=[r['id'] for r in rows if r['status']!='ACCEPT']
        if bad: raise ValueError('Missing or unreviewed clips: '+str(bad))
        audio=read(ep/'audio_plan.json',{})
        if not set(audio.get('voices',{}))<=set(by_id): raise ValueError('Unknown voice target')
        if any(r['role']=='narration' and r['id'] not in audio.get('voices',{}) for r in rows):
            from viral_video.application import workflow as pipeline
            if pipeline.progress()['render']['status']!='DONE': raise ValueError('Complete render before automated speech')
        from viral_video.application import workflow as pipeline
        pipeline.require('editing')
        run('stitch',*argv)
        return {'stitched':True}
    opt=argparse.ArgumentParser(allow_abbrev=False)
    opt.add_argument('--shot',action='append',default=[])
    opt.add_argument('--concurrency',type=int)
    selection=opt.add_mutually_exclusive_group()
    selection.add_argument('--failed-only',action='store_true')
    selection.add_argument('--rejected-only',action='store_true')
    opt.add_argument('--plan-id')
    opt.add_argument('--dry-run',action='store_true')
    selection.add_argument('--retry',action='store_true')
    args=opt.parse_args(argv)
    if args.retry and not args.shot: raise ValueError('Retry requires explicit --shot')
    selected=[]
    if set(args.shot)-set(by_id): raise ValueError('Unknown shot')
    for r in rows:
        sid=r['id']
        if args.shot and sid not in args.shot: continue
        if r['method']!='video':
            if sid in args.shot: raise ValueError('Local shot '+sid)
            continue
        if args.failed_only and r['status']!='FAILED': continue
        if args.rejected_only:
            attempts=native.get(sid,{}).get('attempts',[])
            if not attempts or (attempts[-1].get('review') or {}).get('verdict')!='REJECT': continue
        if r['status']=='UNRESOLVED': raise ValueError('Reconcile before retry: '+sid)
        if not (args.retry or args.rejected_only or args.failed_only) and r['status']!='NEW':
            if sid in args.shot: raise ValueError('Review first; use explicit --retry for '+sid)
            continue
        old=jobs.get(sid,{})
        history=st.setdefault('attempt_counts',{}).setdefault(sid,{})
        if old.get('key') and not old.get('budget_key'): history.setdefault(old['key'],old.get('count',0))
        count=history.get(r['input'],r['attempts'] if not old else 0)
        selected.append((sid,count))
    targets=[sid for sid,_ in selected]
    for sid in targets:
        predecessor=by_id[sid].get('predecessor')
        if predecessor and predecessor not in targets:
            raise ValueError('Split chain before '+sid+' and attach reviewed predecessor frame; recompile')
    panels=ep/'storyboard-panels'
    from viral_video.quality.approval import ready
    missing_panels=bool(targets and not ready(ep,targets))
    if missing_panels and not args.dry_run:
        raise ValueError('Unconfirmed animatic; review storyboard-panels before reserving budget')
    from viral_video.application import compiler
    from viral_video.application import executor
    plans=compiler.compile_batch(ep,sb,plan,by_id,targets,spec)
    route={sid:item['provider'] for sid,item in plans.items()}
    # An automatic provider change has its own retry history. Import older
    # counters conservatively when the previous actual provider is unknown.
    for i,(sid,_) in enumerate(selected):
        history=st['attempt_counts'][sid]
        key=by_id[sid]['input']
        effective=digest([key,route[sid]])
        old=jobs.get(sid,{})
        if key in history and not old.get('budget_key'):
            history.setdefault(digest([key,old.get('model') or route[sid]]),history[key])
        count=history.get(effective,by_id[sid]['attempts'] if not old else 0)
        if count>=2: raise ValueError('Attempt budget exhausted: '+sid)
        selected[i]=(sid,count)
        plans[sid]['budget_key']=effective
    plan_id=digest(plans)
    if args.plan_id and args.plan_id!=plan_id: raise ValueError('Execution plan changed')
    if plans:
        write(ep/'execution_plan.json',dict(plan_id=plan_id,shots=compiler.summary(plans)))
    from viral_video.core import settings as runtime_settings
    if selected:
        seconds=sum(by_id[sid]['duration'] for sid,_ in selected)
        if seconds>runtime_settings.long_confirm_s(): raise ValueError('Batch over duration budget')
        spent=sum(x['seconds'] for x in st.get('submissions',[]))
        if spent+seconds>p.get('max_ai_seconds',float('inf')): raise ValueError('AI duration budget exceeded')
    if args.concurrency is None: args.concurrency=runtime_settings.max_concurrency()
    if args.concurrency<1: raise ValueError('Invalid concurrency')
    if args.dry_run or not selected:
        return {**compiler.estimate(plans,sb,args.concurrency),'plan_id':plan_id,'targets':targets,'seconds':seconds if selected else 0,'reserved_seconds':report['reserved_seconds'],'models':route,'submitted':False,'needs_animatic':missing_panels}
    from viral_video.application import workflow as pipeline
    if pipeline.progress()['render']['status']=='BLOCKED': raise ValueError('BLOCKED: run resume and finish prerequisites')
    st.setdefault('submissions',[]).append(dict(shots=[s for s,_ in selected],seconds=seconds))
    for sid,count in selected:
        st['attempt_counts'][sid][plans[sid]['budget_key']]=count+1
        jobs[sid]=dict(budget_key=plans[sid]['budget_key'],task=__import__('uuid').uuid4().hex,model=route[sid],key=by_id[sid]['input'],count=count+1,pending=True,before=by_id[sid]["attempts"])
    ledger.commit(state,st,plans)
    skipped=executor.execute(ep,{sid:jobs[sid]['task'] for sid in targets},args.concurrency or 2)
    for sid in skipped:
        job=jobs[sid]
        job.update(failed=True,pending=False,verification='Chain stopped before dispatch')
        st['attempt_counts'][sid][job['budget_key']]-=1
        job['count']-=1
        st['submissions'][-1]['seconds']-=by_id[sid]['duration']
        st['submissions'][-1]['shots'].remove(sid)
    result=ledger.artifacts(ep/'shots_state.json')
    for sid,_ in selected:
        item=ledger.attempt(ep,sid,jobs[sid]['task'])
        if item and item['status']=='SUCCEEDED':
            file_hash=sha(item['video_path'])
            if file_hash!=item['sha256']: raise ValueError('Changed candidate')
            accepted=item['review']['verdict']=='ACCEPT'
            if accepted:
                if result[sid].get('winner_version')!=item['version'] or sha(by_id[sid]['path'])!=file_hash:
                    raise ValueError('Winner mismatch. Use recover')
                jobs[sid]['winner_hash']=file_hash
            jobs[sid].update(candidate=file_hash,pending=False,needs_review=not accepted)
    ledger.commit(state,st)
    if any(jobs[sid]['pending'] for sid in targets):
        raise ValueError('Reconcile incomplete submission before retry')
    if all(r['id'] in targets or r['status']=='ACCEPT' for r in rows):
        receipt=ep/'render-result.json'
        write(receipt,{r['id']:jobs.get(r['id'],{}).get('task') or r['key'] for r in rows})
        pipeline.rendered(receipt)
    return {'submitted':targets,'models':route}

if __name__=='__main__':
    try:
        action=sys.argv[1]
        argv=sys.argv[2:]
        if action=='capabilities': result=capabilities()
        else:
            with lock(state): result=sync(action,argv)
            if action in ('compile','render','judge','review','recover','resolve-task','adopt','stitch') and not (action=='render' and '--dry-run' in argv):
                from viral_video.presentation import viewer
                viewer.refresh(quiet=True)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,KeyError,OSError,sp.CalledProcessError) as e:
        sys.exit(str(e))
