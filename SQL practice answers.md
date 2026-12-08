# Answers to SQL practice

Your query can look different and still be right: compare the results, not the text.

```sql
-- 1
SELECT * FROM exercises;

-- 2
SELECT exercise_id, question FROM exercises WHERE kind = 'choice';

-- 3  (times are to the second, so two attempts can tie; attempt_id breaks the tie, since ids only go up)
SELECT * FROM attempts ORDER BY attempted_at DESC, attempt_id DESC LIMIT 5;

-- 4  (% matches any text; this finds 'Chapter 3: ...' but not 'Chapter 30')
SELECT exercise_id, section, question FROM exercises WHERE chapter LIKE 'Chapter 3:%';

-- 5
SELECT COUNT(*) FROM exercises;

-- 6
SELECT verdict, COUNT(*) AS how_many FROM attempts GROUP BY verdict;

-- 7
SELECT chapter, COUNT(*) AS exercises FROM exercises GROUP BY chapter ORDER BY exercises DESC;

-- 8  (WHERE filters rows before grouping; HAVING filters the groups)
SELECT exercise_id, COUNT(*) AS attempts FROM attempts GROUP BY exercise_id HAVING COUNT(*) > 1;

-- 9
SELECT a.attempted_at, a.exercise_id, e.question, a.answer, a.verdict
FROM attempts a JOIN exercises e ON e.exercise_id = a.exercise_id;

-- 10
SELECT e.exercise_id, e.question, c.option_number, c.label
FROM choices c JOIN exercises e ON e.exercise_id = c.exercise_id
ORDER BY e.exercise_id, c.option_number;

-- 11  (a plain JOIN would drop runs that have no attempts; LEFT JOIN keeps them, with NULLs.
--      COUNT(a.attempt_id) counts only non-NULL values, so those runs show 0)
SELECT r.run_id, r.started_at, COUNT(a.attempt_id) AS attempts
FROM runs r LEFT JOIN attempts a ON a.run_id = r.run_id
GROUP BY r.run_id ORDER BY r.run_id;

-- 12
SELECT DISTINCT exercise_id FROM attempts WHERE try_number = 2 AND verdict = 'correct';

-- 13  (first tries only; the comparison verdict = 'correct' is 1 or 0, so AVG gives the share)
SELECT e.chapter,
       COUNT(*) AS first_tries,
       ROUND(100.0 * AVG(a.verdict = 'correct'), 1) AS percent_correct
FROM attempts a JOIN exercises e ON e.exercise_id = a.exercise_id
WHERE a.try_number = 1
GROUP BY e.chapter
ORDER BY percent_correct;

-- 14
SELECT exercise_id, question FROM exercises
WHERE exercise_id NOT IN (SELECT exercise_id FROM attempts WHERE verdict = 'correct');

-- 15
SELECT feedback AS reason, COUNT(*) AS times FROM attempts
WHERE verdict = 'skipped' GROUP BY feedback ORDER BY times DESC;
```

**Design questions**
- *Choices as a table:* questions have different numbers of choices. Separate rows mean no empty `choice5` columns and no new column when a question has 6 choices, and you can query choices like any other data (question 10). This is called normalization.
- *Stored counts:* `correct_count` is quick to read and records what the run reported at the time. The risk is the two disagreeing if attempts are later edited or deleted. Data you can compute is usually computed, unless reading it is slow or you want a snapshot.
- *Run length:* `ROUND((julianday(ended_at) - julianday(started_at)) * 24 * 60, 1) AS minutes FROM runs`.
