"""The tracker for AI tools: a Model Context Protocol server at /mcp (Streamable HTTP, JSON replies).

Clients send `Authorization: Bearer` with MCP_TOKEN, if one is set, or a token from connecting (connect.py).
"""
import hmac
import json
from datetime import date, datetime

from flask import Blueprint, abort, current_app, request, url_for

from . import connect, training, updates
from .db import get_db
from .models import AREAS, CARDIO, RANGES, REPS, Entry, Exercise, SavedWorkout, Workout
from .training import Problem

bp = Blueprint("mcp", __name__)
VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
INSTRUCTIONS = (
    "One person's gym workouts. Exercises belong to muscle groups. Saved workouts are lists of exercises to load "
    "and do again, each with an optional target of sets and reps, like 3 × 8–10: when the person names one, start it with saved_workout_id. A workout has a focus (general "
    "areas, like Chest or Arms), can start with cardio (log_cardio, just the type and the minutes) and has "
    "a list of exercises; each is logged once, with its rep range (high, medium or low reps) "
    "and the heaviest weight in kilograms, and optionally a 1 rep max. The sets done aren't recorded. One workout is under way at a time: "
    "start_workout, log_exercise for each, then finish_workout. Personal bests are the heaviest weight in each "
    "rep range and the heaviest 1 rep max. The app itself can be updated with update_app; its Updates page is "
    "under Extra in the app, at the address get_update_status gives. Ask before deleting or changing anything the person didn't ask you to."
)


def _found(db, model, row_id, what: str):
    row = db.get(model, row_id)
    if row is None or getattr(row, "hidden", False):
        raise Problem(f"There's no {what} with the id {row_id}.")
    return row


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        raise Problem("The date must look like 2027-03-31.") from None


def _past_day(text: str | None) -> date | None:
    day = _day(text)
    if day and day > training.today():
        raise Problem("The date can't be in the future.")
    return day


def _exercise(e: Exercise) -> dict:
    return {"exercise_id": e.id, "name": e.name, "muscle_groups": [g.name for g in e.groups], "key_exercise": e.key,
            "weight_increment_kg": e.increment, "note": e.note}


def _workout(w: Workout) -> dict:
    return {"workout_id": w.id, "date": w.date.isoformat(), "name": w.name, "focus": w.focus, "finished": w.finished,
            "cardio": {"type": w.cardio, "minutes": w.cardio_minutes} if w.cardio_minutes else None,
            "exercises": [{"exercise_id": e.exercise_id, "name": e.exercise.name, "note": e.exercise.note, "done": e.done,
                           "target": e.target or None, "rep_range": e.rep_range, "max_weight_kg": e.weight,
                           "one_rep_max_kg": e.one_rep_max} for e in w.entries]}


def _saved(s: SavedWorkout) -> dict:
    return {"saved_workout_id": s.id, "name": s.name, "focus": s.focus, "archived": s.archived,
            "last_used": s.last_used.isoformat() if s.last_used else None,
            "exercises": [{"exercise_id": e.id, "name": e.name, "target": s.targets[e.id] or None} for e in s.exercises]}


def _targets(args) -> dict[int, str]:
    return {t.get("exercise_id"): training.target(t.get("sets"), t.get("reps_from"), t.get("reps_to"))
            for t in args.get("targets") or []}


def _bests(best: dict) -> dict:
    return {**{f"{r}_reps_kg": best.get(r) for r in RANGES}, "one_rep_max_kg": best.get("1rm")}


def _which(db, args) -> Workout:
    """The workout asked for, or the one under way."""
    if args.get("workout_id") is not None:
        return _found(db, Workout, args["workout_id"], "workout")
    workout = training.active(db)
    if workout is None:
        raise Problem("There's no workout under way. Give a workout_id, or start one.")
    return workout


def _entry(workout: Workout, exercise_id: int) -> Entry:
    for e in workout.entries:
        if e.exercise_id == exercise_id:
            return e
    raise Problem("That exercise isn't in the workout. Add it with add_workout_exercises.")


# ---------- tools: one for everything the app's pages do ----------

def list_exercises(db, args):
    group = (args.get("muscle_group") or "").casefold()
    rows = [(e, n) for e, n in training.exercises(db) if not group or group in [g.name.casefold() for g in e.groups]]
    return {"muscle_groups": training.group_choices(db),
            "exercises": [{**_exercise(e), "times_done": n} for e, n in rows]}


def add_exercises(db, args):
    return {"added": [_exercise(training.save_exercise(db, None, x.get("name"), x.get("muscle_groups") or [],
                                                      x.get("weight_increment_kg")))
                      for x in args["exercises"]]}


def update_exercise(db, args):
    e = _found(db, Exercise, args["exercise_id"], "exercise")
    training.save_exercise(db, e, args.get("name", e.name), args.get("muscle_groups", [g.name for g in e.groups]),
                           args.get("weight_increment_kg"))
    if "note" in args:
        training.save_note(e, args["note"])
    if "key_exercise" in args:
        e.key = args["key_exercise"]
    return _exercise(e)


def delete_exercise(db, args):
    e = _found(db, Exercise, args["exercise_id"], "exercise")
    saved = training.saved_with(db, e)
    training.delete_exercise(db, e)
    return {"deleted": e.name, "taken_out_of": saved}


def list_workouts(db, args):
    found = training.finished(db)
    since, until = _day(args.get("from_date")), _day(args.get("to_date"))
    found = [w for w in found if (not since or w.date >= since) and (not until or w.date <= until)]
    under_way = training.active(db)
    return {"under_way": _workout(under_way) if under_way else None, "finished_count": len(found),
            "finished": [_workout(w) for w in found[:max(1, args.get("limit", 20))]]}


def get_workout(db, args):
    w = _which(db, args)
    best = training.bests(db, [e.exercise_id for e in w.entries])
    last = training.earlier(db, w)[0]
    out = _workout(w)
    for e in out["exercises"]:
        e["last_time"] = {f"{r}_reps_kg": last.get(e["exercise_id"], {}).get(r) for r in RANGES}
        e["personal_bests"] = _bests(best.get(e["exercise_id"], {}))
    return out


def start_workout(db, args):
    ids, focus = args.get("exercise_ids") or [], training.focus_text(db, args.get("focus") or [])
    saved, targets = None, {}
    if args.get("saved_workout_id") is not None:
        saved = _found(db, SavedWorkout, args["saved_workout_id"], "saved workout")
        leave_out = args.get("leave_out") or []
        ids = [e.id for e in saved.exercises if e.id not in leave_out] + ids
        focus = focus or saved.focus
    if args.get("repeat_workout_id") is not None:
        before = _found(db, Workout, args["repeat_workout_id"], "workout")
        ids = [e.exercise_id for e in (before.done or before.entries) if not e.exercise.hidden] + ids
        focus = focus or before.focus
        targets = {e.exercise_id: e.target for e in before.entries}
        targets.update(saved.targets if saved else {})
    given = _targets(args)
    if set(given) - set(ids):
        raise Problem("There's a target for an exercise that isn't in the workout.")
    return _workout(training.start(db, ids, focus, _past_day(args.get("date")), saved, {**targets, **given}))


def add_workout_exercises(db, args):
    w = _which(db, args)
    training.add_exercises(db, w, args["exercise_ids"])
    return _workout(w)


def order_workout_exercises(db, args):
    w = _which(db, args)
    if sorted(args["exercise_ids"]) != sorted(e.exercise_id for e in w.entries):
        raise Problem("Give every exercise in the workout once, in the order wanted.")
    training.put_in_order(db, w, args["exercise_ids"])
    return _workout(w)


def remove_workout_exercise(db, args):
    w = _which(db, args)
    if len(w.entries) == 1:
        raise Problem("That's the workout's only exercise. Use delete_workout to remove the workout.")
    w.entries.remove(_entry(w, args["exercise_id"]))
    training.keep_something(w)
    return _workout(w)


def log_exercise(db, args):
    w = _which(db, args)
    e = _entry(w, args["exercise_id"])
    new_best = training.log(db, e, args.get("rep_range", e.rep_range), e.sets,
                            args.get("max_weight_kg", e.weight), args.get("one_rep_max_kg", e.one_rep_max))
    return {"new_personal_best": new_best, "workout": _workout(w)}


def log_cardio(db, args):
    w = _which(db, args)
    training.log_cardio(db, w, args["type"], args["minutes"])
    return _workout(w)


def list_saved_workouts(db, _args):
    return {"saved_workouts": [_saved(s) for away in (False, True) for s in training.saved_workouts(db, away)]}


def save_workout(db, args):
    saved = None
    if args.get("saved_workout_id") is not None:
        saved = _found(db, SavedWorkout, args["saved_workout_id"], "saved workout")
    focus = training.focus_text(db, args["focus"]) if "focus" in args else saved.focus if saved else ""
    ids = args.get("exercise_ids", [e.id for e in saved.exercises] if saved else [])
    if saved is None or args.keys() - {"saved_workout_id", "archived"}:
        saved = training.save_workout(db, saved, args.get("name", saved.name if saved else ""), focus, ids,
                                      _targets(args))
    if "archived" in args:
        saved.archived = args["archived"]
        db.flush()
    return _saved(saved)


def delete_saved_workout(db, args):
    saved = _found(db, SavedWorkout, args["saved_workout_id"], "saved workout")
    db.delete(saved)
    return {"deleted": saved.name}


def finish_workout(db, _args):
    w = _which(db, {})
    training.finish(db, w)
    went = training.summary(db, w)
    return {**_workout(w), "summary": {
        "exercises": went["exercises"], "new_bests": went["new_bests"],
        "changes": [{"exercise": e.exercise.name, "what": what, "change": went["changes"][e.id, what]}
                    for e in w.done for what in ("weight", "1rm") if (e.id, what) in went["changes"]]}}


def update_workout(db, args):
    w = _which(db, args)
    if "focus" in args:
        w.focus = training.focus_text(db, args["focus"])
    if "date" in args:
        training.set_date(w, args["date"])
    return _workout(w)


def delete_workout(db, args):
    w = _found(db, Workout, args["workout_id"], "workout")
    db.delete(w)
    return {"deleted": _workout(w)}


def get_records(db, args):
    everything = [e for e, _ in training.exercises(db)]
    ids = args.get("exercise_ids")
    chosen = [e for e in everything if (e.id in ids if ids else e.key or args.get("all"))]
    best = training.bests(db, [e.id for e in chosen])
    return {"records": [{**_exercise(e), **_bests(best.get(e.id, {}))} for e in chosen]}


def get_weight_history(db, args):
    e = _found(db, Exercise, args["exercise_id"], "exercise")
    return {"name": e.name, "days": [
        {"date": d["date"].isoformat(), "max_weight_kg": {k: kg for k, kg in d["kg"].items() if k != "1rm"},
         "one_rep_max_kg": d["kg"].get("1rm")} for d in training.weights(db, e.id)]}


def get_area_progress(db, args):
    lifted = training.lifted(db)
    area = next((a for a in lifted if a.casefold() == args["area"].casefold()), None)
    if area is None:
        raise Problem(f"There are no weights for {args['area']} yet. Areas with some: {', '.join(lifted) or 'none'}.")
    return {"area": area, "days": [{"date": d["date"].isoformat(), "percent_since_start": d["percent"]}
                                   for d in training.progress(db, lifted[area])]}


def get_stats(db, _args):
    s = training.stats(db)
    grid = s.pop("grid")
    return {"workouts": {k: s[k] for k in ("this_week", "this_month", "this_year", "all_time")},
            "consistency": {"weeks_looked_at": s["weeks"], "weeks_trained": s["weeks_trained"],
                            "workouts_a_week": s["per_week"], "weeks_in_a_row": s["streak"]},
            "days_trained": [d.isoformat() for week in grid for d, trained, _ in week if trained]}


def get_rest_times(db, _args):
    return {"rest_seconds": training.rest_times(db)}


def set_rest_times(db, args):
    training.save_rest_times(db, args["rest_seconds"])
    return get_rest_times(db, args)


def set_appearance(db, args):
    training.save_theme(db, args["theme"])
    return {"theme": training.theme(db)}


def get_update_status(_db, _args):
    now = updates.status()
    since = datetime.fromtimestamp(now["since"], training.TZ).isoformat() if now["since"] else None
    return {**now, "since": since, "updates_page": current_app.config["PUBLIC_URL"] + url_for("updates.page")}


def update_app(db, args):
    updates.ask()
    return get_update_status(db, args)


JSON_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list,
              "object": dict, "null": type(None)}


WORDS = {"string": "text", "integer": "a whole number", "number": "a number", "boolean": "true or false",
         "array": "a list", "object": "an object", "null": "null"}


def _is(value, kind: str) -> bool:
    if isinstance(value, bool):
        return kind == "boolean"
    if kind == "integer" and isinstance(value, int) and abs(value) >= 2 ** 63:
        return False   # more than the database can look up
    return isinstance(value, JSON_TYPES[kind])


def _check(value, schema: dict, name: str = "arguments") -> None:
    """Wrong types, however deep, become a plain message rather than a crash, and "false" is never taken as true."""
    kinds = [schema["type"]] if isinstance(schema["type"], str) else schema["type"]
    if "enum" in schema and value not in schema["enum"]:
        raise Problem(f"{name} must be one of {', '.join('null' if v is None else str(v) for v in schema['enum'])}.")
    if not any(_is(value, kind) for kind in kinds):
        raise Problem(f"{name} must be {' or '.join(WORDS[kind] for kind in kinds)}.")
    if isinstance(value, list):
        most = schema.get("maxItems", 500)
        if len(value) > most:
            raise Problem(f"{name} can have {most} at most.")
        for item in value:
            _check(item, schema["items"], f"Everything in {name}")
    if isinstance(value, dict):
        props = schema["properties"]
        unknown = sorted(set(value) - set(props))
        if unknown:
            raise Problem(f"This tool doesn't take {', '.join(unknown)}.")
        for key in schema["required"]:
            if value.get(key) is None and "null" not in props[key]["type"]:
                raise Problem(f"{key} is needed.")
        for key, inside in value.items():
            _check(inside, props[key], key)


def _schema(props: dict | None = None, required=()) -> dict:
    return {"type": "object", "properties": props or {}, "required": list(required), "additionalProperties": False}


READ = {"readOnlyHint": True, "openWorldHint": False}
WRITE = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False}
SAME_AGAIN = {**WRITE, "idempotentHint": True}
DELETE = {**WRITE, "destructiveHint": True, "idempotentHint": True}

ID = {"type": "integer"}
IDS = {"type": "array", "items": ID, "maxItems": 100}
NAMES = {"type": "array", "items": {"type": "string"}, "maxItems": 30}
AREA_WORDS = f"General areas: {', '.join(AREAS)}."
DAY = {"type": "string", "format": "date", "description": "Like 2027-03-31."}
WORKOUT = {"type": "integer", "description": "Leave out for the workout under way."}
KG = {"type": ["number", "null"], "description": "Kilograms, like 62.5. null clears it."}
STEP = {"type": "number", "description": "How much each tap of + or - changes the weight in the app. Default 2.5."}
TARGETS = {"type": "array", "maxItems": 100, "description": "The sets and reps to aim for in each exercise. Leave an "
           "exercise out to keep its target, or give null sets and reps to clear it.", "items": {
    "type": "object", "properties": {"exercise_id": ID, "sets": {"type": ["integer", "null"]},
                                     "reps_from": {"type": ["integer", "null"]},
                                     "reps_to": {"type": ["integer", "null"], "description": "Leave out for one number."}},
    "required": ["exercise_id"], "additionalProperties": False}}

TOOLS = {
    "list_exercises": (list_exercises, READ, _schema({"muscle_group": {"type": "string"}}),
        "The exercises, most used first, with their muscle groups. Give a muscle group to see only its exercises."),
    "add_exercises": (add_exercises, WRITE, _schema({"exercises": {"type": "array", "maxItems": 300, "items": {
        "type": "object", "properties": {"name": {"type": "string"}, "muscle_groups": NAMES, "weight_increment_kg": STEP},
        "required": ["name", "muscle_groups"], "additionalProperties": False}}}, required=("exercises",)),
        "Adds exercises, each with one or more muscle groups. Use the muscle groups from list_exercises where they fit; new ones are made as needed. All or nothing."),
    "update_exercise": (update_exercise, SAME_AGAIN, _schema({
        "exercise_id": ID, "name": {"type": "string"}, "muscle_groups": NAMES, "weight_increment_kg": STEP,
        "note": {"type": "string", "description": "A short reminder shown every time it's done, like a seat height. Empty clears it."},
        "key_exercise": {"type": "boolean", "description": "Show its bests on the Records page."}},
        required=("exercise_id",)),
        "Renames an exercise, replaces its muscle groups, sets its weight increment or note, or puts it on the Records page. Only what's given changes."),
    "delete_exercise": (delete_exercise, DELETE, _schema({"exercise_id": ID}, required=("exercise_id",)),
        "Takes an exercise off the list, and out of any saved workouts. Past workouts keep it. Check with the person first."),
    "list_workouts": (list_workouts, READ, _schema({
        "from_date": DAY, "to_date": DAY, "limit": {"type": "integer", "minimum": 1, "maximum": 500,
                                                    "description": "Default 20."}}),
        "Past workouts, newest first, with what was logged, and the one under way if there is one."),
    "get_workout": (get_workout, READ, _schema({"workout_id": WORKOUT}),
        "One workout, with the personal bests for each of its exercises and the weight used last time in each rep range."),
    "start_workout": (start_workout, WRITE, _schema({
        "exercise_ids": IDS, "focus": {**NAMES, "description": AREA_WORDS},
        "saved_workout_id": {"type": "integer", "description": "Load a saved workout. Changes here don't change it."},
        "leave_out": {**IDS, "description": "Exercises in the saved workout to skip this time."},
        "repeat_workout_id": {"type": "integer", "description": "Use a past workout's exercises and focus."},
        "targets": TARGETS,
        "date": {**DAY, "description": "For logging a past workout. Default: today."}}),
        "Starts a workout by loading a saved one, repeating a past one, or from a list of exercises (exercise_ids are added to a loaded one)."),
    "list_saved_workouts": (list_saved_workouts, READ, _schema(),
        "Saved workouts and their exercises, last used first. Archived ones come last: leave them out unless the person asks about them."),
    "save_workout": (save_workout, WRITE, _schema({
        "saved_workout_id": {"type": "integer", "description": "Change this one. Leave out to save a new one."},
        "archived": {"type": "boolean", "description": "true puts it away, so it isn't offered to start. false brings it back."},
        "name": {"type": "string"}, "focus": {**NAMES, "description": AREA_WORDS},
        "exercise_ids": {**IDS, "description": "All of its exercises, in order."}, "targets": TARGETS}),
        "Saves a list of exercises to load again, with the sets and reps to aim for, or changes, archives or unarchives a saved one. A new one needs a name and exercise_ids. Only what's given changes."),
    "delete_saved_workout": (delete_saved_workout, DELETE, _schema({"saved_workout_id": ID}, required=("saved_workout_id",)),
        "Deletes a saved workout. Workouts already done stay in the history. Check with the person first."),
    "log_cardio": (log_cardio, SAME_AGAIN, _schema({
        "workout_id": WORKOUT, "type": {"type": ["string", "null"], "enum": [*CARDIO, None]},
        "minutes": {"type": ["integer", "null"], "description": "Whole minutes. null for both clears it."}},
        required=("type", "minutes")),
        "Logs or corrects the optional cardio at the start of a workout: just what it was and for how long."),
    "add_workout_exercises": (add_workout_exercises, SAME_AGAIN, _schema({"workout_id": WORKOUT, "exercise_ids": IDS},
                                                                         required=("exercise_ids",)),
        "Adds exercises to a workout."),
    "order_workout_exercises": (order_workout_exercises, SAME_AGAIN, _schema({"workout_id": WORKOUT, "exercise_ids": IDS},
                                                                             required=("exercise_ids",)),
        "Changes the order of a workout's exercises. Give all of them, in the new order. What's logged is kept."),
    "remove_workout_exercise": (remove_workout_exercise, DELETE, _schema({"workout_id": WORKOUT, "exercise_id": ID},
                                                                         required=("exercise_id",)),
        "Takes an exercise out of a workout, with anything logged for it."),
    "log_exercise": (log_exercise, SAME_AGAIN, _schema({
        "workout_id": WORKOUT, "exercise_id": ID, "rep_range": {"type": "string", "enum": list(RANGES),
            "description": ", ".join(f"{r} is {REPS[r]} reps" for r in RANGES)},
        "max_weight_kg": {**KG, "description": "Kilograms, like 62.5. 0 is body weight. null clears it."}, "one_rep_max_kg": KG}, required=("exercise_id",)),
        "Logs or corrects how an exercise went in a workout. Only what's given changes. Says if it's a new best."),
    "finish_workout": (finish_workout, WRITE, _schema(),
        "Finishes the workout under way, and says how it went against last time. Exercises with nothing logged are left out."),
    "update_workout": (update_workout, SAME_AGAIN, _schema({"workout_id": WORKOUT, "focus": {**NAMES, "description": AREA_WORDS}, "date": DAY}),
        "Changes a workout's focus or date."),
    "delete_workout": (delete_workout, DELETE, _schema({"workout_id": ID}, required=("workout_id",)),
        "Deletes a workout, finished or under way, for good. Check with the person first."),
    "get_records": (get_records, READ, _schema({
        "exercise_ids": IDS, "all": {"type": "boolean", "description": "Every exercise, not just the key ones."}}),
        "Personal bests in each rep range and for 1 rep max. Default: the key exercises on the Records page."),
    "get_weight_history": (get_weight_history, READ, _schema({"exercise_id": ID}, required=("exercise_id",)),
        "An exercise's heaviest weight in each rep range, and 1 rep max, on each day it was done, oldest first: the graph on the Stats page."),
    "get_area_progress": (get_area_progress, READ, _schema({"area": {"type": "string", "description": "A general area, like Legs."}}, required=("area",)),
        "How an area's weights have changed on average since the start, in percent, for each rep range and 1 rep max (1rm): the Progress by area graph on the Stats page."),
    "get_stats": (get_stats, READ, _schema(),
        "How many workouts this week, month, year and in all, and how consistent the last 12 weeks were."),
    "get_rest_times": (get_rest_times, READ, _schema(),
        "The two rest times, in seconds, that the app's timer offers during a workout."),
    "set_rest_times": (set_rest_times, SAME_AGAIN, _schema({"rest_seconds": {**IDS, "description":
        "Two times, each 15 to 600 in steps of 15."}}, required=("rest_seconds",)),
        "Changes the two rest times the app's timer offers."),
    "set_appearance": (set_appearance, SAME_AGAIN, _schema({"theme": {"type": "string", "enum": list(training.THEMES)}},
        required=("theme",)), "Makes the app dark or light, or auto to follow the phone."),
    "get_update_status": (get_update_status, READ, _schema(),
        "The version of the tracker app that's running, what changed lately, how the last update went, and the address of the Updates page. ready is false when the server isn't checking for requests."),
    "update_app": (update_app, WRITE, _schema(),
        "Updates the tracker app to the newest version on GitHub's main branch, only when the person asks. The server starts it within 5 minutes, backs up first, and the app restarts, so it's away for a minute or two. Check get_update_status afterwards."),
}


# ---------- the protocol ----------

def _reply(msg_id, result=None, error=None):
    body = {"jsonrpc": "2.0", "id": msg_id}
    body["error" if error else "result"] = error or result
    return current_app.response_class(json.dumps(body), mimetype="application/json")


def _allowed() -> bool:
    scheme, _, sent = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not sent:
        return False
    token = current_app.config["MCP_TOKEN"]
    return bool(token) and hmac.compare_digest(sent.encode(), token.encode()) or connect.allows(sent)


@bp.route("/mcp", methods=["GET", "POST", "DELETE"])
def endpoint():
    # A web page in a browser mustn't be able to reach this (DNS rebinding): only the tracker's own origin
    # and Claude's.
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in (current_app.config["PUBLIC_URL"], "https://claude.ai", "https://claude.com"):
        abort(403)
    if not _allowed():
        return {"error": "invalid_token"}, 401, {"WWW-Authenticate": connect.challenge_header()}
    if request.method != "POST":
        return "", 405, {"Allow": "POST"}   # no server-initiated stream and no sessions

    msg = request.get_json(silent=True)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _reply(None, error={"code": -32600, "message": "Send one JSON-RPC 2.0 message."})
    method, msg_id, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if msg_id is None:
        return "", 202   # a notification or a response: nothing to say back

    if method == "initialize":
        asked = params.get("protocolVersion")
        return _reply(msg_id, {"protocolVersion": asked if asked in VERSIONS else VERSIONS[0],
                               "capabilities": {"tools": {"listChanged": False}},
                               "serverInfo": {"name": "exercise-tracker", "title": "Exercise Tracker", "version": "1.0"},
                               "instructions": INSTRUCTIONS})
    if method == "ping":
        return _reply(msg_id, {})
    if method == "tools/list":
        return _reply(msg_id, {"tools": [{"name": name, "description": desc, "inputSchema": schema,
                                          "annotations": hints}
                                         for name, (_fn, hints, schema, desc) in TOOLS.items()]})
    if method == "tools/call":
        tool = TOOLS.get(params.get("name"))
        args = params.get("arguments") or {}
        if tool is None:
            return _reply(msg_id, error={"code": -32602, "message": f"No tool called {params.get('name')!r}."})
        if not isinstance(args, dict):
            return _reply(msg_id, error={"code": -32602, "message": "arguments must be an object."})
        try:
            _check(args, tool[2])
            data = tool[0](get_db(), args)
            get_db().commit()
        except Problem as e:
            get_db().rollback()
            return _reply(msg_id, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        return _reply(msg_id, {"content": [{"type": "text", "text": json.dumps(data)}], "structuredContent": data})
    return _reply(msg_id, error={"code": -32601, "message": f"The tracker doesn't handle {method!r}."})
