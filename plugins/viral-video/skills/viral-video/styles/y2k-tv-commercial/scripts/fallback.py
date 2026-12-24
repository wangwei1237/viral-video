"""Browser-independent, simplified 720p animated wordart."""
import json,math,sys,subprocess as sp,os
from PIL import Image,ImageDraw,ImageFont
source,output=sys.argv[1:]
font=os.getenv('Y2K_FONT') or '/System/Library/Fonts/Hiragino Sans GB.ttc'
if not os.path.isfile(font):
    font=sp.check_output(['fc-match','-f','%{file}','sans:lang=zh'],text=True)
cues=json.load(open('y2k_cues.json'))
frames=int(sp.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=nb_frames','-of','csv=p=0',source]))
def layer(c):
    im=Image.new('RGBA',(720,160))
    d=ImageDraw.Draw(im)
    if c['rib']:
        d.polygon([(22,30),(698,30),(673,80),(698,130),(22,130),(47,80)],fill='#b4120d',outline='#ffca43',width=5)
    size=min(76,int(540/len(c['text'])))
    f=ImageFont.truetype(font,size)
    x0,y0,x1,y1=d.textbbox((0,0),c['text'],font=f)
    x,y=360-(x0+x1)//2,74-(y0+y1)//2
    gold=c['pal']=='gold'
    edge='#881406' if gold else '#092f88'
    for off,col,w in [(9,edge,7),(0,'white',6),(0,edge,4)]:
        d.text((x,y+off),c['text'],font=f,fill=col,stroke_width=w,stroke_fill=col)
    mask=Image.new('L',im.size)
    ImageDraw.Draw(mask).text((x,y),c['text'],font=f,fill=255,stroke_width=1)
    grad=Image.new('RGB',im.size)
    g=ImageDraw.Draw(grad)
    for i in range(160):
        b=int(200*abs(math.sin((i-y-y0)/size*math.pi*1.6)))
        g.line((0,i,720,i),fill=(255,255-b//3,255-b) if gold else (255-b,255-b//3,255))
    im.paste(grad,(0,0),mask)
    return im
tiles=[layer(c) for c in cues]
cmd=['ffmpeg','-v','error','-n','-i',source,'-f','rawvideo','-pix_fmt','rgba','-s','720x1280','-r','30','-i','pipe:0','-filter_complex','[0:v][1:v]overlay=shortest=1[v]','-map','[v]','-map','0:a:0','-c:a','copy','-c:v','libx264','-pix_fmt','yuv420p','-b:v','6M','-movflags','+faststart',output]
with sp.Popen(cmd,stdin=sp.PIPE) as proc:
    for frame in range(frames):
        im=Image.new('RGBA',(720,1280))
        for c,tile in zip(cues,tiles):
            t=frame/30-c['s']
            if t<0 or frame/30>=c['e']: continue
            scale=1-.26*math.exp(-13*t)*math.cos(27*t)
            pic=tile.resize((round(720*scale),round(160*scale)))
            im.alpha_composite(pic,(360-pic.width//2,round(c['y'])-pic.height//2))
            break
        proc.stdin.write(im.tobytes())
    proc.stdin.close()
    if proc.wait(): raise SystemExit('Fallback failed')
