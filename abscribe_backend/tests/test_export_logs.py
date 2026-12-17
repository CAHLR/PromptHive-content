import csv
import datetime as dt
import json

from abscribe_backend import export_logs


def ts(day):
    return dt.datetime(2026, 12, day, 12, 0, tzinfo=dt.timezone.utc)


def sample():
    return {
        "questionGenerations": [{
            "id": "q1", "eventType": "question_generation", "userId": "author@berkeley.edu",
            "userName": "urban-wallaby", "serverTimestamp": ts(5), "generationRunId": "run1",
            "questions": [{"id": "a", "text": "1+1?", "answer": "2"},
                          {"id": "b", "text": "2+2?", "answer": "4"}],
        }],
        "hintGenerations": [{
            "id": "h1", "eventType": "hint_generation", "userId": "author@berkeley.edu",
            "serverTimestamp": ts(20), "hints": [{"hintId": "h1", "title": "Start"}],
        }],
        "promptHints": [
            {"id": "p2", "parentId": "p1", "userId": "other@berkeley.edu", "dateCreated": ts(6),
             "likedUsers": ["author@berkeley.edu"], "userMessages": [{"content": "v2"}]},
            {"id": "p1", "parentId": None, "userId": "author@berkeley.edu", "dateCreated": ts(4),
             "likedUsers": [], "userMessages": [{"content": "v1"}, {"content": "x", "hidden": True}]},
        ],
    }


def read_csv(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_default_export_hides_identities_but_keeps_joins(tmp_path):
    export_logs.export(sample(), tmp_path, env="dev", anonymiser=export_logs.Anonymiser("s"))
    text = "".join(p.read_text() for p in tmp_path.iterdir())
    assert "berkeley.edu" not in text and "urban-wallaby" not in text
    q = json.loads((tmp_path / "questionGenerations.jsonl").read_text())
    history = read_csv(tmp_path / "prompt_history.csv")
    # Same person, same code, across collections and likes.
    assert q["userId"] == history[0]["userId"]
    p2 = json.loads((tmp_path / "promptHints.jsonl").read_text().splitlines()[1])
    assert p2["likedUsers"] == [q["userId"]]


def test_item_tables_and_prompt_history(tmp_path):
    manifest = export_logs.export(sample(), tmp_path, env="dev", anonymiser=None)
    questions = read_csv(tmp_path / "questionGenerations_questions.csv")
    assert [r["text"] for r in questions] == ["1+1?", "2+2?"]
    assert questions[0]["log_generationRunId"] == "run1"
    history = read_csv(tmp_path / "prompt_history.csv")
    assert [r["promptId"] for r in history] == ["p1", "p2"]  # oldest first
    assert history[1]["parentId"] == "p1" and history[1]["likes"] == "1"
    assert history[0]["promptText"] == "v1"  # hidden messages left out
    assert manifest["counts"]["hintGenerations_hints"] == 1
    assert manifest["anonymised"] is False


def test_date_range(tmp_path):
    manifest = export_logs.export(sample(), tmp_path, env="dev", anonymiser=None,
                                  since=ts(5), until=ts(10))
    assert manifest["counts"]["questionGenerations"] == 1
    assert manifest["counts"]["hintGenerations"] == 0
    assert manifest["counts"]["promptHints"] == 1


def test_reads_only(monkeypatch):
    calls = []

    class Snap:
        id = "x"
        def to_dict(self): return {"a": 1}

    class Ref:
        def collection(self, name): calls.append(("collection", name)); return self
        def document(self, name): calls.append(("document", name)); return self
        def stream(self, timeout): return [Snap()]
        def __getattr__(self, name): raise AssertionError("write attempted: " + name)

    assert export_logs.read_collection(Ref(), "prod", "promptHints") == [{"a": 1, "id": "x"}]
    assert calls == [("collection", "PromptHive"), ("document", "prod"), ("collection", "promptHints")]
