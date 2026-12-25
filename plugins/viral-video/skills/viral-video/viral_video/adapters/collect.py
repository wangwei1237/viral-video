# /// script
# requires-python = ">=3.10"
# dependencies = ["requests>=2.31"]
# ///
"""Fetch a known remote task. No code path submits a new render."""
if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import os,sys,subprocess,tempfile
from pathlib import Path
from viral_video.storage import ledger
from viral_video.adapters import routing
from viral_video.core.env import load_pwd_dotenv
from viral_video.core.context import current

if __name__=='__main__':
    load_pwd_dotenv()
    plan,phase,remote,details=ledger.task(current().episode,sys.argv[1])
    if not remote or phase!='SUBMITTED': raise ValueError('No remote task')
    dest=Path(sys.argv[2])
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out=Path(tmp)/'clip.mp4'
        routing.video(plan['provider']).collect(remote,out,details)
        subprocess.run(['ffmpeg','-v','error','-xerror','-i',out,'-map','0:v:0','-f','null','-'],check=True)
        os.link(out,dest)
