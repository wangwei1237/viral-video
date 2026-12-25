# /// script
# requires-python = ">=3.10"
# dependencies = ["requests>=2.31"]
# ///
"""Provider contracts with no network or real vendor calls."""
import sys,os,tempfile,subprocess as sp,json
from unittest.mock import patch
from pathlib import Path
V=Path(os.getenv('TEST_VIRAL_DIR',Path(__file__).resolve().parents[1]/'plugins/viral-video/skills/viral-video'))
sys.path.insert(0,str(V))
from viral_video.adapters import bl,seedance2,dashscope_wan27 as wan
from viral_video.adapters import routing
with tempfile.TemporaryDirectory() as d, patch('requests.sessions.Session.request',side_effect=AssertionError('network disabled')):
    root=Path(d)
    os.environ.update(VIRAL_EP=str(root/'episode-001'),VIRAL_PROVIDERS_FILE=str(root/'config'),VIRAL_LOG_DIR=d,VIRAL_PROJECT='test',VIRAL_EPISODE='001')
    inp=root/'shot.png'
    inp.write_bytes(b'fixture')
    out=root/'out.mp4'
    params=dict(kind='r2v',prompt='fixture',media=[inp],voice=None,duration=4,out_path=out,extra=dict(resolution='720P',ratio='9:16'))
    def download(url,path):path.write_bytes(b'fixture')
    for provider in (wan,seedance2):
        with patch.object(provider,'_submit',return_value='test') as submit,patch.object(provider,'_wait',return_value={'content':{'video_url':'https://example.invalid/v'}} if provider==seedance2 else 'video'),patch.object(provider,'_download',side_effect=download),patch.object(wan,'_upload',return_value='fixture'):
            result=provider.render(**params)
            payload=submit.call_args.args[1]
            assert result['task_id']=='test' and out.exists()
            spec=payload.get('parameters',payload)
            assert spec['duration']==4 and spec['ratio']=='9:16'
            out.unlink()
    # Never invoke a vendor binary in this test.
    def mock(cmd,**kwargs):
        if 'download' in cmd: download('mock',Path(cmd[cmd.index('--out')+1]))
        if 'ref' in cmd: assert '--async' in cmd and '--image' in cmd and '9:16' in cmd
        return sp.CompletedProcess(cmd,0,json.dumps({'task_id':'test','status':'SUCCEEDED'}),'')
    with patch.object(bl.sp if hasattr(bl,'sp') else bl.subprocess,'run',side_effect=mock) as calls:
        result=bl.render(**params)
        assert calls.call_count==3 and out.exists()
    for name,required in [('wan27','video_ref'),('seedance2','local_video'),('happywan','negative_prompt')]:
        try:routing.resolve('video',name,features=[required],check=False)
        except ValueError:pass
        else:raise AssertionError(name)
    from viral_video.adapters import review
    assert review._RUBRIC.is_file()
    for floor,expected in [(5,'REJECT'),(8,'ACCEPT')]:
        axes={k:9 for k in review.AXES}
        axes['logic']=floor
        response=json.dumps(dict(breakdown=axes,critique='test'))
        with patch.object(review,'_run_omni',return_value=sp.CompletedProcess([],0,response,'')):
            result=review.score_clip(ep_dir=root,shot_id='S01-001',version=1,video_path=out,characters=[],prompt='test',duration=4)
            assert result['verdict']==expected,result
    print('PASS six-axis review with veto')
    print('PASS HappyWan, Wan and Seedance adapter contracts; unsupported capability rejection')
