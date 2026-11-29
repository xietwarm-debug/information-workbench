"""
se_v06 — Information Workbench v0.6 信息源验证与采集实验工具箱。

设计目标（对应 v0.6 任务书 Stage C）：
  * DNS / HTTPS 可达性验证
  * HTTP 状态码与重定向链检查（含 SSRF 复检）
  * RSS / Atom 解析、JSON 与 XML 结构识别
  * API 认证要求识别
  * HTML 正文提取、PDF 文本提取、发布日期提取
  * 编码检测（中/英/其他）
  * 内容变化检测、重复材料检测
  * 超时 / 重试 / 频率限制 / robots.txt 与访问条款记录
  * 请求耗时与数据量统计

所有模块只读外部网络，不写生产库、不改生产后端。
"""

__version__ = "0.6.0"

__all__ = ["__version__"]
