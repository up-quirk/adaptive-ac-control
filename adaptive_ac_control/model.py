"""Read-only event analysis. All event times are Unix seconds, all temperatures °C."""
from bisect import bisect_right
from statistics import median
import math
import re


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def rounded(value):
    return round(value, 3) if value is not None else None


def quantile(values, p=.5):
    x = sorted(values)
    if not x:
        return None
    a = (len(x) - 1) * p
    j = math.floor(a)
    return rounded(x[j] + (x[math.ceil(a)] - x[j]) * (a-j))


def default_config():
    def zone(name, interval, labels):
        return dict(name=name, room="", target="", outdoor="", enable="", boost="",
                    cadence=interval, stale=12 if interval else 75, band=.2, wait=5,
                    horizon=20 if interval else 45, limit=27, learn=True,
                    devices=[dict(name=x, climate="", room="", power="", unit="",
                                  source="off", threshold=100, powerAge=30) for x in labels])
    return {"zones": [zone("Wohnzimmer", 90, ["Wohnzimmer", "Wintergarten"]),
                      zone("Gästezimmer", 0, ["Gästezimmer"])]}


def validate(config):
    def fields(obj, names):
        if not isinstance(obj, dict) or set(obj) != set(names.split()):
            raise ValueError("Unvollständige oder unbekannte Profilfelder.")

    def entity(s, domains):
        if not isinstance(s, str) or (s and (not re.fullmatch(r"[a-z_]+\.[a-z0-9_]{1,160}", s)
                                            or s.split(".")[0] not in domains)):
            raise ValueError("Ungültige Entity-ID. Bitte Domäne und Schreibweise prüfen.")

    def name(s, optional=False):
        if not isinstance(s, str) or len(s) > 60 or (not optional and not s.strip()):
            raise ValueError("Bitte einen Namen mit höchstens 60 Zeichen eingeben.")

    def bounds(n, low, high):
        if type(n) not in (int, float) or not low <= n <= high:
            raise ValueError(f"Wert außerhalb des Bereichs {low} bis {high}.")

    fields(config, "zones")
    if not isinstance(config["zones"], list) or len(config["zones"]) != 2:
        raise ValueError("Genau zwei unabhängige Bereiche erwartet.")
    climates = set()
    for i, z in enumerate(config["zones"]):
        fields(z, "name room target outdoor enable boost cadence stale band wait horizon limit learn devices")
        name(z["name"])
        for k in ("room", "outdoor"):
            entity(z[k], ["sensor"])
        entity(z["target"], ["input_number", "number", "sensor"])
        for k in ("enable", "boost"):
            entity(z[k], ["input_boolean", "binary_sensor", "switch"])
        for k, lo, hi in (("cadence", 0, 3600), ("stale", 3, 240), ("band", .1, 1),
                          ("wait", 0, 90), ("horizon", 5, 120), ("limit", 15, 35)):
            bounds(z[k], lo, hi)
        if z["limit"] != int(z["limit"]):
            raise ValueError("Für dieses Profil ist eine ganzzahlige Gerätegrenze erforderlich.")
        if z["stale"] * 60 < z["cadence"]:
            raise ValueError("Die Verfallszeit muss mindestens dem Meldeintervall entsprechen.")
        if type(z["learn"]) is not bool or not isinstance(z["devices"], list) or len(z["devices"]) != 2-i:
            raise ValueError("Erwartet werden zwei Innengeräte im ersten und eines im zweiten Bereich.")
        for d in z["devices"]:
            fields(d, "name climate room power unit source threshold powerAge")
            name(d["name"])
            name(d["unit"], True)
            entity(d["room"], ["sensor"])
            entity(d["climate"], ["climate"])
            entity(d["power"], ["sensor"])
            if d["climate"] and d["climate"] in climates:
                raise ValueError("Ein Innengerät darf nur einmal zugeordnet sein.")
            climates.add(d["climate"])
            bounds(d["threshold"], .01, 50000)
            bounds(d["powerAge"], 1, 180)
            if d["source"] not in ("off", "action", "watts", "kw", "hz"):
                raise ValueError("Unbekannte Verdichterquelle.")
            if d["source"] in ("watts", "kw", "hz") and not d["power"]:
                raise ValueError("Für dieses Signal fehlt eine Sensor-ID.")
    return config


def entities(cfg):
    ids = set()
    for z in cfg["zones"]:
        ids.update(z[k] for k in ("room", "target", "outdoor", "enable", "boost"))
        for d in z["devices"]:
            ids.update([d["climate"], d["room"]])
            if d["source"] in ("watts", "kw", "hz"):
                ids.add(d["power"])
    return sorted(ids - {""})


class Series:
    """One real change per timestamp. Identical values never create a new sample."""
    def __init__(self, data):
        self.rows, self.times = [], []
        for r in sorted({s[0]: s for s in data}.values(), key=lambda s: s[0]):
            if self.rows and r[1:] == self.rows[-1][1:]:
                continue
            self.rows.append(r)
            self.times.append(r[0])

    def at(self, t):
        ix = bisect_right(self.times, t) - 1
        return self.rows[ix] if ix >= 0 else [None] * 6

    def inside(self, start, end):
        return [r for r in self.rows if start <= r[0] < end]


def compressor(d, cfg, streams, start, end):
    source = d["source"]
    if source == "off":
        return None
    group = [other for z in cfg["zones"] for other in z["devices"]
             if other is d or (d["unit"] and other["unit"] == d["unit"])]
    prev = None
    known = active = starts = 0
    for t in range(start, end, 60):
        if source == "action":
            vals = [streams[x["climate"]].at(t)[4] for x in group]
            state = (True if any(v in ("heating", "cooling") for v in vals)
                     else False if all(v in ("idle", "off", "fan") for v in vals) else None)
        else:
            row = streams[d["power"]].at(t)
            v = number(row[1])
            state = None
            if v is not None and v >= 0 and t-row[0] <= d["powerAge"]*60:
                v *= 1000 if source == "kw" else 1
                state = v >= d["threshold"] * (.8 if prev else 1)
        if state is not None:
            minutes = min(60, end-t)/60
            known += minutes
            active += minutes if state else 0
            starts += int(state and prev is False)
        prev = state
    return dict(source=source, unit=d["unit"], active=round(active), known=round(known),
                starts=starts, coverage=round(known*6000/(end-start)), members=len(group))


def fit(points, band, cadence, stale, shared):
    """Stable non-overlapping intervals. No repeated samples from a uniform grid."""
    buckets = {k: [] for k in ("warm", "hold", "rate", "bias", "cold", "mild")}
    excluded = 0
    ref = None
    horizon = max(10, min(45, 2 * cadence / 60))
    previous_t = None
    for p in points:
        if previous_t is not None and p["t"] - previous_t > stale * 60:
            ref = None
        previous_t = p["t"]
        if not p["ok"]:
            excluded += 1
            ref = None
            continue
        error = p["target"] - p["room"]
        if p["inside"] is not None and not shared:
            buckets["warm" if error > band else "hold"].append(p["inside"] - p["room"])
        if ref is None or ref["target"] != p["target"] or ref["segment"] != p["segment"]:
            ref = p
            continue
        minutes = (p["t"] - ref["t"]) / 60
        if minutes < horizon:
            continue
        if minutes <= max(2*horizon, stale) and minutes <= 100:
            rate = (p["room"]-ref["room"]) * 60/minutes
            if ref["target"]-ref["room"] > band and 0 < rate <= 5:
                buckets["rate"].append(rate)
                if ref["outdoor"] is not None:
                    buckets["cold" if ref["outdoor"] <= 3 else "mild"].append(rate)
            if (abs(rate) <= .4 and abs(error) <= band
                    and abs(ref["target"]-ref["room"]) <= band and ref["setting"] == p["setting"]
                    and ref["revision"] == p["revision"] and not shared):
                buckets["bias"].append(p["setting"] - p["target"])
        ref = p
    def describe(a):
        return dict(n=len(a), median=quantile(a), low=quantile(a, .25), high=quantile(a, .75))
    return dict(stats={k: describe(v) for k, v in buckets.items()},
                excluded=excluded, window=round(horizon, 1))


def analyze(raw, cfg, zi, di, start, end):
    z = cfg["zones"][zi]
    d = z["devices"][di]
    streams = {key: Series(raw.get(key, [])) for key in entities(cfg)+[""]}
    def stream(key):
        return streams[z[key]]
    room = streams[d["room"] or z["room"]]
    dev = streams[d["climate"]]
    shared = di > 0 and (not d["room"] or d["room"] == z["room"])
    samples = room.inside(start, end)
    gaps = [(b[0]-a[0])/60 for a,b in zip(samples,samples[1:])
            if number(b[1]) is not None and number(a[1]) is not None]
    interval = z["cadence"] or (quantile(gaps) or 15)*60
    points = []
    # Segment boundaries prevent fitting through off periods, handovers and data gaps.
    breaks = set()
    previous = None
    settings = []
    for r in dev.rows:
        if previous is None or (r[1], r[5]) != (previous[1], previous[5]):
            breaks.add(r[0])
        if previous is None or r[2] != previous[2] or r[1] != previous[1]:
            settings.append([r[0], number(r[2]), r[1]])
        previous = r
    for k in ("target", "enable", "boost"):
        breaks.update(stream(k).times)
    cuts = sorted(breaks)
    revisions = [x[0] for x in settings]
    for r in samples:
        t = r[0]
        goal = number(stream("target").at(t)[1])
        if di == 0 and goal is not None and stream("boost").at(t)[1] == "on":
            goal += .5
        ext = number(stream("outdoor").at(t)[1])
        climate = dev.at(t)
        temp, command, internal = number(r[1]), number(climate[2]), number(climate[3])
        enabled = not z["enable"] or stream("enable").at(t)[1] == "on"
        valid_boost = di > 0 or not z["boost"] or stream("boost").at(t)[1] in ("on","off")
        if temp is not None and not 5 <= temp <= 42:
            temp = None
        if internal is not None and not 5 <= internal <= 50:
            internal = None
        if ext is not None and not -40 <= ext <= 55:
            ext = None
        ok = (temp is not None and goal is not None and 10 <= goal <= 35 and enabled
              and valid_boost and climate[1] == "heat" and command is not None and 5 <= command <= 40)
        points.append(dict(t=t, room=rounded(temp), target=rounded(goal), setting=command,
                           inside=internal, outdoor=ext, action=climate[4], mode=climate[1],
                           fan=climate[5], ok=bool(ok), segment=bisect_right(cuts, t),
                           revision=bisect_right(revisions, t)))
    learned = fit(points, z["band"], interval, z["stale"], shared)
    readings = [p for p in points if p["ok"]]
    mae = (sum(abs(p["room"]-p["target"]) for p in readings)/len(readings)) if readings else None
    changes = [[start,number(dev.at(start)[2]),dev.at(start)[1]]] + [
        s for s in settings if start < s[0] < end]
    actual = sum(a[2] == b[2] == "heat" and None not in (a[1],b[1]) and a[1] != b[1]
                 for a,b in zip(changes, changes[1:]))
    return dict(start=start, end=end, points=points, settings=changes, shared=shared,
                n=len(readings), mae=rounded(mae), actual=actual, cadence=interval,
                medianGap=quantile(gaps), p95=quantile(gaps, .95),
                staleGaps=sum(v > z["stale"] for v in gaps), fit=learned,
                compressor=compressor(d, cfg, streams, start, end))
