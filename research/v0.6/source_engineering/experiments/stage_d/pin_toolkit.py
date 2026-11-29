"""
pin_toolkit.py — 冻结"本次比较实际使用的适配器代码"。

背景（必须诚实记录）：Stage D 运行期间，同一工作区的其它并行实验在持续改写
research/v0.6/source_engineering/src/se_v06/（实测 fetch.py 在 17:13 前后一度被
以 GBK 往返写成乱码、随后又被替换为另一版本）。为了让 records/ 里的数字可复现，
这里把当时磁盘上的模块字节原样复制一份到 experiments/stage_d/_pinned_toolkit/，
并记录 sha256；后续所有测量都从这份冻结副本导入。

用法：
  python experiments/stage_d/pin_toolkit.py
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench\research\v0.6\source_engineering")
SRC = ROOT / "src" / "se_v06"
PIN = ROOT / "experiments" / "stage_d" / "_pinned_toolkit" / "se_v06"
REC = ROOT / "records"


def main() -> int:
    PIN.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in SRC.glob("*.py"))
    rows = []
    for p in files:
        raw = p.read_bytes()
        dst = PIN / p.name
        dst.write_bytes(raw)
        txt = None
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            txt = None
        pua = sum(1 for ch in (txt or "") if 0xE000 <= ord(ch) <= 0xF8FF)
        rows.append({
            "module": "se_v06/" + p.name,
            "bytes": len(raw),
            "lines": (txt or "").count("\n") + 1 if txt else None,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "live_mtime": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
            "utf8_clean": txt is not None,
            "private_use_chars": pua,
        })
        print("%-28s %6d bytes  utf8_clean=%s pua=%d" % (p.name, len(raw), txt is not None, pua))

    out = {
        "pinned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_dir": str(SRC),
        "pinned_dir": str(PIN),
        "note": ("Stage D 运行期间 src/se_v06/ 被其它并行实验持续改写（fetch.py 曾短暂变为 GBK 往返乱码），"
                 "故冻结字节副本；records 中所有提取指标均来自这份副本。"),
        "modules": rows,
    }
    (REC / "stage_d_toolkit_hashes.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nwrote %s" % (REC / "stage_d_toolkit_hashes.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
