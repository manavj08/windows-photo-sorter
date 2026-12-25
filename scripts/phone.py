"""Android phone over ADB (USB debugging): storage report, file list, exact duplicates, opt-in deletes.

Reads with `adb shell` only. Nothing on the phone changes unless delete is switched on and you confirm a delete,
and a phone delete is permanent (Android has no Recycle Bin for files removed this way).
iPhone: import the photos to the PC first (Photos app / Windows Photos), then scan that folder.
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(__file__))
import orgdupes
from common import DATA, load, save

PLAN = os.path.join(DATA, "phone_plan.json")
ROOTS = ["DCIM", "Pictures", "Movies", "Download", "Documents", "Music", "WhatsApp", "Android/media", "Telegram", "Snapchat"]
BASE = "/sdcard"
SYSTEM_PKG = re.compile(r"^(android|com\.android|com\.google\.android|com\.samsung|com\.miui|com\.xiaomi|com\.oppo|com\.vivo|com\.oneplus)\b")
_lock = threading.RLock()
_plan = None
allow_delete = False
RUN = None            # tests replace this: RUN(args_list, timeout) -> (returncode, stdout)


class PhoneError(ValueError):
    pass


def q(path):
    """Quote a path for the phone's shell."""
    return "'" + path.replace("'", "'\\''") + "'"


def adb_path():
    found = shutil.which("adb")
    if found:
        return found
    home = os.path.expanduser("~")
    for p in (os.path.join(ROOT_DIR(), "platform-tools", "adb.exe"), os.path.join(ROOT_DIR(), "platform-tools", "adb"),
              os.path.join(home, "AppData", "Local", "Android", "Sdk", "platform-tools", "adb.exe"),
              os.path.join(home, "Library", "Android", "sdk", "platform-tools", "adb"), os.path.join(home, "Android", "Sdk", "platform-tools", "adb")):
        if os.path.exists(p):
            return p
    return None


def ROOT_DIR():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run(args, timeout=120):
    if RUN:
        return RUN(args, timeout)
    adb = adb_path()
    if not adb:
        raise PhoneError("ADB is not installed. Download 'platform-tools' from developer.android.com/tools/releases/platform-tools, "
                         "unzip it into this app's folder (so it has a platform-tools folder), and try again.")
    r = subprocess.run([adb] + args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return r.returncode, r.stdout


def sh(serial, command, timeout=300):
    code, out = _run(["-s", serial, "shell", command], timeout)
    return out


def devices():
    code, out = _run(["devices", "-l"], 30)
    res = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            model = next((p.split(":", 1)[1] for p in parts if p.startswith("model:")), "")
            state = {"device": "ready", "unauthorized": "unauthorized", "offline": "offline"}.get(parts[1], parts[1])
            res.append({"serial": parts[0], "state": state, "model": model.replace("_", " ")})
    return res


def pick_device(serial=None):
    ds = devices()
    ready = [d for d in ds if d["state"] == "ready"]
    if serial:
        d = next((d for d in ds if d["serial"] == serial), None)
        if not d or d["state"] != "ready":
            raise PhoneError("That phone is not ready.")
        return d["serial"]
    if ready:
        return ready[0]["serial"]
    if any(d["state"] == "unauthorized" for d in ds):
        raise PhoneError("The phone is asking for permission. Unlock it and tap 'Allow USB debugging'.")
    raise PhoneError("No phone found. Turn on USB debugging (Settings > Developer options), plug in the cable, and choose 'File transfer' on the phone.")


# ---------- storage report ----------
def storage(serial):
    out = {"total": 0, "used": 0, "free": 0, "folders": [], "leftovers": [], "note": ""}
    for line in sh(serial, f"df -k {BASE}").splitlines():
        m = re.match(r"^\S+\s+(\d+)\s+(\d+)\s+(\d+)", line.strip())
        if m:
            out["total"], out["used"], out["free"] = (int(x) * 1024 for x in m.groups())
    folders = []
    for line in sh(serial, f"du -k -d 2 {BASE} 2>/dev/null").splitlines():
        m = re.match(r"^(\d+)\s+(/.+)$", line.strip())
        if m and m.group(2).rstrip("/") != BASE:
            folders.append({"path": m.group(2), "bytes": int(m.group(1)) * 1024, "depth": m.group(2).rstrip("/").count("/") - 1})
    out["folders"] = sorted(folders, key=lambda f: -f["bytes"])[:40]
    installed = {l.split(":", 1)[1].strip() for l in sh(serial, "pm list packages").splitlines() if l.startswith("package:")}
    for sub in ("data", "obb"):
        raw = sh(serial, f"ls {BASE}/Android/{sub} 2>&1")
        listing = raw.split()
        if not listing or "denied" in raw.lower() or "no such file" in raw.lower():
            out["note"] = "Android hides the app-data folders on this phone, so leftovers from uninstalled apps can't be listed over USB."
            continue
        for name in listing:
            if "." in name and name not in installed and not SYSTEM_PKG.match(name):
                size = 0
                m = re.match(r"^(\d+)", sh(serial, f"du -sk {q(f'{BASE}/Android/{sub}/{name}')} 2>/dev/null").strip())
                if m:
                    size = int(m.group(1)) * 1024
                out["leftovers"].append({"package": name, "where": f"Android/{sub}", "bytes": size})
    out["leftovers"].sort(key=lambda x: -x["bytes"])
    return out


# ---------- file list and duplicates ----------
def list_files(serial, progress, check):
    items = []
    for n, root in enumerate(ROOTS):
        check()
        progress("listing", n, len(ROOTS), root)
        folder = f"{BASE}/{root}"
        out = sh(serial, f"[ -d {q(folder)} ] && find {q(folder)} -type f -exec stat -c '%s|%Y|%n' {{}} + 2>/dev/null", 600)
        for line in out.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3 and parts[0].isdigit() and "/." not in parts[2] and not parts[2].endswith((".nomedia", ".thumbnails")):
                items.append({"id": len(items), "src": parts[2], "bytes": int(parts[0]), "mtime": int(parts[1] or 0)})
    return items


def hash_files(serial, paths, progress, check, total_done=0, total=0):
    """sha256 of files on the phone, in batches (one adb call per batch)."""
    res, batch, size = {}, [], 0

    def flush():
        nonlocal batch, size
        if not batch:
            return
        for line in sh(serial, "sha256sum " + " ".join(q(p) for p in batch), 900).splitlines():
            m = re.match(r"^([0-9a-f]{64})\s+(.+)$", line)
            if m:
                res[m.group(2)] = m.group(1)
        batch, size = [], 0
    for p in paths:
        check()
        batch.append(p)
        size += len(p) + 4
        if size > 6000 or len(batch) >= 60:
            progress("comparing", total_done + len(res), total, os.path.basename(p))
            flush()
    flush()
    return res


def _rank(it):
    """Keep the camera's own copy (DCIM) over Pictures, then everything else; Download last."""
    top = it["src"].split("/")[2:3]
    area = {"DCIM": 0, "Pictures": 1, "Movies": 1, "Documents": 1, "Download": 3}.get(top[0] if top else "", 2)
    return (area,) + orgdupes.keeper_rank(it["src"], it["mtime"])


def scan(serial=None, progress=None, ctl=None):
    global _plan
    progress = progress or (lambda *a: None)
    check = (ctl.check if ctl else (lambda: None))
    serial = pick_device(serial)
    progress("storage", 0, 0, "")
    rep = storage(serial)
    items = list_files(serial, progress, check)
    by_size = {}
    for it in items:
        if it["bytes"] > 0:
            by_size.setdefault(it["bytes"], []).append(it)
    cand = [g for g in by_size.values() if len(g) > 1]
    total = sum(len(g) for g in cand)
    hashes = hash_files(serial, [i["src"] for g in cand for i in g], progress, check, 0, total)
    groups = []
    for g in cand:
        same = {}
        for it in g:
            h = hashes.get(it["src"])
            if h:
                same.setdefault(h, []).append(it)
        for mem in same.values():
            if len(mem) > 1:
                keeper = min(mem, key=lambda i: _rank(i))
                groups.append({"gid": len(groups), "kind": "exact", "bytes": keeper["bytes"], "keeper": keeper["id"],
                               "members": [{"id": i["id"], "src": i["src"], "bytes": i["bytes"], "mtime": i["mtime"]} for i in mem]})
    plan = {"serial": serial, "created": time.time(), "storage": rep, "files": len(items), "bytes": sum(i["bytes"] for i in items),
            "large": sorted(items, key=lambda i: -i["bytes"])[:100], "dups": groups}
    with _lock:
        _plan = plan
        save(PLAN, plan)
    progress("done", 1, 1, "")
    return summary()


def get_plan():
    global _plan
    with _lock:
        if _plan is None:
            _plan = load(PLAN)
        return _plan


def summary():
    p = get_plan()
    if not p:
        return {"plan": False, "allow_delete": allow_delete}
    groups = p["dups"]
    return {"plan": True, "serial": p["serial"], "files": p["files"], "bytes": p["bytes"], "storage": p["storage"], "large": p["large"][:50],
            "sets": len(groups), "extra_files": sum(len(g["members"]) - 1 for g in groups),
            "extra_bytes": sum(g["bytes"] * (len(g["members"]) - 1) for g in groups), "allow_delete": allow_delete}


def dup_page(offset=0, limit=20):
    p = get_plan() or {"dups": []}
    groups = sorted(p["dups"], key=lambda g: -g["bytes"] * (len(g["members"]) - 1))
    return {"total": len(groups), "groups": [{**g, "members": [{**m, "name": os.path.basename(m["src"])} for m in g["members"]]}
                                             for g in groups[offset:offset + min(limit, 100)]]}


# ---------- deleting (permanent, opt-in) ----------
def set_allow_delete(on):
    global allow_delete
    allow_delete = bool(on)


def _group(gid):
    g = next((g for g in (get_plan() or {}).get("dups", []) if g["gid"] == int(gid)), None)
    if not g:
        raise PhoneError("That duplicate set no longer exists.")
    return g


def set_keeper(gid, item_id):
    with _lock:
        g = _group(gid)
        if int(item_id) not in {m["id"] for m in g["members"]}:
            raise PhoneError("That file is not in this set.")
        g["keeper"] = int(item_id)
        save(PLAN, _plan)


def delete_copy(gid, item_id):
    """Permanently remove one extra copy from the phone, after checking it is still identical to the kept copy."""
    if not allow_delete:
        raise PhoneError("Deleting from the phone is switched off. Turn it on first; phone deletes can't be undone.")
    with _lock:
        g = _group(gid)
        item_id = int(item_id)
        if item_id == g["keeper"]:
            raise PhoneError("That is the copy being kept.")
        m = next((m for m in g["members"] if m["id"] == item_id), None)
        keep = next((m for m in g["members"] if m["id"] == g["keeper"]), None)
        if not m or not keep:
            raise PhoneError("That file is not in this set.")
        if not m["src"].startswith(BASE + "/") or "/../" in m["src"]:
            raise PhoneError("Only files in the phone's shared storage can be deleted.")
        serial = _plan["serial"]
        h = hash_files(serial, [keep["src"], m["src"]], lambda *a: None, lambda: None)
        if keep["src"] not in h:
            raise PhoneError("The copy being kept is no longer on the phone, so nothing was deleted.")
        if m["src"] not in h or h[m["src"]] != h[keep["src"]]:
            raise PhoneError("This file has changed since the scan, so it was not deleted. Scan again.")
        sh(serial, f"rm -- {q(m['src'])}")
        if "still" in sh(serial, f"[ -e {q(m['src'])} ] && echo still"):
            raise PhoneError("The phone would not delete that file.")
        g["members"] = [x for x in g["members"] if x["id"] != item_id]
        if len(g["members"]) < 2:
            _plan["dups"] = [x for x in _plan["dups"] if x["gid"] != g["gid"]]
        save(PLAN, _plan)
        return m["bytes"]


def delete_extras(gid):
    ids = [m["id"] for m in _group(gid)["members"] if m["id"] != _group(gid)["keeper"]]
    freed, n = 0, 0
    for i in ids:
        try:
            freed += delete_copy(gid, i)
            n += 1
        except PhoneError:
            if n == 0:
                raise
            break
    return {"deleted": n, "bytes": freed}
