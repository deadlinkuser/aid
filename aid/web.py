import http.client
import json
import os
import re
import secrets
import shutil
import socket
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from aid import __version__
from aid.auth import AuthManager

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("AID_DATA_DIR", "/data"))
if not DATA_DIR.exists():
    DATA_DIR = Path.home() / "containers" / "aid" / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

APPS_FILE = DATA_DIR / "apps.json"
I18N_DIR = BASE_DIR / "i18n"

BUILTIN_APPS: List[Dict[str, Any]] = [
    {
        "id": "jellyfin",
        "name": "Jellyfin",
        "container_name": "jellyfin",
        "port": 8096,
        "url": "",
        "icon": "/static/icons/jellyfin.svg",
        "description": "Watch your movies, TV shows, music, and digitized family photos on any screen.",
        "description_de": "Filme, Serien, Musik und digitalisierte Familienfotos auf jedem Bildschirm ansehen.",
        "managed": True,
        "builtin": True,
    },
    {
        "id": "abr",
        "name": "ABR — Batch Renamer",
        "container_name": "abr",
        "port": 8490,
        "url": "",
        "icon": "/static/icons/abr.svg",
        "description": "Clean up and organize photo and media filenames automatically in batches.",
        "description_de": "Foto- und Mediendateinamen automatisch in Stapeln bereinigen und ordnen.",
        "managed": True,
        "builtin": True,
    },
    {
        "id": "ave",
        "name": "AVE — Video Engine",
        "container_name": "ave",
        "port": 8488,
        "url": "",
        "icon": "/static/icons/ave.svg",
        "description": "Convert large or older videos so they play smoothly on every TV and save disk space.",
        "description_de": "Große oder ältere Videos umwandeln, damit sie flüssig laufen und Platz sparen.",
        "managed": True,
        "builtin": True,
    },
    {
        "id": "avf",
        "name": "AVF — Video Finder",
        "container_name": "avf",
        "port": 8489,
        "url": "",
        "icon": "/static/icons/avf.svg",
        "description": "Scan media folders to spot duplicate videos or broken files before they waste space.",
        "description_de": "Medienordner nach doppelten oder beschädigten Videodateien durchsuchen.",
        "managed": True,
        "builtin": True,
    },
]

app = FastAPI(title="AID — All Inclusive Dashboard", version=__version__)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
auth_mgr = AuthManager(DATA_DIR, "aid", os.environ.get("AID_WEB_USER", ""), os.environ.get("AID_WEB_PASSWORD", ""))
app.add_middleware(SessionMiddleware, secret_key=secrets.token_hex(32), max_age=86400 * 7, same_site="strict")

def _load_translations(lang: str) -> Dict[str, str]:
    code = str(lang).lower()[:2]
    clean_lang = code if code in {"en", "de", "fr", "es"} else "en"
    en_data = json.loads((I18N_DIR / "en.json").read_text(encoding="utf-8"))
    if clean_lang == "en":
        return en_data
    de_file = I18N_DIR / f"{clean_lang}.json"
    if de_file.exists():
        merged = dict(en_data)
        merged.update(json.loads(de_file.read_text(encoding="utf-8")))
        return merged
    return en_data

def _load_custom_apps() -> List[Dict[str, Any]]:
    if not APPS_FILE.exists():
        return []
    try:
        data = json.loads(APPS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def _save_custom_apps(apps: List[Dict[str, Any]]) -> None:
    tmp = APPS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(apps, indent=2), encoding="utf-8")
    tmp.replace(APPS_FILE)

def _find_container_socket() -> Optional[str]:
    candidates = [
        os.environ.get("CONTAINER_SOCK", ""),
        "/run/podman/podman.sock",
        "/var/run/docker.sock",
        f"/run/user/{os.getuid()}/podman/podman.sock",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None

class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, sock_path: str, timeout: float = 3.0):
        super().__init__("localhost", timeout=timeout)
        self.sock_path = sock_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.sock_path)

def _socket_request(method: str, path: str) -> Optional[Any]:
    sock_path = _find_container_socket()
    if not sock_path:
        return None
    try:
        conn = _UnixHTTPConnection(sock_path, timeout=3.0)
        conn.request(method, path)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        conn.close()
        if resp.status >= 400:
            return {"_error": resp.status, "detail": raw}
        return json.loads(raw) if raw.strip() else {"ok": True}
    except Exception:
        return None

def _format_uptime(started_at: str) -> str:
    if not started_at or started_at.startswith("0001-01-01"):
        return "—"
    try:
        cleaned = re.sub(r"\.\d+Z$", "Z", started_at.strip()).replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        secs = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
        days, rem = divmod(secs, 86400)
        hours, rem = divmod(rem, 3600)
        mins, _ = divmod(rem, 60)
        if days > 0:
            return f"{days}d {hours}h {mins}m"
        if hours > 0:
            return f"{hours}h {mins}m"
        return f"{mins}m"
    except Exception:
        return "—"

def _port_open(port: int) -> bool:
    if not port:
        return False
    for host in ("127.0.0.1", "host.containers.internal"):
        try:
            with socket.create_connection((host, int(port)), timeout=0.35):
                return True
        except Exception:
            continue
    return False

def _get_containers_map() -> Dict[str, Dict[str, Any]]:
    items = _socket_request("GET", "/v4.0.0/libpod/containers/json?all=true")
    if not isinstance(items, list):
        items = _socket_request("GET", "/containers/json?all=true")
    result: Dict[str, Dict[str, Any]] = {}
    if not isinstance(items, list):
        return result
    for c in items:
        names = c.get("Names") or []
        if isinstance(names, str):
            names = [names]
        state = str(c.get("State", "")).lower()
        status_text = str(c.get("Status", ""))
        uptime = _format_uptime(str(c.get("StartedAt", ""))) if state == "running" else "—"
        if uptime == "—" and status_text.lower().startswith("up "):
            uptime = status_text[3:].strip()
        for raw_name in names:
            clean = raw_name.lstrip("/").lower()
            result[clean] = {"name": raw_name.lstrip("/"), "state": "running" if state == "running" else "stopped", "uptime": uptime}
    return result

def _is_authenticated(request: Request) -> bool:
    return True if not auth_mgr.is_enabled() else bool(request.session.get("aid_user"))

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    if not auth_mgr.is_enabled() or _is_authenticated(request):
        return RedirectResponse("/", status_code=302)
    err_html = "<p style='color:#fca5a5'>Incorrect username or password.</p>" if error else ""
    return HTMLResponse(f"<!doctype html><html><body style='font-family:sans-serif;background:#0f172a;color:#fff;display:flex;justify-content:center;align-items:center;height:100vh'><form method='post' action='/login' style='background:#1e293b;padding:2rem;border-radius:12px;width:320px'><h2>AID Sign In</h2>{err_html}<label>Username</label><input name='username' required style='width:100%;padding:.5rem;margin:.4rem 0 1rem'><label>Password</label><input type='password' name='password' required style='width:100%;padding:.5rem;margin:.4rem 0 1rem'><button type='submit' style='width:100%;padding:.6rem;background:#2563eb;color:#fff;border:none;border-radius:6px'>Sign In</button></form></body></html>")

@app.post("/login")
async def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    if auth_mgr.verify(username, password):
        request.session["aid_user"] = username
        return RedirectResponse("/", status_code=302)
    return RedirectResponse("/login?error=1", status_code=302)

@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)

@app.get("/", response_class=HTMLResponse)
async def index(request: Request, lang: str = "en"):
    if not _is_authenticated(request):
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse(request=request, name="index.html", context={"t": _load_translations(lang), "lang": str(lang).lower()[:2] if str(lang).lower()[:2] in {"en", "de", "fr", "es"} else "en", "auth_user": auth_mgr.current_username(), "version": __version__, "auth_enabled": auth_mgr.is_enabled()})

@app.post("/api/auth/update")
async def api_auth_update(request: Request, current_pw: str = Form(""), new_user: str = Form("aid"), new_pw: str = Form("")):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ok, msg = auth_mgr.update_credentials(current_pw, new_user, new_pw)
    if ok and auth_mgr.is_enabled():
        request.session["aid_user"] = new_user.strip() or "aid"
    return RedirectResponse(url="/", status_code=303)

import tarfile
from datetime import datetime
JF_CFG_DIR = Path("/host-containers/jellyfin/config")
JF_BAK_DIR = Path("/host-backups/jellyfin")

@app.get("/api/jellyfin/backups")
async def api_jf_backups(request: Request):
    if not _is_authenticated(request): raise HTTPException(status_code=401)
    items = sorted(JF_BAK_DIR.glob("*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True) if JF_BAK_DIR.is_dir() else []
    return {"backups": [{"name": p.name, "size_mb": round(p.stat().st_size / 1048576, 1)} for p in items]}

@app.post("/api/jellyfin/backup")
async def api_jf_backup(request: Request):
    if not _is_authenticated(request): raise HTTPException(status_code=401)
    if not JF_CFG_DIR.is_dir(): return JSONResponse({"ok": False, "message": "Jellyfin config not found."}, status_code=404)
    JF_BAK_DIR.mkdir(parents=True, exist_ok=True)
    was_run = _container_state("jellyfin") == "running"
    if was_run: _podman_api("POST", "/containers/jellyfin/stop?t=15", timeout=20.0)
    try:
        out = JF_BAK_DIR / f"jellyfin_{datetime.now().strftime('%Y-%m-%d_%H%M')}.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            tar.add(JF_CFG_DIR, arcname="config", filter=lambda ti: None if any(x in {"cache", "transcodes"} for x in Path(ti.name).parts) else ti)
        return {"ok": True, "message": f"Backup saved: {out.name} ({round(out.stat().st_size / 1048576, 1)} MB)"}
    finally:
        if was_run: _podman_api("POST", "/containers/jellyfin/start", timeout=15.0)

@app.post("/api/jellyfin/restore")
async def api_jf_restore(request: Request, payload: Dict[str, Any]):
    if not _is_authenticated(request): raise HTTPException(status_code=401)
    fname = Path(str(payload.get("filename", ""))).name
    arc = (JF_BAK_DIR / fname).resolve()
    if not fname.endswith(".tar.gz") or not arc.is_relative_to(JF_BAK_DIR.resolve()) or not arc.is_file():
        return JSONResponse({"ok": False, "message": "Backup not found."}, status_code=404)
    was_run = _container_state("jellyfin") == "running"
    if was_run: _podman_api("POST", "/containers/jellyfin/stop?t=15", timeout=20.0)
    try:
        ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        if JF_CFG_DIR.exists(): JF_CFG_DIR.rename(JF_CFG_DIR.parent / f"config.pre-restore.{ts}")
        with tarfile.open(arc, "r:gz") as tar: tar.extractall(JF_CFG_DIR.parent, filter="data")
        return {"ok": True, "message": f"Restored {fname} (old config saved as config.pre-restore.{ts})."}
    finally:
        if was_run: _podman_api("POST", "/containers/jellyfin/start", timeout=15.0)

@app.post("/api/jellyfin/update-image")
async def api_jf_update_image(request: Request):
    if not _is_authenticated(request): raise HTTPException(status_code=401)
    code, raw = _podman_api("POST", "/images/pull?reference=docker.io%2Fjellyfin%2Fjellyfin%3Alatest", timeout=120.0)
    if code >= 400: return JSONResponse({"ok": False, "message": f"Pull failed: {raw[:120]}"}, status_code=500)
    _podman_api("POST", "/containers/jellyfin/restart?t=15", timeout=25.0)
    return {"ok": True, "message": "Updated Jellyfin image and restarted!"}

@app.get("/api/jellyfin/logs")
async def api_jf_logs(request: Request):
    if not _is_authenticated(request): raise HTTPException(status_code=401)
    code, raw = _podman_api("GET", "/containers/jellyfin/logs?stdout=true&stderr=true&tail=80", timeout=8.0)
    clean = "".join(ch for ch in raw if ord(ch) in (9, 10, 13) or 32 <= ord(ch) <= 126)
    return {"ok": code < 400, "logs": clean[-5000:] if clean else "No logs."}

@app.get("/api/apps")
async def api_apps(request: Request, lang: str = "en"):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    containers = _get_containers_map()
    all_apps = [dict(a) for a in BUILTIN_APPS] + _load_custom_apps()
    enriched = []
    for item in all_apps:
        cname = str(item.get("container_name", "")).lower()
        port = int(item.get("port") or 0)
        cinfo = containers.get(cname)
        state = cinfo["state"] if cinfo else ("running" if port and _port_open(port) else "stopped")
        live_detail = ""
        if item.get("id") == "ave" and state == "running":
            try:
                import urllib.request as _ur
                with _ur.urlopen("http://127.0.0.1:8488/api/status", timeout=0.4) as _resp:
                    _st = json.loads(_resp.read().decode("utf-8"))
                    _sval = str(_st.get("state", "idle")).upper()
                    _pct = _st.get("progress_percent", 0)
                    live_detail = f"{_sval} ({_pct}%)" if _sval == "RUNNING" else _sval
            except Exception:
                pass
        uptime = cinfo["uptime"] if cinfo else ("Active" if state == "running" else "—")
        desc = item.get("description_de") if lang.startswith("de") and item.get("description_de") else item.get("description", "")
        enriched.append({**item, "description": desc, "state": state, "live_detail": live_detail, "uptime": uptime, "can_control": bool(cname), "installed": bool(cinfo is not None or (port and _port_open(port)))})
    return {"apps": enriched}

@app.post("/api/apps")
async def api_add_app(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    body = await request.json()
    name = str(body.get("name", "")).strip()
    raw_url = str(body.get("url", "")).strip()
    cname = re.sub(r"[^a-zA-Z0-9_.-]", "", str(body.get("container_name", "")).strip())
    desc = str(body.get("description", "")).strip() or "Custom outside application"
    icon = str(body.get("icon", "")).strip() or "/static/icons/custom.svg"
    if not name or not raw_url:
        raise HTTPException(status_code=400, detail="App name and web address/port are required.")
    port = int(re.sub(r"\D", "", raw_url) or 0) if raw_url.startswith(":") else 0
    if not port:
        m = re.search(r":(\d{2,5})", raw_url)
        if m:
            port = int(m.group(1))
    custom = _load_custom_apps()
    new_entry = {"id": f"custom-{secrets.token_hex(4)}", "name": name, "container_name": cname, "port": port, "url": raw_url, "icon": icon, "description": desc, "managed": bool(cname), "builtin": False}
    custom.append(new_entry)
    _save_custom_apps(custom)
    return {"ok": True, "app": new_entry}

@app.delete("/api/apps/{app_id}")
async def api_delete_app(request: Request, app_id: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    _save_custom_apps([a for a in _load_custom_apps() if a.get("id") != app_id])
    return {"ok": True}

@app.post("/api/wake/{target}")
async def api_wake_app(target: str):
    if not re.match(r"^[a-zA-Z0-9_.-]+$", target):
        raise HTTPException(status_code=400, detail="Invalid target")
    containers = _get_containers_map()
    cinfo = containers.get(target.lower())
    if cinfo is None:
        return JSONResponse({"installed": False, "running": False}, status_code=404)
    if cinfo["state"] != "running":
        (DATA_DIR / ".control_requested").write_text(f"start:{target}\n", encoding="utf-8")
    return JSONResponse({"installed": True, "running": cinfo["state"] == "running"}, headers={"Access-Control-Allow-Origin": "*"})

@app.post("/api/container/{container_name}/{action}")
async def api_container_action(request: Request, container_name: str, action: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if action not in ("start", "stop", "restart") or not re.match(r"^[a-zA-Z0-9_.-]+$", container_name):
        raise HTTPException(status_code=400, detail="Invalid request")
    ctrl_file = DATA_DIR / ".control_requested"
    ctrl_file.write_text(f"{action}:{container_name}\n", encoding="utf-8")
    return {"ok": True, "message": f"{action.capitalize()} requested for {container_name}"}

@app.post("/api/throttle/{mode}")
async def api_throttle(request: Request, mode: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if mode not in ("normal", "quiet"):
        raise HTTPException(status_code=400, detail="Invalid mode")
    (DATA_DIR / ".throttle_requested").write_text(mode, encoding="utf-8")
    try:
        import urllib.request as _ur
        _req = _ur.Request(
            "http://127.0.0.1:8488/api/quiet",
            data=json.dumps({"enabled": mode == "quiet"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        _ur.urlopen(_req, timeout=0.5).close()
    except Exception:
        pass
    return {"ok": True, "mode": mode}

@app.post("/api/upgrade/{target}")
async def api_trigger_upgrade(request: Request, target: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not re.match(r"^[a-zA-Z0-9_.-]+$", target):
        raise HTTPException(status_code=400, detail="Unknown target")
    if target not in {"aid", "abr", "ave", "avf", "jellyfin"}:
        (DATA_DIR / ".control_requested").write_text(f"update:{target}\n", encoding="utf-8")
        return {"ok": True, "message": f"Pulling latest image and restarting {target}..."}
    if target == "aid":
        (DATA_DIR / ".upgrade_requested").write_text(str(time.time()), encoding="utf-8")
        return {"ok": True, "message": "AID hub upgrade requested. Refresh in ~15 seconds."}
    target_dir = Path(f"/host-containers/{target}/data")
    if target_dir.exists():
        (target_dir / ".upgrade_requested").write_text(str(time.time()), encoding="utf-8")
        return {"ok": True, "message": f"{target.upper()} upgrade triggered!"}
    (DATA_DIR / ".control_requested").write_text(f"upgrade:{target}\n", encoding="utf-8")
    return {"ok": True, "message": f"Upgrading {target.upper()} in the background now. Backups are saved automatically."}

@app.get("/api/ops")
async def api_ops(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    load1, load5, _ = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    cpu_count = os.cpu_count() or 1
    mem_total_kb, mem_avail_kb = 0, 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_total_kb = int(line.split()[1])
            elif line.startswith("MemAvailable:"):
                mem_avail_kb = int(line.split()[1])
    except Exception:
        pass
    mem_used_gb = round((mem_total_kb - mem_avail_kb) / 1048576, 1) if mem_total_kb else 0.0
    mem_total_gb = round(mem_total_kb / 1048576, 1) if mem_total_kb else 0.0
    mem_pct = round(((mem_total_kb - mem_avail_kb) / mem_total_kb) * 100, 1) if mem_total_kb else 0.0
    mounts, seen_devs = [], set()
    for path in ["/", "/mnt/ark/media", "/mnt/data/media", "/scratch", "/data"]:
        if os.path.exists(path):
            try:
                st = os.stat(path)
                if st.st_dev in seen_devs and path != "/":
                    continue
                seen_devs.add(st.st_dev)
                u = shutil.disk_usage(path)
                mounts.append({"path": path, "used_gb": round(u.used / (1024**3), 1), "total_gb": round(u.total / (1024**3), 1), "pct": round((u.used / u.total) * 100, 1) if u.total else 0})
            except Exception:
                pass
    return {"cpu": {"load1": round(load1, 2), "load5": round(load5, 2), "cores": cpu_count}, "memory": {"used_gb": mem_used_gb, "total_gb": mem_total_gb, "pct": mem_pct}, "mounts": mounts, "containers": list(_get_containers_map().values())}

_UPD_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}

@app.get("/api/updates-summary")
async def api_updates_summary(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    now = time.time()
    if now - _UPD_CACHE["ts"] < 3600 and _UPD_CACHE["data"]:
        return {"updates": _UPD_CACHE["data"]}
    from concurrent.futures import ThreadPoolExecutor
    repo_map = {"aid": "aid", "abr": "abr", "ave": "ave", "avf": "avf", "jellyfin": "easy-jellyfin-setup"}
    def _chk(item):
        k, rname = item
        try:
            u = f"https://github.com{rname}/releases/latest"
            req = urllib.request.Request(u, headers={"User-Agent": "AID-Dashboard"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                tag = str(json.loads(resp.read().decode("utf-8")).get("tag_name", "")).lstrip("v")
                if not tag:
                    return k, {"available": False, "tag": ""}
                avail = (tag != __version__) if k == "aid" else True
                return k, {"available": avail, "tag": tag}
        except Exception:
            return k, {"available": False, "tag": ""}
    with ThreadPoolExecutor(max_workers=5) as ex:
        res = dict(ex.map(_chk, repo_map.items()))
    _UPD_CACHE["ts"] = now
    _UPD_CACHE["data"] = res
    return {"updates": res}

@app.get("/api/version/{target}")
async def api_target_version(request: Request, target: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    repo_map = {"aid": "aid", "abr": "abr", "ave": "ave", "avf": "avf", "jellyfin": "easy-jellyfin-setup"}
    if target not in repo_map:
        return {"target": target, "local": "container", "remote": "latest image", "update_available": True, "can_one_click": True}
    local_v = __version__ if target == "aid" else ""
    remote_v, avail = local_v, (target != "aid")
    try:
        u = "https://github.com" + f"/repos/deadlinkuser/{repo_map[target]}/releases/latest"
        req = urllib.request.Request(u, headers={"User-Agent": "AID-Dashboard"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            tag = str(json.loads(resp.read().decode("utf-8")).get("tag_name", "")).lstrip("v")
            if tag:
                remote_v = tag
                avail = (tag != __version__) if target == "aid" else True
    except Exception:
        pass
    has_trigger = (target == "aid") or Path(f"/host-containers/{target}/data").exists()
    return {"target": target, "local": local_v, "remote": remote_v, "update_available": avail, "can_one_click": has_trigger}

@app.get("/api/version")
async def api_version(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    remote_version, update_available = __version__, False
    try:
        api_url = "https://github.com" + "/repos/deadlinkuser/aid/releases/latest"
        req = urllib.request.Request(api_url, headers={"User-Agent": "AID-Dashboard"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            tag = str(json.loads(resp.read().decode("utf-8")).get("tag_name", "")).lstrip("v")
            if tag:
                remote_version, update_available = tag, (tag != __version__)
    except Exception:
        pass
    return {"local": __version__, "remote": remote_version, "update_available": update_available}
