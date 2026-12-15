"""
Export every MCQ quiz question to JSON and CSV (the CSV opens in Excel / Google Sheets).

  python3 seeds/export_quiz_questions.py         read the seed scripts in seeds/ (no database needed)
  backend/venv/bin/python seeds/export_quiz_questions.py --db
                                                read the live database: every lesson's quiz plus the
                                                'mcqs' collection (admin-panel and AI-generated questions)

Output goes to seeds/quiz_export/: quiz_questions.{json,csv}, or quiz_questions_db.{json,csv} with --db.
--db uses MONGO_URI from the environment, else from backend/.env. It only reads, never writes.
"""
import argparse
import ast
import csv
import importlib.util
import json
import os
import re
import sys
import types
from pathlib import Path

SEEDS_DIR = Path(__file__).resolve().parent
REPO_DIR = SEEDS_DIR.parent
OUT_DIR = SEEDS_DIR / "quiz_export"

# Seed scripts in the order seed_all.sh runs them; everything else that has quizzes follows.
PYTHON_CORE_ORDER = [
    "seed_master_lms.py", "seed_master_lms_phase2.py", "seed_master_lms_phase3.py",
    "seed_master_lms_phase4a.py", "seed_master_lms_phase4b.py",
]


# ------------------------------------------------------------------ from seed scripts

def _install_fake_pymongo():
    """Seed scripts create a MongoClient when imported. Replace pymongo with a stub that accepts
    client["db"]["collection"] but refuses any actual call, so an import can never touch a database."""
    class _NoDB:
        def __getitem__(self, _):
            return self
        def __getattr__(self, _):
            return self
        def __call__(self, *a, **k):
            raise RuntimeError("database access is disabled while exporting")
    fake = types.ModuleType("pymongo")
    fake.MongoClient = lambda *a, **k: _NoDB()
    sys.modules["pymongo"] = fake


def _lessons_in(obj, seen):
    """Yield every dict that has an 'mcq_quiz' list, anywhere inside obj."""
    if id(obj) in seen:
        return
    seen.add(id(obj))
    if isinstance(obj, dict):
        if isinstance(obj.get("mcq_quiz"), list):
            yield obj
        for v in obj.values():
            yield from _lessons_in(v, seen)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _lessons_in(v, seen)


def _lessons_from_broken_file(text):
    """For a script that no longer parses: pull out each "mcq_quiz": [...] block on its own and
    attribute it to the nearest "id"/"title" before it."""
    for m in re.finditer(r'"mcq_quiz"\s*:\s*\[', text):
        start = m.end() - 1
        quiz = None
        for end in (i for i, ch in enumerate(text[start:], start) if ch == "]"):
            try:
                quiz = ast.literal_eval(text[start:end + 1])
                break
            except (ValueError, SyntaxError):
                continue
        if quiz is None:
            continue
        ids = list(re.finditer(r'"id"\s*:\s*"([^"]+)"', text[:start]))
        title = re.search(r'"title"\s*:\s*"([^"]+)"', text[ids[-1].end():start]) if ids else None
        yield {"id": ids[-1].group(1) if ids else "", "title": title.group(1) if title else "", "mcq_quiz": quiz}


def from_scripts():
    _install_fake_pymongo()
    core = [SEEDS_DIR / "python_core" / n for n in PYTHON_CORE_ORDER]
    # mcq/ is left out: those scripts hold no questions, they generate them with Gemini at run time.
    others = sorted(p for d in ("python_core", "old") for p in (SEEDS_DIR / d).glob("*.py")
                    if p not in core and "mcq_quiz" in p.read_text())
    records = []
    for path in core + others:
        rel = path.relative_to(SEEDS_DIR).as_posix()
        course = "Python Core" if path.parent.name == "python_core" else f"Old: {path.stem}"
        text = path.read_text()
        try:
            ast.parse(text)
        except SyntaxError:
            lessons = list(_lessons_from_broken_file(text))
        else:
            spec = importlib.util.spec_from_file_location(f"_seed_{path.stem}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)  # __name__ is not "__main__", so the seed itself never runs
            seen = set()
            lessons = [l for v in vars(module).values() if not isinstance(v, types.ModuleType)
                       for l in _lessons_in(v, seen)]
        for lesson in lessons:
            for n, q in enumerate(lesson["mcq_quiz"], 1):
                records.append(_record(course, lesson, n, q, rel))
    return records


# ------------------------------------------------------------------ from the database

def _mongo_uri():
    if os.getenv("MONGO_URI"):
        return os.environ["MONGO_URI"]
    env = REPO_DIR / "backend" / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and key.strip() == "MONGO_URI":
                return value.strip().strip("'\"")
    return "mongodb://localhost:27017"


def from_database():
    from pymongo import MongoClient
    uri = _mongo_uri()
    db = MongoClient(uri, serverSelectionTimeoutMS=8000)["lms_database"]
    try:
        db.command("ping")
    except Exception as e:
        sys.exit(f"Cannot reach MongoDB at {re.sub(r'//[^@/]*@', '//***@', uri)}: {str(e).split(' (configured')[0]}")

    courses = {c.get("id"): c.get("name") or c.get("title") or c.get("id") for c in db.courses.find({}, {"_id": 0})}
    lessons = list(db.lessons.find({}, {"_id": 0, "id": 1, "title": 1, "course_id": 1, "category_title": 1,
                                        "difficulty": 1, "mcq_quiz": 1}))
    titles = {(l.get("course_id"), l.get("id")): l.get("title") for l in lessons}

    by_key = {}  # the MCQ scripts copy the same questions into both places; list each once
    def add(rec):
        """Returns True if the question is new, False if it was merged into an existing one."""
        key = (rec["course"], rec["lesson_id"], rec["question"].strip())
        if key in by_key:
            if rec["source"] not in by_key[key]["source"]:
                by_key[key]["source"] += " + " + rec["source"]
            return False
        by_key[key] = rec
        return True

    numbering = {}  # (course, lesson) -> last question number used
    for l in sorted(lessons, key=lambda l: (str(l.get("course_id")), str(l.get("id")))):
        course = courses.get(l.get("course_id"), l.get("course_id") or "(no course)")
        for n, q in enumerate(l.get("mcq_quiz") or [], 1):
            add(_record(course, l, n, q, "lesson quiz"))
            numbering[(course, l.get("id", ""))] = n
    for q in db.mcqs.find({}, {"_id": 0}).sort([("course_id", 1), ("lesson_id", 1)]):
        lesson = {"id": q.get("lesson_id", ""), "title": titles.get((q.get("course_id"), q.get("lesson_id")), q.get("topic", "")),
                  "difficulty": q.get("difficulty", "")}
        course = courses.get(q.get("course_id"), q.get("course_id") or "(no course)")
        rec = _record(course, lesson, 0, q, "mcqs collection")
        if add(rec):  # number new questions after the lesson's own quiz
            rec["no"] = numbering[(course, lesson["id"])] = numbering.get((course, lesson["id"]), 0) + 1
    return list(by_key.values())


# ------------------------------------------------------------------ output

def _record(course, lesson, n, q, source):
    options = [str(o) for o in (q.get("options") or q.get("choices") or [])]
    answer = str(q.get("answer") or q.get("correct_answer") or "")
    return {
        "course": course,
        "lesson_id": lesson.get("id", ""),
        "lesson_title": lesson.get("title", ""),
        "category": lesson.get("category_title", ""),
        "difficulty": lesson.get("difficulty", ""),
        "no": n,
        "question": str(q.get("question") or q.get("text") or ""),
        "options": options,
        "answer": answer,
        "explanation": str(q.get("explanation") or ""),
        "answer_in_options": answer in options,
        "source": source,
    }


def write(records, stem):
    OUT_DIR.mkdir(exist_ok=True)
    json_path, csv_path = OUT_DIR / f"{stem}.json", OUT_DIR / f"{stem}.csv"
    json_path.write_text(json.dumps(records, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    n_opts = max((len(r["options"]) for r in records), default=4)
    cols = ["course", "lesson_id", "lesson_title", "category", "difficulty", "no", "question",
            *[f"option_{i}" for i in range(1, n_opts + 1)], "answer", "explanation", "answer_in_options", "source"]
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:  # BOM so Excel reads UTF-8 correctly
        w = csv.writer(f)
        w.writerow(cols)
        for r in records:
            opts = r["options"] + [""] * (n_opts - len(r["options"]))
            w.writerow([r["course"], r["lesson_id"], r["lesson_title"], r["category"], r["difficulty"], r["no"],
                        r["question"], *opts, r["answer"], r["explanation"],
                        "yes" if r["answer_in_options"] else "NO", r["source"]])
    return json_path, csv_path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", action="store_true", help="export from MongoDB instead of the seed scripts")
    args = ap.parse_args()

    records = from_database() if args.db else from_scripts()
    paths = write(records, "quiz_questions_db" if args.db else "quiz_questions")

    print(f"{len(records)} quiz questions exported\n")
    counts = {}
    for r in records:
        c = counts.setdefault(r["course"], [0, set(), 0])
        c[0] += 1
        c[1].add(r["lesson_id"])
        c[2] += not r["answer_in_options"]
    for course, (n, lessons, bad) in counts.items():
        note = f"  ({bad} with an answer that isn't one of the options)" if bad else ""
        print(f"  {course:42} {n:5} questions, {len(lessons):3} lessons{note}")
    print()
    for p in paths:
        print(f"  {p.relative_to(REPO_DIR)}")


if __name__ == "__main__":
    main()
