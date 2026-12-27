"""What the tracker does, for the pages and the MCP server alike."""
import os
import re
from datetime import date, datetime, timedelta
from math import log10
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, tuple_
from sqlalchemy.exc import IntegrityError

from .models import AREA_OF, AREAS, CARDIO, RANGES, Entry, Exercise, MuscleGroup, SavedExercise, SavedWorkout, Setting, Workout

TZ = ZoneInfo(os.environ.get("TZ") or "UTC")
GRID_WEEKS = 12
REST = (90, 180)   # seconds: the usual rests for moderate and for heavy sets
REST_CHOICES = range(15, 601, 15)
THEMES = {"auto": "Auto", "light": "Light", "dark": "Dark"}
PREVIOUS = 20   # past workouts offered to do again

# Offered for every exercise, from the top of the body down. Others can be added.
MUSCLES = ("Neck", "Traps", "Shoulders", "Chest", "Upper back", "Lats", "Lower back", "Biceps", "Triceps", "Forearms",
           "Abs", "Obliques", "Glutes", "Outer hips", "Inner thighs", "Quads", "Hamstrings", "Calves")


class Problem(Exception):
    """Something that can't be done, said plainly enough to show the person."""


def today() -> date:
    return datetime.now(TZ).date()


# ---------- exercises ----------

def exercises(db) -> list[tuple[Exercise, int]]:
    """Every exercise with how many workouts it's been done in, most used first."""
    used = func.count(Entry.id)
    rows = db.execute(select(Exercise, used)
                      .outerjoin(Entry, (Entry.exercise_id == Exercise.id) & Entry.done)
                      .where(~Exercise.hidden).group_by(Exercise.id).order_by(used.desc(), Exercise.name))
    return [(e, n) for e, n in rows]


def groups(db) -> list[MuscleGroup]:
    """Muscle groups that have an exercise."""
    return list(db.scalars(select(MuscleGroup).where(
        MuscleGroup.id.in_(select(MuscleGroup.id).join(Exercise.groups).where(~Exercise.hidden)))
        .order_by(MuscleGroup.name)))


def group_choices(db) -> list[str]:
    """The standard muscle groups, then any others that have been added."""
    known = {m.casefold() for m in MUSCLES}
    return [*MUSCLES, *(g.name for g in groups(db) if g.name.casefold() not in known)]


def _name(text, what: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if not text:
        raise Problem(f"Give the {what} a name.")
    if len(text) > limit:
        raise Problem(f"Keep the {what}'s name under {limit} characters.")
    return text


def increment_kg(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.25 <= value <= 50:
        raise Problem("The weight increment must be from 0.25 to 50 kg.")
    return round(value, 2)


def save_note(exercise: Exercise, text) -> None:
    text = " ".join(str(text or "").split())
    if len(text) > 200:
        raise Problem("Keep the note under 200 characters.")
    exercise.note = text


def save_exercise(db, exercise: Exercise | None, name, group_names, increment=None) -> Exercise:
    """Adds an exercise, or changes one. Muscle groups that don't exist yet are made. No increment leaves it as it is."""
    name = _name(name, "exercise", 80)
    wanted = {n.casefold(): n for n in (_name(g, "muscle group", 40) for g in group_names if str(g).strip())}
    if not wanted:
        raise Problem(f"Choose at least one muscle group for {name}.")
    if any("," in n for n in wanted.values()):
        raise Problem("Muscle group names can't have a comma in them.")
    if increment is not None:
        increment = increment_kg(increment)
    same = db.scalar(select(Exercise).where(Exercise.name == name))
    if same and same is not exercise:
        if exercise or not same.hidden:
            raise Problem(f"There's already an exercise called {same.name}.")
        exercise = same   # it was deleted: bring it back with its history
    if exercise is None:
        exercise = Exercise()
        db.add(exercise)
    exercise.name, exercise.hidden = name, False
    if increment is not None:
        exercise.increment = increment
    known = {g.name.casefold(): g for g in db.scalars(select(MuscleGroup))}
    standard = {m.casefold(): m for m in MUSCLES}
    exercise.groups = [known.get(k) or MuscleGroup(name=standard.get(k, n)) for k, n in wanted.items()]
    db.flush()
    return exercise


def saved_with(db, exercise: Exercise) -> list[str]:
    """The names of the saved workouts it's in. They lose it if it's deleted."""
    return list(db.scalars(select(SavedWorkout.name).join(SavedWorkout.items)
                           .where(SavedExercise.exercise_id == exercise.id).order_by(SavedWorkout.name)))


def delete_exercise(db, exercise: Exercise) -> None:
    """Past workouts keep it, so one that's been used is only hidden."""
    for entry in db.scalars(select(Entry).join(Workout).where(
            Entry.exercise_id == exercise.id, ~Entry.done, ~Workout.finished)):
        db.delete(entry)
    db.flush()
    if db.scalar(select(Entry.id).where(Entry.exercise_id == exercise.id).limit(1)):
        exercise.hidden, exercise.key = True, False
    else:
        db.delete(exercise)


def bests(db, exercise_ids=None, except_entry: Entry | None = None) -> dict[int, dict[str, float]]:
    """The heaviest weight for each exercise in each range, and its heaviest one rep max ("1rm")."""
    def rows(*what):
        q = select(Entry.exercise_id, *what)
        if exercise_ids is not None:
            q = q.where(Entry.exercise_id.in_(list(exercise_ids)))
        if except_entry is not None:
            q = q.where(Entry.id != except_entry.id)
        return q

    out: dict[int, dict[str, float]] = {}
    for ex, rep_range, best in db.execute(rows(Entry.rep_range, func.max(Entry.weight))
                                          .where(Entry.weight.is_not(None))
                                          .group_by(Entry.exercise_id, Entry.rep_range)):
        out.setdefault(ex, {})[rep_range] = best
    for ex, best in db.execute(rows(func.max(Entry.one_rep_max)).where(Entry.one_rep_max.is_not(None))
                               .group_by(Entry.exercise_id)):
        out.setdefault(ex, {})["1rm"] = best
    return out


def earlier(db, workout: Workout) -> tuple[dict, dict]:
    """The weight used last time, and the best, before this workout. Both are {exercise id: {range or "1rm": kg}}."""
    last: dict[int, dict[str, float]] = {}
    best: dict[int, dict[str, float]] = {}
    for ex, rep_range, weight, one_rep_max in db.execute(
            select(Entry.exercise_id, Entry.rep_range, Entry.weight, Entry.one_rep_max).join(Entry.workout)
            .where(Entry.exercise_id.in_([e.exercise_id for e in workout.entries]),
                   Workout.finished, tuple_(Workout.date, Workout.id) < (workout.date, workout.id))
            .order_by(Workout.date, Workout.id)):
        for key, kg in ((rep_range, weight), ("1rm", one_rep_max)):
            if kg is not None:
                last.setdefault(ex, {})[key] = kg   # the latest one stays
                best.setdefault(ex, {})[key] = max(kg, best.get(ex, {}).get(key, kg))
    return last, best


def summary(db, workout: Workout) -> dict:
    """How a workout went against the ones before it. "changes" is {(entry id, "weight" or "1rm"): words}."""
    last, best = earlier(db, workout)
    changes, new_bests = {}, 0
    for e in workout.done:
        for what, key, kg in (("weight", e.rep_range, e.weight), ("1rm", "1rm", e.one_rep_max)):
            if kg is None:
                continue
            was = last.get(e.exercise_id, {}).get(key)
            if was is None:
                words = "First 1 rep max" if key == "1rm" else f"First weight at {key} reps"
            elif kg == was:
                words = "Same as last time"
            else:
                words = f"{'Up' if kg > was else 'Down'} {abs(kg - was):g} kg from last time"
                if kg > best[e.exercise_id][key]:
                    new_bests += 1
                    words = "New best, " + words[0].lower() + words[1:]
            changes[e.id, what] = words
    return {"exercises": len(workout.done), "sets": sum(e.sets or 0 for e in workout.done), "new_bests": new_bests,
            "changes": changes}


def weights(db, exercise_id: int) -> list[dict]:
    """Each day the exercise was done, oldest first, with its heaviest weight in each range and one rep max ("1rm")."""
    days = {}
    for day, rep_range, weight, one_rep_max in db.execute(
            select(Workout.date, Entry.rep_range, Entry.weight, Entry.one_rep_max).join(Entry.workout)
            .where(Entry.exercise_id == exercise_id, Workout.finished).order_by(Workout.date)):
        for key, kg in ((rep_range, weight), ("1rm", one_rep_max)):
            if kg is not None:
                kilos = days.setdefault(day, {})
                kilos[key] = max(kg, kilos.get(key, kg))
    return [{"date": day, "kg": kilos} for day, kilos in days.items()]


# ---------- what to aim for ----------

def lifted(db) -> dict[str, list[int]]:
    """The ids of the exercises with a weight in a finished workout, by area."""
    found: dict[str, list[int]] = {}
    for e in db.scalars(select(Exercise).where(Exercise.id.in_(
            select(Entry.exercise_id).join(Entry.workout)
            .where(Workout.finished, (Entry.weight > 0) | (Entry.one_rep_max > 0))))):
        for area in e.areas:
            found.setdefault(area, []).append(e.id)
    return {a: found[a] for a in [*AREAS, *sorted(found.keys() - AREAS.keys())] if a in found}


def progress(db, exercise_ids) -> list[dict]:
    """How far several exercises' weights have moved together, in percent since the start, for each range and "1rm".

    Each day moves a line by the average change from last time, counting an exercise that wasn't done as no change.
    Adding up kilos instead would jump with every new exercise, and let a leg press drown out a leg curl. It's the
    geometric mean, so going up and back down ends where it began. Body weight has no percentage, so it's left out."""
    days: dict[date, dict] = {}
    for day, ex, rep_range, weight, one_rep_max in db.execute(
            select(Workout.date, Entry.exercise_id, Entry.rep_range, Entry.weight, Entry.one_rep_max).join(Entry.workout)
            .where(Entry.exercise_id.in_(exercise_ids), Workout.finished).order_by(Workout.date)):
        for key, kg in ((rep_range, weight), ("1rm", one_rep_max)):
            if kg:
                lifts = days.setdefault(day, {}).setdefault(key, {})
                lifts[ex] = max(kg, lifts.get(ex, kg))
    last: dict[str, dict[int, float]] = {}
    moved: dict[str, float] = {}   # as logarithms, so averages can be added up
    out = []
    for day, ranges in days.items():
        for key, lifts in ranges.items():
            before = last.setdefault(key, {})
            change = sum(log10(kg / before[ex]) for ex, kg in lifts.items() if ex in before)
            moved[key] = moved.get(key, 0) + (change / len(before) if before else 0)
            before.update(lifts)
        percent = {key: 10 ** moved[key] * 100 - 100 for key in ranges}
        out.append({"date": day, "percent": {key: round(p, 1 if abs(p) < 10 else 0) + 0.0 for key, p in percent.items()}})
    return out


def target(sets, low, high=None) -> str:
    """The sets and reps to aim for, like "3 × 8–10", or "" for no target."""
    if sets is None and low is None and high is None:
        return ""
    high = low if high is None else high
    if any(isinstance(n, bool) or not isinstance(n, int) for n in (sets, low, high)):
        raise Problem("A target needs whole numbers for the sets and the reps, like 3 sets of 8 to 10.")
    if not 1 <= sets <= 20 or not 1 <= low <= high <= 100:
        raise Problem("A target can be 1 to 20 sets of 1 to 100 reps, with the lower number of reps first.")
    return f"{sets} × {low}" + (f"–{high}" if high != low else "")


def target_parts(text: str) -> tuple[str, str, str]:
    """A target's sets, lowest reps and highest reps, for the boxes they're typed in."""
    found = re.fullmatch(r"(\d+) × (\d+)(?:–(\d+))?", text)
    return tuple(n or "" for n in found.groups()) if found else ("", "", "")


def range_for(text: str) -> str:
    """The rep range a target falls in, going by its middle: 8 to 10 is medium."""
    _, low, high = target_parts(text)
    middle = (int(low) + int(high or low)) / 2
    return "low" if middle < 6 else "medium" if middle < 13 else "high"


# ---------- workouts ----------

def active(db) -> Workout | None:
    return db.scalar(select(Workout).where(~Workout.finished).order_by(Workout.id.desc()).limit(1))


def finished(db, limit: int | None = None) -> list[Workout]:
    return list(db.scalars(select(Workout).where(Workout.finished)
                           .order_by(Workout.date.desc(), Workout.id.desc()).limit(limit)))


def areas(db) -> list[str]:
    """The general areas that have an exercise, then any others that have been added."""
    found = {a for e, _ in exercises(db) for a in e.areas}
    return [a for a in AREAS if a in found] + sorted(found - set(AREAS))


def focus_text(db, names) -> str:
    known = {**{a.casefold(): a for a in areas(db)}, **AREA_OF}   # a single muscle counts as its area
    unknown = [n for n in names if str(n).casefold() not in known]
    if unknown:
        raise Problem(f"There's no area called {unknown[0]}.")
    return ", ".join(dict.fromkeys(known[str(n).casefold()] for n in names))[:200]


def start(db, exercise_ids, focus: str = "", day: date | None = None, saved: SavedWorkout | None = None,
          targets: dict[int, str] | None = None) -> Workout:
    """Targets are the saved workout's unless others are given."""
    under_way = Problem("There's already a workout under way. Finish or discard it first.")
    if active(db):
        raise under_way
    if not exercise_ids:
        raise Problem("Choose at least one exercise.")
    workout = Workout(date=day or today(), focus=focus, name=saved.name if saved else "")
    db.add(workout)
    try:
        db.flush()
    except IntegrityError:   # another tap got in first
        raise under_way from None
    if saved:
        saved.last_used = max(workout.date, saved.last_used or workout.date)
    add_exercises(db, workout, exercise_ids)
    targets = {**(saved.targets if saved else {}), **(targets or {})}
    for entry in workout.entries:
        entry.target = targets.get(entry.exercise_id, "")
        if entry.target:
            entry.rep_range = range_for(entry.target)
    db.flush()
    return workout


def add_exercises(db, workout: Workout, exercise_ids) -> None:
    """Adds exercises to a workout, each on the rep range it was last done in."""
    have = {e.exercise_id for e in workout.entries}
    for ex_id in dict.fromkeys(exercise_ids):
        if ex_id in have:
            continue
        exercise = db.get(Exercise, ex_id)
        if exercise is None or exercise.hidden:
            raise Problem(f"There's no exercise with the id {ex_id}.")
        last = db.scalar(select(Entry.rep_range).join(Workout).where(Entry.exercise_id == ex_id, Entry.done)
                         .order_by(Workout.date.desc(), Entry.id.desc()).limit(1))
        workout.entries.append(Entry(exercise=exercise, sort=len(workout.entries), rep_range=last or "medium"))
    db.flush()


def put_in_order(db, workout: Workout, exercise_ids) -> None:
    """Puts a workout's exercises in this order. Any left out stay as they were, at the start."""
    place = {ex_id: n for n, ex_id in enumerate(exercise_ids)}
    for n, entry in enumerate(sorted(workout.entries, key=lambda e: place.get(e.exercise_id, -1))):
        entry.sort = n
    db.flush()
    db.expire(workout, ["entries"])


def _weight(value, what: str, least: float) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not least <= value <= 1000:
        raise Problem(f"The {what} must be from {least:g} to 1000 kg.")
    return round(value, 2)


def keep_something(workout: Workout) -> None:
    """A finished workout with nothing in it would still count in the stats."""
    if workout.finished and not workout.done and not workout.cardio_minutes:
        raise Problem("That's all this workout has logged. To remove it, delete the workout.")


def log(db, entry: Entry, rep_range, sets, weight, one_rep_max) -> bool:
    """Saves how an exercise went. True when it beats an earlier best."""
    if rep_range not in RANGES:
        raise Problem("The rep range must be high, medium or low.")
    if sets is not None and (isinstance(sets, bool) or not isinstance(sets, int) or not 1 <= sets <= 50):
        raise Problem("Sets must be a whole number from 1 to 50.")
    weight, one_rep_max = _weight(weight, "weight", 0), _weight(one_rep_max, "1 rep max", 0.25)
    before = bests(db, [entry.exercise_id], except_entry=entry).get(entry.exercise_id, {})
    entry.rep_range, entry.sets, entry.weight, entry.one_rep_max = rep_range, sets, weight, one_rep_max
    keep_something(entry.workout)
    db.flush()
    return bool((weight and rep_range in before and weight > before[rep_range])
                or (one_rep_max and "1rm" in before and one_rep_max > before["1rm"]))


def log_cardio(db, workout: Workout, cardio, minutes) -> None:
    """Saves the cardio a workout started with. No minutes means it hasn't been done."""
    if cardio is not None and cardio not in CARDIO:
        raise Problem(f"The cardio must be one of {', '.join(CARDIO)}.")
    if minutes is not None:
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 600:
            raise Problem("The time must be a whole number of minutes, from 1 to 600.")
        if cardio is None:
            raise Problem("Choose the type of cardio.")
    workout.cardio, workout.cardio_minutes = cardio, minutes
    keep_something(workout)
    db.flush()


def set_date(workout: Workout, text) -> None:
    try:
        day = date.fromisoformat(str(text))
    except ValueError:
        raise Problem("The date must look like 2027-03-31.") from None
    if day > today():
        raise Problem("The date can't be in the future.")
    if day.year < 2000:
        raise Problem("Check the year.")
    workout.date = day


def rest_times(db) -> list[int]:
    """The two rests offered in a workout, in seconds."""
    saved = db.get(Setting, "rest")
    return [int(s) for s in saved.value.split(",")] if saved else list(REST)


def save_rest_times(db, times) -> None:
    if len(times) != 2 or any(isinstance(s, bool) or s not in REST_CHOICES for s in times):
        raise Problem("Choose two rest times, each from 15 seconds to 10 minutes in steps of 15 seconds.")
    db.merge(Setting(name="rest", value=",".join(str(s) for s in times)))
    db.flush()


def theme(db) -> str:
    saved = db.get(Setting, "theme")
    return saved.value if saved else "auto"


def save_theme(db, choice) -> None:
    if choice not in THEMES:
        raise Problem("Choose auto, light or dark.")
    db.merge(Setting(name="theme", value=choice))
    db.flush()


def finish(db, workout: Workout) -> None:
    """Ends a workout, leaving out the exercises that weren't done."""
    if not workout.cardio_minutes:
        workout.cardio = None
    if not workout.done and not workout.cardio:
        raise Problem("Nothing's logged yet. Log an exercise first, or discard the workout.")
    workout.entries = workout.done
    workout.finished = True
    db.flush()


# ---------- saved workouts ----------

def saved_workouts(db, archived: bool = False) -> list[SavedWorkout]:
    """The last used first, then the ones not used yet."""
    return list(db.scalars(select(SavedWorkout).where(SavedWorkout.archived == archived)
                           .order_by(SavedWorkout.last_used.desc().nulls_last(), SavedWorkout.id)))


def saved_called(db, name: str) -> SavedWorkout | None:
    return db.scalar(select(SavedWorkout).where(SavedWorkout.name == name))


def _free_name(db, saved: SavedWorkout | None, name) -> str:
    name = _name(name, "workout", 80)
    same = saved_called(db, name)
    if same and same is not saved:
        kind = "an archived" if same.archived else "a saved"
        raise Problem(f"There's already {kind} workout called {same.name}. Choose another name.")
    return name


def rename_saved(db, saved: SavedWorkout, name) -> None:
    saved.name = _free_name(db, saved, name)
    db.flush()


def save_workout(db, saved: SavedWorkout | None, name, focus: str, exercise_ids,
                 targets: dict[int, str] | None = None) -> SavedWorkout:
    """Keeps a list of exercises to load again, or changes one that's kept. Targets not given stay as they are."""
    name = _free_name(db, saved, name)
    ids = list(dict.fromkeys(exercise_ids))
    if not ids:
        raise Problem("Choose at least one exercise.")
    chosen = [db.get(Exercise, i) for i in ids]
    for i, exercise in zip(ids, chosen):
        if exercise is None or exercise.hidden:
            raise Problem(f"There's no exercise with the id {i}.")
    targets = {**(saved.targets if saved else {}), **(targets or {})}
    if set(targets) - set(ids) - set(saved.targets if saved else {}):
        raise Problem("There's a target for an exercise that isn't in the workout.")
    if saved is None:
        saved = SavedWorkout()
        db.add(saved)
    saved.name, saved.focus = name, focus
    saved.items = [SavedExercise(exercise=e, sort=n, target=targets.get(e.id, "")) for n, e in enumerate(chosen)]
    try:
        db.flush()
    except IntegrityError:   # another tap got in first
        raise Problem(f"There's already a saved workout called {name}. Choose another name.") from None
    return saved


# ---------- stats ----------

def stats(db) -> dict:
    now = today()
    days = list(db.scalars(select(Workout.date).where(Workout.finished, Workout.date <= now)))
    monday = now - timedelta(days=now.weekday())
    trained = {d - timedelta(days=d.weekday()) for d in days}

    # This week only counts for or against once there's a workout in it.
    latest = monday if monday in trained else monday - timedelta(weeks=1)
    streak, week = 0, latest
    while week in trained:
        streak += 1
        week -= timedelta(weeks=1)

    # Someone who began three weeks ago is measured over three weeks, not twelve.
    first = min(trained, default=latest)
    weeks = min(GRID_WEEKS, (latest - first).days // 7 + 1)
    since = latest - timedelta(weeks=weeks - 1)
    recent = [d for d in days if d >= since]
    done = set(days)
    return {
        "this_week": sum(d >= monday for d in days),
        "this_month": sum(d >= now.replace(day=1) for d in days),
        "this_year": sum(d >= now.replace(month=1, day=1) for d in days),
        "all_time": len(days),
        "weeks": weeks,
        "weeks_trained": len({w for w in trained if w >= since}),
        "per_week": round(len(recent) / weeks, 1),
        "streak": streak,
        "grid": [[(d, d in done, d > now) for d in (monday + timedelta(weeks=w, days=i) for i in range(7))]
                 for w in range(1 - GRID_WEEKS, 1)],
    }
