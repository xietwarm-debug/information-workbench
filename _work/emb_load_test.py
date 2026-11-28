# -*- coding: utf-8 -*-
"""测试模型下载与加载（CPU）"""
import sys, time, os
sys.stdout.reconfigure(encoding="utf-8")

t0 = time.time()
from sentence_transformers import SentenceTransformer
print("import ok %.1fs" % (time.time() - t0), flush=True)

mid = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
t1 = time.time()
m = SentenceTransformer(mid, device="cpu")
print("load ok %.1fs dim=%d" % (time.time() - t1, m.get_sentence_embedding_dimension()), flush=True)

import numpy as np
t2 = time.time()
v = m.encode(["测试中文句子", "another english sentence"], normalize_embeddings=True)
print("encode ok %.2fs shape=%s" % (time.time() - t2, v.shape), flush=True)
print("cache:", os.path.expanduser("~/.cache/huggingface/hub"))
for d in os.listdir(os.path.expanduser("~/.cache/huggingface/hub")):
    print("  ", d)
