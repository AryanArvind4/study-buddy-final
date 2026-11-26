"""Personal timetable: the student's courses (from NTHU course data) plus their own weekly events."""
import re
from datetime import datetime, timezone

from bson import ObjectId
from flask import Blueprint, jsonify, session

# NTHU class periods (registrar's standard schedule). "d" is not on the published
# table; it follows the evening pattern (a 18:30, b 19:30, c 20:30).
PERIODS = [
    ("1", "08:00", "08:50"), ("2", "09:00", "09:50"), ("3", "10:10", "11:00"), ("4", "11:10", "12:00"),
    ("n", "12:10", "13:00"), ("5", "13:20", "14:10"), ("6", "14:20", "15:10"), ("7", "15:30", "16:20"),
    ("8", "16:30", "17:20"), ("9", "17:30", "18:20"), ("a", "18:30", "19:20"), ("b", "19:30", "20:20"),
    ("c", "20:30", "21:20"), ("d", "21:30", "22:20"),
]
PERIOD_TIMES = {p: (start, end) for p, start, end in PERIODS}
# NTHU day letters -> 0=Monday ... 6=Sunday
DAYS = {"M": 0, "T": 1, "W": 2, "R": 3, "F": 4, "S": 5, "U": 6}
SLOT_RE = re.compile(r"[MTWRFSU][1-9abcdn]")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
COLORS = {"indigo", "violet", "sky", "emerald", "amber", "rose", "slate"}
MAX_EVENTS = 60
EARLIEST, LATEST = "06:00", "23:59"


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def course_blocks(schedule):
    """Stored schedule [{room, slots:['T3','T4']}] -> blocks merged into continuous runs per day.

    T3 + T4 in the same room become one block 10:10-12:00.
    """
    blocks = []
    for entry in schedule or []:
        room = entry.get("room", "")
        by_day = {}
        for slot in entry.get("slots", []):
            if SLOT_RE.fullmatch(slot) and slot[1] in PERIOD_TIMES:
                by_day.setdefault(DAYS[slot[0]], []).append(slot[1])
        order = [p for p, _, _ in PERIODS]
        for day, periods in by_day.items():
            periods = sorted(set(periods), key=order.index)
            run = [periods[0]]
            for p in periods[1:]:
                if order.index(p) == order.index(run[-1]) + 1:
                    run.append(p)
                else:
                    blocks.append(_block(day, run, room))
                    run = [p]
            blocks.append(_block(day, run, room))
    return sorted(blocks, key=lambda b: (b["day"], b["start"]))


def _block(day, run, room):
    return {
        "day": day,
        "start": PERIOD_TIMES[run[0]][0],
        "end": PERIOD_TIMES[run[-1]][1],
        "periods": run,
        "room": room,
    }


def init_timetable(app, db, *, login_required, json_body, get_str, parse_object_id,
                   get_current_semester, current_courses):
    students = db["students"]
    courses = db["courses"]
    events = db["timetable_events"]
    try:
        events.create_index([("owner_id", 1)])
    except Exception as e:
        print(f"⚠️ Could not create timetable index: {e}")

    bp = Blueprint("timetable", __name__)

    def me():
        return ObjectId(session["user_id"])

    def error(message, status=400):
        return jsonify({"error": message}), status

    def serialize_event(e):
        return {
            "id": str(e["_id"]),
            "title": e["title"],
            "days": e["days"],
            "start": e["start"],
            "end": e["end"],
            "location": e.get("location", ""),
            "note": e.get("note", ""),
            "color": e.get("color", "slate"),
        }

    def validate_event(data, partial=False):
        """Return (fields, error_message)."""
        fields = {}
        if not partial or "title" in data:
            title = " ".join(get_str(data, "title", 60).split())
            if not title:
                return None, "Give the event a name"
            fields["title"] = title
        if not partial or "days" in data:
            days = data.get("days")
            if not isinstance(days, list) or not days or not all(isinstance(d, int) and 0 <= d <= 6 for d in days):
                return None, "Pick at least one day"
            fields["days"] = sorted(set(days))
        for key in ("start", "end"):
            if not partial or key in data:
                value = get_str(data, key, 5)
                if not TIME_RE.match(value):
                    return None, "Times must look like 09:30"
                fields[key] = value
        start = fields.get("start")
        end = fields.get("end")
        if start and end:
            if to_minutes(end) <= to_minutes(start):
                return None, "The end time must be after the start time"
            if to_minutes(start) < to_minutes(EARLIEST):
                return None, f"Events can start from {EARLIEST}"
        if "location" in data:
            fields["location"] = get_str(data, "location", 80)
        if "note" in data:
            fields["note"] = get_str(data, "note", 300)
        if "color" in data:
            color = get_str(data, "color", 20)
            if color not in COLORS:
                return None, "Unknown colour"
            fields["color"] = color
        return fields, None

    @bp.route("/timetable", methods=["GET"])
    @login_required
    def get_timetable():
        uid = me()
        user = students.find_one({"_id": uid}, {"course_ids": 1})
        if not user:
            return error("Student not found", 404)
        semester = get_current_semester()
        picked = current_courses(user.get("course_ids"), semester)
        found = {c["科號"]: c for c in courses.find({"科號": {"$in": picked}})} if picked else {}
        scheduled, unscheduled = [], []
        for code in picked:
            c = found.get(code)
            item = {
                "code": code if c else "",
                "name_en": (c or {}).get("課程英文名稱", ""),
                "name_zh": (c or {}).get("課程中文名稱", "") if c else code,
                "credits": (c or {}).get("credits"),
                "teachers": (c or {}).get("teachers", []),
                "language": (c or {}).get("language", ""),
                "blocks": course_blocks((c or {}).get("schedule")),
            }
            (scheduled if item["blocks"] else unscheduled).append(item)
        evs = [serialize_event(e) for e in events.find({"owner_id": uid}).sort("start", 1)]
        return jsonify({
            "semester": semester,
            "periods": [{"code": p, "start": s, "end": e} for p, s, e in PERIODS],
            "courses": scheduled,
            "unscheduled": unscheduled,
            "events": evs,
        })

    @bp.route("/events", methods=["POST"])
    @login_required
    def create_event():
        uid = me()
        if events.count_documents({"owner_id": uid}) >= MAX_EVENTS:
            return error(f"You can have up to {MAX_EVENTS} events")
        fields, msg = validate_event(json_body())
        if msg:
            return error(msg)
        doc = {"color": "slate", "location": "", "note": "", **fields,
               "owner_id": uid, "created_at": now(), "updated_at": now()}
        doc["_id"] = events.insert_one(doc).inserted_id
        return jsonify({"event": serialize_event(doc)}), 201

    def own_event(event_id):
        oid = parse_object_id(event_id)
        return events.find_one({"_id": oid, "owner_id": me()}) if oid else None

    @bp.route("/events/<event_id>", methods=["PATCH"])
    @login_required
    def update_event(event_id):
        doc = own_event(event_id)
        if not doc:
            return error("Event not found", 404)
        data = json_body()
        fields, msg = validate_event(data, partial=True)
        if msg:
            return error(msg)
        start = fields.get("start", doc["start"])
        end = fields.get("end", doc["end"])
        if to_minutes(end) <= to_minutes(start):
            return error("The end time must be after the start time")
        fields["updated_at"] = now()
        events.update_one({"_id": doc["_id"]}, {"$set": fields})
        return jsonify({"event": serialize_event(events.find_one({"_id": doc["_id"]}))})

    @bp.route("/events/<event_id>", methods=["DELETE"])
    @login_required
    def delete_event(event_id):
        doc = own_event(event_id)
        if not doc:
            return error("Event not found", 404)
        events.delete_one({"_id": doc["_id"]})
        return jsonify({"ok": True})

    app.register_blueprint(bp)
