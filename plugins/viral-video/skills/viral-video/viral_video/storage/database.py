"""Project discovery and transactional upgrade of episode ledgers."""
import fcntl, json, os, re, sqlite3, tempfile
from pathlib import Path
from contextlib import contextmanager

from viral_video.core.settings import config_dir

SKILL=Path(__file__).resolve().parents[2]
CONFIG=config_dir()
VERSION=300
TABLES={
    'state':('id INTEGER,body TEXT NOT NULL','id'),
    'events':('ts REAL,shot TEXT,provider TEXT,stage TEXT,data TEXT',''),
    'jobs':('shot TEXT,body TEXT NOT NULL','shot'),
    'counts':('shot TEXT,fingerprint TEXT,n INTEGER','shot,fingerprint'),
    'reservations':('seq INTEGER,body TEXT NOT NULL','seq'),
    'tasks':('id TEXT,shot TEXT,provider TEXT,plan TEXT,phase TEXT,remote TEXT,details TEXT,created REAL','id'),
    'artifacts':('kind TEXT,shot TEXT,body TEXT','kind,shot'),
    'exports':('kind TEXT,dirty INTEGER','kind'),
    'receipts':('stage TEXT,data TEXT','stage'),
}

def safe(path):
    path=Path(path).resolve()
    if path.is_relative_to(SKILL) or path.is_relative_to(config_dir()):
        raise ValueError('Use a workspace outside the skill and user configuration')
    return path

@contextmanager
def lock(path):
    safe(path)
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with open(str(path)+'.lock','a+') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        yield

def projects(name):
    explicit=os.getenv('VIRAL_PROJECTS_DIR')
    cwd=Path.cwd()
    if explicit:
        base=Path(explicit).expanduser().resolve()
    else:
        base=cwd/'projects'
        for parent in (cwd,*cwd.parents):
            if parent.name==name and (parent/'creative_plan.json').is_file():
                base=parent.parent
                break
            if (parent/'projects'/name).is_dir():
                base=parent/'projects'
                break
    project=safe(base/name)
    if project.parent!=base or project.name!=name: raise ValueError('Project symlink escapes workspace')
    ep=project/('episode-'+os.environ['VIRAL_EPISODE'])
    if safe(ep)!=ep or (project/'production.db').is_symlink(): raise ValueError('Unsafe episode or database link')
    return base

def paths(value,old,new):
    if isinstance(value,str):
        return new+value[len(old):] if value==old or value.startswith(old+'/') else value
    if isinstance(value,list): return [paths(x,old,new) for x in value]
    if isinstance(value,dict): return {paths(k,old,new):paths(v,old,new) for k,v in value.items()}
    return value

def encode(ep,value):
    return json.dumps(paths(value,str(ep.parent.resolve()),'@project'),ensure_ascii=False,allow_nan=False)

def decode(ep,value):
    return paths(json.loads(value),'@project',str(ep.parent.resolve()))

def migrate(db,project):
    db.execute('CREATE TABLE IF NOT EXISTS imports(episode TEXT PRIMARY KEY,backup TEXT)')
    for name,(columns,key) in TABLES.items():
        pk=', PRIMARY KEY(episode,'+key+')' if key else ''
        db.execute(f'CREATE TABLE IF NOT EXISTS {name}(episode TEXT NOT NULL,{columns}{pk})')
    db.execute('CREATE TABLE IF NOT EXISTS inspections(seq INTEGER PRIMARY KEY,episode TEXT,stage TEXT,signature TEXT,status TEXT,body TEXT,created REAL)')
    db.execute('CREATE INDEX IF NOT EXISTS inspection_stage ON inspections(episode,stage,seq)')
    db.execute('CREATE INDEX IF NOT EXISTS event_episode ON events(episode)')
    db.execute(f'PRAGMA user_version={VERSION}')

def import_episodes(db,project):
    for old in sorted(project.glob('episode-*/production.db')):
        ep=old.parent
        if not re.fullmatch(r'episode-[0-9]+',ep.name): continue
        if old.is_symlink() or ep.is_symlink(): raise ValueError('Unsafe legacy path')
        if db.execute('SELECT 1 FROM imports WHERE episode=?',(ep.name,)).fetchone(): continue
        if any(db.execute(f'SELECT 1 FROM {name} WHERE episode=?',(ep.name,)).fetchone()
               for name in (*TABLES,'inspections')):
            raise ValueError('Conflict with existing episode '+ep.name)
        backup=ep/'before-v2'/ 'production.sqlite.bak'
        backup.parent.mkdir(exist_ok=True)
        if backup.parent.is_symlink() or backup.is_symlink(): raise ValueError('Unsafe backup path')
        src=sqlite3.connect(old.as_uri()+'?mode=ro',uri=True)
        try:
            if src.execute('PRAGMA quick_check').fetchone()!=('ok',): raise ValueError('Damaged ledger')
            tables={row[0] for row in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not tables or tables-set(TABLES): raise ValueError('Unsupported legacy database')
            with tempfile.NamedTemporaryFile(dir=backup.parent,delete=False) as tmp:
                dest=sqlite3.connect(tmp.name)
                try: src.backup(dest)
                finally: dest.close()
            backup=backup if not backup.exists() else Path(tmp.name+'.bak')
            Path(tmp.name).replace(backup)
            src.close()
            src=sqlite3.connect(backup.as_uri()+'?mode=ro',uri=True)
            for name in tables:
                columns=[c.split()[0] for c in TABLES[name][0].split(',')]
                for row in src.execute(f"SELECT {','.join(columns)} FROM {name}"):
                    values=[encode(ep,json.loads(v)) if k in ('body','plan','details','data') and v else v for k,v in zip(columns,row)]
                    db.execute(f"INSERT INTO {name} VALUES (?{',?'*len(values)})",[ep.name,*values])
                n=src.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
                if db.execute(f'SELECT count(*) FROM {name} WHERE episode=?',(ep.name,)).fetchone()[0]!=n:
                    raise ValueError('Incomplete import for '+ep.name)
            db.execute('INSERT INTO imports VALUES(?,?)',(ep.name,str(backup.relative_to(project))))
        finally: src.close()


@contextmanager
def connect(ep):
    ep=Path(ep).absolute()
    if not re.fullmatch(r'episode-[0-9]+',ep.name): raise ValueError('Expected episode-NNN')
    safe(ep)
    if ep.is_symlink(): raise ValueError('Invalid episode')
    ep.mkdir(parents=True,exist_ok=True)
    project=ep.parent.resolve()
    path=project/'production.db'
    if path.is_symlink(): raise ValueError('Database must be local')
    if not path.exists():
        fd=os.open(path,os.O_CREAT|os.O_RDWR,0o600)
        os.close(fd)
    db=sqlite3.connect(path,timeout=30)
    try:
        db.execute('PRAGMA trusted_schema=OFF')
        version=db.execute('PRAGMA user_version').fetchone()[0]
        if version!=VERSION or (ep/'production.db').exists():
            with db:
                db.execute('BEGIN IMMEDIATE')
                version=db.execute('PRAGMA user_version').fetchone()[0]
                if version>VERSION or version not in (0,211,220,VERSION): raise ValueError('Unsupported project schema')
                if version==0 and db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    raise ValueError('Unrecognized database at project root')
                if version!=VERSION: migrate(db,project)
                import_episodes(db,project)
        with db: yield db
    finally: db.close()

if __name__=='__main__':
    print(projects(os.environ['VIRAL_PROJECT']))

def relocate(project,old):
    """Only rewrite project-owned absolute references, never arbitrary prose."""
    project=safe(project)
    old=str(Path(old).expanduser().resolve())
    if old==str(project) or old=='/': raise ValueError('Specify previous absolute project root')
    selected=[project/f for f in ('creative_plan.json','media_sources.json')]
    for ep in project.glob('episode-*'):
        if not ep.is_dir() or ep.is_symlink(): continue
        selected.extend(ep/name for name in ('production_state.json','shot_registry.json','shots_state.json',
            'production_plan.json','audio_plan.json','cast.json','props.json','movie_set.json',
            'storyboard-panels/panels.json','storyboard.json','production_report.json'))
        selected.extend((ep/'scenes').glob('scene-*.json'))
    changes={}
    for path in selected:
        if not path.is_file(): continue
        if not path.resolve().is_relative_to(project): raise ValueError('External manifest')
        value=json.loads(path.read_text())
        updated=paths(value,old,str(project))
        if updated!=value: changes[path]=updated
    import shutil
    def _atomic_dump(path,value):
        with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
            json.dump(value,f,ensure_ascii=False,allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        Path(f.name).replace(path)
    folder=Path(tempfile.mkdtemp(prefix='before-move-',dir=project))
    for path in changes:
        backup=folder/path.relative_to(project)
        backup.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,backup)
    try:
        for path,value in changes.items(): _atomic_dump(path,value)
    except Exception:
        for path in changes: shutil.copy2(folder/path.relative_to(project),path)
        raise
    return dict(updated=len(changes),backup=str(folder),next='compile and recheck approvals')

def archive_legacy(old,backup):
    """Retire only a verified, unchanged old ledger on explicit migration."""
    from contextlib import closing
    if not backup.is_file() or old.is_symlink() or backup.is_symlink():
        raise ValueError('Missing verified backup')
    def dump(path):
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            return tuple(db.iterdump())
    if dump(old)!=dump(backup):
        raise ValueError('Legacy database changed since import. Preserve both versions for reconciliation.')
    if any(Path(str(old)+suffix).exists() for suffix in ('-wal','-journal','-shm')):
        raise ValueError('Close previous database writers before migration')
    archived=old.parent/'before-v2'/'original.sqlite.bak'
    if archived.exists(): raise ValueError('Legacy archive exists')
    old.rename(archived)
