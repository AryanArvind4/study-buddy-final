"""Shuttle timetable sync, /shuttle and service notices. In-memory fake database; no network."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update({"MONGO_URI": "mongodb://fake", "SECRET_KEY": "test-secret", "FLASK_ENV": "test",
                   "MONGO_DB_NAME": "test", "ADMIN_EMAILS": "admin@gapp.nthu.edu.tw"})

import mongomock
import pymongo

shared = mongomock.MongoClient()
pymongo.MongoClient = lambda *a, **k: shared

import app as A  # noqa: E402
import shuttle  # noqa: E402
import shuttle_sync as S  # noqa: E402

A.app.config["SESSION_COOKIE_SECURE"] = False
H = {"Origin": "https://studybuddynthu.org"}
results = []


def check(name, cond, detail=None):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))


# ---- sample data in the API's shape
def run(time, line, dep, desc="", bus="middle-sized_bus", stops=None):
    if stops is None:
        stops = [("北校門口", time), ("台積館", time)] if dep != "台積館" else [("台積館", time), ("北校門口", time)]
    return {"dep_info": {"time": time, "description": desc, "dep_stop": dep, "line": line, "bus_type": bus},
            "stops_time": [{"stop": s, "arrive_time": t if len(t) == 5 else "0" + t} for s, t in stops]}


def sample(main_saturday_marked=True, extra=0):
    weekday = [run(f"{7 + i // 6}:{(i % 6) * 10:02d}", "main_red" if i % 2 else "main_green",
                   "校門" if i % 3 else "台積館") for i in range(40 + extra)]
    weekday += [
        run("8:40", "main_red", "校門", "大型巴士,週六有行駛" if main_saturday_marked else "大型巴士", "large-sized_bus"),
        run("10:55", "nanda_route_1", "校門", "週五停駛", "large-sized_bus",
            [("北校門口", "10:55"), ("台積館", "11:00"), ("南大校區校門口右側(食品路校牆邊)", "11:15")]),
        run("7:30", "nanda_route_1", "南大", "此為付費市區公車(83號公車直達兩校區)", "route_83",
            [("南大校區校門口右側(食品路校牆邊)", "07:30"), ("北校門口", "07:50")]),
        run("9:00", "nanda_route_2", "校門", " ", "large-sized_bus",
            [("北校門口", "09:00"), ("南大校區校門口右側(食品路校牆邊)", "09:20")]),
    ]
    weekend = [
        run("8:53", "main_red", "校門", "大型巴士", "large-sized_bus"),
        run("9:00", "nanda_route_1", "校門", "", "middle-sized_bus",
            [("北校門口", "09:00"), ("南大校區校門口右側(食品路校牆邊)", "09:20")]),
    ]
    routes = [
        {"direction": "往台積館 (To TSMC Building)", "duration": "2026/10/05 ~ 2026/12/24"},
        {"direction": "往南大校區 (To Nanda Campus)", "duration": "2026/10/5 ~ 2026/12/27"},
    ]
    stops = [{"name": "北校門口", "name_en": "North Main Gate", "latitude": "24.79589", "longitude": "120.99633"},
             {"name": "台積館", "name_en": "TSMC Building", "latitude": "x", "longitude": None}]
    return {"weekday": weekday, "weekend": weekend, "routes": routes, "stops": stops}


def find(doc, time, line):
    return [d for d in doc["departures"] if d["time"] == time and d["line"] == line]


# ---- turning API data into our timetable
doc = S.build(sample())
check("times get a leading zero", all(len(d["time"]) == 5 for d in doc["departures"]) and find(doc, "07:30", "route1"))
d = find(doc, "08:40", "red")[0]
check("'also on Saturdays' bus runs Mon-Sat", d["days"] == [0, 1, 2, 3, 4, 5], d)
check("large bus noted by type, not repeated as a note", d["bus"] == "large" and d["notes"] == [], d)
d = find(doc, "10:55", "route1")[0]
check("'not on Fridays' bus runs Mon-Thu", d["days"] == [0, 1, 2, 3] and d["route"] == "nanda" and d["direction"] == "up", d)
d = find(doc, "07:30", "route1")[0]
check("city bus 83 recognised; direction back from Nanda is 'down'",
      d["bus"] == "city83" and d["direction"] == "down" and d["notes"] == [], d)
check("blank note ignored", find(doc, "09:00", "route2")[0]["notes"] == [])
sat_nanda = [x for x in doc["departures"] if x["route"] == "nanda" and x["days"] == [5, 6]]
check("Nanda weekend buses run Saturday and Sunday", len(sat_nanda) == 1 and sat_nanda[0]["time"] == "09:00", sat_nanda)
check("weekend table's main bus skipped when the weekday table marks Saturday buses",
      not find(doc, "08:53", "red"))
doc2 = S.build(sample(main_saturday_marked=False))
check("...but used (Saturdays only) when nothing is marked", find(doc2, "08:53", "red")[0]["days"] == [5])
check("departures sorted by time", [x["time"] for x in doc["departures"]] == sorted(x["time"] for x in doc["departures"]))
check("valid dates per route", doc["valid"] == {"main": {"from": "2026-10-05", "to": "2026-12-24"},
                                                "nanda": {"from": "2026-10-05", "to": "2026-12-27"}}, doc["valid"])
names = {s["name"]: s for s in doc["stops"]}
check("stops listed with English names, gate first",
      doc["stops"][0]["name"] == "北校門口" and names["南大校區校門口右側(食品路校牆邊)"]["name_en"] == "Nanda Campus Gate"
      and names["北校門口"]["lat"] == 24.79589 and names["台積館"]["lat"] is None, doc["stops"])


def rejects(label, raw):
    try:
        S.build(raw)
        check(f"rejects {label}", False)
    except S.ShuttleError:
        check(f"rejects {label}", True)


rejects("too few departures", {**sample(), "weekday": sample()["weekday"][:5]})
rejects("no Nanda buses", {**sample(), "weekday": [r for r in sample()["weekday"] if "nanda" not in r["dep_info"]["line"]],
                           "weekend": []})
bad = sample()
bad["weekday"][0]["dep_info"]["time"] = "25:99"
rejects("an impossible time", bad)
bad = sample()
bad["weekday"][0]["dep_info"]["line"] = "airport"
rejects("an unknown line", bad)
bad = sample()
bad["weekday"][0]["stops_time"] = []
rejects("a bus with no stops", bad)
rejects("a schedule that isn't a list", {**sample(), "weekday": {"error": "down"}})

# ---- storing it
db = A.db
r = S.sync(db, raw=sample(), dry_run=True)
check("dry run changes nothing", r["status"] == "dry_run" and S.current(db) is None and db["shuttle_sync_runs"].count_documents({}) == 0)
r = S.sync(db, raw=sample())
stored = S.current(db)
check("sync stores the timetable", r["status"] == "ok" and stored and len(stored["departures"]) == r["departures"]
      and stored["official"]["nanda"].startswith("https://affairs.site.nthu.edu.tw"), r)
r = S.sync(db, raw={**sample(), "weekday": []})
check("bad download keeps the last good copy", r["status"] == "failed" and len(S.current(db)["departures"]) == len(stored["departures"]), r)
check("every run is logged", db["shuttle_sync_runs"].count_documents({}) == 2)
r = S.sync(db, raw=sample(extra=6))
check("good download replaces it", len(S.current(db)["departures"]) == len(stored["departures"]) + 6)

# ---- /shuttle
anon = A.app.test_client()
r = anon.get("/shuttle")
body = r.json
check("timetable is public", r.status_code == 200 and body["available"] and len(body["departures"]) > 40)
check("includes stops, valid dates, official links, sync time",
      body["stops"] and body["valid"]["main"]["to"] == "2026-12-24" and body["official"]["main"].startswith("https://")
      and body["synced_at"].endswith("+00:00"), {k: body[k] for k in ("valid", "synced_at")})
check("today is Taipei's date", body["today"] == datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d"))

# Before the first daily run, the page fetches once by itself (and not again for a while).
db["shuttle"].delete_many({})
calls = []
real_sync = shuttle.sync
shuttle.sync = lambda d: (calls.append(1), S.sync(d, raw=sample()))[1]
r = anon.get("/shuttle")
check("first visit fetches the timetable if none is stored", calls == [1] and r.json["available"])
db["shuttle"].delete_many({})
r = anon.get("/shuttle")
check("...but doesn't keep retrying on every visit", calls == [1] and r.json["available"] is False and r.json["notices"] == [])

# Two visitors at once while the first download is running: the second waits for it.
import threading  # noqa: E402
import time as _time  # noqa: E402
db["shuttle"].delete_many({})
calls.clear()
A.app.extensions["shuttle_first_sync"]["at"] = 0.0  # forget the earlier attempt
shuttle.sync = lambda d: (calls.append(1), _time.sleep(0.3), S.sync(d, raw=sample()))[2]
answers = []
threads = [threading.Thread(target=lambda: answers.append(A.app.test_client().get("/shuttle").json["available"]))
           for _ in range(2)]
for t in threads:
    t.start()
    _time.sleep(0.05)
for t in threads:
    t.join()
check("visitors arriving during the first download all get the timetable", answers == [True, True] and calls == [1],
      (answers, calls))
shuttle.sync = real_sync
S.sync(db, raw=sample())


# ---- notices
def login(email):
    _id = A.students_collection.insert_one({"name": email.split("@")[0], "email": email, "course_ids": []}).inserted_id
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = str(_id)
        s["user_email"] = email
    return c


admin = login("admin@gapp.nthu.edu.tw")
student = login("student@gapp.nthu.edu.tw")
check("/me tells the page who is an admin", admin.get("/me").json["is_admin"] is True and student.get("/me").json["is_admin"] is False)

today = datetime.now(timezone(timedelta(hours=8))).date()
day = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
notice = {"message": "No buses 12/25-12/27 (Constitution Day)", "route": "all",
          "start_date": day(1), "end_date": day(3), "no_service": True}
check("students can't post notices", student.post("/shuttle/notices", json=notice, headers=H).status_code == 403)
check("signed-out visitors can't post notices", anon.post("/shuttle/notices", json=notice, headers=H).status_code == 401)
check("notices can't be posted from another website",
      admin.post("/shuttle/notices", json=notice, headers={"Origin": "https://evil.example"}).status_code == 403)
r = admin.post("/shuttle/notices", json=notice, headers=H)
check("admin posts a notice", r.status_code == 201 and r.json["notice"]["no_service"] is True, r.json)
nid = r.json["notice"]["id"]
check("notice shows on the timetable", [n["id"] for n in anon.get("/shuttle").json["notices"]] == [nid])
for body, label in [
    ({**notice, "message": " "}, "empty message"),
    ({**notice, "route": "airport"}, "unknown route"),
    ({**notice, "start_date": "12/25"}, "badly written date"),
    ({**notice, "start_date": "2026-02-30"}, "date that doesn't exist"),
    ({**notice, "start_date": day(3), "end_date": day(1)}, "end before start"),
    ({**notice, "start_date": day(-5), "end_date": day(-1)}, "notice already over"),
]:
    check(f"rejects notice with {label}", admin.post("/shuttle/notices", json=body, headers=H).status_code == 400)
db["shuttle_notices"].insert_one({"message": "old", "route": "all", "start_date": day(-9), "end_date": day(-2)})
check("finished notices are hidden", [n["id"] for n in anon.get("/shuttle").json["notices"]] == [nid])
r = admin.post("/shuttle/notices", json={**notice, "message": "Sports Day timetable", "route": "nanda",
                                         "start_date": day(0), "end_date": day(0), "no_service": False}, headers=H)
check("a notice for today is allowed and listed first",
      r.status_code == 201 and anon.get("/shuttle").json["notices"][0]["route"] == "nanda")
check("students can't remove notices", student.delete(f"/shuttle/notices/{nid}", headers=H).status_code == 403)
check("removing a missing notice -> 404", admin.delete("/shuttle/notices/nope", headers=H).status_code == 404)
check("admin removes a notice", admin.delete(f"/shuttle/notices/{nid}", headers=H).status_code == 200
      and nid not in [n["id"] for n in anon.get("/shuttle").json["notices"]])
check("students can't force a refresh", student.post("/shuttle/sync", headers=H).status_code == 403)

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
