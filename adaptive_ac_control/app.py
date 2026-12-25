"""Ingress application. Core access is limited here to GET history and a sensor picker."""
import argparse
import datetime as dt
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
import time
from urllib.parse import urlencode

from model import analyze, default_config, entities, validate

DAY = 86400
WEB = Path(__file__).parent / "web"
ALLOWED = {"/": ("index.html", "text/html"), "/ui.js": ("ui.js", "text/javascript"),
           "/style.css": ("style.css", "text/css")}
LOCK = threading.RLock()
IMPORT = threading.Lock()
WAKE = threading.Event()
LIVE = bool(os.environ.get("SUPERVISOR_TOKEN"))
ROOT = Path("/data") if LIVE else Path("data")


def now():
    return int(time.time())


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def save(name, value):
    tmp = ROOT / (name + ".tmp")
    tmp.write_bytes(encode(value))
    tmp.replace(ROOT / name)


def load(name, default):
    path = ROOT / name
    return json.loads(path.read_bytes()) if path.exists() else default


def get_core(resource, args=None):
    if resource != "states" and not resource.startswith("history/period/"):
        raise ValueError("Unzulässige Datenquelle.")
    path = "/core/api/" + resource + ("?" + urlencode(args) if args else "")
    con = http.client.HTTPConnection("supervisor", timeout=35)
    try:
        # Fixed origin, no redirects and no caller-provided path or method.
        con.request("GET", path, headers={"Authorization": "Bearer " + os.environ["SUPERVISOR_TOKEN"]})
        r = con.getresponse()
        if r.status != 200:
            raise RuntimeError(f"Home Assistant meldet HTTP {r.status}.")
        data = r.read(32*1024*1024+1)
        if len(data) > 32*1024*1024:
            raise RuntimeError("Datenmenge zu groß. Kürzeren Bereich wählen.")
        return json.loads(data)
    finally:
        con.close()


def stamp(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


def fetch(ids, start, end):
    rows = []
    groups = get_core("history/period/" + stamp(start),
                      {"end_time": stamp(end), "filter_entity_id": ",".join(ids),
                       "significant_changes_only": "0"})
    for group in groups:
        for record in group:
            key = record.get("entity_id")
            if key not in ids:
                continue
            date = record.get("last_updated") or record.get("last_changed")
            if not date:
                continue
            t = int(dt.datetime.fromisoformat(date.replace("Z", "+00:00")).timestamp())
            a = record.get("attributes") or {}
            vals = [record["state"]] + [a.get(k) for k in
                    ("temperature", "current_temperature", "hvac_action", "fan_mode")]
            rows.append((key, t, encode(vals)))
    return rows


def database():
    con = sqlite3.connect(ROOT / "events.sqlite", timeout=20)
    con.execute("CREATE TABLE IF NOT EXISTS events (id TEXT, t INTEGER, v BLOB, PRIMARY KEY(id,t))")
    return con


def ingest(cfg, start, end):
    ids = entities(cfg)
    if not ids or not LIVE:
        return
    with IMPORT:
        db = database()
        try:
            while start < end:
                stop = min(end, start + DAY)
                rows = fetch(ids, start, stop)
                with db:
                    db.executemany("INSERT OR REPLACE INTO events VALUES(?,?,?)", rows)
                    db.execute("DELETE FROM events WHERE t < ?", (now()-90*DAY,))
                start = stop
        finally:
            db.close()


def cached(cfg, start, end):
    db = database()
    data = {}
    try:
        for key in entities(cfg):
            prior = db.execute("SELECT t,v FROM events WHERE id=? AND t<? ORDER BY t DESC LIMIT 1",
                               (key, start)).fetchall()
            rows = db.execute("SELECT t,v FROM events WHERE id=? AND t>=? AND t<? ORDER BY t",
                              (key, start, end)).fetchall()
            data[key] = [[t]+json.loads(v) for t,v in prior+rows]
        return data
    finally:
        db.close()


def demo(cfg, start, end):
    """Deterministic synthetic measurements. No data copied from a residence."""
    cfg = json.loads(encode(cfg))
    raw = {}
    for i, z in enumerate(cfg["zones"]):
        for k in ("room", "outdoor", "target"):
            z[k] = f"sensor.example_{k}_{i}"
            raw[z[k]] = []
        z["enable"] = z["boost"] = ""
        for j, d in enumerate(z["devices"]):
            d.update(climate=f"climate.example_{i}_{j}", room="", source="action", unit="")
            raw[d["climate"]] = []
        for t in range((start-3600)//60*60, end, 60):
            m = (t//60 + 60) % 1440
            elapsed = (m-450) % 1440
            high = 450 <= m < 1360
            goal = (22 if high else 19.5) - i*.4
            temp = (22-2.5*math.exp(-elapsed/(54+22*i)) if high else
                    19.5+2.5*math.exp(-((m-1360)%1440)/155))
            temp += .123*math.sin(t/530)+.075*math.sin(t/1440)-i*.4
            air = 4+4*math.sin((m-590)/229)+1.2*math.cos(t/143000)
            def value(k, v):
                raw[z[k]].append([t,str(v),None,None,None,None])
            if t//60 % (17 if i else 2) == 0:
                value("room", round(temp, 2))
            value("target", goal)
            value("outdoor", round(air, 1))
            for j,d in enumerate(z["devices"]):
                setting = round(goal + (1.8 if temp < goal else -1.2))
                raw[d["climate"]].append([t,"heat",setting,round(temp+3.4+i-j+.7*math.sin(t/1300)),
                                          "heating" if temp < goal+.05 else "idle","Auto"])
    return cfg, raw


def fit_all(cfg, data, start, end, saved):
    for i,z in enumerate(cfg["zones"]):
        if not z["learn"]:
            continue
        for j,d in enumerate(z["devices"]):
            report = analyze(data, cfg, i, j, start, end)
            if report["n"] >= 3:
                saved[f"{i}.{j}"] = dict(fit=report["fit"], n=report["n"], start=start, end=end)
    return saved


def worker():
    while True:
        WAKE.clear()
        try:
            with LOCK:
                cfg = load("profiles.json", default_config())
                status = load("sync.json", {})
            if LIVE and entities(cfg):
                end = now()
                last = status.get("last") or end-2*DAY
                ingest(cfg, max(end-7*DAY, last-300), end)
                raw = cached(cfg, end-7*DAY, end)
                saved = fit_all(cfg, raw, end-7*DAY, end, load("learned.json", {}))
                with LOCK:
                    if cfg == load("profiles.json", default_config()):
                        save("learned.json", saved)
                        save("sync.json", {"last":end,"error":""})
        except Exception as exc:
            with LOCK:
                status = load("sync.json", {})
                status["error"] = "Datenabruf fehlgeschlagen. Neuer Versuch folgt. " + type(exc).__name__
                save("sync.json", status)
        WAKE.wait(300)


def report(args):
    with LOCK:
        cfg = load("profiles.json", default_config())
    i,j = args.get("zone"), args.get("device")
    start,end = args.get("start"),args.get("end")
    if type(i) is not int or i not in (0,1) or type(j) is not int or not 0 <= j < 2-i:
        raise ValueError("Bereich oder Gerät fehlt.")
    if (type(start) is not int or type(end) is not int or not 60 <= end-start <= 14*DAY
            or end > now()+120 or start < now()-90*DAY):
        raise ValueError("Bitte 1 Minute bis 14 Tage aus den letzten 90 Tagen auswählen.")
    is_demo = not LIVE or args.get("demo") is True
    if is_demo:
        cfg, data = demo(cfg, start, end)
    else:
        z = cfg["zones"][i]
        d = z["devices"][j]
        if not ((z["room"] or d["room"]) and z["target"] and d["climate"]):
            raise ValueError("In den Einstellungen zuerst Raumfühler, Raumziel und Klimagerät zuordnen.")
        if args.get("refresh") is True:
            ingest(cfg, max(now()-90*DAY, start-4*3600), end)
            WAKE.set()
        data = cached(cfg, start, end)
    result = analyze(data, cfg, i, j, start, end)
    result["demo"] = is_demo
    result["saved"] = None if is_demo else load("learned.json", {}).get(f"{i}.{j}")
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, value, status=200, mime="application/json"):
        payload = value if isinstance(value, bytes) else encode(value)
        self.send_response(status)
        self.send_header("Content-Type", mime+"; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def serve(self):
        if self.client_address[0] != ("172.30.32.2" if LIVE else "127.0.0.1"):
            return self.send({},403)
        if not LIVE and self.headers.get("Host","").split(":")[0] not in ("127.0.0.1","localhost"):
            return self.send({},403)
        path = self.path.partition("?")[0]
        if self.command == "GET":
            if path in ALLOWED:
                name,mime = ALLOWED[path]
                return self.send((WEB/name).read_bytes(),mime=mime)
            if path == "/api/status":
                with LOCK:
                    return self.send(dict(config=load("profiles.json", default_config()),live=LIVE,
                                          sync=load("sync.json",{})))
            if path == "/api/entities":
                rows = get_core("states") if LIVE else []
                return self.send(sorted(x["entity_id"] for x in rows if x["entity_id"].split(".")[0]
                                        in {"climate","sensor","input_number","number","binary_sensor","input_boolean","switch"}))
        if self.command == "POST":
            length = int(self.headers.get("Content-Length","0"))
            if not 0 < length <= 32000 or self.headers.get("X-AC-UI") != "1" or self.headers.get_content_type() != "application/json":
                return self.send({},400)
            args = json.loads(self.rfile.read(length))
            if not isinstance(args,dict):
                return self.send({},400)
            if path == "/api/report":
                return self.send(report(args))
            if path == "/api/config":
                validate(args)
                with LOCK:
                    old = load("profiles.json",default_config())
                    saved = load("learned.json",{})
                    for i,(before,after) in enumerate(zip(old["zones"],args["zones"])):
                        if dict(before,learn=True) != dict(after,learn=True):
                            saved = {k:v for k,v in saved.items() if not k.startswith(str(i)+".")}
                    save("profiles.json",args)
                    save("learned.json",saved)
                    save("sync.json",{})
                WAKE.set()
                return self.send({"ok":True})
        self.send({},404)

    def do_GET(self):
        try:
            self.serve()
        except ValueError as exc:
            self.send({"error":str(exc)[:180]},400)
        except Exception as exc:
            self.send({"error":"Abruf nicht möglich. "+type(exc).__name__},502)

    do_POST = do_GET


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Adaptive AC Control")
    cli.add_argument("--port",type=int,default=8099)
    cli.add_argument("--data",type=Path,default=ROOT)
    args = cli.parse_args()
    ROOT = args.data
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    threading.Thread(target=worker,daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0" if LIVE else "127.0.0.1",args.port),Handler)
    print("Adaptive AC Control 0.1.0", "Ingress" if LIVE else "Local demo", args.port)
    server.serve_forever()
