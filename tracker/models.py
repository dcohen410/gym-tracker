"""Tables. Weights are kilograms."""
from datetime import date

from sqlalchemy import Boolean, Column, Date, Float, ForeignKey, Index, Integer, String, Table, or_, text
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

RANGES = {"high": "High", "medium": "Medium", "low": "Low"}
REPS = {"high": "13+", "medium": "6–12", "low": "1–5"}   # the usual ranges for endurance, size and strength
CARDIO = ("Walk", "Run", "Ride", "Elliptical", "Row", "Stair Climber")

# What a workout can focus on, and the muscles in each.
AREAS = {
    "Chest": ("Chest",),
    "Back": ("Traps", "Upper back", "Lats", "Lower back"),
    "Shoulders": ("Neck", "Shoulders"),
    "Arms": ("Biceps", "Triceps", "Forearms"),
    "Legs": ("Glutes", "Outer hips", "Inner thighs", "Quads", "Hamstrings", "Calves"),
    "Core": ("Abs", "Obliques"),
}
AREA_OF = {name.casefold(): area for area, muscles in AREAS.items() for name in (area, *muscles)}

exercise_groups = Table(
    "exercise_groups", Base.metadata,
    Column("exercise_id", ForeignKey("exercises.id", ondelete="CASCADE"), primary_key=True),
    Column("group_id", ForeignKey("muscle_groups.id", ondelete="CASCADE"), primary_key=True),
)


class MuscleGroup(Base):
    __tablename__ = "muscle_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40, collation="NOCASE"), unique=True)


class Exercise(Base):
    __tablename__ = "exercises"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80, collation="NOCASE"), unique=True)
    key: Mapped[bool] = mapped_column(Boolean, default=False)       # shown on the Records page
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)    # deleted, but past workouts use it
    increment: Mapped[float] = mapped_column(Float, default=2.5, server_default="2.5")   # not used now; kept so what was set isn't lost
    note: Mapped[str] = mapped_column(String(200), default="", server_default="")   # "Seat 4", shown in every workout
    groups: Mapped[list[MuscleGroup]] = relationship(secondary=exercise_groups, order_by=MuscleGroup.name)

    @property
    def areas(self) -> list[str]:
        """Where it's offered. Presses and rows work the arms and shoulders too, but they're chest and back exercises.
        A muscle group someone has added is its own area."""
        found = dict.fromkeys(AREA_OF.get(g.name.casefold(), g.name) for g in self.groups)
        for helper in ("Arms", "Shoulders"):
            if len(found) > 1:
                found.pop(helper, None)
        return list(found)


class Workout(Base):
    __tablename__ = "workouts"
    # One under way at a time, even if Start is tapped twice.
    __table_args__ = (Index("one_under_way", "finished", unique=True, sqlite_where=text("finished = 0")),)
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    focus: Mapped[str] = mapped_column(String(200), default="")     # "Chest, Arms", as it was on the day
    name: Mapped[str] = mapped_column(String(80), default="", server_default="")   # the saved workout's
    cardio: Mapped[str | None] = mapped_column(String(20))
    cardio_minutes: Mapped[int | None] = mapped_column(Integer)
    finished: Mapped[bool] = mapped_column(Boolean, default=False)
    entries: Mapped[list["Entry"]] = relationship(back_populates="workout", order_by="Entry.sort, Entry.id",
                                                  cascade="all, delete-orphan")

    @property
    def done(self) -> list["Entry"]:
        return [e for e in self.entries if e.done]

    @property
    def title(self) -> str:
        return self.name or self.focus or "Workout"

    @property
    def summary(self) -> str:
        cardio = [f"{self.cardio} {self.cardio_minutes} min"] if self.cardio_minutes else []
        return ", ".join(cardio + [e.exercise.name for e in (self.done if self.finished else self.entries)])


class SavedWorkout(Base):
    """A list of exercises to load again."""
    __tablename__ = "saved_workouts"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80, collation="NOCASE"), unique=True)
    focus: Mapped[str] = mapped_column(String(200), default="")
    last_used: Mapped[date | None] = mapped_column(Date)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")   # kept, but not offered to start
    items: Mapped[list["SavedExercise"]] = relationship(order_by="SavedExercise.sort", cascade="all, delete-orphan")

    @property
    def exercises(self) -> list[Exercise]:
        return [i.exercise for i in self.items if not i.exercise.hidden]

    @property
    def targets(self) -> dict[int, str]:
        return {i.exercise_id: i.target for i in self.items}


class SavedExercise(Base):
    __tablename__ = "saved_exercises"
    saved_id: Mapped[int] = mapped_column(ForeignKey("saved_workouts.id", ondelete="CASCADE"), primary_key=True)
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"), primary_key=True)
    sort: Mapped[int] = mapped_column(Integer)
    target: Mapped[str] = mapped_column(String(20), default="", server_default="")   # "3 × 8–10", or nothing
    exercise: Mapped[Exercise] = relationship()


class Setting(Base):
    __tablename__ = "settings"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


class Connection(Base):
    """A copy of Claude allowed to use the tracker. Only hashes of its tokens are kept; times are Unix seconds."""
    __tablename__ = "connections"
    id: Mapped[int] = mapped_column(primary_key=True)
    created: Mapped[int] = mapped_column(Integer)
    renewed: Mapped[int] = mapped_column(Integer)
    password_mark: Mapped[str] = mapped_column(String(16))          # a new password ends the connection
    access_hash: Mapped[str] = mapped_column(String(64), unique=True)
    access_ends: Mapped[int] = mapped_column(Integer)
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True)
    old_refresh_hash: Mapped[str | None] = mapped_column(String(64))


class Device(Base):
    """A phone that asked to be told when a rest is done: its push address, and the keys that encrypt what's sent."""
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str] = mapped_column(String(100))
    auth: Mapped[str] = mapped_column(String(40))


class Entry(Base):
    """One exercise in a workout: the rep range and the heaviest weight, not each set. 0 kg is body weight."""
    __tablename__ = "entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    workout_id: Mapped[int] = mapped_column(ForeignKey("workouts.id", ondelete="CASCADE"), index=True)
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id"), index=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    rep_range: Mapped[str] = mapped_column(String(10))
    target: Mapped[str] = mapped_column(String(20), default="", server_default="")   # the saved workout's, on the day
    sets: Mapped[int | None] = mapped_column(Integer)               # not asked for any more, but older workouts have it
    weight: Mapped[float | None] = mapped_column(Float)
    one_rep_max: Mapped[float | None] = mapped_column(Float)
    workout: Mapped[Workout] = relationship(back_populates="entries")
    exercise: Mapped[Exercise] = relationship()

    @hybrid_property
    def done(self) -> bool:
        return self.sets is not None or self.weight is not None or self.one_rep_max is not None

    @done.inplace.expression
    @classmethod
    def _done_sql(cls):
        return or_(cls.sets.is_not(None), cls.weight.is_not(None), cls.one_rep_max.is_not(None))
