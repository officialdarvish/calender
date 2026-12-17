"""Consistent SQLite snapshots and versioned, authenticated backup manifests."""
import hashlib
import os
import sqlite3
from pathlib import Path


def snapshot(source, destination):
    source, destination = Path(source).resolve(strict=True), Path(destination).absolute()
    if not source.is_file() or source == destination.resolve():
        raise ValueError('distinct database source and destination required')
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        src = sqlite3.connect(source.as_uri()+'?mode=ro', uri=True, timeout=15)
        try:
            dst = sqlite3.connect(destination)
            try:
                src.backup(dst, pages=128, sleep=.05)
                if dst.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise RuntimeError('backup integrity check failed')
            finally:
                dst.close()
        finally:
            src.close()
        with destination.open('rb') as f:
            digest=hashlib.file_digest(f,'sha256').hexdigest()
            os.fsync(f.fileno())
        return {'path':str(destination),'bytes':destination.stat().st_size,'sha256':digest}
    except BaseException:
        destination.unlink(missing_ok=True)
        raise

# All unknown environment settings are external by default, not exported.
SAFE_ENV = frozenset({
    "MASI_PUBLIC_HOST", "MASI_PANEL_HOST", "MASI_DATA_DIR", "MASI_BOOKING_LEAD",
    "MASI_FROM_EMAIL", "MASI_SMTP_ENABLED", "MASI_NOTIFICATIONS_ENABLED",
    "MASI_ORDER_HOLDS_ENABLED", "MASI_PAYPAL_SANDBOX_ENABLED",
    "MASI_LEGACY_DIRECT_BOOKINGS_ENABLED", "MASI_TON_TESTNET_ENABLED",
    "MASI_GOOGLE_VERIFICATION_FILE",
})
DISABLED = {
    key: "0" for key in ("MASI_SMTP_ENABLED", "MASI_NOTIFICATIONS_ENABLED",
    "MASI_ORDER_HOLDS_ENABLED", "MASI_PAYPAL_SANDBOX_ENABLED",
    "MASI_LEGACY_DIRECT_BOOKINGS_ENABLED", "MASI_TON_TESTNET_ENABLED",
    "MASI_BACKUP_ENABLED", "MASI_DEV")
}
FORMAT = 2
CHUNK_BYTES = 16 * 1024 * 1024
MAX_BYTES = 10 * 1024**3

def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def safe_files(root):
    root=Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("unsafe backup root")
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or p.is_mount() or not (p.is_file() or p.is_dir()):
            raise ValueError("unsafe data tree")
        if p.is_file():
            yield p

def copy_snapshot(source, destination):
    """Call only after ALL writers are stopped; keep cross-database coherence."""
    import shutil
    source,destination=Path(source),Path(destination)
    paths=list(safe_files(source))
    databases={}
    for p in paths:
        rel=p.relative_to(source)
        if rel.parts[0] in ("acme","backup-control.sqlite3","smtp-panel.gcm","support-telegram.gcm") or p.name.endswith(("-wal","-shm","-journal")):
            continue
        target=destination/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        with p.open("rb") as f:
            is_db=f.read(16)==b"SQLite format 3\x00"
        if is_db or rel.as_posix() in ("auth.sqlite3","schedule.sqlite3"):
            snapshot(p,target)
            databases[rel.as_posix()]=database_schema(target)
        else:
            shutil.copyfile(p,target)
            target.chmod(0o600)
    if not {"auth.sqlite3","schedule.sqlite3"}<=databases.keys():
        raise ValueError("required project databases missing")
    return databases

def database_schema(path):
    import json
    with sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
            raise ValueError("backup database integrity check failed")
        version=db.execute("PRAGMA user_version").fetchone()[0]
        schema=db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    return {"user_version":version,"schema_sha256":hashlib.sha256(json.dumps(schema,ensure_ascii=False).encode()).hexdigest()}

def build_manifest(root, state, values, databases, captured_at):
    import json,tarfile,re
    root=Path(root)
    bundle=root/"bundle.tar.gz"
    if digest(bundle)!=state["sha256"]:
        raise ValueError("backup source bundle checksum mismatch")
    with tarfile.open(bundle,"r:gz") as tar:
        commit=tar.pax_headers.get("comment")
        if not isinstance(commit,str) or not re.fullmatch(r"[a-f0-9]{40,64}",commit):
            commit=None
    config={k:v for k,v in values.items() if k in SAFE_ENV}
    (root/"env.json").write_text(json.dumps(config,sort_keys=True),encoding="utf-8")
    secret=values.get("MASI_SECRET_KEY","")
    if len(secret)<50:
        raise ValueError("source signing key missing")
    result={"format":FORMAT,"captured_at":captured_at,"version":state["version"],
        "bundle_sha256":state["sha256"],"source_commit":commit,
        "external_keys":sorted(set(values)-SAFE_ENV),
        "signing_key_sha256":hashlib.sha256(secret.encode()).hexdigest(),
        "databases":databases,
        "files":{p.relative_to(root).as_posix():{"bytes":p.stat().st_size,"sha256":digest(p)} for p in safe_files(root)}}
    if sum(f["bytes"] for f in result["files"].values())>MAX_BYTES:
        raise ValueError("backup exceeds restore size limit")
    (root/"manifest.json").write_text(json.dumps(result,sort_keys=True),encoding="utf-8")
    return result

def verify_manifest(root):
    import json
    root=Path(root)
    manifest=json.loads((root/"manifest.json").read_text())
    if manifest.get("format")!=FORMAT:
        raise ValueError("unsupported backup format")
    actual={p.relative_to(root).as_posix():{"bytes":p.stat().st_size,"sha256":digest(p)}
            for p in safe_files(root) if p!=root/"manifest.json"}
    if actual!=manifest["files"]:
        raise ValueError("backup manifest mismatch")
    if not {"auth.sqlite3","schedule.sqlite3"}<=manifest["databases"].keys():
        raise ValueError("required databases missing from manifest")
    for name,schema in manifest["databases"].items():
        if "data/"+name not in actual or database_schema(root/"data"/name)!=schema:
            raise ValueError("database schema mismatch")
    state=json.loads((root/"state.json").read_text())
    if manifest["version"]!=state["version"] or manifest["bundle_sha256"]!=state["sha256"] or digest(root/"bundle.tar.gz")!=state["sha256"]:
        raise ValueError("source bundle metadata mismatch")
    config=json.loads((root/"env.json").read_text())
    if not isinstance(config,dict) or not set(config)<=SAFE_ENV or any(not isinstance(v,str) for v in config.values()):
        raise ValueError("invalid backed-up environment")
    return manifest

def restored_values(root, external):
    import json,hmac
    manifest=verify_manifest(root)
    if not set(manifest["external_keys"])<=set(external):
        raise ValueError("missing external settings; recover original protected environment separately")
    secret=external.get("MASI_SECRET_KEY","")
    if not hmac.compare_digest(hashlib.sha256(secret.encode()).hexdigest(),manifest["signing_key_sha256"]):
        raise ValueError("external signing key differs from source")
    config=json.loads((Path(root)/"env.json").read_text())
    config.update({k:external[k] for k in manifest["external_keys"]})
    config.update(DISABLED)
    return config

def split_archive(archive,directory,chunk_bytes=CHUNK_BYTES):
    """Only call with authenticated encrypted archive; 16 MiB fits Bot API getFile."""
    import json
    archive,directory=Path(archive),Path(directory)
    if not 1<=chunk_bytes<=CHUNK_BYTES or any(directory.iterdir()):
        raise ValueError("empty chunk directory and bounded chunk size required")
    parts=[]
    with archive.open("rb") as src:
        while block:=src.read(chunk_bytes):
            if len(parts)>=1024:
                raise ValueError("too many chunks")
            name="part-%04d.bin"%len(parts)
            target=directory/name
            with target.open("xb") as out:
                out.write(block)
            target.chmod(0o600)
            parts.append({"name":name,"bytes":len(block),"sha256":hashlib.sha256(block).hexdigest()})
    if not parts:
        raise ValueError("empty archive")
    manifest={"format":1,"bytes":archive.stat().st_size,"sha256":digest(archive),"parts":parts}
    (directory/"parts.json").write_text(json.dumps(manifest,sort_keys=True),encoding="utf-8")
    return manifest

def join_archive(directory,destination):
    """Reject missing, reordered, extra or damaged parts before restore."""
    import json,re
    directory,destination=Path(directory),Path(destination)
    if (directory/"parts.json").is_symlink() or not (directory/"parts.json").is_file() or (directory/"parts.json").stat().st_size>1024*1024:
        raise ValueError("unsafe chunk manifest")
    manifest=json.loads((directory/"parts.json").read_text())
    parts=manifest.get("parts",[])
    if manifest.get("format")!=1 or not 1<=len(parts)<=1024 or not 0<manifest["bytes"]<=MAX_BYTES+64*1024**2:
        raise ValueError("invalid chunk manifest")
    names=[p["name"] for p in parts]
    if names!=["part-%04d.bin"%i for i in range(len(parts))] or set(p.name for p in directory.iterdir())!=set(names)|{"parts.json"}:
        raise ValueError("missing, extra or reordered chunks")
    try:
        with destination.open("xb") as out:
            for part in parts:
                p=directory/part["name"]
                if p.is_symlink() or not p.is_file() or not 0<part["bytes"]<=CHUNK_BYTES or p.stat().st_size!=part["bytes"] or digest(p)!=part["sha256"]:
                    raise ValueError("chunk integrity check failed")
                with p.open("rb") as src:
                    while block:=src.read(1024*1024):
                        out.write(block)
        if destination.stat().st_size!=manifest["bytes"] or digest(destination)!=manifest["sha256"]:
            raise ValueError("assembled archive integrity check failed")
    except FileExistsError:
        raise
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    destination.chmod(0o600)
    return manifest
