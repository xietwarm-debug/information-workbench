# -*- coding: utf-8 -*-
"""模块冒烟测试：懒加载 / 降级 / 编码 / 检索 / 相似度矩阵 / 跨语言"""
import sys, time
sys.path.insert(0, r"E:\Work\search\information-workbench")
sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
from backend.app.events import embedding as E

print("1) import 完成，模型是否已加载:", E._STATE["model"] is not None)
print("2) MODEL_CANDIDATES:", E.MODEL_CANDIDATES)
print("3) available():", E.available())
print("4) model_name():", E.model_name(), "| version:", E.model_version(), "| dim:", E.model_dim())
print("5) status:", {k: v for k, v in E.status().items() if k not in ("attempts",)})

v = E.encode_texts(["人工智能芯片出口管制", "AI chip export controls", ""])
print("6) encode_texts shape:", v.shape, "norm:", np.linalg.norm(v, axis=1).round(4))
print("7) 空输入:", E.encode_texts([]).shape)

m = E.similarity_matrix(["人工智能芯片出口管制", "美国限制对华AI芯片出口"], ["AI chip export control", "天气预报"])
print("8) similarity_matrix:\n", m.round(3))

print("9) 降级测试（依赖不可用时）:")
import builtins
real_import = builtins.__import__
def fake_import(name, *a, **k):
    if name.startswith("sentence_transformers"):
        raise ImportError("模拟缺失")
    return real_import(name, *a, **k)
saved = dict(E._STATE)
E._STATE.update({"tried": False, "model": None, "name": "", "dim": 0, "error": ""})
builtins.__import__ = fake_import
try:
    print("   available():", E.available(), "| model_name():", repr(E.model_name()))
    print("   encode_texts:", E.encode_texts(["x"]).shape, "| similarity_matrix:", E.similarity_matrix(["a"]).shape)
    print("   search:", E.search(np.ones(4)), "| build_index:", E.build_index(limit=1)["ok"])
    print("   不抛异常 ✓")
finally:
    builtins.__import__ = real_import
    E._STATE.clear(); E._STATE.update(saved)

print("10) 检索（索引当前行数 %d）:" % E.index_size())
print("   search 空库时返回:", E.search(np.ones(384), topk=3))
print("OK")
