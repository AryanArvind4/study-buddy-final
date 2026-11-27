"""Campus shuttle timetable (/shuttle) and admin service notices."""
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, session

from shuttle_sync import OFFICIAL_PAGES, current, sync

TAIPEI = timezone(timedelta(hours=8))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ROUTES = ("all", "main", "nanda")
MAX_NOTICES = 20


def taipei_today():
    return datetime.now(TAIPEI).strftime("%Y-%m-%d")


def init_shuttle(app, db, *, login_required, json_body, get_str, parse_object_id, is_admin):
    notices = db["shuttle_notices"]
    bp = Blueprint("shuttle", __name__)
    first_sync = {"at": 0.0, "lock": threading.Lock()}
    app.extensions["shuttle_first_sync"] = first_sync  # lets tests reset the timer

    def error(message, status=400):
        return jsonify({"error": message}), status

    def serialize_notice(n):
        return {
            "id": str(n["_id"]),
            "message": n["message"],
            "route": n.get("route", "all"),
            "start_date": n["start_date"],
            "end_date": n["end_date"],
            "no_service": bool(n.get("no_service")),
        }

    def active_notices():
        found = notices.find({"end_date": {"$gte": taipei_today()}}).sort("start_date", 1).limit(MAX_NOTICES)
        return [serialize_notice(n) for n in found]

    def schedule():
        doc = current(db)
        # Before the daily job has ever run (e.g. right after deploying), fetch once now.
        # At most one try per 10 minutes per server process, so a broken API can't slow every page.
        # Visitors who arrive during that fetch wait for it rather than seeing "not available".
        if not doc and first_sync["lock"].acquire(timeout=30):
            try:
                doc = current(db)
                if not doc and time.time() - first_sync["at"] > 600:
                    first_sync["at"] = time.time()
                    sync(db)
                    doc = current(db)
            finally:
                first_sync["lock"].release()
        return doc

    @bp.route("/shuttle", methods=["GET"])
    def get_shuttle():
        doc = schedule()
        body = {
            "available": bool(doc),
            "official": OFFICIAL_PAGES,
            "notices": active_notices(),
            "today": taipei_today(),
        }
        if doc:
            body.update({
                "departures": doc["departures"],
                "stops": doc["stops"],
                "valid": doc.get("valid") or {},
                "synced_at": doc["synced_at"].replace(tzinfo=timezone.utc).isoformat(),
            })
        return jsonify(body)

    @bp.route("/shuttle/notices", methods=["POST"])
    @login_required
    def add_notice():
        if not is_admin():
            return error("Admin access required", 403)
        data = json_body()
        message = " ".join(get_str(data, "message", 200).split())
        route = get_str(data, "route", 10) or "all"
        start, end = get_str(data, "start_date", 10), get_str(data, "end_date", 10)
        if not message:
            return error("Write the notice")
        if route not in ROUTES:
            return error("Unknown route")
        if not DATE_RE.match(start) or not DATE_RE.match(end):
            return error("Dates must look like 2026-12-25")
        try:
            datetime.strptime(start, "%Y-%m-%d")
            datetime.strptime(end, "%Y-%m-%d")
        except ValueError:
            return error("That date doesn't exist")
        if end < start:
            return error("The end date must be on or after the start date")
        if end < taipei_today():
            return error("That notice would already be over")
        if notices.count_documents({"end_date": {"$gte": taipei_today()}}) >= MAX_NOTICES:
            return error(f"At most {MAX_NOTICES} notices at a time")
        doc = {
            "message": message, "route": route, "start_date": start, "end_date": end,
            "no_service": bool(data.get("no_service")),
            "created_by": session.get("user_email"), "created_at": datetime.now(timezone.utc).replace(tzinfo=None),
        }
        doc["_id"] = notices.insert_one(doc).inserted_id
        return jsonify({"notice": serialize_notice(doc)}), 201

    @bp.route("/shuttle/notices/<notice_id>", methods=["DELETE"])
    @login_required
    def delete_notice(notice_id):
        if not is_admin():
            return error("Admin access required", 403)
        oid = parse_object_id(notice_id)
        if not oid or not notices.delete_one({"_id": oid}).deleted_count:
            return error("Notice not found", 404)
        return jsonify({"message": "Notice removed"})

    @bp.route("/shuttle/sync", methods=["POST"])
    @login_required
    def sync_now():
        """Admin-only refresh (it also runs daily by itself)."""
        if not is_admin():
            return error("Admin access required", 403)
        result = sync(db)
        keys = ("status", "departures", "main", "nanda", "valid", "error")
        return jsonify({k: result[k] for k in keys if k in result}), (200 if result["status"] == "ok" else 502)

    app.register_blueprint(bp)
