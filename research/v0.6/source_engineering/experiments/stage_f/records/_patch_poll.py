import io, sys

p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()
old = '''            t = threading.Thread(target=srv.serve_forever, name="srv-%s" % host, daemon=True)'''
new = '''            # poll_interval 调小：stop() 里 shutdown() 是逐个等待服务线程退出，
            # 500 个主机时默认 0.5s 轮询会让关闭变成几分钟。
            t = threading.Thread(target=srv.serve_forever, name="srv-%s" % host,
                                 kwargs={"poll_interval": 0.02}, daemon=True)'''
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
io.open(p, "w", encoding="utf-8", newline="").write(s)
print("patched serve_forever poll_interval")
