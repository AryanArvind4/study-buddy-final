"""Keep a copy of the NTHU campus shuttle timetable in our database.

The timetable comes from the NTHU Student Association's open data API
(https://api.nthusa.tw, source: github.com/NTHU-SA/NTHU-Data-API), which reads
NTHU General Affairs' official bus pages. We copy it once a day (GitHub Action,
see .github/workflows/sync-courses.yml) so the site never depends on that API
being up, and students' browsers never talk to a third party.

A download that looks wrong is rejected and the last good copy is kept.

Run by hand:  python shuttle_sync.py [--dry-run] [--db NAME]
"""
import argparse
import os
import re
import sys
from datetime import datetime, timezone

import requests

API = "https://api.nthusa.tw"
DOC_ID = "schedule"
MIN_DEPARTURES = 40          # a normal weekday has ~350; fewer than this means something broke
OFFICIAL_PAGES = {
    "main": "https://affairs.site.nthu.edu.tw/p/412-1165-20978.php",
    "nanda": "https://affairs.site.nthu.edu.tw/p/412-1165-20979.php",
}

TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
DATE_RE = re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})")
WEEKDAYS = [0, 1, 2, 3, 4]   # Monday..Friday; 5 = Saturday, 6 = Sunday

# Notes that the official timetable attaches to single departures.
NO_FRIDAY = "週五停駛"        # "no service on Fridays"
ALSO_SATURDAY = "週六有行駛"   # "also runs on Saturdays"
NOTE_EN = {
    "大型巴士": "Large bus",
    NO_FRIDAY: "Not on Fridays",
    ALSO_SATURDAY: "Also on Saturdays",
}
BUS_TYPES = {"large-sized_bus": "large", "middle-sized_bus": "medium", "route_83": "city83"}

# English stop names in case the stops list is missing one.
STOP_EN = {
    "北校門口": "North Main Gate",
    "綜二館": "General Building II",
    "楓林小徑": "Maple Path",
    "人社院&生科館": "CHSS/CLS Building",
    "台積館": "TSMC Building",
    "奕園停車場": "Yi Pavilion Parking Lot",
    "教育學院大樓&南門停車場": "COE Building/South Gate Parking Lot",
    "南大校區校門口右側(食品路校牆邊)": "Nanda Campus Gate",
}


class ShuttleError(Exception):
    pass


def fetch(path, params=None, timeout=30):
    resp = requests.get(f"{API}{path}", params=params, timeout=timeout,
                        headers={"User-Agent": "StudyBuddy-shuttle-sync"})
    resp.raise_for_status()
    return resp.json()


def fetch_all():
    """Download everything the timetable needs. Returns a dict of raw API data."""
    def schedule(day):
        return fetch("/buses/schedule", {"route": "all", "day": day, "direction": "all",
                                         "details": "true", "limit": 2000})
    return {
        "weekday": schedule("weekday"),
        "weekend": schedule("weekend"),
        "routes": fetch("/buses/routes"),
        "stops": fetch("/buses/stops"),
    }


def hhmm(value):
    m = TIME_RE.match(str(value or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ShuttleError(f"Bad time {value!r}")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _notes(description):
    parts = [p.strip() for p in re.split(r"[,，、]", description or "") if p.strip()]
    return parts


def departure(item, days):
    """One bus run from the API, in our shape."""
    info = item.get("dep_info") or {}
    line = str(info.get("line") or "")
    if line.startswith("main_"):
        route, colour = "main", line[5:]           # red / green
    elif line.startswith("nanda_"):
        route, colour = "nanda", line.replace("nanda_route_", "route")  # route1 / route2
    else:
        raise ShuttleError(f"Unknown line {line!r}")
    stops = [{"stop": str(s.get("stop") or "").strip(), "time": hhmm(s.get("arrive_time"))}
             for s in item.get("stops_time") or []]
    stops = [s for s in stops if s["stop"]]
    if len(stops) < 2:
        raise ShuttleError(f"A {line} bus at {info.get('time')} has fewer than two stops")
    dep_stop = str(info.get("dep_stop") or "").strip()
    # "down" = towards the main gate (main campus) or back from Nanda; "up" = the other way.
    down = dep_stop in ("台積館", "南大")
    notes = _notes(info.get("description"))
    bus = BUS_TYPES.get(info.get("bus_type"), "medium")
    return {
        "route": route,
        "line": colour,
        "direction": "down" if down else "up",
        "time": hhmm(info.get("time")),
        "bus": bus,
        "days": days,
        "notes": [NOTE_EN.get(n, n) for n in notes
                  if n not in (NO_FRIDAY, ALSO_SATURDAY, "大型巴士") and not (bus == "city83" and "83" in n)],
        "stops": stops,
    }


def build(raw):
    """Turn raw API data into the document we store. Raises ShuttleError if it looks wrong."""
    weekday, weekend = raw.get("weekday"), raw.get("weekend")
    if not isinstance(weekday, list) or not isinstance(weekend, list):
        raise ShuttleError("Schedule is not a list")

    departures = []
    for item in weekday:
        notes = _notes((item.get("dep_info") or {}).get("description"))
        days = [d for d in WEEKDAYS if not (d == 4 and NO_FRIDAY in notes)]
        if ALSO_SATURDAY in notes:
            days.append(5)
        departures.append(departure(item, days))

    # Saturday main-campus buses are marked "also runs on Saturdays" in the weekday table,
    # which matches NTHU's PDF. Only use the separate weekend table for them if that mark is missing.
    main_saturday_marked = any(d["route"] == "main" and 5 in d["days"] for d in departures)
    for item in weekend:
        line = str((item.get("dep_info") or {}).get("line") or "")
        if line.startswith("nanda_"):
            departures.append(departure(item, [5, 6]))   # Nanda shuttle runs Saturdays and Sundays
        elif not main_saturday_marked:
            departures.append(departure(item, [5]))      # campus buses: Saturdays only

    if len(departures) < MIN_DEPARTURES:
        raise ShuttleError(f"Only {len(departures)} departures (expected at least {MIN_DEPARTURES})")
    for route in ("main", "nanda"):
        if not any(d["route"] == route for d in departures):
            raise ShuttleError(f"No {route} buses in the data")
    departures.sort(key=lambda d: (d["time"], d["route"], d["direction"]))

    stop_names = {}
    for s in raw.get("stops") or []:
        if isinstance(s, dict) and s.get("name"):
            stop_names[str(s["name"]).strip()] = {
                "en": str(s.get("name_en") or "").strip() or STOP_EN.get(s["name"], s["name"]),
                "lat": _num(s.get("latitude")),
                "lng": _num(s.get("longitude")),
            }
    used = {s["stop"] for d in departures for s in d["stops"]}
    stops = [{"name": n, "name_en": (stop_names.get(n) or {}).get("en") or STOP_EN.get(n, n),
              "lat": (stop_names.get(n) or {}).get("lat"), "lng": (stop_names.get(n) or {}).get("lng")}
             for n in sorted(used, key=lambda n: list(STOP_EN).index(n) if n in STOP_EN else 99)]

    return {"departures": departures, "stops": stops, "valid": valid_dates(raw.get("routes"))}


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def valid_dates(routes):
    """{'main': {'from': '2026-10-05', 'to': '2026-12-24'}, 'nanda': {...}} from the routes list."""
    out = {}
    for r in routes or []:
        if not isinstance(r, dict):
            continue
        direction = str(r.get("direction") or "")
        key = "nanda" if ("南大" in direction or "校本部" in direction) else "main"
        dates = DATE_RE.findall(str(r.get("duration") or ""))
        if len(dates) >= 2 and key not in out:
            (y1, m1, d1), (y2, m2, d2) = dates[:2]
            out[key] = {"from": f"{y1}-{int(m1):02d}-{int(d1):02d}", "to": f"{y2}-{int(m2):02d}-{int(d2):02d}"}
    return out


def current(db):
    return db["shuttle"].find_one({"_id": DOC_ID})


def sync(db, raw=None, dry_run=False):
    """Download (unless raw data is given), check, and store the timetable. Returns a summary."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    summary = {"started_at": started, "source": API, "dry_run": dry_run}
    try:
        if raw is None:
            raw = fetch_all()
        doc = build(raw)
        summary.update({
            "status": "dry_run" if dry_run else "ok",
            "departures": len(doc["departures"]),
            "main": sum(d["route"] == "main" for d in doc["departures"]),
            "nanda": sum(d["route"] == "nanda" for d in doc["departures"]),
            "valid": doc["valid"],
        })
        if not dry_run:
            db["shuttle"].replace_one({"_id": DOC_ID}, {
                "_id": DOC_ID, **doc, "source": API, "official": OFFICIAL_PAGES, "synced_at": started,
            }, upsert=True)
        return summary
    except (ShuttleError, requests.RequestException, ValueError, TypeError, AttributeError) as e:
        summary.update({"status": "failed", "error": f"{type(e).__name__}: {e}"})
        return summary
    finally:
        summary["finished_at"] = datetime.now(timezone.utc).replace(tzinfo=None)
        if not dry_run:
            db["shuttle_sync_runs"].insert_one(dict(summary))
            summary.pop("_id", None)


def _main():
    parser = argparse.ArgumentParser(description="Copy the NTHU shuttle timetable into the database")
    parser.add_argument("--dry-run", action="store_true", help="download and check only; change nothing")
    parser.add_argument("--db", help="database name (default: MONGO_DB_NAME or study_partner)")
    args = parser.parse_args()

    if args.dry_run:
        result = sync(None, dry_run=True)
    else:
        try:
            from dotenv import load_dotenv
            load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
        except ImportError:
            pass
        import certifi
        from pymongo import MongoClient

        uri = os.getenv("MONGO_URI")
        if not uri:
            sys.exit("MONGO_URI is not set")
        db_name = args.db or os.getenv("MONGO_DB_NAME", "study_partner")
        db = MongoClient(uri, tlsCAFile=certifi.where(), serverSelectionTimeoutMS=30000)[db_name]
        print(f"Database: {db_name}")
        result = sync(db)
    for key in ("status", "departures", "main", "nanda", "valid", "error"):
        if key in result:
            print(f"  {key}: {result[key]}")
    sys.exit(0 if result["status"] in ("ok", "dry_run") else 1)


if __name__ == "__main__":
    _main()
