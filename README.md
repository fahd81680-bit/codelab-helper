# CodeLab Helper

A helper for **CodeLab** homework (the Java practice website by Turing's Craft).

You click one button. The helper reads the question, writes an answer, and hands it in.
Then it goes to the next question and does it again, all by itself.

---

## What it does, step by step

1. You open a CodeLab question in Google Chrome.
2. You click the blue **{ }** button at the top of Chrome.
3. The helper **reads** the question.
4. It asks an AI (a computer brain) to **write an answer**.
5. It **checks** the answer on your computer first, to make sure it works.
6. It **puts the answer in the box** and presses **Submit**.
7. It **looks at the grade**.
   - ✅ Right? It goes to the next question.
   - ❌ Wrong? It reads what CodeLab said and tries **one more time**.
   - Still wrong? It skips that one and writes it down for you.
8. It **keeps going** until the end, then shows you a list of the ones you need to do yourself.

**To stop it:** press **Stop** in the little note in the corner, or click the **{ }** button again.

**Just want help with one question?** Right-click the **{ }** button and pick
**Draft this question only (don't submit)**. It writes the answer but does not hand it in.

---

## What you need

- A **Mac**
- **Google Chrome**
- An **OpenAI API key** (a secret password that lets the helper use the AI). You get it at platform.openai.com. Using it costs a little money.
- **Java**, so the helper can test answers. Get it by typing this in Terminal:

  ```bash
  brew install openjdk
  ```

---

## Setting it up (only once)

**Step 1: Save your secret key.**
Open Terminal and type:

```bash
nano ~/.codelab-api-key
```

Paste your key, press **Control + O**, then **Enter**, then **Control + X**.
The key lives on your computer only. It is **never** put in this project and **never** goes to GitHub.

**Step 2: Install the helper.**
Double-click **Install CodeLab Helper.command** in this folder.
If your Mac asks "Can Terminal open files?", click **OK**.
When it says **Done**, close the window.

**Step 3: Add the button to Chrome.**
1. In Chrome, go to `chrome://extensions`
2. Turn on **Developer mode** (switch in the top right corner)
3. Click **Load unpacked**
4. Pick the **extension** folder inside this folder

**Step 4: Pin the button.**
Click the puzzle piece 🧩 at the top of Chrome, then click the pin 📌 next to **CodeLab Draft**.

That's it! 🎉

---

## When it says "no"

The helper is careful. It will **not** touch the page when:

- it can't read the question,
- the question has a picture it would need to look at,
- the answer doesn't pass its own test,
- you switched to a different question while it was working,
- you typed in the answer box while it was working.

If the box already has your answer in it, it **asks you first** before changing it.

It also stops by itself after **5 skips in a row**, or when it reaches the end.

---

## It remembers and learns 🧠

Every question, answer, and grade is saved in a little database on your Mac.

- When an answer is wrong, the helper writes down **why**.
- Next time it sees that question, it **reads its old mistakes** first, so it doesn't make them again.
- It also looks at answers CodeLab **liked** on nearby questions, to copy their style.

Want to look inside? Double-click **Open CodeLab Database.command**.
Want to learn databases? Open **SQL practice.md**. It has fun practice questions about your own homework data.
(The answers are in **SQL practice answers.md**. No peeking! 🙈)

---

## Changed the code?

Double-click **Install CodeLab Helper.command** again, then press the 🔄 reload arrow on
**CodeLab Draft** in `chrome://extensions`.

---

## ⚠️ Please be smart about it

Your school has rules about doing your own homework. Using a tool that hands in work for you
might break those rules, and might break CodeLab's rules too. **You** are responsible for how you use it.
The best use: let it show you an answer, then **learn from it**.

---

## For grown-ups (technical details)

**How the pieces fit together**

- `extension/`: the Chrome extension (Manifest V3). `background.js` reads the page, fills the answer, presses Submit and Next.
- `codelab_assistant/native_host.py`: a small local program Chrome talks to through *native messaging*. It holds the API key, so the extension never sees it.
- `codelab_assistant/solver.py`: builds the prompt and calls OpenAI (`gpt-4.1-mini` by default) with plain `urllib`.
- `codelab_assistant/answer.py`: works out what kind of answer the question wants (statement, expression, method, class, program) and compiles it with `javac` the way CodeLab does. Given variables and "defined in the same class" methods get stand-ins.
- `codelab_assistant/extract.py`: turns the page text into an exercise. `feedback.py` reads the grade.
- `codelab_assistant/db.py`: the SQLite log (`exercises`, `choices`, `runs`, `attempts`, the `unfinished` view) and `lessons()`, which feeds past failures into the next prompt.
- `codelab_assistant/install_helper.py`: what the installer runs. It copies the helper to
  `~/Library/Application Support/CodeLab Assistant/` (macOS won't let Chrome run programs from Desktop),
  creates *your own* extension signing key in `.codelab/` (ignored by git), and registers the native host with Chrome.
- `cli.py`, `browser.py`: an older command-line version that drives Chrome with Playwright.

**Where things are kept**

- API key: `~/.codelab-api-key` (or the `OPENAI_API_KEY` environment variable)
- Database: `~/Library/Application Support/CodeLab Assistant/data/codelab.db`
- Helper log (never contains the key or answers): `.../CodeLab Assistant/data/helper.log`

**Running the tests**

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python -m playwright install chromium
./.venv/bin/python -m unittest tests.test_offline tests.test_answer tests.test_auto tests.test_browser_local tests.test_extension tests.test_auto_extension
```

The extension tests load the real extension in a test Chromium with pretend CodeLab pages and a pretend AI.
No real CodeLab account or API key is used.
