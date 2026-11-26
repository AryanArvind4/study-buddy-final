"""Timetable and custom events. In-memory fake database; no network."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update({"MONGO_URI": "mongodb://fake", "SECRET_KEY": "test-secret", "FLASK_ENV": "test", "MONGO_DB_NAME": "test"})

import mongomock
import pymongo

shared = mongomock.MongoClient()
pymongo.MongoClient = lambda *a, **k: shared

import app as A  # noqa: E402
from timetable import course_blocks  # noqa: E402

A.app.config["SESSION_COOKIE_SECURE"] = False
H = {"Origin": "https://studybuddynthu.org"}
results = []


def check(name, cond, detail=None):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))


# ---- turning NTHU slots into blocks
b = course_blocks([{"room": "EECS 103", "slots": ["T3", "T4", "R7"]}])
check("consecutive periods merge into one block",
      b == [{"day": 1, "start": "10:10", "end": "12:00", "periods": ["3", "4"], "room": "EECS 103"},
            {"day": 3, "start": "15:30", "end": "16:20", "periods": ["7"], "room": "EECS 103"}], b)
b = course_blocks([{"room": "A", "slots": ["M2", "M4"]}])
check("non-consecutive periods stay separate", len(b) == 2 and b[0]["end"] == "09:50" and b[1]["start"] == "11:10", b)
b = course_blocks([{"room": "A", "slots": ["W4", "Wn", "W5"]}])
check("lunch period n sits between 4 and 5", len(b) == 1 and b[0]["start"] == "11:10" and b[0]["end"] == "14:10", b)
b = course_blocks([{"room": "A", "slots": ["Sa", "Ub", "Fd"]}])
check("weekend and evening periods", [(x["day"], x["start"]) for x in b] == [(4, "21:30"), (5, "18:30"), (6, "19:30")], b)
check("no schedule -> no blocks", course_blocks(None) == [] and course_blocks([{"room": "X", "slots": []}]) == [])

# ---- data
A.db["meta"].insert_one({"_id": "courses", "current_semester": "11510"})
A.courses_collection.insert_many([
    {"科號": "11510CS  235100", "課程中文名稱": "資料結構", "課程英文名稱": "Data Structures", "semester": "11510",
     "credits": 3.0, "teachers": [{"zh": "王", "en": "WANG"}], "language": "中",
     "schedule": [{"room": "EECS 103", "slots": ["T3", "T4"]}, {"room": "EECS 104", "slots": ["R5"]}]},
    {"科號": "11510CS  999900", "課程中文名稱": "專題", "課程英文名稱": "Project", "semester": "11510",
     "credits": 2.0, "schedule": []},
    {"科號": "11410CS  235100", "課程中文名稱": "舊資料結構", "課程英文名稱": "Old DS", "semester": "11410",
     "schedule": [{"room": "X", "slots": ["M1"]}]},
])


def make_user(name, courses):
    _id = A.students_collection.insert_one({
        "name": name, "email": f"{name.lower()}@gapp.nthu.edu.tw", "college": "College of Science",
        "department": "Department of Mathematics", "course_ids": courses,
        "study_spots": ["Library"], "study_times": ["Evening (6-9 PM)"]}).inserted_id
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = str(_id)
    return _id, c


A._semester_cache["at"] = 0
alice, ca = make_user("Alice", ["11510CS  235100", "11510CS  999900", "11410CS  235100", "Reading club"])
bob, cb = make_user("Bob", [])

r = ca.get("/timetable")
t = r.json
check("timetable loads", r.status_code == 200 and t["semester"] == "11510")
check("course with times appears with blocks", len(t["courses"]) == 1 and len(t["courses"][0]["blocks"]) == 2
      and t["courses"][0]["teachers"][0]["en"] == "WANG", t["courses"])
names = [c["name_zh"] for c in t["unscheduled"]]
check("courses without times listed separately (official + hand-typed)", "專題" in names and "Reading club" in names, names)
check("last semester's course left out", all("Old" not in (c["name_en"] or "") for c in t["courses"] + t["unscheduled"]))
check("period table included", len(t["periods"]) == 14 and t["periods"][0] == {"code": "1", "start": "08:00", "end": "08:50"})
check("anonymous users can't see timetables", A.app.test_client().get("/timetable").status_code == 401)

# ---- events
ev = {"title": "Badminton club", "days": [0, 2], "start": "18:30", "end": "20:00", "location": "Gym", "color": "emerald"}
r = ca.post("/events", json=ev, headers=H)
check("add event", r.status_code == 201 and r.json["event"]["days"] == [0, 2], r.json)
eid = r.json["event"]["id"]
check("event shows in timetable", any(e["id"] == eid for e in ca.get("/timetable").json["events"]))
check("other students don't see it", cb.get("/timetable").json["events"] == [])
bad = [
    ({**ev, "title": "  "}, "empty name"),
    ({**ev, "days": []}, "no days"),
    ({**ev, "days": [7]}, "day out of range"),
    ({**ev, "days": ["Mon"]}, "day not a number"),
    ({**ev, "start": "25:00"}, "invalid time"),
    ({**ev, "start": "9:30"}, "time without leading zero"),
    ({**ev, "start": "20:00", "end": "19:00"}, "end before start"),
    ({**ev, "start": "05:00"}, "before 06:00"),
    ({**ev, "color": "<script>"}, "unknown colour"),
]
for body, label in bad:
    check(f"rejects {label}", ca.post("/events", json=body, headers=H).status_code == 400)
r = ca.patch(f"/events/{eid}", json={"end": "21:00", "title": "Badminton"}, headers=H)
check("edit event", r.status_code == 200 and r.json["event"]["end"] == "21:00" and r.json["event"]["title"] == "Badminton")
check("edit can't make end before start", ca.patch(f"/events/{eid}", json={"end": "17:00"}, headers=H).status_code == 400)
check("someone else can't edit it", cb.patch(f"/events/{eid}", json={"title": "x"}, headers=H).status_code == 404)
check("someone else can't delete it", cb.delete(f"/events/{eid}", headers=H).status_code == 404)
check("bad id -> 404", ca.patch("/events/nope", json={"title": "x"}, headers=H).status_code == 404)
check("delete event", ca.delete(f"/events/{eid}", headers=H).status_code == 200 and ca.get("/timetable").json["events"] == [])

for i in range(60):
    ca.post("/events", json={**ev, "title": f"E{i}"}, headers=H)
check("event limit enforced", ca.post("/events", json=ev, headers=H).status_code == 400)

# ---- PATCH works from the website and is blocked from other sites
r = ca.options("/events/x", headers={**H, "Access-Control-Request-Method": "PATCH"})
check("browsers may send PATCH from the website", "PATCH" in r.headers.get("Access-Control-Allow-Methods", ""))
r = ca.patch(f"/events/{eid}", json={"title": "x"}, headers={"Origin": "https://evil.example"})
check("PATCH from another website blocked", r.status_code == 403)

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
