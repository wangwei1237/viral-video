"""Only built-in descriptors know vendor credentials, protocols and model defaults."""
import os,subprocess as sp,sys
from pathlib import Path
BIN=Path(__file__).resolve().parent
ALIASES={'bl':'happywan','happyhorse':'happywan','wan':'wan27','dashscope_wan27':'wan27','seedance':'seedance2'}
BUILTINS={
 'happywan':dict(module='bl',tools=['bl'],seconds=[2,45],features=['video_ref','local_video','audio_ref','multi_voice']),
 'wan27':dict(module='dashscope_wan27',tools=['bl'],keys=['DASHSCOPE_API_KEY','BAILIAN_API_KEY'],seconds=[2,15],features=['audio_ref','first_frame','negative_prompt']),
 'seedance2':dict(module='seedance2',keys=['ARK_API_KEY','VOLCENGINE_API_KEY'],seconds=[2,15],features=['video_ref','audio_ref','multi_voice','remote','first_frame'],voice_mode='media')
}
DEFAULTS={'image':'openai','edit':'openai','video':'auto','speech':'cosyvoice','continuity':'agent','review':'agent'}
SERVICES={'openai':(['image','edit'],'openai'),'cosyvoice':(['speech'],'bl'),'qwen_tts':(['speech'],'uv'),
          'omni':(['review'],'bl'),'qwen':(['continuity','text'],'bl'),'bailian_image':(['image'],'bl')}


def describe():
    rows={**BUILTINS,**{k:dict(capabilities=c,tools=[t]) for k,(c,t) in SERVICES.items()}}
    for name in BUILTINS:
        rows[name]=dict(rows[name],kinds=['t2v','i2v','r2v'],ratios=['9:16','16:9','1:1','4:3','3:4','21:9'],
                        resolutions=['480P','720P','1080P'],policy='local compatibility profile, verify remote support')
    rows['qwen_tts']['keys']=['DASHSCOPE_API_KEY','BAILIAN_API_KEY']
    return rows

def defaults(stage):
    if stage=='speech' and os.getenv('VIRAL_NARRATOR_TTS_MODEL','').startswith('qwen'):
        return 'qwen_tts'
    return DEFAULTS.get(stage,'auto')

def narration(key):
    default='qwen-tts-flash' if key=='qwen_tts' else ('cosyvoice-v3-flash' if key=='cosyvoice' else '')
    return dict(voice=os.getenv('VIRAL_NARRATOR_VOICE','longanyang' if key=='cosyvoice' else 'default'),
                rate=float(os.getenv('VIRAL_NARRATOR_SPEECH_RATE','1.2')),
                model=os.getenv('VIRAL_NARRATOR_TTS_MODEL',default))

def service_call(key,stage,payload):
    if key=='omni':
        from viral_video.adapters.review import score_clip
        return score_clip(**payload) or dict(verdict='PENDING',score=None)
    if key=='qwen':
        cmd=[BIN/'bailian','text','chat','--model',os.getenv('VIRAL_TEXT_MODEL','qwen-plus'),'--message',payload['prompt']]
    elif key in ('cosyvoice','qwen_tts'):
        cmd=[BIN/'bailian','speech','synthesize'] if key=='cosyvoice' else ['uv','run',BIN/'tts_qwen.py']
        cmd+=['--text',payload['text'],'--voice',payload['voice'],'--rate',str(payload.get('rate',1)),'--out',payload['output']]
        if key=='cosyvoice' and payload.get('model'): cmd+=['--model',payload['model']]
        if key=='qwen_tts' and payload.get('model','').startswith('qwen'): cmd+=['--model',payload['model']]
    elif key in ('openai','bailian_image'):
        if key=='openai':
            cmd=[sys.executable,BIN/'openai_log.py','edit' if stage=='edit' else 'generate',
                 '--output-dir',payload['directory'],'--name',payload['name']]
            for image in payload.get('images',[]): cmd+=['--image',image]
        else:
            cmd=[BIN/'bailian','image','generate','--out-dir',payload['directory'],'--out-prefix',payload['name']]
        if key=='openai' and ':' in str(payload.get('size','')):
            w,h=map(int,payload['size'].split(':'))
            payload=dict(payload,size=('1024x1024' if w==h else '1024x1536' if w<h else '1536x1024'))
        for option in ('size','model','prompt'):
            if payload.get(option): cmd+=['--'+option,payload[option]]
    else: raise ValueError('Use review_clip for structured review')
    result=sp.run(cmd,capture_output=True,text=True,timeout=300)
    if result.returncode: raise RuntimeError(f'{stage}/{key} failed: '+result.stderr[-500:])
    return {'text':result.stdout}


def model_id(name,kind,profile):
    if name=='happywan': return os.environ.get('VIRAL_BL_MODEL','happywan')
    if name=='wan27': return {'t2v':'wan2.7-t2v-2026-04-25','i2v':'wan2.7-i2v-2026-04-25','r2v':'wan2.7-r2v'}[kind]
    if name=='seedance2': return os.environ.get('SEEDANCE2_MODEL','doubao-seedance-2-0-260128')
    return profile.get('model',name)
