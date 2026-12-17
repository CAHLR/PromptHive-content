"""Export PromptHive's Firestore logs to CSV and JSON Lines files.

Read-only: this script never writes to or deletes anything in Firestore.

Usage (from abscribe_backend/, with FIREBASE_SERVICE_ACCOUNT_PATH set):

    poetry run python -m abscribe_backend.export_logs --env dev --out exports

By default the export is safe to share outside the lab: user IDs and emails
are replaced with stable anonymous codes and display names are removed.
Pass --keep-identities only for exports that stay inside the lab.

See docs/LOGGING.md for what each collection and field means.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT_COLLECTION = "PromptHive"

# Collection name -> field that holds the time the record was made.
COLLECTIONS = {
    "questionGenerations": "serverTimestamp",
    "difficultyEstimates": "serverTimestamp",
    "hintGenerations": "serverTimestamp",
    "promptHints": "dateCreated",
    "prompt_hints": "dateCreated",  # older shared prompts, kept for history
    "scratchpadPromptHints": "dateCreated",
}

# Fields that identify a person. userId can be an instructor email on AWS.
ID_FIELDS = ("userId",)
NAME_FIELDS = ("userName",)
ID_LIST_FIELDS = ("likedUsers", "liked_users")


# ---------------------------------------------------------------------------
# Value cleaning
# ---------------------------------------------------------------------------
def to_plain(value: Any) -> Any:
    """Turn Firestore values (timestamps, nested maps) into JSON-safe values."""
    if isinstance(value, dict):
        return {k: to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain(v) for v in value]
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=dt.timezone.utc)
        return value.astimezone(dt.timezone.utc).isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def record_time(record: dict, field: str) -> Optional[dt.datetime]:
    value = record.get(field)
    if field == "serverTimestamp" and value is None:
        value = record.get("timestamp")
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if isinstance(value, dt.datetime):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    return None


class Anonymiser:
    """Replace user IDs with stable codes like ``u_3f9a1c2b``.

    The same person gets the same code everywhere in one export, so records
    can still be joined. Pass the same --salt to keep codes stable across
    exports; without it each export uses a new random salt.
    """

    def __init__(self, salt: Optional[str]):
        self.salt = salt or secrets.token_hex(16)

    def code(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        digest = hashlib.sha256(f"{self.salt}:{value}".encode()).hexdigest()
        return "u_" + digest[:12]

    def clean(self, record: dict) -> dict:
        out = dict(record)
        for field in ID_FIELDS:
            if field in out:
                out[field] = self.code(out[field])
        for field in NAME_FIELDS:
            out.pop(field, None)
        for field in ID_LIST_FIELDS:
            if isinstance(out.get(field), list):
                out[field] = [self.code(v) for v in out[field]]
        return out


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def get_client():
    """Build a read-only Firestore client from the same env vars as the logger."""
    import firebase_admin  # type: ignore
    from firebase_admin import credentials, firestore  # type: ignore

    path = (
        os.environ.get("FIREBASE_SERVICE_ACCOUNT_PATH")
        or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    )
    inline = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not path and not inline:
        raise SystemExit(
            "No Firebase key found. Set FIREBASE_SERVICE_ACCOUNT_PATH to the key file."
        )
    if not firebase_admin._apps:
        firebase_admin.initialize_app(
            credentials.Certificate(path or json.loads(inline)),
            name="[DEFAULT]",
        )
    return firestore.client()


def read_collection(client: Any, env: str, name: str) -> list[dict]:
    ref = client.collection(ROOT_COLLECTION).document(env).collection(name)
    return [{**(snap.to_dict() or {}), "id": snap.id} for snap in ref.stream(timeout=60)]


# ---------------------------------------------------------------------------
# Shaping
# ---------------------------------------------------------------------------
def in_range(record: dict, time_field: str, since, until) -> bool:
    if since is None and until is None:
        return True
    when = record_time(record, time_field)
    if when is None:
        return False
    if since is not None and when < since:
        return False
    if until is not None and when >= until:
        return False
    return True


def flatten(record: dict) -> dict:
    """One CSV row: plain values stay, lists and maps become JSON text."""
    row = {}
    for key, value in record.items():
        if isinstance(value, (dict, list)):
            row[key] = json.dumps(value, ensure_ascii=False)
        else:
            row[key] = value
    return row


def item_rows(collection: str, records: Iterable[dict]) -> tuple[Optional[str], list[dict]]:
    """Long tables with one row per question, scored item, or hint."""
    keep = ("id", "generationRunId", "userId", "lessonName", "spreadsheetId",
            "scratchpadId", "serverTimestamp")
    if collection == "questionGenerations":
        name, list_field = "questionGenerations_questions", "questions"
    elif collection == "difficultyEstimates":
        name, list_field = "difficultyEstimates_items", "itemResults"
    elif collection == "hintGenerations":
        name, list_field = "hintGenerations_hints", "hints"
    else:
        return None, []
    rows = []
    for record in records:
        for position, item in enumerate(record.get(list_field) or []):
            if not isinstance(item, dict):
                continue
            row = {f"log_{k}": record.get(k) for k in keep}
            row["position"] = position
            row.update(flatten(item))
            rows.append(row)
    return name, rows


def prompt_history_rows(records_by_collection: dict[str, list[dict]]) -> list[dict]:
    """One row per saved shared prompt, with the prompt it was built from."""
    rows = []
    seen = set()
    for collection in ("promptHints", "prompt_hints"):
        for record in records_by_collection.get(collection, []):
            if record["id"] in seen:
                continue  # promptHints copy wins over an older duplicate
            seen.add(record["id"])
            messages = record.get("userMessages") or []
            text = "\n\n".join(
                m.get("content", "") for m in messages
                if isinstance(m, dict) and not m.get("hidden")
            )
            liked = record.get("likedUsers") or record.get("liked_users") or []
            rows.append({
                "promptId": record["id"],
                "parentId": record.get("parentId") or record.get("parent_id"),
                "parentMissing": record.get("parentMissing"),
                "childrenIds": json.dumps(record.get("childrenIds") or [], ensure_ascii=False),
                "scratchpadId": record.get("scratchpadId"),
                "userId": record.get("userId"),
                "lessonName": record.get("lessonName"),
                "spreadsheetId": record.get("spreadsheetId"),
                "status": record.get("status"),
                "likes": len(liked),
                "lessonsTested": json.dumps(record.get("lessonsTested") or [], ensure_ascii=False),
                "model": record.get("model"),
                "temperature": record.get("temperature"),
                "dateCreated": record.get("dateCreated"),
                "sourceCollection": collection,
                "promptText": text,
            })
    rows.sort(key=lambda r: str(r.get("dateCreated") or ""))
    return rows


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def write_csv(path: Path, rows: list[dict]) -> None:
    columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def write_jsonl(path: Path, records: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def export(records_by_collection: dict[str, list[dict]], out_dir: Path, *, env: str,
           anonymiser: Optional[Anonymiser], since=None, until=None) -> dict:
    """Write every file for an export and return the manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    cleaned_all = {}
    for collection, records in records_by_collection.items():
        time_field = COLLECTIONS.get(collection, "serverTimestamp")
        kept = [r for r in records if in_range(r, time_field, since, until)]
        cleaned = [to_plain(anonymiser.clean(r) if anonymiser else r) for r in kept]
        cleaned.sort(key=lambda r: str(r.get(time_field) or r.get("timestamp") or ""))
        cleaned_all[collection] = cleaned
        counts[collection] = len(cleaned)
        if not cleaned:
            continue
        write_jsonl(out_dir / f"{collection}.jsonl", cleaned)
        write_csv(out_dir / f"{collection}.csv", [flatten(r) for r in cleaned])
        name, rows = item_rows(collection, cleaned)
        if name and rows:
            write_csv(out_dir / f"{name}.csv", rows)
            counts[name] = len(rows)

    history = prompt_history_rows(cleaned_all)
    if history:
        write_csv(out_dir / "prompt_history.csv", history)
    counts["prompt_history"] = len(history)

    manifest = {
        "exportedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "environment": env,
        "anonymised": anonymiser is not None,
        "since": since.isoformat() if since else None,
        "until": until.isoformat() if until else None,
        "counts": counts,
        "notes": "Field meanings: docs/LOGGING.md in CAHLR/PromptHive-content.",
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def parse_date(text: Optional[str]) -> Optional[dt.datetime]:
    if not text:
        return None
    value = dt.datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Export PromptHive logs (read-only).")
    parser.add_argument("--env", default="dev", help="dev (tests) or prod (real use). Default: dev")
    parser.add_argument("--out", default="exports", help="Folder to write into. Default: exports")
    parser.add_argument("--collections", nargs="+", choices=list(COLLECTIONS),
                        default=list(COLLECTIONS), help="Default: all")
    parser.add_argument("--since", help="Only records on or after this date, e.g. 2026-12-01")
    parser.add_argument("--until", help="Only records before this date, e.g. 2027-01-01")
    parser.add_argument("--keep-identities", action="store_true",
                        help="Keep user IDs and names. Lab-internal exports only.")
    parser.add_argument("--salt", help="Reuse a salt so anonymous codes match an earlier export.")
    args = parser.parse_args(argv)

    client = get_client()
    data = {name: read_collection(client, args.env, name) for name in args.collections}
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out) / f"prompthive-{args.env}-{stamp}"
    anonymiser = None if args.keep_identities else Anonymiser(args.salt)
    manifest = export(data, out_dir, env=args.env, anonymiser=anonymiser,
                      since=parse_date(args.since), until=parse_date(args.until))
    print(f"Wrote {out_dir}")
    for name, count in manifest["counts"].items():
        print(f"  {name}: {count}")
    if anonymiser and not args.salt:
        print("Tip: pass --salt next time if you need codes to match across exports.")


if __name__ == "__main__":
    main()
