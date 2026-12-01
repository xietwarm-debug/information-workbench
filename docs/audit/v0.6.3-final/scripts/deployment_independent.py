"""Isolated deployment acceptance; only tracked public inputs plus pending v0.6.3 source.

Run with the prepared venv. No production database or network is used. The source
snapshot is deliberately independent of ignored developer files and credentials.
"""
from pathlib import Path
import hashlib, json, os, shutil, sqlite3, subprocess, sys, time, uuid

ROOT = Path('E:\\Work\\Knowledge-OS\\information-workbench-final-audit')
OUT = ROOT / 'docs/audit/v0.6.3-final/evidence/deployment-clean'
OUT.mkdir(parents=True, exist_ok=True)
RUN = ROOT / '.audit-runtime' / ('deployment-' + uuid.uuid4().hex[:10])
SRC = RUN / 'source'
SRC.mkdir(parents=True)
files = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
files += ['backend/app/evidence_version.py',
          'backend/migrations/versions/0016_v063_admission_contract.py',
          'backend/migrations/versions/0017_v063_evidence_version.py']
manifest = {}
for name in sorted(set(files)):
    if not name or not name.startswith(('backend/', 'scripts/', 'config/', 'data/imports/',
                                        'data/migrations/', 'research/v0.6.2/scripts/',
                                        'research/v0.6.1/fusion/out/')):
        continue
    p = ROOT / name
    if not p.is_file():
        continue
    dest = SRC / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(p, dest)
    manifest[name] = hashlib.sha256(p.read_bytes()).hexdigest()
(OUT / 'source-files.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
guard_log = OUT / 'network-guard.jsonl'
guard_log.write_text('', encoding='utf8')
# Every subprocess (including the fulltext child) inherits PYTHONPATH=backend.
(SRC / 'backend/sitecustomize.py').write_text('''import json, os, sys
def audit(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname'):
        with open(os.environ['IW_OFFLINE_AUDIT'], 'a', encoding='utf8') as f:
            f.write(json.dumps({'pid':os.getpid(),'event':event,'args':repr(args)})+'\\n')
        raise RuntimeError('Offline deployment attempted network: '+event)
sys.addaudithook(audit)
with open(os.environ['IW_OFFLINE_AUDIT'], 'a', encoding='utf8') as f:
    f.write(json.dumps({'pid':os.getpid(),'event':'guard_installed'})+'\\n')
''', encoding='utf8')
commands = []
def run(label, args, db, cwd=None):
    env = dict(os.environ, IW_DB_PATH=str(db), IW_DATA_DIR=str(db.parent),
               IW_SCHEDULER='false', IW_AI_ENABLED='false', IW_FULLTEXT_FETCH='0',
               IW_OFFLINE_AUDIT=str(guard_log), PYTHONPATH=str(SRC/'backend'),
               PYTHONIOENCODING='utf-8')
    start=time.monotonic()
    p=subprocess.run([sys.executable,'-X','utf8',*args],cwd=cwd or SRC,env=env,
                     capture_output=True,text=True,encoding='utf8',errors='replace',timeout=180)
    (OUT/(label+'.log')).write_text(p.stdout+'\n'+p.stderr,encoding='utf8')
    commands.append(dict(label=label,args=args,exit=p.returncode,seconds=round(time.monotonic()-start,3)))
    (OUT/'commands.json').write_text(json.dumps(commands,indent=2),encoding='utf8')
    assert p.returncode==0, (label,p.stderr[-2500:],p.stdout[-1000:])
    return p.stdout

def query(db, sql):
    with sqlite3.connect(db) as c:return c.execute(sql).fetchall()
def identity(db):
    return query(db,'select source_id,organization_id,source_group_id,publisher_key from registry_sources order by source_id')
def migrate(label,db,*extra):
    return run(label,['scripts/migrate_v062.py','--db',str(db),'--apply',
                      '--steps','schema,identity_rekey,domain,fulltext',*extra],db)
def init(label,db):
    run(label+'-phase1',['-m','app.internal.import_sources'],db)
    run(label+'-registry',['scripts/import_registry.py','--db',str(db),'--mode','init','--apply'],db)
    migrate(label+'-migrate',db)

fresh=RUN/'fresh.db'
init('fresh',fresh)
assert query(fresh,'select version_num from alembic_version')==[('0017_v063_evidence_version',)]
assert query(fresh,'select count(*),sum(enabled) from registry_sources')==[(390,0)]
base=identity(fresh)
again=migrate('fresh-repeat',fresh)
assert '总改动行  : 0' in again
assert identity(fresh)==base
run('identity-rollback',['scripts/migrate_v062.py','--db',str(fresh),'--rollback','identity_rekey','--apply'],fresh)
assert sum(a!=b for a,b in zip(base,identity(fresh)))==70
migrate('identity-reapply',fresh)
assert identity(fresh)==base

# Build and verify an actual 0013 schema through downgrade, with retained public
# registry and one synthetic summary. No current-model create_all shortcut.
old=RUN/'old0013.db'
with sqlite3.connect(fresh) as s, sqlite3.connect(old) as d:s.backup(d)
run('downgrade-0013',['-m','alembic','downgrade','0013_v06_drift_events'],old,SRC/'backend')
assert query(old,'select version_num from alembic_version')==[('0013_v06_drift_events',)]
assert 'content_grade' not in {r[1] for r in query(old,'pragma table_info(articles)')}
with sqlite3.connect(old) as c:
    c.execute("INSERT INTO articles(original_title,original_url,discovered_at,collected_at,clean_content,extraction_status,processing_status) VALUES (?,?,datetime('now'),datetime('now'),?,?,?)",
              ('Migration summary','https://example.invalid/deploy-summary',
               'A published abstract with measured results. '*30,'summary','READY'))
    c.commit()
backup=RUN/'before-upgrade.backup.db'
with sqlite3.connect(old) as s, sqlite3.connect(backup) as d:s.backup(d)
backup_sha=hashlib.sha256(backup.read_bytes()).hexdigest()
migrate('upgrade-0013',old)
assert identity(old)==base
assert query(old,'select content_grade from articles')==[('SUMMARY',)]
assert query(old,'pragma foreign_key_check')==[]
assert '总改动行  : 0' in migrate('upgrade-repeat',old)
run('backup-restore',['scripts/migrate_v062.py','--db',str(old),'--rollback-from-backup',str(backup)],old)
assert query(old,'select version_num from alembic_version')==[('0013_v06_drift_events',)]
assert query(old,'select clean_content from articles')==query(backup,'select clean_content from articles')
assert identity(old)==identity(backup)
migrate('restored-upgrade',old)
assert identity(old)==base
assert query(old,'select content_grade from articles')==[('SUMMARY',)]
events=[json.loads(s) for s in guard_log.read_text(encoding='utf8').splitlines()]
attempts=[r for r in events if r['event']!='guard_installed']
assert not attempts,attempts
result=dict(status='PASS',source_file_count=len(manifest),source_snapshot=str(SRC),
            revision='0017_v063_evidence_version',sources=390,enabled_sources=0,
            identity_rollback_rows=70,offline_processes_guarded=len(events),network_attempts=len(attempts),
            backup_sha256=backup_sha,restored_upgrade_identity_equal=True,
            upgraded_summary_grade='SUMMARY',foreign_key_violations=0)
(OUT/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8')
print(json.dumps(result,indent=2))
