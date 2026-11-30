import os, sys, json, zlib
from unittest.mock import patch
sys.path.insert(0, r'E:\Work\search\iw-v062\backend')
os.environ['IW_DB_PATH'] = r'E:\Work\search\iw-v062\data\runtime\v062_i2_sec.db'
import httpx
from app.registry import fetch

def gz(raw):
    co = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    return co.compress(raw) + co.flush()

raw = b'\x00' * (8 * 1024 * 1024)
bomb = gz(raw)

class Bytes(httpx.SyncByteStream):
    def __init__(self, data, chunk=4096):
        self.data = data
        self.chunk = chunk
    def __iter__(self):
        for i in range(0, len(self.data), self.chunk):
            yield self.data[i:i + self.chunk]

def ok(u):
    return fetch.DNSResult('example.com', True, ['93.184.216.34'])

res = {'bomb_compressed': len(bomb), 'bomb_raw': len(raw)}
for st in (200, 404, 500):
    for enc in ('gzip', 'deflate', 'identity'):
        body = bomb if enc != 'identity' else raw[:200000]
        headers = {'content-type': 'text/plain'}
        if enc != 'identity':
            headers['content-encoding'] = enc
        c = fetch.HttpClient(sleep=False, retries=0, max_bytes=65536)
        with patch.object(fetch, 'assert_safe_url', ok), \
                patch.object(c, '_client', lambda pin, _s=st, _h=headers, _b=body: httpx.Client(
                    transport=httpx.MockTransport(
                        lambda req: httpx.Response(_s, stream=Bytes(_b), headers=_h)))):
            r = c.get('https://origin.example/x')
        res['status%d_%s' % (st, enc)] = {
            'stored': len(r.content), 'truncated': r.truncated,
            'reason_code': r.reason_code, 'trunc_reason': r.body_truncated_reason,
            'raw_bytes': r.raw_bytes, 'content_encoding': r.content_encoding}
print(json.dumps(res, ensure_ascii=False, indent=1))
