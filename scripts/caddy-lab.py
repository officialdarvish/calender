"""Real Caddy isolated local TLS/reload lab; no production hosts or public ACME."""
import os,subprocess,tempfile,socket,sys,time,json
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import threading
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from masi import caddy_proxy as c
def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0));return s.getsockname()[1]
def run(*a,**kw):
    result=subprocess.run(a,capture_output=True,text=True,**kw)
    if result.returncode:
        print(result.stderr,file=sys.stderr)
        result.check_returncode()
    return result
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200);self.end_headers();self.wfile.write(b'{"status":"ok"}')
    def log_message(self,*a):pass
def main():
    binary=sys.argv[1]
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);env=dict(os.environ,XDG_DATA_HOME=str(p/"data"),XDG_CONFIG_HOME=str(p/"config"))
        http,tls,admin=free(),free(),free()
        if len({http,tls,admin})!=3:raise RuntimeError("test port collision")
        for port in range(18080,18181):
            try:server=ThreadingHTTPServer(("127.0.0.1",port),Health);break
            except OSError:continue
        else:raise RuntimeError("no loopback port")
        threading.Thread(target=server.serve_forever,daemon=True).start()
        path=p/"Caddyfile"
        base=f"{{\n admin 127.0.0.1:{admin}\n http_port {http}\n https_port {tls}\n skip_install_trust\n}}\nhttp://other.example.test:{http} {{\n respond unrelated\n}}\n"
        state={"public":"site.example.test","panel":"panel.example.test","port":port,"email":"fixture@example.test"}
        def config(maintenance=False):
            return base+c.render(state,maintenance=maintenance).replace("tls fixture@example.test","tls internal").replace("site.example.test {",f"site.example.test:{tls} {{").replace("panel.example.test {",f"panel.example.test:{tls} {{")
        path.write_text(config())
        run(binary,"validate","--config",str(path),"--adapter","caddyfile",env=env)
        process=subprocess.Popen([binary,"run","--config",str(path),"--adapter","caddyfile"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            ca=p/"data/caddy/pki/authorities/local/root.crt"
            def get(host,port,scheme,path="/",trust=True):
                args=["curl","--noproxy","*","-fsS","--max-time","3","--resolve",f"{host}:{port}:127.0.0.1"]
                if scheme=="https" and trust:args+=["--cacert",str(ca)]
                return run(*args,f"{scheme}://{host}:{port}{path}").stdout
            for _ in range(60):
                try:
                    if ca.exists() and json.loads(get("site.example.test",tls,"https","/healthz"))["status"]=="ok":break
                except (subprocess.CalledProcessError,ValueError):pass
                time.sleep(.2)
            else:raise RuntimeError("Caddy test TLS did not become ready")
            assert json.loads(get("panel.example.test",tls,"https","/healthz"))["status"]=="ok"
            assert get("other.example.test",http,"http")=="unrelated"
            path.write_text(config(True))
            run(binary,"validate","--config",str(path),"--adapter","caddyfile",env=env)
            run(binary,"reload","--config",str(path),"--adapter","caddyfile","--address",f"127.0.0.1:{admin}",env=env)
            assert get("other.example.test",http,"http")=="unrelated"
            assert json.loads(get("panel.example.test",tls,"https","/healthz"))["status"]=="ok"
            try:get("site.example.test",tls,"https","/")
            except subprocess.CalledProcessError as e:assert e.returncode==22
            else:raise AssertionError("maintenance should reject writes")
            path.write_text(base)
            run(binary,"reload","--config",str(path),"--adapter","caddyfile","--address",f"127.0.0.1:{admin}",env=env)
            assert get("other.example.test",http,"http")=="unrelated"
            print("PASS: real Caddy local TLS, two hosts, maintenance reload and unrelated host preserved after removal")
        finally:
            process.terminate();process.wait(timeout=10)
            server.shutdown();server.server_close()
if __name__=="__main__":main()
