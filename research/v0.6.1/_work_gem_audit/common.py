# -*- coding: utf-8 -*-
"""Shared loaders / normalizers for the Gemini delivery audit."""
import json, os, re, csv, collections

BASE = r'E:\Work\search\information-workbench\research\v0.6.1\gemini_raw'
J = os.path.join(BASE, '02_SOURCE_REGISTRY.json')
C = os.path.join(BASE, '03_SOURCE_REGISTRY.csv')

LIST_FIELDS = ['languages','subdomains','content_types','collection_methods','collection_endpoints',
               'verification_evidence_urls','known_biases','limitations','independent_crosscheck_sources']
BOOL_FIELDS = ['fulltext_available','historical_data_available','default_enabled']
NUM_FIELDS = ['recommended_poll_interval_minutes','quality_score']
DICT_FIELDS = ['score_breakdown']

PLACEHOLDER_STR = {'', 'n/a', 'na', 'tbd', 'unknown', 'none', 'null', '-', '待定', '未知', '待补'}

def load_json():
    return json.load(open(J, encoding='utf-8'))

def load_csv():
    with open(C, encoding='utf-8', newline='') as f:
        rd = csv.DictReader(f)
        rows = list(rd)
        cols = rd.fieldnames
    return rows, cols

def jkey(r):
    return r['source_id']

def norm_scalar(v):
    """Canonical text form for a scalar json value."""
    if v is None: return None
    if isinstance(v, bool): return 'true' if v else 'false'
    if isinstance(v, (int, float)): return repr(v) if isinstance(v, float) else str(v)
    return str(v)

def csv_to_native(cell, field):
    """Parse a CSV cell into the JSON-native type expected by `field`."""
    if cell is None: return None
    raw = cell.strip()
    if field in LIST_FIELDS:
        if raw == '' or raw.lower() in ('null','none'):
            return None if raw == '' else raw
        try:
            v = json.loads(raw)
            if isinstance(v, list): return v
            return ('__nonlist__', raw)
        except Exception:
            return ('__unparsable__', raw)
    if field in DICT_FIELDS:
        if raw == '': return None
        try:
            v = json.loads(raw)
            if isinstance(v, dict): return v
            return ('__nondict__', raw)
        except Exception:
            return ('__unparsable__', raw)
    if field in BOOL_FIELDS:
        if raw == '': return None
        if raw in ('True','true','TRUE','1'): return True
        if raw in ('False','false','FALSE','0'): return False
        return ('__nonbool__', raw)
    if field in NUM_FIELDS:
        if raw == '': return None
        try: return int(raw)
        except Exception:
            try: return float(raw)
            except Exception: return ('__nonnum__', raw)
    if raw == '': return None
    return raw

def is_placeholder(v):
    """Task-2 placeholder detection: null / '' / [] / N/A / TBD / unknown / None / 待定..."""
    if v is None: return 'null'
    if isinstance(v, str):
        s = v.strip()
        if s == '': return 'empty_string'
        if s.lower() in PLACEHOLDER_STR: return 'placeholder:' + s
        return None
    if isinstance(v, list):
        if len(v) == 0: return 'empty_list'
        if all(isinstance(x, str) and x.strip().lower() in PLACEHOLDER_STR for x in v):
            return 'placeholder_list'
        return None
    if isinstance(v, dict):
        if len(v) == 0: return 'empty_dict'
        return None
    return None


KNOWN_METHODS = {'REST_API','HTML_MONITOR','OPEN_DATA','PDF_DOCUMENT','ATOM','RSS','MANUAL_SEARCH','GRAPHQL_API','MANUAL_ONLY','SITEMAP'}
