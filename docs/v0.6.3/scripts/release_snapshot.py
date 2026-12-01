"""Reproducible local-only database snapshot; publish metadata, never DB bytes."""
import hashlib,importlib.util,json,platform,sqlite3,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
R=Path(__file__).resolve().parents[3];E=R/'docs/v0.6.3/evidence'
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
source=R/'.audit-runtime/personal-trial-3.db';backup=R/'.audit-runtime/v063-release-snapshot.db'
a=sqlite3.connect('file:'+source.as_posix()+'?mode=ro',uri=True);b=sqlite3.connect(backup);a.backup(b);a.close();b.close()
spec=importlib.util.spec_from_file_location('manifest',R/'scripts/make_release_manifest.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
metrics=m._metrics(backup)
freeze=subprocess.check_output([sys.executable,'-m','pip','freeze'],text=True)
(E/'release-pip-freeze.txt').write_text(freeze,encoding='utf8')
with sqlite3.connect(backup) as c:
    enabled=[{'source_id':r[0],'name':r[1],'endpoint':r[2]} for r in c.execute('SELECT source_id,display_name,endpoint FROM registry_sources WHERE enabled=1 ORDER BY source_id')]
out={'schema':'iw.v063.release_snapshot/1','measured_utc':datetime.now(timezone.utc).isoformat(),
    'code_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=R,text=True).strip(),
    'audit_baseline_sha':'3014ce60b87dc811fb78af8cc86610f3709637f1',
    'development_baseline_sha':'f3d34c646bf8a27228acab6445b8a117c672a6ea',
    'db_backup_path':str(backup),'db_backup_sha256':sha(backup),
    'metrics':metrics,'metric_rules':'scripts/make_release_manifest.py::_metrics',
    'metric_rule_sha256':sha(R/'scripts/make_release_manifest.py'),
    'python':platform.python_version(),'dependency_freeze_sha256':sha(E/'release-pip-freeze.txt'),
    'enabled_sources':enabled,'disabled_features':['JS rendering','opportunity generation','unattended scheduler','AI model calls'],
    'evidence':{p.relative_to(R).as_posix():sha(p) for p in sorted(E.rglob('*')) if p.is_file()}}
(R/'docs/v0.6.3/09_RELEASE_SNAPSHOT_MANIFEST.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=str),encoding='utf8')
print(json.dumps({'metrics':len(metrics),'enabled_sources':len(enabled),'database_sha256':out['db_backup_sha256']}))
