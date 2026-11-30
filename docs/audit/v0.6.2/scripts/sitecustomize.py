"""Opt-in audit network trap for offline migration subprocesses only."""
import os,socket,json
if os.environ.get('IW_AUDIT_NETBLOCK_LOG'):
 def blocked(*args,**kw):
  with open(os.environ['IW_AUDIT_NETBLOCK_LOG'],'a',encoding='utf8') as f:f.write(json.dumps({'attempt':repr(args[1:] if args and isinstance(args[0],socket.socket) else args)})+'\n')
  raise RuntimeError('Independent audit: unexpected network attempt during offline initialization')
 socket.socket.connect=blocked
 socket.create_connection=blocked
