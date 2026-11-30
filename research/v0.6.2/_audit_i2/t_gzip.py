import os, sys, json, zlib
sys.path.insert(0, r'E:\Work\search\iw-v062\backend')
os.environ['IW_DB_PATH'] = r'E:\Work\search\iw-v062\data\runtime\v062_i2_sec.db'
import httpx
from app.registry import netguard

def gz(raw):
    co = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    return co.compress(raw) + co.flush()

raw = b'\x00' * (4 * 1024 * 1024)
bomb = gz(raw)
print('compressed', len(bomb), 'raw', len(raw))

out = {}
for label, resp in [
    ('content_kwarg', httpx.Response(404, content=bomb, headers={'content-encoding': 'gzip'})),
    ('plain_404_noenc', httpx.Response(404, content=b'z' * 100000)),
]:
    try:
        r = netguard.read_bounded(resp, max_bytes=65536)
        out[label] = {'bytes_out': r.bytes_out, 'raw_bytes': r.raw_bytes,
                      'truncated': r.truncated, 'encoding': r.encoding,
                      'decode_error': r.decode_error,
                      'encoding_unsupported': r.encoding_unsupported}
    except Exception as exc:
        out[label] = {'exc': '%s: %s' % (type(exc).__name__, exc)}
print(json.dumps(out, ensure_ascii=False, indent=1))

# check httpx behaviour of iter_raw with content= and content-encoding
r = httpx.Response(404, content=bomb, headers={'content-encoding': 'gzip'})
print('iter_raw pieces:', [len(c) for c in r.iter_raw()])
r2 = httpx.Response(404, content=bomb, headers={'content-encoding': 'gzip'})
print('iter_bytes pieces:', [len(c) for c in r2.iter_bytes()])
