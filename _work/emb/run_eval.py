# -*- coding: utf-8 -*-
"""运行真实评测并写出 evidence/v0.3/embedding_eval.json

注意：本脚本放在独立子目录 _work/emb/ 执行——_work/ 下可能有其它 agent 的 select.py 等文件，
会遮蔽标准库导致 HuggingFace 解析失败（module 'select' has no attribute 'select'）。
"""
import sys, json, time
sys.path.insert(0, r"E:\Work\search\information-workbench")
sys.stdout.reconfigure(encoding="utf-8")

from backend.app.events import embedding as E

t0 = time.time()
r = E.evaluate()
print("evaluate ok=%s error=%r 总耗时 %.1fs" % (r.get("ok"), r.get("error"), time.time() - t0))
print("written:", r.get("written_to"))
print("--- model/encode ---")
print(json.dumps({"model": r.get("model"), "encode": r.get("encode")}, ensure_ascii=False, indent=2))
print("--- retrieval ---")
print(json.dumps(r.get("retrieval", {}).get("methods", {}), ensure_ascii=False, indent=2))
print("--- crosslingual ---")
print(json.dumps({k: v for k, v in r.get("crosslingual", {}).items() if k != "examples"},
                 ensure_ascii=False, indent=2))
print("--- crosslingual examples ---")
print(json.dumps(r.get("crosslingual", {}).get("examples"), ensure_ascii=False, indent=2))
print("--- manual ---")
mc = r.get("manual_check", {})
print(json.dumps({k: v for k, v in mc.items() if k != "pairs"}, ensure_ascii=False, indent=2))
print("--- index ---")
ix = r.get("index", {})
print("rebuild:", ix.get("build_rebuild"))
print("incremental:", ix.get("build_incremental"))
print("rows_after:", ix.get("rows_after"))
print("--- conclusion ---")
print(json.dumps(r.get("conclusion", {}), ensure_ascii=False, indent=2))
print("--- total_seconds ---", r.get("total_seconds"))
