"""Local assembly for mixed projects and reusable voice tracks; no provider calls."""
import subprocess as sp
import tempfile
from pathlib import Path
from viral_video.storage.registry import probe,sha,write

def assemble(rows,spec,audio,destination,crossfade=0):
    if not 0<=crossfade<min(probe(r['path'])['duration'] for r in rows):
        raise ValueError('Invalid crossfade')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        parts=[]
        clock=[]
        offset=0
        for row in rows:
            sid=row['id']
            path=row['path']
            meta=probe(path)
            voice=audio.get('voices',{}).get(sid)
            if row.get('role')=='narration' and not voice:
                raise ValueError('Provide cached voices for narration: '+sid)
            w,h=spec['width'],spec['height']
            part=Path(folder)/f'{len(parts)}.mp4'
            cmd=['ffmpeg','-v','error','-i',path]
            track='0:a:0'
            if voice:
                seconds=float(sp.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',voice]))
                if seconds>meta['duration']+.03: raise ValueError('Voice longer than clip: '+sid)
                cmd+=['-i',voice]
                track='1:a:0'
            elif not meta['audio']:
                cmd+=['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
                track='1:a:0'
            sp.run(cmd+['-map','0:v:0','-map',track,'-vf',f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30',
                   '-af','apad','-t',str(meta['duration']),'-ar','48000','-ac','2','-c:a','aac','-b:a','192k','-c:v','libx264','-pix_fmt','yuv420p',part],check=True)
            parts.append(part)
            end=offset+probe(part)['duration']
            clock.append(dict(shot=sid,start=offset,end=end,method=row['method'],voice_sha256=sha(voice) if voice else None))
            offset=end-crossfade
        offset=clock[-1]['end']
        listing=Path(folder)/'list'
        listing.write_text(''.join(f"file '{p.name}'\n" for p in parts))
        mux=Path(folder)/'master.mp4'
        cmd=['ffmpeg','-v','error','-f','concat','-i',listing]
        if crossfade and len(parts)>1:
            from viral_video.media.ffmpeg_helpers import concat
            combined=concat(parts,Path(folder)/'combined.mp4',crossfade_s=crossfade)
            cmd=['ffmpeg','-v','error','-i',combined]
        layers=[]
        for scene,track in audio.get('scene_tracks',{}).items():
            active=[seg for r,seg in zip(rows,clock) if r['scene']==scene]
            if active:
                start=active[0]['start']
                layers.append(dict(file=track,time=start,length=active[-1]['end']-start,gain=audio.get('bgm_gain',0.15)))
        if audio.get('bgm'):
            layers.append(dict(file=audio['bgm'],time=0,gain=audio.get('bgm_gain',0.15)))
        layers+=audio.get('effects',[])
        filters=[]
        for i,layer in enumerate(layers,1):
            if i==1 and audio.get('bgm'): cmd+=['-stream_loop','-1','-t',str(offset)]
            if 'length' in layer: cmd+=['-stream_loop','-1','-t',str(layer['length'])]
            delay=round(1000*float(layer['time']))
            if not 0<=delay<offset*1000: raise ValueError('Effect outside timeline')
            cmd+=['-i',layer['file']]
            filters.append(f"[{i}:a]volume={float(layer.get('gain',1))},adelay={delay}:all=1[a{i}]")
        if layers:
            filters.append('[0:a]'+''.join(f'[a{i}]' for i in range(1,len(layers)+1))+f'amix=inputs={len(layers)+1}:duration=first:normalize=0,alimiter=limit=0.95:level=false[m]')
            cmd+=['-filter_complex',';'.join(filters),'-map','0:v','-map','[m]']
        sp.run(cmd+['-c:v','copy','-c:a','aac','-b:a','192k','-ar','48000',mux],check=True)
        probe(mux)
        mux.replace(destination)
        write(destination.with_suffix('.shots.json'),clock)
