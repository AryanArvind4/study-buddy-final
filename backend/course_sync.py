"""Keep the course list in sync with NTHU's official open course data.

Runs from the command line (daily, via .github/workflows/sync-courses.yml) and
from the admin-only /update_courses_from_nthu endpoint. It never deletes
courses, because student profiles refer to them by code.

    python course_sync.py              # sync the database named in MONGO_DB_NAME (default study_partner)
    python course_sync.py --dry-run    # download and check the feed, change nothing
    python course_sync.py --db study_partner_dev

Course codes start with the semester, e.g. 11510 = academic year 115, fall
(10 = fall, 20 = spring). The newest semester in the database is "current":
search only shows its courses and matching only counts them.
"""
import argparse
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone

import requests
from pymongo import UpdateOne

FEED_URL = "https://www.ccxp.nthu.edu.tw/ccxp/INQUIRE/JH/OPENDATA/open_course_data.json"
MIN_COURSES = 1000          # a real semester has ~3,000; fewer means a broken download
MIN_VALID_SHARE = 0.95      # this share of rows must look like courses
SEMESTER_RE = re.compile(r"^\d{5}")
META_ID = "courses"


class FeedError(Exception):
    """The downloaded feed doesn't look like a real course list. Nothing was changed."""


def semester_of(code):
    """'11510CS 235100' -> '11510'; codes typed by hand have no semester -> None."""
    if isinstance(code, str) and SEMESTER_RE.match(code):
        return code[:5]
    return None


def fetch_feed(url=FEED_URL, timeout=60):
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    resp.encoding = "utf-8-sig"
    return resp.json()


def _clean(value):
    return value.strip() if isinstance(value, str) else ""


def _lines(value):
    return [line for line in (_clean(value).replace("\r", "").split("\n")) if line.strip()]


def normalize(row):
    """One feed row -> the course document we store, or None if it isn't usable."""
    if not isinstance(row, dict):
        return None
    code = _clean(row.get("科號"))
    name_zh = _clean(row.get("課程中文名稱"))
    if not code or not name_zh or not semester_of(code):
        return None
    schedule = []
    for line in _lines(row.get("教室與上課時間")):
        room, _, slots = line.partition("\t")
        slot_list = re.findall(r"[MTWRFSU][1-9abcdn]", slots.strip())
        schedule.append({"room": room.strip(), "slots": slot_list})
    teachers = []
    for line in _lines(row.get("授課教師")):
        zh, _, en = line.partition("\t")
        teachers.append({"zh": zh.strip(), "en": en.strip()})
    try:
        credits = float(_clean(row.get("學分數")) or 0)
    except ValueError:
        credits = None
    return {
        # Field names kept in Chinese because search and name lookups use them.
        "科號": code,
        "課程中文名稱": name_zh,
        "課程英文名稱": _clean(row.get("課程英文名稱")),
        "semester": semester_of(code),
        "credits": credits,
        "language": _clean(row.get("授課語言")),
        "teachers": teachers,
        "schedule": schedule,
        "cancelled": bool(_clean(row.get("停開註記"))),
    }


def validate(rows):
    """Check the feed and return (semester, documents). Raises FeedError if it looks wrong."""
    if not isinstance(rows, list):
        raise FeedError("Feed is not a list of courses")
    docs = [d for d in (normalize(r) for r in rows) if d]
    if len(docs) < MIN_COURSES:
        raise FeedError(f"Only {len(docs)} usable courses (expected at least {MIN_COURSES})")
    if len(docs) < MIN_VALID_SHARE * len(rows):
        raise FeedError(f"Only {len(docs)} of {len(rows)} rows look like courses")
    semesters = Counter(d["semester"] for d in docs)
    semester, count = semesters.most_common(1)[0]
    if count < MIN_VALID_SHARE * len(docs):
        raise FeedError(f"Feed mixes semesters: {dict(semesters)}")
    # Keep only the main semester's rows; de-duplicate codes (last one wins).
    unique = {d["科號"]: d for d in docs if d["semester"] == semester}
    return semester, list(unique.values())


def current_semester(db):
    meta = db["meta"].find_one({"_id": META_ID}) or {}
    return meta.get("current_semester")


def sync(db, rows=None, dry_run=False, source=FEED_URL):
    """Download (unless rows are given), check, and upsert courses. Returns a summary dict."""
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    summary = {"started_at": started, "source": source, "dry_run": dry_run}
    try:
        if rows is None:
            rows = fetch_feed(source)
        semester, docs = validate(rows)
        previous = current_semester(db)
        if previous and semester < previous:
            raise FeedError(f"Feed is for {semester}, older than the current {previous}; not rolling back")
        summary.update({"semester": semester, "courses_in_feed": len(docs), "previous_semester": previous})
        if dry_run:
            summary["status"] = "dry_run"
            return summary

        ops = [
            UpdateOne(
                {"科號": d["科號"]},
                {"$set": {**d, "last_seen_at": started}, "$setOnInsert": {"created_at": started}},
                upsert=True,
            )
            for d in docs
        ]
        result = db["courses"].bulk_write(ops, ordered=False)
        db["courses"].create_index("科號")
        db["courses"].create_index("semester")
        db["meta"].update_one(
            {"_id": META_ID},
            {"$set": {"current_semester": semester, "last_sync_at": started, "courses_in_feed": len(docs)}},
            upsert=True,
        )
        summary.update({
            "status": "ok",
            "new_courses": result.upserted_count,
            "updated_courses": result.modified_count,
            "new_semester": previous != semester,
        })
        return summary
    except (FeedError, requests.RequestException, ValueError) as e:
        summary.update({"status": "failed", "error": f"{type(e).__name__}: {e}"})
        return summary
    finally:
        summary["finished_at"] = datetime.now(timezone.utc).replace(tzinfo=None)
        if not dry_run:
            db["course_sync_runs"].insert_one({k: v for k, v in summary.items()})
            summary.pop("_id", None)


def _main():
    parser = argparse.ArgumentParser(description="Sync courses from NTHU's open course data")
    parser.add_argument("--dry-run", action="store_true", help="download and check only; change nothing")
    parser.add_argument("--db", help="database name (default: MONGO_DB_NAME or study_partner)")
    args = parser.parse_args()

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

    result = sync(db, dry_run=args.dry_run)
    print(f"Database: {db_name}")
    for key in ("status", "semester", "previous_semester", "courses_in_feed", "new_courses",
                "updated_courses", "new_semester", "error"):
        if key in result:
            print(f"  {key}: {result[key]}")
    sys.exit(0 if result["status"] in ("ok", "dry_run") else 1)


if __name__ == "__main__":
    _main()
