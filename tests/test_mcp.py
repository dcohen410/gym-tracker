import json

from tracker import training
from tracker.mcp import TOOLS

from .conftest import TOKEN


def rpc(client, method, params=None, token=TOKEN, **headers):
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                       headers={"Authorization": f"Bearer {token}", **headers})


def call(client, tool, /, **args):
    result = rpc(client, "tools/call", {"name": tool, "arguments": args}).json["result"]
    text = result["content"][0]["text"]
    return text if result.get("isError") else json.loads(text)


def test_only_the_token_gets_in(client):
    assert rpc(client, "ping", token="wrong").status_code == 401
    assert rpc(client, "ping", Origin="https://evil.example").status_code == 403
    assert rpc(client, "ping").json["result"] == {}
    assert rpc(client, "initialize", {"protocolVersion": "2025-06-18"}).json["result"]["protocolVersion"] == "2025-06-18"
    assert client.get("/mcp", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 405


def test_the_whole_app_through_mcp(client):
    added = call(client, "add_exercises", exercises=[
        {"name": "Bench press", "muscle_groups": ["Chest", "Triceps"]}, {"name": "Squat", "muscle_groups": ["Legs"]},
        {"name": "Fly", "muscle_groups": ["Chest"]}])["added"]
    bench, squat, fly = (e["exercise_id"] for e in added)
    assert [e["name"] for e in call(client, "list_exercises", muscle_group="chest")["exercises"]] == ["Bench press", "Fly"]
    call(client, "update_exercise", exercise_id=bench, weight_increment_kg=5)
    bench_now = call(client, "update_exercise", exercise_id=bench, name="Barbell bench", key_exercise=True)
    assert bench_now["weight_increment_kg"] == 5

    w = call(client, "start_workout", exercise_ids=[bench], focus=["chest"], date="2026-01-05")
    assert w["focus"] == "Chest" and w["date"] == "2026-01-05"
    call(client, "add_workout_exercises", exercise_ids=[squat, fly])
    call(client, "remove_workout_exercise", exercise_id=fly)
    call(client, "log_exercise", exercise_id=bench, rep_range="low", max_weight_kg=100)
    call(client, "log_exercise", exercise_id=bench, one_rep_max_kg=120)
    assert [e["name"] for e in call(client, "finish_workout")["exercises"]] == ["Barbell bench"]
    assert call(client, "get_records")["records"][0] | {"low_reps_kg": 100, "one_rep_max_kg": 120} == \
        call(client, "get_records")["records"][0]

    again = call(client, "start_workout", repeat_workout_id=w["workout_id"])
    assert again["focus"] == "Chest" and again["date"] == training.today().isoformat()
    assert call(client, "log_exercise", exercise_id=bench, max_weight_kg=105)["new_personal_best"] is True
    assert call(client, "get_workout")["exercises"][0]["personal_bests"]["low_reps_kg"] == 105
    call(client, "update_workout", focus=["Legs"])
    assert call(client, "list_workouts")["under_way"]["focus"] == "Legs"
    call(client, "delete_workout", workout_id=again["workout_id"])
    assert call(client, "get_stats")["workouts"]["all_time"] == 1
    call(client, "delete_exercise", exercise_id=squat)
    assert len(call(client, "list_exercises")["exercises"]) == 2


def test_what_claude_sends_is_checked_all_the_way_down(client, gym):
    add = lambda **x: call(client, "add_exercises", exercises=[{"name": "Row", "muscle_groups": ["Back"], **x}])
    assert add(muscle_groups="Back") == "muscle_groups must be a list."   # not B, a, c and k
    assert add(muscle_groups=[5]) == "Everything in muscle_groups must be text."
    assert add(name=5) == "name must be text." and "doesn't take increment" in add(increment=5)
    assert call(client, "add_exercises", exercises=[{"name": "Row"}]) == "muscle_groups is needed."
    assert "exercise_ids can have 100" in call(client, "start_workout", exercise_ids=[1] * 101)
    assert "must look like" in call(client, "list_workouts", from_date="last week")
    assert "must be a whole number" in call(client, "get_workout", workout_id=10 ** 30)
    assert "isn't in the workout" in call(client, "start_workout", exercise_ids=[gym["Fly"].id],
                                          targets=[{"exercise_id": gym["Squat"].id, "sets": 3, "reps_from": 5}])
    assert "Row" not in str(call(client, "list_exercises")) and call(client, "list_workouts", to_date="2999-01-01")["under_way"] is None


def test_every_tool_says_what_it_takes():
    def look(schema):
        assert schema["type"]
        if schema["type"] == "array":
            look(schema["items"])
        if schema["type"] == "object":
            assert set(schema["required"]) <= set(schema["properties"])
            for prop in schema["properties"].values():
                look(prop)
    for _, _, schema, _ in TOOLS.values():
        look(schema)


def test_mistakes_are_explained_and_change_nothing(client, gym):
    assert "needed" in call(client, "delete_workout")
    assert "doesn't take" in call(client, "get_stats", nope=1)
    assert "already an exercise" in call(client, "add_exercises", exercises=[
        {"name": "Row", "muscle_groups": ["Back"]}, {"name": "Fly", "muscle_groups": ["Chest"]}])
    assert "Row" not in str(call(client, "list_exercises"))
    assert "future" in call(client, "start_workout", exercise_ids=[gym["Fly"].id], date="2999-01-01")
    assert "no exercise" in call(client, "start_workout", exercise_ids=[999])
    assert "no workout under way" in call(client, "finish_workout")
