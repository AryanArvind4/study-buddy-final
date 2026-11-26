"""Course sync: feed checks, semester rollover, and its effect on search, matching and /me.

Runs on an in-memory fake database with made-up feeds; never touches the network or MongoDB.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update({"MONGO_URI": "mongodb://fake", "SECRET_KEY": "test-secret", "FLASK_ENV": "test",
                   "MONGO_DB_NAME": "test", "ADMIN_EMAILS": "admin@gapp.nthu.edu.tw"})

import mongomock
import pymongo

shared = mongomock.MongoClient()
pymongo.MongoClient = lambda *a, **k: shared


def _bulk_write(self, ops, ordered=True):
    """mongomock can't run newer pymongo batch updates; apply them one by one (tests only)."""
    from types import SimpleNamespace
    upserted = modified = 0
    for op in ops:
        r = self.update_one(op._filter, op._doc, upsert=op._upsert)
        upserted += 1 if r.upserted_id is not None else 0
        modified += r.modified_count
    return SimpleNamespace(upserted_count=upserted, modified_count=modified)


mongomock.collection.Collection.bulk_write = _bulk_write

import app as A  # noqa: E402
import course_sync  # noqa: E402

A.app.config["SESSION_COOKIE_SECURE"] = False
H = {"Origin": "https://studybuddynthu.org"}
results = []


def check(name, cond, detail=None):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))


def feed(semester, n=1200, extra=()):
    rows = [{
        "科號": f"{semester}CS  {i:06d}",
        "課程中文名稱": f"課程{i}",
        "課程英文名稱": f"Course {i}",
        "學分數": "3",
        "授課語言": "中",
        "停開註記": "",
        "教室與上課時間": "EECS台達103\tT3T4\nEECS台達104\tR5\n",
        "授課教師": "王小明\tWANG, XIAO-MING\n",
    } for i in range(n)]
    return rows + list(extra)


db = A.db

# ---- feed checks (nothing changes when a check fails)
check("rejects non-list feed", course_sync.sync(db, rows={"x": 1})["status"] == "failed")
check("rejects a feed that is too small", "expected at least" in course_sync.sync(db, rows=feed("11410", n=50)).get("error", ""))
mixed = feed("11410", n=700) + feed("11510", n=700)
check("rejects a feed mixing semesters", "mixes semesters" in course_sync.sync(db, rows=mixed).get("error", ""))
garbage = feed("11410", n=1100) + [{"foo": "bar"}] * 200
check("rejects a feed with many broken rows", course_sync.sync(db, rows=garbage)["status"] == "failed")
check("failed runs changed nothing", db["courses"].count_documents({}) == 0 and course_sync.current_semester(db) is None)
check("failed runs are logged", db["course_sync_runs"].count_documents({"status": "failed"}) == 4)
r = course_sync.sync(db, rows=feed("11410"), dry_run=True)
check("dry run checks but changes nothing", r["status"] == "dry_run" and db["courses"].count_documents({}) == 0)

# ---- first sync
r = course_sync.sync(db, rows=feed("11410"))
check("first sync adds all courses", r["status"] == "ok" and r["new_courses"] == 1200, r)
check("current semester recorded", course_sync.current_semester(db) == "11410")
doc = db["courses"].find_one({"科號": "11410CS  000001"})
check("course details stored", doc["semester"] == "11410" and doc["credits"] == 3.0
      and doc["schedule"] == [{"room": "EECS台達103", "slots": ["T3", "T4"]}, {"room": "EECS台達104", "slots": ["R5"]}]
      and doc["teachers"] == [{"zh": "王小明", "en": "WANG, XIAO-MING"}], doc)
r = course_sync.sync(db, rows=feed("11410"))
check("running again adds no duplicates", r["new_courses"] == 0 and db["courses"].count_documents({}) == 1200)

# ---- students on the old semester
def make_user(name, courses):
    _id = A.students_collection.insert_one({
        "name": name, "email": f"{name.lower()}@gapp.nthu.edu.tw", "college": "College of Science",
        "department": "Department of Mathematics", "course_ids": courses,
        "study_spots": ["Library"], "study_times": ["Evening (6-9 PM)"], "email_verified": True}).inserted_id
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = str(_id)
        s["user_email"] = f"{name.lower()}@gapp.nthu.edu.tw"
    return _id, c

old = "11410CS  000001"
alice, ca = make_user("Alice", [old, "My reading group"])
bob, cb = make_user("Bob", [old])
A._semester_cache["at"] = 0
r = ca.get("/get_matches")
bob_m = [m for m in r.json["matches"] if m["student_id"] == str(bob)][0]
check("same-semester courses match", old in bob_m["shared_courses"], bob_m)
check("no banner while courses are current", ca.get("/me").json["needs_course_update"] is False)

# ---- rollover to a new semester
r = course_sync.sync(db, rows=feed("11510", n=1300))
check("new semester synced", r["status"] == "ok" and r["new_semester"] is True and r["previous_semester"] == "11410", r)
check("old courses kept (profiles refer to them)", db["courses"].count_documents({"semester": "11410"}) == 1200)
check("current semester moved forward", course_sync.current_semester(db) == "11510")
r = course_sync.sync(db, rows=feed("11410"))
check("never rolls back to an older semester", r["status"] == "failed" and "not rolling back" in r["error"])

A._semester_cache["at"] = 0
r = ca.get("/search_courses?q=Course 1")
codes = [c["code"] for c in r.json["courses"]]
check("search only shows the current semester", codes and all(c.startswith("11510") for c in codes), codes[:3])
r = ca.get("/get_matches")
bob_m = [m for m in r.json["matches"] if m["student_id"] == str(bob)][0]
check("last semester's courses no longer count for matching", old not in bob_m["shared_courses"], bob_m)
me = ca.get("/me").json
check("/me reports the new semester", me["current_semester"] == "11510")
check("banner shown when all official courses are old", me["needs_course_update"] is True)
check("options include the current semester", ca.get("/get_options").json["current_semester"] == "11510")
new = "11510CS  000002"
r = ca.put("/update_profile", json={"course_ids": [new]}, headers=H)
check("banner gone after picking a current course", r.status_code == 200 and ca.get("/me").json["needs_course_update"] is False)
_, cc = make_user("Carol", ["Hand-typed course only"])
check("no banner for hand-typed courses", cc.get("/me").json["needs_course_update"] is False)

# ---- admin endpoint uses the same sync
r = ca.post("/update_courses_from_nthu", headers=H)
check("course sync endpoint is admin only", r.status_code == 403)
admin_id, cadmin = make_user("Admin", [new])
course_sync.fetch_feed = lambda *a, **k: feed("11510", n=1300)
r = cadmin.post("/update_courses_from_nthu", headers=H)
check("admin can run the sync", r.status_code == 200 and r.json["status"] == "ok" and r.json["semester"] == "11510", r.json)
course_sync.fetch_feed = lambda *a, **k: []
r = cadmin.post("/update_courses_from_nthu", headers=H)
check("admin sync reports a bad feed without changing data", r.status_code == 502 and r.json["status"] == "failed"
      and db["courses"].count_documents({"semester": "11510"}) == 1300)

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
