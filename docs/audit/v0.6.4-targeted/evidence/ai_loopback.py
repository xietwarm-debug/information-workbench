"""Count requests received by an actual loopback stub across separate application processes."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

root = Path.cwd()
evidence = root/"docs/audit/v0.6.4-targeted/evidence"
if len(sys.argv)>1:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.analysis import client,pipeline
    from app.db import session_scope
    from app.models import Article
    from app.services.settings_service import ai_runtime_config
    with TestClient(app) as api:
        assert api.put("/api/v1/settings", json={"ai":{"enabled":True}}).status_code==200
        cfg=ai_runtime_config()
        assert cfg["requested_enabled"] and cfg["configured"]
        if sys.argv[1]=="seed":
            with session_scope() as s:
                s.add(Article(original_url="https://example.invalid/offline-audit"))
        elif sys.argv[1]=="disabled":
            assert not cfg["enabled"] and cfg["deployment_forced_disabled"]
            assert pipeline.pick_l2_queue(1)==[1]
            assert pipeline._run_queue(1,pipeline.STAGE_BASIC)["errors"][0]["reason"]=="AI_DISABLED"
            for task,model in [("classify",None),("research_report",None),("score","alternate")]:
                try:
                    client.chat_json(task,"audit","fixture",model=model)
                except client.AiNotConfigured:
                    continue
                raise AssertionError("unexpected call")
        else:
            assert cfg["enabled"]
            result=client.chat_json("classify","audit","fixture")
            assert result["data"]=={"ok":True}
    raise SystemExit(0)

requests=[]
class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        requests.append({"path":self.path,"model":payload["model"]})
        data=json.dumps({"choices":[{"message":{"content":json.dumps({"ok":True})}}],
                         "usage":{"prompt_tokens":1,"completion_tokens":1}}).encode()
        self.send_response(200); self.send_header("Content-Length",str(len(data))); self.end_headers(); self.wfile.write(data)
    def log_message(self,*args):
        pass
with tempfile.TemporaryDirectory(dir=root/".audit-runtime") as tmp:
    measurements=[]
    with ThreadingHTTPServer(("127.0.0.1",0),Receiver) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        env=dict(os.environ,PYTHONPATH=str(root/"backend"),IW_DB_PATH=str(Path(tmp)/"test.db"),
                 IW_DATA_DIR=tmp,IW_LOG_DIR=tmp,IW_AI_API_KEY="audit-synthetic",
                 IW_AI_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                 NO_PROXY="127.0.0.1,localhost",IW_SCHEDULER="false",IW_REGISTRY_SCHEDULER="false",
                 IW_REGISTRY_JS_RENDER="false",IW_OPPORTUNITY_ENABLED="false")
        for phase,switch,expected in [("seed","true",0),("disabled","false",0),("positive","true",1)]:
            count=len(requests)
            subprocess.run([sys.executable,__file__,phase],env=dict(env,IW_AI_ENABLED=switch),check=True)
            observed=len(requests)-count
            measurements.append({"fresh_process":phase,"deployment_switch":switch,"requests":observed})
            assert observed==expected
        server.shutdown()
    (evidence/"ai-loopback.json").write_text(json.dumps({"phases":measurements,"received":requests},indent=2),encoding="utf8")
