"""Bound once at the CLI boundary, inherited by isolated media workers."""
import os,json,re
from dataclasses import dataclass
from pathlib import Path
from viral_video.storage.database import projects,safe,CONFIG

ROOT=Path(__file__).resolve().parents[2]
@dataclass(frozen=True)
class ProductionContext:
    project: Path
    episode: Path
    intent: str
    @property
    def database(self): return self.project/'production.db'

def current():
    ep=Path(os.environ['VIRAL_EP'])
    return ProductionContext(ep.parent,ep,os.environ.get('VIRAL_INTENT','production'))

def bind(name,intent):
    if not re.fullmatch('[a-zA-Z0-9_-]+',name): raise ValueError('Invalid project id')
    eid=os.environ.setdefault('VIRAL_EPISODE','001')
    if not re.fullmatch('[0-9]+',eid): raise ValueError('Invalid episode')
    os.environ['VIRAL_PROJECT']=name
    root=projects(name)
    ep=root/name/('episode-'+eid)
    file=ep/'production_plan.json'
    settings=json.loads(file.read_text()) if file.exists() else {}
    os.environ.update(VIRAL_EP=str(ep),VIRAL_PROJECTS_DIR=str(root),VIRAL_LOG_DIR=str(ep/'logs'),
                      VIRAL_SERVICES=json.dumps(settings.get('services',{})),VIRAL_INTENT=intent)
    return current()

def normalize_episode_id(value):
    token=str(value).removeprefix('episode-')
    if not token.isdigit(): raise ValueError('Invalid episode')
    return 'episode-'+token

def project_dir(name):
    if name!=current().project.name: raise ValueError('Project mismatch')
    return current().project

def episode_dir(name,number):
    result=project_dir(name)/normalize_episode_id(number)
    if result!=current().episode: raise ValueError('Episode mismatch')
    return result
