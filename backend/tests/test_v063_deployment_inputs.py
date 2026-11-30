import importlib.util
import sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[2]

def test_identity_input_hash_is_enforced(tmp_path):
    spec=importlib.util.spec_from_file_location('v063_migration',ROOT/'scripts/migrate_v062.py')
    mod=importlib.util.module_from_spec(spec);sys.modules[spec.name]=mod;spec.loader.exec_module(mod)
    assert mod._load_golden()['counts']['rows']==70
    tampered=tmp_path/'identity.json';tampered.write_text('{}',encoding='utf8')
    with pytest.raises(SystemExit,match='哈希'):
        mod._load_golden(tampered)

def test_real_readability_extracts_without_forced_fallback():
    pytest.importorskip('readability')
    from app.registry.adapters.html import extract_readability
    body='<html><head><title>Independent study</title></head><body><article>'+''.join(
        '<p>Study paragraph %d describes reproducible experimental measurements, detailed methods and independent observations about natural processes.</p>'%i for i in range(15))+'</article></body></html>'
    result=extract_readability(body,'https://example.org/study')
    assert result.ok and 'reproducible experimental' in result.text

def test_absent_readability_reports_failure(monkeypatch):
    from app.registry.adapters.html import extract_readability
    monkeypatch.setitem(sys.modules,'readability',None)
    assert not extract_readability('<article>Test article</article>').ok
