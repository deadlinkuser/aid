import http.client, json, os, re, secrets, shutil, socket, tarfile, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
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
APPS_FILE, CONFIG_FILE, I18N_DIR = DATA_DIR / "apps.json", DATA_DIR / "config.json", BASE_DIR / "i18n"
SUPPORTED_LANGS, MAX_BACKUPS = {"en", "de", "es", "fr", "it"}, int(os.environ.get("AID_MAX_BACKUPS", "3"))
JF_CFG_DIR, JF_BAK_DIR, QUADLET_DIR = Path("/host-containers/jellyfin/config"), Path("/host-backups/jellyfin"), Path("/host-quadlets")

BUILTIN_APPS: List[Dict[str, Any]] = [
    {"id": "jellyfin", "name": "Jellyfin", "container_name": "jellyfin", "port": 8096, "url": "", "icon": "/static/icons/jellyfin.svg", "description": "Watch your movies, TV shows, music, and digitized family photos on any screen.", "description_de": "Filme, Serien, Musik und digitalisierte Familienfotos auf jedem Bildschirm ansehen.", "managed": True, "builtin": True},
    {"id": "abr", "name": "ABR — Batch Renamer", "container_name": "abr", "port": 8490, "url": "", "icon": "/static/icons/abr.svg", "description": "Clean up and organize photo and media filenames automatically in batches.", "description_de": "Foto- und Mediendateinamen automatisch in Stapeln bereinigen und ordnen.", "managed": True, "builtin": True},
    {"id": "ave", "name": "AVE — Video Engine", "container_name": "ave", "port": 8488, "url": "", "icon": "/static/icons/ave.svg", "description": "Convert large or older videos so they play smoothly on every TV and save disk space.", "description_de": "Große oder ältere Videos umwandeln, damit sie flüssig laufen und Platz sparen.", "managed": True, "builtin": True},
    {"id": "avf", "name": "AVF — Video Finder", "container_name": "avf", "port": 8489, "url": "", "icon": "/static/icons/avf.svg", "description": "Scan media folders to spot duplicate videos or broken files before they waste space.", "description_de": "Medienordner nach doppelten oder beschädigten Videodateien durchsuchen.", "managed": True, "builtin": True},
]

app = FastAPI(title="AID — All Inclusive Dashboard", version=__version__)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
auth_mgr = AuthManager(DATA_DIR, "aid", os.environ.get("AID_WEB_USER", ""), os.environ.get("AID_WEB_PASSWORD", ""))
app.add_middleware(SessionMiddleware, secret_key=secrets.token_hex(32), max_age=86400 * 7, same_site="strict")

def _load_config() -> Dict[str, Any]:
    try:
        d = json.loads(CONFIG_FILE.read_text(encoding="utf-8")) if CONFIG_FILE.exists() else {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def _save_config(cfg: Dict[str, Any]) -> None:
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(CONFIG_FILE)

def _load_translations(lang: str) -> Dict[str, str]:
    c = str(lang).lower()[:2]
    clean = c if c in SUPPORTED_LANGS else "en"
    en = json.loads((I18N_DIR / "en.json").read_text(encoding="utf-8"))
    if clean != "en" and (I18N_DIR / f"{clean}.json").exists():
        en.update(json.loads((I18N_DIR / f"{clean}.json").read_text(encoding="utf-8")))
    return en

def _find_container_socket() -> Optional[str]:
    for p in (os.environ.get("CONTAINER_SOCK", ""), "/run/podman/podman.sock", "/var/run/docker.sock", f"/run/user/{os.getuid()}/podman/podman.sock"):
        if p and os.path.exists(p):
            return p
    return None

class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, sock_path: str, timeout: float = 5.0):
        super().__init__("localhost", timeout=timeout)
        self.sock_path = sock_path
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.sock_path)

def _podman_api(method: str, path: str, timeout: float = 8.0) -> Tuple[int, str]:
    sp = _find_container_socket()
    if not sp:
        return 503, "Container socket not found."
    try:
        conn = _UnixHTTPConnection(sp, timeout=timeout)
        conn.request(method, path)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        if "/logs" in path:
            lines, idx, n = [], 0, len(raw)
            while idx + 8 <= n and raw[idx] in (1, 2) and raw[idx + 1:idx + 4] == b"\x00\x00\x00":
                flen = int.from_bytes(raw[idx + 4:idx + 8], "big")
                idx += 8
                lines.append(raw[idx:idx + flen].decode("utf-8", errors="replace"))
                idx += flen
            return resp.status, ("".join(lines) if lines else raw.decode("utf-8", errors="replace"))
        return resp.status, raw.decode("utf-8", errors="replace")
    except Exception as exc:
        return 502, str(exc)

def _socket_request(method: str, path: str, timeout: float = 5.0) -> Optional[Any]:
    st, raw = _podman_api(method, path, timeout=timeout)
    if st >= 400:
        return {"_error": st, "detail": raw}
    if not raw.strip():
        return {"ok": True}
    try:
        return json.loads(raw)
    except Exception:
        return {"ok": True, "raw": raw}

def _prune_backups(bak_dir: Path, keep: int = MAX_BACKUPS) -> None:
    if keep < 1 or not bak_dir.is_dir():
        return
    for old in sorted(bak_dir.glob("*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True)[keep:]:
        try:
            old.unlink()
        except Exception:
            pass

def _format_uptime(started_at: str) -> str:
    if not started_at or started_at.startswith("0001-01-01"):
        return "—"
    try:
        dt = datetime.fromisoformat(re.sub(r"\.\d+Z$", "Z", started_at.strip()).replace("Z", "+00:00"))
        secs = max(0, int((datetime.now(timezone.utc) - dt).total_seconds()))
        days, rem = divmod(secs, 86400)
        hours, rem = divmod(rem, 3600)
        mins, _ = divmod(rem, 60)
        return f"{days}d {hours}h {mins}m" if days > 0 else (f"{hours}h {mins}m" if hours > 0 else f"{mins}m")
    except Exception:
        return "—"

def _port_open(port: int) -> bool:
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
    res: Dict[str, Dict[str, Any]] = {}
    if not isinstance(items, list):
        return res
    for c in items:
        names = c.get("Names") or []
        names = [names] if isinstance(names, str) else names
        st = str(c.get("State", "")).lower()
        up = _format_uptime(str(c.get("StartedAt", ""))) if st == "running" else "—"
        for rn in names:
            res[rn.lstrip("/").lower()] = {"name": rn.lstrip("/"), "state": "running" if st == "running" else "stopped", "uptime": up}
    return res

def _is_authenticated(request: Request) -> bool:
    return True if not auth_mgr.is_enabled() else bool(request.session.get("aid_user"))

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, error: str = ""):
    if not auth_mgr.is_enabled() or _is_authenticated(request):
        return RedirectResponse("/", status_code=302)
    err = "<p style='color:#fca5a5'>Incorrect username or password.</p>" if error else ""
    return HTMLResponse(f"<!doctype html><html><body style='font-family:sans-serif;background:#0f172a;color:#fff;display:flex;justify-content:center;align-items:center;height:100vh'><form method='post' action='/login' style='background:#1e293b;padding:2rem;border-radius:12px;width:320px'><h2>AID Sign In</h2>{err}<label>Username</label><input name='username' required style='width:100%;padding:.5rem;margin:.4rem 0 1rem'><label>Password</label><input type='password' name='password' required style='width:100%;padding:.5rem;margin:.4rem 0 1rem'><button type='submit' style='width:100%;padding:.6rem;background:#2563eb;color:#fff;border:none;border-radius:6px'>Sign In</button></form></body></html>")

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
    clean_lang = str(lang).lower()[:2] if str(lang).lower()[:2] in SUPPORTED_LANGS else "en"
    return templates.TemplateResponse(request=request, name="index.html", context={"t": _load_translations(clean_lang), "lang": clean_lang, "auth_user": auth_mgr.current_username(), "version": __version__, "auth_enabled": auth_mgr.is_enabled()})

@app.post("/api/auth/update")
async def api_auth_update(request: Request, current_pw: str = Form(""), new_user: str = Form("aid"), new_pw: str = Form("")):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    ok, _ = auth_mgr.update_credentials(current_pw, new_user, new_pw)
    if ok and auth_mgr.is_enabled():
        request.session["aid_user"] = new_user.strip() or "aid"
    return RedirectResponse(url="/", status_code=303)

@app.get("/api/jellyfin/backups")
async def api_jf_backups(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401)
    items = sorted(JF_BAK_DIR.glob("*.tar.gz"), key=lambda p: p.stat().st_mtime, reverse=True) if JF_BAK_DIR.is_dir() else []
    return {"backups": [{"name": p.name, "size_mb": round(p.stat().st_size / 1048576, 1)} for p in items]}

@app.post("/api/jellyfin/backup")
async def api_jf_backup(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401)
    if not JF_CFG_DIR.is_dir():
        return JSONResponse({"ok": False, "message": "Jellyfin config folder not found."}, status_code=404)
    JF_BAK_DIR.mkdir(parents=True, exist_ok=True)
    was_run = _get_containers_map().get("jellyfin", {}).get("state") == "running"
    if was_run:
        _podman_api("POST", "/containers/jellyfin/stop?t=15", timeout=20.0)
    try:
        out = JF_BAK_DIR / f"jellyfin_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            tar.add(str(JF_CFG_DIR), arcname="config")
        _prune_backups(JF_BAK_DIR, MAX_BACKUPS)
        return {"ok": True, "message": f"Backup saved: {out.name} (keeping newest {MAX_BACKUPS})."}
    except Exception as exc:
        return JSONResponse({"ok": False, "message": f"Backup error: {exc}"}, status_code=500)
    finally:
        if was_run:
            _podman_api("POST", "/containers/jellyfin/start", timeout=15.0)

@app.post("/api/jellyfin/restore")
async def api_jf_restore(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401)
    fname = Path(str((await request.json()).get("filename", ""))).name
    src = JF_BAK_DIR / fname
    if not fname.endswith(".tar.gz") or not src.is_file():
        return JSONResponse({"ok": False, "message": "Backup archive not found."}, status_code=404)
    was_run = _get_containers_map().get("jellyfin", {}).get("state") == "running"
    if was_run:
        _podman_api("POST", "/containers/jellyfin/stop?t=15", timeout=20.0)
    try:
        if JF_CFG_DIR.is_dir():
            safety = JF_BAK_DIR / f"pre_restore_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.tar.gz"
            with tarfile.open(safety, "w:gz") as tar:
                tar.add(str(JF_CFG_DIR), arcname="config")
            shutil.rmtree(JF_CFG_DIR)
        JF_CFG_DIR.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(src, "r:gz") as tar:
            tar.extractall(path=str(JF_CFG_DIR.parent), filter="data")
        _prune_backups(JF_BAK_DIR, MAX_BACKUPS)
        return {"ok": True, "message": f"Restored {fname} successfully."}
    except Exception as exc:
        return JSONResponse({"ok": False, "message": f"Restore failed: {exc}"}, status_code=500)
    finally:
        if was_run:
            _podman_api("POST", "/containers/jellyfin/start", timeout=15.0)

@app.post("/api/jellyfin/update-image")
async def api_jf_update_image(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401)
    code, raw = _podman_api("POST", "/images/create?fromImage=docker.io%2Fjellyfin%2Fjellyfin&tag=latest", timeout=120.0)
    if code >= 400:
        return JSONResponse({"ok": False, "message": f"Pull failed: {raw[:140]}"}, status_code=500)
    _podman_api("POST", "/containers/jellyfin/restart?t=15", timeout=25.0)
    return {"ok": True, "message": "Updated Jellyfin image and restarted!"}

@app.get("/api/jellyfin/logs")
async def api_jf_logs(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401)
    code, raw = _podman_api("GET", "/containers/jellyfin/logs?stdout=true&stderr=true&tail=80", timeout=8.0)
    if code >= 400:
        return JSONResponse({"ok": False, "logs": f"Could not load Jellyfin logs ({code}): {raw[:200]}"}, status_code=200)
    clean = "".join(ch for ch in raw if ord(ch) in (9, 10, 13) or 32 <= ord(ch) <= 126)
    return {"ok": True, "logs": clean[-5000:] if clean.strip() else "No logs available yet."}

def _load_custom_apps() -> List[Dict[str, Any]]:
    try:
        d = json.loads(APPS_FILE.read_text(encoding="utf-8")) if APPS_FILE.exists() else []
        return d if isinstance(d, list) else []
    except Exception:
        return []

def _save_custom_apps(apps: List[Dict[str, Any]]) -> None:
    tmp = APPS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(apps, indent=2), encoding="utf-8")
    tmp.replace(APPS_FILE)

@app.get("/api/apps")
async def api_apps(request: Request, lang: str = "en"):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    containers = _get_containers_map()
    all_apps = [dict(a) for a in BUILTIN_APPS] + _load_custom_apps()
    order = _load_config().get("card_order", [])
    if isinstance(order, list) and order:
        pos = {str(aid): i for i, aid in enumerate(order)}
        all_apps.sort(key=lambda x: pos.get(str(x.get("id", "")), 9999))
    enriched = []
    for item in all_apps:
        cname = str(item.get("container_name", "")).strip()
        cinfo = containers.get(cname.lower()) if cname else None
        port = int(item.get("port") or 0)
        state = cinfo["state"] if cinfo else ("running" if (port and _port_open(port)) else "stopped")
        live_detail = ""
        if item.get("id") == "ave" and state == "running":
            try:
                with urllib.request.urlopen("http://127.0.0" + ":8488/api/status", timeout=0.4) as r:
                    st = json.loads(r.read().decode("utf-8"))
                    sv = str(st.get("state", "idle")).upper()
                    live_detail = f"{sv} ({st.get('progress_percent', 0)}%)" if sv == "RUNNING" else sv
            except Exception:
                pass
        desc = item.get("description_de") if lang.startswith("de") and item.get("description_de") else item.get("description", "")
        enriched.append({**item, "description": desc, "state": state, "live_detail": live_detail, "uptime": cinfo["uptime"] if cinfo else ("Active" if state == "running" else "—"), "can_control": bool(cname), "installed": bool(cinfo is not None or (port and _port_open(port)))})
    return {"apps": enriched}

@app.post("/api/apps/order")
async def api_save_order(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    order = (await request.json()).get("order", [])
    if not isinstance(order, list):
        raise HTTPException(status_code=400, detail="Invalid order")
    cfg = _load_config()
    cfg["card_order"] = [str(x) for x in order if str(x).strip()]
    _save_config(cfg)
    return {"ok": True}

@app.post("/api/apps")
async def api_add_app(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    body = await request.json()
    name, url = str(body.get("name", "")).strip(), str(body.get("url", "")).strip()
    if not name or not url:
        raise HTTPException(status_code=400, detail="Name and URL required")
    apps = _load_custom_apps()
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "app"
    new_app = {"id": f"custom-{slug}-{int(time.time())}", "name": name, "container_name": str(body.get("container_name", "")).strip(), "port": 0, "url": url, "icon": str(body.get("icon", "")).strip() or "/static/icons/custom.svg", "description": str(body.get("description", "")).strip() or "Custom shortcut", "managed": bool(str(body.get("container_name", "")).strip()), "builtin": False}
    apps.append(new_app)
    _save_custom_apps(apps)
    return {"ok": True, "app": new_app}

@app.delete("/api/apps/{app_id}")
async def api_delete_app(request: Request, app_id: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    _save_custom_apps([a for a in _load_custom_apps() if a.get("id") != app_id])
    return {"ok": True}

@app.post("/api/container/{container_name}/{action}")
async def api_container_action(request: Request, container_name: str, action: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if action not in ("start", "stop", "restart") or not re.match(r"^[a-zA-Z0-9_.-]+$", container_name):
        raise HTTPException(status_code=400, detail="Invalid request")
    (DATA_DIR / ".control_requested").write_text(f"{action}:{container_name}\n", encoding="utf-8")
    if container_name.lower() in ("abr", "ave", "avf", "jellyfin"):
        want = "running" if action in ("start", "restart") else "stopped"
        for _ in range(20):
            time.sleep(0.4)
            if _get_containers_map().get(container_name.lower(), {}).get("state", "stopped") == want:
                return {"ok": True, "message": f"{container_name}: {action} completed."}
        return {"ok": True, "message": f"{container_name}: {action} requested."}
    q = "?t=15" if action in ("stop", "restart") else ""
    code, raw = _podman_api("POST", f"/containers/{container_name}/{action}{q}", timeout=20.0)
    if code < 400 or code in (304, 404):
        return {"ok": True, "message": f"{container_name}: {action} completed."}
    return JSONResponse({"ok": False, "message": f"Could not {action} {container_name} ({code}): {raw[:140]}"}, status_code=500)

@app.post("/api/wake/{target}")
async def api_wake_app(target: str):
    if not re.match(r"^[a-zA-Z0-9_.-]+$", target):
        raise HTTPException(status_code=400, detail="Invalid target")
    cinfo = _get_containers_map().get(target.lower())
    if cinfo is None:
        return JSONResponse({"installed": False, "running": False}, status_code=404)
    if cinfo is None or cinfo["state"] != "running":
        if target.lower() in ("abr", "ave", "avf", "jellyfin"):
            (DATA_DIR / ".control_requested").write_text(f"start:{target.lower()}\n", encoding="utf-8")
            for _ in range(15):
                time.sleep(0.4)
                if _get_containers_map().get(target.lower(), {}).get("state") == "running":
                    break
        elif cinfo is not None:
            _podman_api("POST", f"/containers/{cinfo['name']}/start", timeout=15.0)
    running = _get_containers_map().get(target.lower(), {}).get("state") == "running"
    return JSONResponse({"installed": True, "running": running}, headers={"Access-Control-Allow-Origin": "*"})

@app.post("/api/quadlet/generate")
async def api_generate_quadlet(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    b = await request.json()
    kind, scope = str(b.get("kind", "container")).lower(), str(b.get("scope", "rootless")).lower()
    name = re.sub(r"[^a-zA-Z0-9_.-]", "", str(b.get("name", "")).strip())
    if kind not in ("container", "network", "pod") or not name:
        raise HTTPException(status_code=400, detail="Valid unit type and name required.")
    if kind == "container":
        img = str(b.get("image", "")).strip()
        if not img:
            raise HTTPException(status_code=400, detail="Container image required.")
        lines = ["[Unit]", f"Description={name} Quadlet", "After=network-online.target", "", "[Container]", f"Image={img}", f"ContainerName={name}", "AutoUpdate=registry"]
        for k, key in (("port", "PublishPort"), ("volume", "Volume"), ("network", "Network")):
            if str(b.get(k, "")).strip():
                lines.append(f"{key}={str(b[k]).strip()}")
        lines += ["", "[Service]", "Restart=always", "TimeoutStartSec=120", "", "[Install]", "WantedBy=default.target", ""]
    elif kind == "network":
        lines = ["[Unit]", f"Description={name} Network", "", "[Network]", f"NetworkName={name}"] + ([f"Subnet={str(b['subnet']).strip()}"] if str(b.get("subnet", "")).strip() else []) + ["", "[Install]", "WantedBy=default.target", ""]
    else:
        lines = ["[Unit]", f"Description={name} Pod", "", "[Pod]", f"PodName={name}"] + ([f"PublishPort={str(b['port']).strip()}"] if str(b.get("port", "")).strip() else []) + ["", "[Install]", "WantedBy=default.target", ""]
    content, fname = "\n".join(lines), f"{name}.{kind}"
    if scope == "rootless" and QUADLET_DIR.is_dir():
        (QUADLET_DIR / fname).write_text(content, encoding="utf-8")
        return {"ok": True, "written": True, "path": f"~/.config/containers/systemd/{fname}", "content": content}
    return {"ok": True, "written": False, "path": f"/etc/containers/systemd/{fname}" if scope == "rootful" else f"~/.config/containers/systemd/{fname}", "content": content}

@app.get("/api/paths")
async def api_paths(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return {"paths": [{"label": "AVE Watch Folder (Drop videos)", "path": "~/containers/ave/watch"}, {"label": "AVE Output Folder (Finished videos)", "path": "~/containers/ave/output"}, {"label": "AVE Originals Hold Folder", "path": "~/containers/ave/watch/_originals"}, {"label": "Jellyfin Media Library", "path": "~/containers/jellyfin/media"}, {"label": "Jellyfin Config Folder", "path": "~/containers/jellyfin/config"}, {"label": "Automated Backup Archives", "path": "~/backups"}, {"label": "Rootless Quadlet Units", "path": "~/.config/containers/systemd"}]}

@app.post("/api/throttle/{mode}")
async def api_throttle(request: Request, mode: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if mode not in ("normal", "quiet"):
        raise HTTPException(status_code=400, detail="Invalid mode")
    (DATA_DIR / ".throttle_requested").write_text(mode, encoding="utf-8")
    try:
        req = urllib.request.Request("http://127.0.0" + ":8488/api/throttle", data=json.dumps({"enabled": mode == "quiet"}).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=0.5).close()
    except Exception:
        pass
    return {"ok": True, "mode": mode}

@app.post("/api/upgrade/{target}")
async def api_trigger_upgrade(request: Request, target: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not re.match(r"^[a-zA-Z0-9_.-]+$", target):
        raise HTTPException(status_code=400, detail="Unknown target")
    if target == "aid":
        (DATA_DIR / ".upgrade_requested").write_text(str(time.time()), encoding="utf-8")
        return {"ok": True, "message": "AID hub upgrade requested. Refresh in ~15 seconds."}
    tdir = Path(f"/host-containers/{target}/data")
    if tdir.exists():
        (tdir / ".upgrade_requested").write_text(str(time.time()), encoding="utf-8")
        return {"ok": True, "message": f"{target.upper()} upgrade triggered!"}
    (DATA_DIR / ".control_requested").write_text(f"upgrade:{target}\n", encoding="utf-8")
    return {"ok": True, "message": f"Upgrading {target.upper()} in the background now. Backups are saved automatically."}

@app.get("/api/ops")
async def api_ops(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    l1, l5, _ = os.getloadavg() if hasattr(os, "getloadavg") else (0.0, 0.0, 0.0)
    cores, mt, ma = os.cpu_count() or 1, 0, 0
    try:
        for ln in Path("/proc/meminfo").read_text().splitlines():
            if ln.startswith("MemTotal:"): mt = int(ln.split()[1])
            elif ln.startswith("MemAvailable:"): ma = int(ln.split()[1])
    except Exception:
        pass
    mounts, seen = [], set()
    for p in ["/", "/mnt/ark/media", "/mnt/data/media", "/scratch", "/data"]:
        if os.path.exists(p):
            try:
                st = os.stat(p)
                if st.st_dev in seen and p != "/": continue
                seen.add(st.st_dev)
                u = shutil.disk_usage(p)
                mounts.append({"path": p, "used_gb": round(u.used / (1024**3), 1), "total_gb": round(u.total / (1024**3), 1), "pct": round((u.used / u.total) * 100, 1) if u.total else 0})
            except Exception:
                pass
    return {"cpu": {"load1": round(l1, 2), "load5": round(l5, 2), "cores": cores}, "memory": {"used_gb": round((mt - ma) / 1048576, 1) if mt else 0.0, "total_gb": round(mt / 1048576, 1) if mt else 0.0, "pct": round(((mt - ma) / mt) * 100, 1) if mt else 0.0}, "mounts": mounts, "containers": list(_get_containers_map().values())}

_UPD_CACHE: Dict[str, Any] = {"ts": 0.0, "data": {}}
_REPOS = {"aid": "aid", "abr": "abr", "ave": "ave", "avf": "avf", "jellyfin": "easy-jellyfin-setup"}

def _fetch_tag(repo: str) -> str:
    try:
        u = f"https://github.com{repo}/tags?per_page=1"
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "AID-Dashboard"}), timeout=3.0) as r:
            items = json.loads(r.read().decode("utf-8"))
            return str(items[0].get("name", "")).lstrip("v") if items else ""
    except Exception:
        return ""

@app.get("/api/updates-summary")
async def api_updates_summary(request: Request, force: int = 0):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not force and time.time() - _UPD_CACHE["ts"] < 900 and _UPD_CACHE["data"]:
        return {"updates": _UPD_CACHE["data"]}
    with ThreadPoolExecutor(max_workers=5) as ex:
        res = {k: {"available": bool(t and (t != __version__ if k == "aid" else True)), "tag": t} for k, t in zip(_REPOS.keys(), ex.map(_fetch_tag, _REPOS.values()))}
    _UPD_CACHE.update({"ts": time.time(), "data": res})
    return {"updates": res}

@app.get("/api/version/{target}")
async def api_target_version(request: Request, target: str):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if target not in _REPOS:
        return {"target": target, "local": "container", "remote": "latest image", "update_available": True, "can_one_click": True}
    tag = _fetch_tag(_REPOS[target])
    lv = __version__ if target == "aid" else ""
    return {"target": target, "local": lv, "remote": tag or lv, "update_available": (tag != __version__) if (target == "aid" and tag) else (target != "aid"), "can_one_click": (target == "aid") or Path(f"/host-containers/{target}/data").exists()}

@app.get("/api/version")
async def api_version(request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    tag = _fetch_tag("aid") or __version__
    return {"local": __version__, "remote": tag, "update_available": tag != __version__}
