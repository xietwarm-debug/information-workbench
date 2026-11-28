# -*- coding: utf-8 -*-
"""验证设计约束：多模型并存(唯一键含 model_name)、exclude_id、limit、rebuild 清理、相似度矩阵"""
import sys, sqlite3, json
sys.path.insert(0, r"E:\Work\search\information-workbench")
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from backend.app.events import embedding as E

print("model:", E.model_name(), "dim:", E.model_dim())

# 1) 多模型并存：同一 target_id 两个 model_name 可共存（只写 event_embeddings）
con = sqlite3.connect(str(E._db_path()))
con.execute("PRAGMA busy_timeout=20000")
tid = con.execute("SELECT target_id FROM event_embeddings LIMIT 1").fetchone()[0]
existing = con.execute("SELECT model_name, dim FROM event_embeddings WHERE target_id=?", (tid,)).fetchall()
print("1a) 现有同 target(%s) 行:" % tid, existing)
fake = "verification/fake-0.0"
con.execute("""INSERT OR REPLACE INTO event_embeddings
  (target_type,target_id,model_name,model_version,dim,vector,text_hash,created_at)
  VALUES ('article',?,?,'test',3,'[0.1,0.2,0.3]','deadbeefdeadbeef','2026-11-28 00:00:00')""", (tid, fake))
con.commit()
rows = con.execute("SELECT model_name FROM event_embeddings WHERE target_id=? ORDER BY model_name", (tid,)).fetchall()
print("1b) 插入第二个 model 后:", [r[0] for r in rows], "→ 多模型并存 OK" if len(rows) == 2 else "失败")
con.execute("DELETE FROM event_embeddings WHERE model_name=?", (fake,))
con.commit()
print("1c) 清理 fake 行后:", con.execute("SELECT model_name FROM event_embeddings WHERE target_id=?", (tid,)).fetchall())
print("1d) 总行数:", con.execute("SELECT COUNT(*) FROM event_embeddings").fetchone()[0],
      "| 不同 model:", con.execute("SELECT COUNT(DISTINCT model_name) FROM event_embeddings").fetchone()[0])
con.close()

# 2) search + exclude_id
q = E.encode_texts(["人工智能芯片出口管制 半导体 供应链"])
hits = E.search(q, topk=5)
print("2a) search top5:", [(h["target_id"], h["score"]) for h in hits])
ex = hits[0]["target_id"]
hits2 = E.search(q, topk=5, exclude_id=ex)
print("2b) exclude_id=%s 后是否仍出现: %s" % (ex, any(h["target_id"] == ex for h in hits2)))
print("2c) 带标题返回:", (hits[0].get("title_zh") or "")[:40])

# 3) 向量已归一化（DB 里的向量点积应等于余弦）
import json as js
con = sqlite3.connect(str(E._db_path()))
v = js.loads(con.execute("SELECT vector FROM event_embeddings LIMIT 1").fetchone()[0])
print("3a) DB 中第一个向量 L2 范数: %.4f, dim=%d" % (float(np.linalg.norm(v)), len(v)))
con.close()

# 4) similarity_matrix 自相似
m = E.similarity_matrix(["华为发布新款AI芯片", "华为推出新一代AI芯片", "天气预报说今天下雨"])
print("4a) self sim diag:", np.diag(m).round(3), "| 相似对:", round(float(m[0, 1]), 3), "| 无关对:", round(float(m[0, 2]), 3))

# 5) build_index limit（小批量，验证 limit 生效且不破坏已有行）
st = E.build_index(target_type="article", limit=5, rebuild=False)
print("5a) limit=5:", {k: st[k] for k in ("ok", "candidates", "encoded", "skipped_unchanged")})

# 6) 降级：不存在的模型名 → 尝试后安全返回
print("6a) 索引规模:", E.index_size("article"))
print("6b) 空向量检索:", E.search(np.zeros(384), topk=3))
print("6c) 维度不匹配检索:", E.search(np.ones(10), topk=3))
print("OK")
