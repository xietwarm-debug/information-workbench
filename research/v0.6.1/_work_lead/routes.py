import glob
import io
import re

pat = re.compile(r'@router\.(?:get|post|patch|put|delete)\(\s*["\']([^"\']+)')
for f in sorted(glob.glob(r"E:\Work\search\information-workbench\backend\app\api\*.py")):
    s = io.open(f, encoding="utf-8").read()
    routes = pat.findall(s)
    if routes:
        name = f.split("\\")[-1]
        print(name, [r for r in routes][:10])
