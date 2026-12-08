# SQL practice with your CodeLab database

Every auto run now records what happened in a database file: each question it read, each answer it submitted, the grade, and each run. The file fills up as you use the extension, so the data is real and yours.

## Opening it

The file is `~/Library/Application Support/CodeLab Assistant/data/codelab.db`. It appears after your first run with the new version.

- **Easiest:** install the free [DB Browser for SQLite](https://sqlitebrowser.org/dl/), then double-click **Open CodeLab Database.command** in this folder. Use the **Browse Data** tab to look at tables and the **Execute SQL** tab to run queries.
- **Without installing anything:** the same double-click opens it in Terminal with `sqlite3` instead. Type a query ending in `;` and press Return. Type `.headers on` and `.mode column` first for readable output, and `.quit` to leave.

Only read from it while you learn (`SELECT`). The extension writes to it, and a stray `DELETE` would lose your history. If you want to experiment with changes, copy the file first and open the copy.

## The tables

```
runs  1 ──< attempts >── 1  exercises  1 ──< choices
```

Read `1 ──<` as "one ... has many". One exercise has many attempts; one run has many attempts; one exercise has many choices.

| Table | One row is | Key columns |
|---|---|---|
| `exercises` | a question the extension has read | `exercise_id` (primary key), `chapter`, `section`, `kind` (code / fill / choice), `format` (statement, method, ...), `question` (the instructions), `full_text` (the entire question as shown: notes, sample runs, choices, starter code) |
| `choices` | one answer choice of a multiple-choice question | `exercise_id` (foreign key), `option_number`, `label` |
| `runs` | one click of the icon (one auto run) | `run_id` (primary key), `started_at`, `ended_at`, `ending`, `correct_count`, `skipped_count` |
| `attempts` | one submission, or one skip | `attempt_id` (primary key), `exercise_id` and `run_id` (foreign keys), `try_number`, `answer`, `verdict` (submitted: correct / rejected / compile_error / unclear; not submitted: skipped / stopped / error), `feedback` (CodeLab's explanation, or why it was skipped) |

There is also a **view** called `unfinished`: a saved query you use like a table. `SELECT * FROM unfinished;` lists every exercise whose latest attempt wasn't correct, with the reason. Try exercise 14 before you look at how it's built: `SELECT sql FROM sqlite_master WHERE name = 'unfinished';`

The extension reads this database too. Before answering an exercise, it collects that exercise's failed answers with CodeLab's feedback, plus answers CodeLab accepted for other exercises in the same section, and shows them to the AI. That's what the `lessons()` function in `codelab_assistant/db.py` does, with three ordinary SELECTs. Once you're through Level 3, reading it is a good exercise.

To see exactly how a table was created: `SELECT sql FROM sqlite_master WHERE name = 'attempts';`

## Exercises

Do them in order; each adds one idea. Answers are in `SQL practice answers.md`. Try first, then check.

**Level 1: reading one table**
1. Show every column of every exercise. *(SELECT \*)*
2. Show only the id and question of exercises whose kind is `'choice'`. *(WHERE)*
3. Show the 5 most recent attempts, newest first. *(ORDER BY, LIMIT)*
4. Show the exercises from Chapter 3. The chapter column holds text like `'Chapter 3: Input and output'`. *(LIKE with %)*

**Level 2: counting and grouping**
5. How many exercises are in the table? *(COUNT)*
6. How many attempts have each verdict? One row per verdict. *(GROUP BY)*
7. How many exercises does each chapter have, biggest first? *(GROUP BY, ORDER BY a count)*
8. Which exercises were attempted more than once? *(HAVING, which filters after grouping, unlike WHERE)*

**Level 3: joining tables**
9. List every attempt with its exercise's question next to it. *(JOIN ... ON)*
10. List the choices of every multiple-choice question, with the question text, in order. *(JOIN, ORDER BY two columns)*
11. For each run, show when it started and how many attempts it made, including runs with zero attempts. *(LEFT JOIN, and why it differs from JOIN)*

**Level 4: real questions about your work**
12. Which exercises needed a second try and then got it right? *(two conditions in WHERE, or a self-join)*
13. Your first-try success rate per chapter, as a percentage. *(CASE inside SUM, or AVG of a 0/1 expression)*
14. Exercises that have never been answered correctly. *(NOT IN or NOT EXISTS with a subquery)*
15. The most common reasons for skips. *(GROUP BY on a text column)*

**Bonus: thinking about the design**
- Why is `choices` its own table instead of columns `choice1`, `choice2`, ... in `exercises`?
- `runs.correct_count` can be computed from `attempts`. Why might you store it anyway, and what's the risk of storing it?
- What would you add to answer "how long did each run take"? (Hint: you already have it. Look at the time columns and SQLite's `julianday()`.)
