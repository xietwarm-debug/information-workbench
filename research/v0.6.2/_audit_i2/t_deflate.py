import os, sys, json, zlib
from unittest.mock import patch
sys.path.insert(0, r'E:\Work\search\iw-v062\backend')
os.environ['IW_DB_PATH'] = r'E:\Work\search\iw-v062\data\runtime\v062_i2_sec.db'
import httpx
from app.registry import fetch

raw = b'A' * (2 * 1024 * 1024)

def zlib_wrapped(d):
    co = zlib.compressobj(9, zlib.DEFLATED, zlib.MAX_WBITS)
    return co.compress(d) + co.flush()

def raw_deflate(d):
    co = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    return co.compress(d) + co.flush()

class Bytes(httpx.SyncByteStream):
    def __init__(self, data, chunk=8192):
        self.data, self.chunk = data, chunk
    def __iter__(self):
        for i in range(0, len(self.data), self.chunk):
            yield self.data[i:i + self.chunk]

def ok(u):
    return fetch.DNSResult('example.com', True, ['93.184.216.34'])

res = {}
for enc, payload in [('deflate_zlib', zlib_wrapped(raw)), ('deflate_raw', raw_deflate(raw))]:
    c = fetch.HttpClient(sleep=False, retries=0, max_bytes=65536)
    h = {'content-type': 'text/plain', 'content-encoding': 'deflate'}
    with patch.object(fetch, 'assert_safe_url', ok), \
            patch.object(c, '_client', lambda pin, _h=h, _b=payload: httpx.Client(
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, stream=Bytes(_b), headers=_h)))):
        r = c.get('https://origin.example/x')
    res[enc] = {'src_bytes': len(payload), 'stored': len(r.content),
                'truncated': r.truncated, 'trunc_reason': r.body_truncated_reason,
                'all_A': set(r.content) <= {65} if r.content else None}
print(json.dumps(res, indent=1))
