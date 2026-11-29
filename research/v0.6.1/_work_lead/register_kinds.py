"""注册 v0.6.1 新增接入方式（sdmx / github_releases / changelog_diff）到枚举与兼容表。"""
from pathlib import Path

BASE = Path(r"E:\Work\search\information-workbench\backend\app\registry")

# ---- service.py ----
p = BASE / "service.py"
s = p.read_text(encoding="utf-8")
old_kinds = '    "pdf_doc", "sitemap", "js_render", "calendar", "email", "manual_only",\n)'
new_kinds = ('    "pdf_doc", "sitemap", "js_render", "calendar", "email", "manual_only",\n'
             '    # ---- v0.6.1 新增接入方式（Stage D）----\n'
             '    "sdmx", "github_releases", "changelog_diff",\n)')
assert old_kinds in s, "SOURCE_KINDS 锚点未找到"
s = s.replace(old_kinds, new_kinds)

old_ad = ('ADAPTER_NAMES = ("feed_default", "json_generic", "sitemap_default", "html_trafilatura",\n'
          '                 "html_readability", "html_selector", "pdf_pymupdf", "playwright_render", "manual")')
new_ad = ('ADAPTER_NAMES = ("feed_default", "json_generic", "sitemap_default", "html_trafilatura",\n'
          '                 "html_readability", "html_selector", "pdf_pymupdf", "playwright_render", "manual",\n'
          '                 # v0.6.1：SDMX 统计、GitHub Releases、更新日志差分\n'
          '                 "sdmx", "github_releases", "changelog_diff")')
assert old_ad in s, "ADAPTER_NAMES 锚点未找到"
s = s.replace(old_ad, new_ad)
p.write_text(s, encoding="utf-8", newline="\n")

# ---- import_service.py ----
p = BASE / "import_service.py"
s = p.read_text(encoding="utf-8")
old_compat = '    "manual_only": {"html", "text", "json", "rss", "atom", "xml_other", "csv", "pdf"},\n}'
new_compat = ('    "manual_only": {"html", "text", "json", "rss", "atom", "xml_other", "csv", "pdf"},\n'
              '    # v0.6.1 新增（Stage D）：SDMX 统计接口返回 xml_other/json；GitHub Releases 走 atom；\n'
              '    # 更新日志差分面向 HTML 页面。\n'
              '    "sdmx": {"xml_other", "json", "csv", "text"},\n'
              '    "github_releases": {"atom", "json", "rss"},\n'
              '    "changelog_diff": {"html", "json", "text"},\n}')
assert old_compat in s, "KIND_COMPAT 锚点未找到"
s = s.replace(old_compat, new_compat)
p.write_text(s, encoding="utf-8", newline="\n")
print("registered kinds in service.py + import_service.py")
