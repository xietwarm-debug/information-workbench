import re

p = r"E:\Work\search\information-workbench\backend\app\research\sources.py"
s = open(p, encoding="utf-8").read()
print("STATUSES:", sorted(set(re.findall(r'"([A-Z_]{4,24})"', s))))
i = s.find("def verify_candidate")
print(s[i:i + 2600])
j = s.find("def discover_from_results")
print("=" * 20, "discover_from_results")
print(s[j:j + 2600])
