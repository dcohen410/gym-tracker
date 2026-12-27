"""The app's pages."""
import csv
import io
from itertools import groupby

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import SQLAlchemyError

from . import alerts, training
from .db import get_db
from .models import CARDIO, RANGES, Entry, Exercise, SavedWorkout, Workout
from .training import Problem

bp = Blueprint("pages", __name__)


def _get(model, row_id):
    return get_db().get(model, row_id) or abort(404)


@bp.app_template_global()
def start_choices() -> dict:
    """What there is to start: the workout under way, or the saved and previous ones."""
    db = get_db()
    return {"active": training.active(db), "saved": training.saved_workouts(db),
            "previous": training.finished(db, training.PREVIOUS)}


@bp.app_template_global()
def theme() -> str:
    try:
        return training.theme(get_db())
    except SQLAlchemyError:   # the error page still has to show
        return "auto"


def _exercise_ids() -> list[int]:
    return request.form.getlist("exercise", type=int)


def _kilograms(text: str) -> float:
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        raise Problem("Use a number for the weight increment, like 2.5.") from None


# ---------- working out ----------

@bp.get("/")
def home():
    db = get_db()
    return render_template("home.html", **start_choices(), has_exercises=bool(training.groups(db)))


@bp.route("/workout/new", methods=["GET", "POST"])
def new_workout():
    db = get_db()
    if workout := training.active(db):
        flash("This workout is still under way. Finish or discard it to start another.")
        return redirect(url_for("pages.workout", workout_id=workout.id))
    # Loaded from a saved workout, or from a past one in History.
    saved = db.get(SavedWorkout, request.args.get("saved", 0, type=int))
    past = db.get(Workout, request.args.get("from", 0, type=int))
    loaded = [e.exercise for e in past.done] if past else saved.exercises if saved else []
    if past and past.name:
        saved = training.saved_called(db, past.name)
    targets = {**({e.exercise_id: e.target for e in past.entries} if past else {}), **(saved.targets if saved else {})}
    source = past or saved
    order = [e.id for e in loaded]
    picked, focus, name = order, source.focus.split(", ") if source else [], ""
    if request.method == "POST":
        picked, focus, name = _exercise_ids(), request.form.getlist("focus"), request.form.get("name", "")
        loaded.sort(key=lambda e: picked.index(e.id) if e.id in picked else len(picked))   # as they were dragged
        try:
            text = training.focus_text(db, focus)
            if saved is None and name.strip():
                saved = training.save_workout(db, None, name, text, picked)
            elif saved and (request.form.get("update") or request.form.get("only")):
                training.save_workout(db, saved, saved.name, text, picked)
                if request.form.get("only"):
                    db.commit()
                    flash(f"{saved.name} saved.")
                    return redirect(url_for("pages.new_workout", saved=saved.id))
            workout = training.start(db, picked, text, saved=saved, targets=targets)
            db.commit()
            return redirect(url_for("pages.workout", workout_id=workout.id))
        except Problem as e:
            db.rollback()
            if under_way := training.active(db):   # Start was tapped twice
                return redirect(url_for("pages.workout", workout_id=under_way.id))
            flash(str(e), "bad")
            saved = saved if saved and saved in db else None   # one that was only just being made is gone again
    return render_template("pick.html", title=saved.name if saved else past.title if past else "New workout",
                           button="Start workout", back=url_for("pages.home"), exercises=training.exercises(db),
                           areas=training.areas(db), loaded=loaded, picked=picked, focus=focus, locked=None,
                           saved=saved, name=name, naming=saved is None, targets=targets)


def _whole(text: str) -> int | None:
    try:
        return int(text) if text.strip() else None
    except ValueError:
        raise Problem("Use whole numbers for the sets and reps, like 3 sets of 8 to 10.") from None


@bp.route("/workouts/edit", methods=["GET", "POST"])
def edit_workouts():
    """The saved workouts, and each one's exercises, sets and reps on a page of its own."""
    db = get_db()
    saved = db.get(SavedWorkout, request.args.get("saved", 0, type=int))
    if saved is None and "new" not in request.args:
        return render_template("edit_workouts.html", workouts=training.saved_workouts(db))
    loaded = saved.exercises if saved else []
    picked, focus = [e.id for e in loaded], saved.focus.split(", ") if saved else []
    name = saved.name if saved else ""
    typed = {i: training.target_parts(t) for i, t in saved.targets.items()} if saved else {}
    if request.method == "POST":
        picked, focus, name = _exercise_ids(), request.form.getlist("focus"), request.form.get("name", "")
        loaded.sort(key=lambda e: picked.index(e.id) if e.id in picked else len(picked))
        typed = {i: tuple(request.form.get(f"{box}-{i}", "") for box in ("sets", "low", "high")) for i in picked}
        try:
            targets = {}
            for i in picked:
                try:
                    targets[i] = training.target(*map(_whole, typed[i]))
                except Problem as e:
                    raise Problem(f"{_get(Exercise, i).name}: {e}") from None
            saved = training.save_workout(db, saved, name, training.focus_text(db, focus), picked, targets)
            db.commit()
            flash(f"{saved.name} saved.")
            return redirect(url_for("pages.edit_workouts"))
        except Problem as e:
            db.rollback()
            flash(str(e), "bad")
            saved = saved if saved and saved in db else None
    return render_template("pick.html", title="Edit workout" if saved else "New workout", button="Save workout", back=url_for("pages.edit_workouts"),
                           exercises=training.exercises(db), areas=training.areas(db), loaded=loaded, picked=picked,
                           focus=focus, locked=None, editing=True, name=name, typed=typed)


@bp.post("/saved/<int:saved_id>")
def rename_saved(saved_id):
    db, saved = get_db(), _get(SavedWorkout, saved_id)
    try:
        training.rename_saved(db, saved, request.form.get("name"))
        db.commit()
        flash("Name saved.")
    except Problem as e:
        db.rollback()
        flash(str(e), "bad")
    return redirect(url_for("pages.new_workout", saved=saved_id))


@bp.get("/saved/archived")
def archived():
    return render_template("archived.html", archived=training.saved_workouts(get_db(), archived=True))


@bp.post("/saved/<int:saved_id>/archive", defaults={"away": True})
@bp.post("/saved/<int:saved_id>/unarchive", defaults={"away": False})
def archive_saved(saved_id, away):
    db, saved = get_db(), _get(SavedWorkout, saved_id)
    saved.archived = away
    db.commit()
    flash(f"{saved.name} archived. To bring it back, go to Extra, then Archived workouts." if away
          else f"{saved.name} is back in Saved workouts.")
    return redirect(url_for("pages.home" if away else "pages.archived"))


@bp.post("/saved/<int:saved_id>/delete")
def delete_saved(saved_id):
    db, saved = get_db(), _get(SavedWorkout, saved_id)
    db.delete(saved)
    db.commit()
    flash(f"{saved.name} deleted. History keeps the workouts you did.")
    return redirect(url_for("pages.home"))


@bp.get("/workout/<int:workout_id>")
def workout(workout_id):
    db, workout = get_db(), _get(Workout, workout_id)
    return render_template("workout.html", workout=workout, CARDIO=CARDIO, last=training.earlier(db, workout)[0], rest=training.rest_times(db),
                           bests=training.bests(db, [e.exercise_id for e in workout.entries]))


@bp.route("/workout/<int:workout_id>/exercises", methods=["GET", "POST"])
def workout_exercises(workout_id):
    db, workout = get_db(), _get(Workout, workout_id)
    if request.method == "POST":
        wanted = _exercise_ids()
        try:
            # Ones already logged stay: clear their numbers first to take them out.
            workout.entries = [e for e in workout.entries if e.done or e.exercise_id in wanted]
            training.add_exercises(db, workout, wanted)
            if not workout.entries:
                raise Problem("Choose at least one exercise.")
            training.put_in_order(db, workout, wanted)
            db.commit()
            return redirect(url_for("pages.workout", workout_id=workout.id))
        except Problem as e:
            db.rollback()
            db.refresh(workout)
            flash(str(e), "bad")
    return render_template("pick.html", title="Change exercises", button="Save exercises",
                           back=url_for("pages.workout", workout_id=workout.id),
                           exercises=training.exercises(db), areas=training.areas(db),
                           loaded=[e.exercise for e in workout.entries],
                           picked={e.exercise_id for e in workout.entries}, focus=workout.focus.split(", "),
                           locked={e.exercise_id for e in workout.done})


def _changed_elsewhere(sent: dict, now: dict) -> bool:
    """Whether Claude, or another phone, has changed this since the page last knew it. The page sends every state the
    server may have from it, as an answer can get lost on the way back."""
    was = sent.get("was")
    return isinstance(was, list) and not any(
        isinstance(w, dict) and all(w.get(name) == value for name, value in now.items()) for w in [*was, sent])


@bp.post("/entries/<int:entry_id>")
def save_entry(entry_id):
    """The workout page saves here as numbers are entered. When it's told no, it loads again and shows what's flashed."""
    db = get_db()
    entry = db.get(Entry, entry_id)
    if entry is None:
        flash("That exercise isn't in the workout any more, so your last change wasn't saved.", "bad")
        return {"error": "This exercise isn't in the workout any more."}, 404
    sent = request.get_json(silent=True)
    if not isinstance(sent, dict):
        return {"error": "That didn't save. Try again."}, 400
    now = lambda: {name: getattr(entry, name) for name in ("rep_range", "weight", "one_rep_max")}
    if _changed_elsewhere(sent, now()):
        flash(f"{entry.exercise.name} was changed somewhere else, so your last change to it wasn't saved. This is the latest.", "bad")
        return {"error": "This was changed somewhere else."}, 409
    # The sets an older workout has stay, unless all its numbers are cleared.
    sets = sent.get("sets", entry.sets if (sent.get("weight"), sent.get("one_rep_max")) != (None, None) else None)
    try:
        if "note" in sent:
            training.save_note(entry.exercise, sent["note"])
        new_best = training.log(db, entry, sent.get("rep_range"), sets, sent.get("weight"),
                                sent.get("one_rep_max"))
    except Problem as e:
        db.rollback()
        return {"error": str(e)}, 422
    db.commit()
    return {"new_best": new_best, "done": entry.done, "now": now(),
            "bests": training.bests(db, [entry.exercise_id]).get(entry.exercise_id, {})}


@bp.post("/workout/<int:workout_id>/cardio")
def save_cardio(workout_id):
    db = get_db()
    workout = db.get(Workout, workout_id)
    if workout is None:
        return {"error": "This workout has been deleted."}, 404
    sent = request.get_json(silent=True)
    if not isinstance(sent, dict):
        return {"error": "That didn't save. Try again."}, 400
    now = lambda: {"cardio": workout.cardio, "minutes": workout.cardio_minutes}
    if _changed_elsewhere(sent, now()):
        flash("The cardio was changed somewhere else, so your last change to it wasn't saved. This is the latest.", "bad")
        return {"error": "This was changed somewhere else."}, 409
    try:
        training.log_cardio(db, workout, sent.get("cardio"), sent.get("minutes"))
    except Problem as e:
        db.rollback()
        return {"error": str(e)}, 422
    db.commit()
    return {"new_best": False, "done": bool(workout.cardio_minutes), "now": now(), "bests": {}}


@bp.post("/workout/<int:workout_id>/finish")
def finish(workout_id):
    db, workout = get_db(), _get(Workout, workout_id)
    try:
        training.finish(db, workout)
    except Problem as e:
        db.rollback()
        flash(str(e), "bad")
        return redirect(url_for("pages.workout", workout_id=workout_id))
    db.commit()
    flash("Workout saved.")
    return redirect(url_for("pages.past_workout", workout_id=workout_id))


@bp.post("/workout/<int:workout_id>/date")
def change_date(workout_id):
    db, workout = get_db(), _get(Workout, workout_id)
    try:
        training.set_date(workout, request.form.get("date"))
        db.commit()
        flash("Date changed.")
    except Problem as e:
        db.rollback()
        flash(str(e), "bad")
    return redirect(url_for("pages.past_workout", workout_id=workout_id))


@bp.post("/workout/<int:workout_id>/delete")
def delete_workout(workout_id):
    db, workout = get_db(), _get(Workout, workout_id)
    was_finished = workout.finished
    db.delete(workout)
    db.commit()
    flash("Workout deleted." if was_finished else "Workout discarded.")
    return redirect(url_for("pages.history" if was_finished else "pages.home"))


# ---------- extra ----------

@bp.get("/extra")
def extra():
    return render_template("extra.html")


@bp.post("/appearance")
def appearance():
    db = get_db()
    try:
        training.save_theme(db, request.form.get("theme"))
        db.commit()
    except Problem as e:
        db.rollback()
        flash(str(e), "bad")
    return redirect(url_for("pages.extra", _anchor="appearance"))


@bp.route("/rest", methods=["GET", "POST"])
def rest():
    db = get_db()
    if request.method == "POST":
        try:
            training.save_rest_times(db, request.form.getlist("rest", type=int))
            db.commit()
            flash("Rest times saved.")
        except Problem as e:
            db.rollback()
            flash(str(e), "bad")
        return redirect(url_for("pages.rest"))
    return render_template("rest.html", times=training.rest_times(db), choices=training.REST_CHOICES,
                           alert_key=alerts.public_key(db))


@bp.get("/workouts.csv")
def download():
    """A row for each exercise done, newest first. A workout that was only cardio gets a row of its own."""
    def text(words):   # a spreadsheet would run a name like "=1+1" as a formula
        return "'" + words if words.startswith(("=", "+", "-", "@", "\t", "\r")) else words
    out = io.StringIO()
    rows = csv.writer(out)
    rows.writerow(["Date", "Workout", "Focus", "Cardio", "Cardio minutes", "Exercise", "Rep range", "Sets",
                   "Max weight (kg)", "1 rep max (kg)"])
    for w in training.finished(get_db()):
        about = [w.date.isoformat(), text(w.title), text(w.focus), w.cardio, w.cardio_minutes]
        for e in w.done:
            rows.writerow(about + [text(e.exercise.name), RANGES[e.rep_range], e.sets, e.weight, e.one_rep_max])
        if not w.done:
            rows.writerow(about + [None] * 5)
    name = f"workouts-{training.today()}.csv"
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",   # the mark makes Excel read it as UTF-8
                    headers={"Content-Disposition": f"attachment; filename={name}", "Cache-Control": "no-store"})


# ---------- looking back ----------

@bp.get("/history")
def history():
    months = groupby(training.finished(get_db()), key=lambda w: f"{w.date:%B %Y}")
    return render_template("history.html", months=[(m, list(ws)) for m, ws in months])


@bp.get("/history/<int:workout_id>")
def past_workout(workout_id):
    workout = _get(Workout, workout_id)
    if not workout.finished:
        return redirect(url_for("pages.workout", workout_id=workout_id))
    return render_template("past_workout.html", workout=workout, went=training.summary(get_db(), workout),
                           today=training.today())


@bp.get("/records")
def records():
    db = get_db()
    everything = [e for e, _ in training.exercises(db)]
    chosen = [e for e in everything if e.key]
    return render_template("records.html", chosen=chosen, bests=training.bests(db, [e.id for e in chosen]),
                           has_exercises=bool(everything))


@bp.route("/records/choose", methods=["GET", "POST"])
def choose_records():
    db = get_db()
    everything = training.exercises(db)
    if request.method == "POST":
        wanted = _exercise_ids()
        for exercise, _ in everything:
            exercise.key = exercise.id in wanted
        db.commit()
        return redirect(url_for("pages.records"))
    return render_template("choose_records.html", exercises=everything)


@bp.get("/stats")
def stats():
    db = get_db()
    weighed = training.bests(db)
    lifts = [e for e, _ in training.exercises(db) if e.id in weighed]
    chosen = next((e for e in lifts if e.id == request.args.get("exercise", type=int)), lifts[0] if lifts else None)
    lifted = training.lifted(db)
    area = request.args.get("area")
    if area not in lifted:
        area = max(lifted, key=lambda a: len(lifted[a]), default=None)
    return render_template("stats.html", s=training.stats(db), chosen=chosen,
                           lifts=sorted(lifts, key=lambda e: e.name.casefold()),
                           graph=_graph(training.weights(db, chosen.id) if chosen else [], "kg", lambda kg: f"{kg:g}"),
                           areas=list(lifted), area=area,
                           trend=_graph(training.progress(db, lifted[area]) if area else [], "percent", _percent))


def _percent(change: float) -> str:
    return f"{change:+g}%".replace("-", "−") if change else "0%"


def _graph(days: list[dict], what: str, say) -> dict | None:
    """Where everything goes on a graph, in a drawing 360 wide and 220 high. `what` is each day's numbers and `say` puts
    one in words."""
    if not days:
        return None
    left, right, top, bottom = 46, 346, 14, 188
    numbers = [n for d in days for n in d[what].values()]
    low, high = min(numbers), max(numbers)
    room = max(high - low, 5)
    # The biggest are for a slip like 1 kg instead of 100, which is a huge percentage.
    step = next(s for s in (2.5, 5, 10, 20, 25, 50, 100, 200, 500, 1000, 5000, 20000, 100000) if room / s <= 4)
    floor = low // step * step - (step if low % step == 0 else 0)
    floor = max(floor, 0) if low >= 0 else floor
    ceiling = -(-high // step) * step
    ceiling += step if ceiling == floor else 0
    first, span = days[0]["date"], (days[-1]["date"] - days[0]["date"]).days

    def y(number):
        return round(bottom - (number - floor) / (ceiling - floor) * (bottom - top), 1)

    def x(day):
        return round(left + (day - first).days / span * (right - left), 1) if span else (left + right) / 2
    return {"left": left, "right": right, "top": top, "bottom": bottom,
            "lines": [(say(floor + step * n), y(floor + step * n)) for n in range(round((ceiling - floor) / step) + 1)],
            "days": [{"x": x(d["date"]), "date": d["date"], "text": {key: say(n) for key, n in d[what].items()}} for d in days],
            "ranges": {key: [(n, x(d["date"]), y(d[what][key])) for n, d in enumerate(days) if key in d[what]]
                       for key in (*RANGES, "1rm")}}


# ---------- the exercise list ----------

@bp.get("/exercises")
def exercises():
    return render_template("exercises.html", exercises=sorted(
        (e for e, _ in training.exercises(get_db())), key=lambda e: e.name.casefold()))


@bp.route("/exercises/new", methods=["GET", "POST"], defaults={"exercise_id": None})
@bp.route("/exercises/<int:exercise_id>", methods=["GET", "POST"])
def exercise(exercise_id):
    db = get_db()
    exercise = _get(Exercise, exercise_id) if exercise_id else None
    form = {"name": exercise.name if exercise else "", "groups": [g.name for g in exercise.groups] if exercise else [],
            "new_groups": "", "note": exercise.note if exercise else "",
            "increment": f"{exercise.increment if exercise else 2.5:g}"}
    if request.method == "POST":
        form = {"name": request.form.get("name", ""), "groups": request.form.getlist("group"),
                "new_groups": request.form.get("new_groups", ""), "note": request.form.get("note", ""),
                "increment": request.form.get("increment", "2.5")}
        try:
            saved = training.save_exercise(db, exercise, form["name"], form["groups"] + form["new_groups"].split(","),
                                           _kilograms(form["increment"]))
            training.save_note(saved, form["note"])
            db.commit()
            flash(f"{saved.name} saved.")
            return redirect(url_for("pages.exercises"))
        except Problem as e:
            db.rollback()
            flash(str(e), "bad")
    return render_template("exercise.html", exercise=exercise, form=form, choices=training.group_choices(db),
                           chosen={g.casefold() for g in form["groups"]}, used=training.saved_with(db, exercise) if exercise else [])


@bp.route("/exercises/increments", methods=["GET", "POST"])
def increments():
    """Every exercise's weight increment on one page. Nothing is saved unless they're all right."""
    db = get_db()
    everything = sorted((e for e, _ in training.exercises(db)), key=lambda e: e.name.casefold())
    typed = {e.id: request.form.get(f"increment-{e.id}", f"{e.increment:g}") for e in everything}
    wrong = {}
    if request.method == "POST":
        for e in everything:
            if typed[e.id] == f"{e.increment:g}":
                continue
            try:
                e.increment = training.increment_kg(_kilograms(typed[e.id]))
            except Problem as problem:
                wrong[e.id] = str(problem)
        if not wrong:
            db.commit()
            flash("Weight increments saved.")
            return redirect(url_for("pages.increments"))
        db.rollback()
        flash("Nothing was saved. Fix the ones marked below and save again.", "bad")
    return render_template("increments.html", exercises=everything, typed=typed, wrong=wrong)


@bp.post("/exercises/<int:exercise_id>/delete")
def delete_exercise(exercise_id):
    db, exercise = get_db(), _get(Exercise, exercise_id)
    name = exercise.name
    training.delete_exercise(db, exercise)
    db.commit()
    flash(f"{name} deleted. Past workouts keep it.")
    return redirect(url_for("pages.exercises"))
