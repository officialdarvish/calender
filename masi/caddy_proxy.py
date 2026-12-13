"""Conservative integration with an operator-approved, standard Caddy systemd service."""
import json
import os
import re
import stat
from pathlib import Path
from . import deployment as d

ROOT=Path("/etc/caddy/Caddyfile")
FRAGMENT=Path("/etc/caddy/masi-english.caddyfile")
IMPORT="\n# BEGIN Masi English managed import\nimport /etc/caddy/masi-english.caddyfile\n# END Masi English managed import\n"

def render(state,maintenance=False,retired=(),challenge=()):
    public,panel=d.domains(state["public"],state["panel"])
    port=d.port_ok(state["port"])
    email=state["email"]
    if not re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}",email):
        raise ValueError("invalid Caddy TLS contact email")
    out=[d.MARKER]
    seen=set()
    def site(name,mode,target=None):
        name=d.hostname(name)
        if name in seen:
            raise ValueError("duplicate Caddy host")
        seen.add(name)
        out.extend([name+" {","    tls "+email])
        if mode=="redirect":
            out.append("    redir https://"+d.hostname(target)+"{uri} 301")
        elif mode=="blocked":
            out.append('    respond "Maintenance" 503')
        else:
            if mode=="maintenance":
                out.extend(["    @health path /healthz","    handle @health {","        reverse_proxy 127.0.0.1:"+str(port),"    }","    handle {",'        respond "Maintenance" 503',"    }"])
            else:
                out.extend(["    reverse_proxy 127.0.0.1:"+str(port)])
        out.append("}")
    for name in (public,panel):
        site(name,"maintenance" if maintenance else "proxy")
    for old,target,_ in state.get("redirects",[]):
        if target not in (public,panel):
            raise ValueError("invalid redirect")
        site(old,"blocked" if old in retired else "redirect",target)
    for name in challenge:
        site(name,"blocked")
    return "\n".join(out)+"\n"

def regular(path):
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("unsupported Caddy configuration path: "+str(path))
    st=path.stat()
    if st.st_uid!=0 or st.st_mode&0o022:
        raise RuntimeError("Caddy configuration must be root-owned and not group/world writable")
    return st

def service_check(o):
    regular(ROOT)
    if not o.active("caddy"):
        raise RuntimeError("Caddy listener is not the supported active caddy.service")
    pid=int(o.run("systemctl","show","caddy","-p","MainPID","--value",capture=True).stdout.strip())
    if pid<=1:
        raise RuntimeError("invalid Caddy MainPID")
    argv=(Path("/proc")/str(pid)/"cmdline").read_bytes().split(b"\0")
    argv=[x.decode() for x in argv if x]
    if "--resume" in argv or "--config" not in argv or argv.index("--config")+1>=len(argv) or argv[argv.index("--config")+1]!=str(ROOT):
        raise RuntimeError("custom Caddy startup; operator must configure proxy manually")
    rows=o.run("ss","-H","-ltnp",capture=True).stdout
    found=False
    for line in rows.splitlines():
        p=line.split()
        if len(p)>=5 and re.search(r":(?:80|443)$",p[3]):
            found=True
            if f"pid={pid}," not in line:
                raise RuntimeError("public listener does not belong to caddy.service")
    if not found:
        raise RuntimeError("Caddy no longer owns a public listener")
    if FRAGMENT.exists() or FRAGMENT.is_symlink():
        regular(FRAGMENT)
        o.assert_managed(FRAGMENT)
    root=ROOT.read_bytes().decode('utf-8')
    if root.count(IMPORT)>1 or (IMPORT not in root and ("masi-english.caddyfile" in root or FRAGMENT.exists())):
        raise RuntimeError("unrecognized Caddy import or fragment; refusing overwrite")
    if IMPORT in root and not FRAGMENT.is_file():
        raise RuntimeError("managed Caddy import missing its fragment")
    return root

def adapt(o):
    raw=o.run("caddy","adapt","--config",str(ROOT),"--adapter","caddyfile",capture=True).stdout
    return json.loads(raw)

def live(o):
    raw=o.run("curl","--noproxy","*","-fsS","--max-time","5","http://127.0.0.1:2019/config/",capture=True).stdout
    return json.loads(raw)

def verify_synced(o):
    disk=adapt(o)
    if disk!=live(o):
        raise RuntimeError("Caddy runtime differs from Caddyfile; refusing reload")
    if disk.get("admin",{}).get("disabled") or disk.get("admin",{}).get("listen","localhost:2019") not in ("localhost:2019","127.0.0.1:2019"):
        raise RuntimeError("unsupported Caddy admin endpoint")
    return disk

def conflicts(config,names):
    """Conservative host overlap check. Reject unknown HTTPS matchers/catchalls."""
    servers=config.get("apps",{}).get("http",{}).get("servers",{})
    for server in servers.values():
        addresses=server.get("listen",[])
        # Pure HTTP default site is not an HTTPS host collision. Explicit
        # HTTP host matchers still conflict with our automatic redirects.
        http_only=bool(addresses) and all(x.endswith(":80") for x in addresses)
        for route in server.get("routes",[]):
            matches=route.get("match",[])
            if not matches and not http_only:
                raise RuntimeError("existing Caddy HTTPS catch-all; manual review required")
            for matcher in matches:
                hosts=matcher.get("host")
                if not hosts and not http_only:
                    raise RuntimeError("unrecognized Caddy HTTPS matcher; manual review required")
                for pattern in hosts or []:
                    if any(d.matches_name(pattern,name) for name in names):
                        raise RuntimeError("conflicting Caddy host: "+pattern)

def preflight(o,names):
    service_check(o)
    conflicts(verify_synced(o),names)

def root_write(content,st):
    d.atomic_write(ROOT,content,stat.S_IMODE(st.st_mode))
    os.chown(ROOT,st.st_uid,st.st_gid)

def apply(o,content):
    original=service_check(o)
    before=verify_synced(o)
    st=regular(ROOT)
    previous=FRAGMENT.read_bytes() if FRAGMENT.exists() else None
    if content is not None:
        raw=content.encode() if isinstance(content,str) else content
        if not raw.startswith(d.MARKER.encode()):
            raise RuntimeError("unowned Caddy fragment")
    else:
        raw=None
    if previous==raw and (raw is not None or IMPORT not in original):
        return
    if ROOT.read_bytes().decode('utf-8')!=original:
        raise RuntimeError("Caddyfile changed concurrently")
    # Only the dedicated fragment and exact managed import are ever changed.
    # No other sites or global Caddy settings are rewritten.
    changed_root=False
    try:
        if raw is not None:
            d.atomic_write(FRAGMENT,raw,0o644)
            if IMPORT not in original:
                changed_root=True
                root_write(original+IMPORT,st)
        elif IMPORT in original:
            changed_root=True
            root_write(original.replace(IMPORT,"",1),st)
            FRAGMENT.unlink()
        o.run("caddy","validate","--config",str(ROOT),"--adapter","caddyfile",capture=True)
        o.ctl("reload","caddy")
        verify_synced(o)
    except BaseException:
        if previous is None:
            FRAGMENT.unlink(missing_ok=True)
        else:
            d.atomic_write(FRAGMENT,previous,0o644)
        if changed_root:
            expected=original+IMPORT if raw is not None else original.replace(IMPORT,"",1)
            if ROOT.read_bytes().decode('utf-8') not in (expected,original):
                raise RuntimeError("Caddyfile changed concurrently; manual recovery required")
            root_write(original,st)
        o.run("caddy","validate","--config",str(ROOT),"--adapter","caddyfile",capture=True)
        if live(o)!=before:
            o.ctl("reload","caddy")
        verify_synced(o)
        raise
