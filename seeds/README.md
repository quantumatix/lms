# Seeds: course content, MCQs and setup scripts

Every script that writes lessons, quizzes, exercises or the admin account into MongoDB.
All of them connect with `MONGO_URI` (default `mongodb://localhost:27017`), database `lms_database`.

## Fill a new database

From the repo root on the server:

```bash
seeds/seed_all.sh
```

This runs everything in `python_core/` in the right order, then `admin_init.py`.
It reads `MONGO_URI` from `backend/.env`, and asks before touching a database that already has lessons.

## What's here

| Path | What it does | Safe to run? |
|---|---|---|
| `seed_all.sh` | Runs `python_core/` in order, then creates the admin | Yes, asks first |
| `export_quiz_questions.py` | Exports every MCQ to `quiz_export/` (see below) | Yes, read-only |
| `admin_init.py` | Creates `admin@lms.com` or resets its password (asks for it, or reads `ADMIN_PASSWORD`) | Yes |
| **`python_core/`** | **The current Python Core course: 24 lessons, 10 MCQs each (240 total)** | |
| `seed_master_lms.py` | Lessons 1–6: intro, variables, types, operators, I/O, if/else | Yes, upserts |
| `seed_master_lms_phase2.py` | Lessons 7–12: loops, nested loops, functions, arguments, return, lambda | Yes, upserts |
| `seed_master_lms_phase3.py` | Lessons 13–16: lists, tuples, sets, dicts | Yes, upserts |
| `seed_master_lms_phase4a.py` | Lessons 17–20: classes, objects, inheritance, polymorphism | Yes, upserts |
| `seed_master_lms_phase4b.py` | Lessons 21–24: files, exceptions, modules, APIs | Yes, upserts |
| `seed_master_exercises.py` | 5 practice exercises per lesson | Replaces all practice exercises |
| `seed_practice_interview.py` | Coding challenges and interview questions | Replaces both collections |
| `migrate_add_course_id.py` | Creates the Python Core course, links all content to it. Run last | Yes |
| **`mcq/`** | **AI-generated MCQs (Gemini)** | |
| `seed_all_mcqs.py` | Generates 5 MCQs with Gemini per lesson | No: replaces hand-written quizzes, costs API calls |
| `generate_missing_mcqs.py` | Same, with retries and a report in `tmp/mcq_generation_report.txt` | No: same as above |
| `practice_stored.json` | 11 saved practice questions (not loaded by anything) | n/a |
| **`old/`** | **Earlier curriculum versions, kept for reference** | **Don't run on production** |
| `seed_syllabus.py` | 24-lesson syllabus, short theory | Deletes all lessons |
| `seed_30day_masterclass.py` | 30-day course (`day1`…`day30`) | Deletes all lessons and exercises |
| `seed_mega_curriculum.py` | 81 lessons plus 29 placeholders, templated MCQs | Deletes all lessons |
| `seed_unified_syllabus.py` | Unified syllabus (was `backend/seed_ultimate_content.py`) | Deletes all lessons |
| `seed_detailed_content.py` | Longer theory for the `intro` lesson | Overwrites `intro` |
| `seed_ultimate_content.py` | Longer theory for `vars`, `types`, `operators`; new `vars` exercises | Overwrites those lessons |
| `seed_lesson_system.py` | Module-based lessons | Broken (syntax error) |

About `mcq/`: both scripts were written for the 30-day course (`day1`…`day30`). They only count questions
in the separate `mcqs` collection, which the `python_core/` seeds don't use, so on the current course
they'd treat every lesson as empty and overwrite its 10 hand-written MCQs with 5 generated ones.
They aren't needed: when a lesson has no quiz, the lesson page generates one on first view.

## Quiz question export

`quiz_export/quiz_questions.csv` (opens in Excel / Google Sheets) and `.json` hold every MCQ found in these
scripts: the 240 Python Core questions first, then the old curricula (marked `Old: ...` in the `course` column;
the 220 from `seed_mega_curriculum` are templated filler). The `answer_in_options` column flags questions
whose answer doesn't match any option.

To refresh it after editing a seed script:

```bash
python3 seeds/export_quiz_questions.py
```

To export what's in a live database instead, including questions generated in the admin panel or by AI
on the lesson page (read-only; writes `quiz_export/quiz_questions_db.*`, which git ignores):

```bash
backend/venv/bin/python seeds/export_quiz_questions.py --db
```

Run any single script with the backend's Python, from the repo root:

```bash
backend/venv/bin/python seeds/python_core/seed_master_lms.py
```
