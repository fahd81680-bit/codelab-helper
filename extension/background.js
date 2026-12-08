// CodeLab Draft.
// Click the toolbar icon: auto run. Answer the open exercise, press Submit, read the grade, retry once with
//   CodeLab's feedback if it was not accepted, go to the next exercise, and repeat. Click again (or Stop) to stop.
// Right-click the icon > "Draft this question only": put a draft in the box without submitting.
// The OpenAI key stays in the local helper; nothing here sees it.

const HOST = "com.codelab.assistant";
const SITE = "https://codelab.turingscraft.com/";
const PANEL = "#wbOne-tabpanel";   // CodeLab's work area
const EDITOR = "#brace-editor, .ace_editor";  // CodeLab's ACE code editor (its id varies by question type)
const SUBMIT = '[data-testid="TC_LAB_WORKBENCH_SUBMIT_TRADEX"]';
const NEXT = '[data-testid="TC_LAB_WORKBENCH_NEXT"]';
const WORK_AREA = '[data-testid="TC_LAB_WORKBENCH_WORKAREA_LINK"]';
const busyTabs = new Set();
const runs = new Map();  // tabId -> {stop}

// ---------- functions that run inside the CodeLab page (each must be self-contained) ----------

// Installs window.__codelabDraftToast(text, kind). kind: "work" | "ok" | "error".
function pageInstallToast() {
  if (window.__codelabDraftToast && window.__codelabDraftToastVersion === 3) return;
  window.__codelabDraftToastVersion = 3;
  window.__codelabDraftToast = (text, kind) => {
    let box = document.getElementById("codelab-draft-toast");
    if (!box) {
      box = document.createElement("div");
      box.id = "codelab-draft-toast";
      box.setAttribute("role", "status");
      box.style.cssText = "position:fixed;right:20px;bottom:20px;z-index:2147483647;max-width:420px;" +
        "padding:12px 36px 12px 14px;border-radius:8px;font:14px/1.4 -apple-system,system-ui,sans-serif;" +
        "color:#fff;box-shadow:0 4px 16px rgba(0,0,0,.25);white-space:pre-line";
      const close = document.createElement("button");
      close.textContent = "×";
      close.setAttribute("aria-label", "Close");
      close.style.cssText = "position:absolute;top:4px;right:8px;background:none;border:0;color:#fff;" +
        "font-size:18px;cursor:pointer";
      close.onclick = () => box.remove();
      const msg = document.createElement("div");
      msg.className = "msg";
      const stop = document.createElement("button");
      stop.className = "stop";
      stop.textContent = "Stop";
      stop.style.cssText = "margin-top:8px;padding:3px 12px;border-radius:4px;border:1px solid #fff;" +
        "background:transparent;color:#fff;cursor:pointer;font:inherit";
      stop.onclick = () => { window.__codelabDraftStop = true; stop.textContent = "Stopping\u2026"; };
      box.append(msg, stop, close);
      document.body.appendChild(box);
    }
    box.style.background = kind === "ok" ? "#1e7d3a" : kind === "error" ? "#b3261e" : "#2f4f8f";
    box.querySelector(".msg").textContent = text;
    const stopButton = box.querySelector(".stop");
    if (!stopButton) { box.remove(); return window.__codelabDraftToast(text, kind); }  // a note from an older version
    stopButton.style.display = window.__codelabAutoRunning ? "block" : "none";
    if (!window.__codelabDraftStop) stopButton.textContent = "Stop";
    clearTimeout(box.__timer);
    if (kind === "ok") box.__timer = setTimeout(() => box.remove(), 12000);
  };
}

function pageToast(text, kind) {
  window.__codelabDraftToast(text, kind);
}

// Auto run flags in the page: whether a run is on (shows the Stop button) and whether Stop was pressed.
function pageAutoFlags(running, clearStop) {
  window.__codelabAutoRunning = running;
  if (clearStop) window.__codelabDraftStop = false;
  return !!window.__codelabDraftStop;
}

// What the work area shows now.
function pageStatus(panelSel) {
  const panel = document.querySelector(panelSel);
  if (!panel) return null;
  const text = panel.innerText;
  return {
    text,
    exerciseId: ((text.match(/^Exercise\s+(\d+)\b/m) || [])[1]) || "",
    status: ((text.match(/^(?:Exercise\s+\d+)?,\s*([a-z][a-z ]*)$/m) || [])[1] || "").trim(),
    busy: /Please wait|Initializing Codelab/.test(text),
    graded: /Print Results|Your Submission/.test(text),
  };
}

// Clicks Submit if it is on the page and enabled. CodeLab can keep it disabled for a moment after the
// answer changes, so the caller retries. Returns "clicked", "disabled" or "missing".
function pageSubmit(panelSel, submitSel) {
  const panel = document.querySelector(panelSel);
  const byText = panel ? Array.from(panel.querySelectorAll("button, input[type=submit], input[type=button]"))
    .find(b => (b.innerText || b.value || "").trim() === "Submit") : null;
  const el = document.querySelector(submitSel) || byText;
  if (!el || !(el.offsetWidth || el.offsetHeight)) return "missing";
  if (el.disabled || el.getAttribute("aria-disabled") === "true" || /\bdisabled\b/.test(el.className)) return "disabled";
  el.click();
  return "clicked";
}

// Shows the Work Area tab (the question and its answer box) if the Results tab is showing.
// Returns true if it had to switch.
function pageShowWorkArea(tabSel) {
  const tab = document.querySelector(tabSel);
  if (!tab || tab.classList.contains("active")) return false;
  (tab.querySelector("a, button") || tab).click();
  return true;
}

// Clicks a CodeLab control (Next, Work Area tab). Returns false if it is not on the page.
function pageClick(selector) {
  const el = document.querySelector(selector);
  if (!el) return false;
  if (el.disabled || el.getAttribute("aria-disabled") === "true") return false;
  (el.querySelector("a, button") || el).click();  // a tab's link sits inside its <li>; the Next arrow is an <i>
  return true;
}

// Reads the exercise. Returns {snapshot, exerciseId, state} or {error}.
async function pageRead(panelSel, editorSel) {
  window.__codelabDraftToast("Reading question…", "work");
  const ANSWER_NAME = /^\d+-\d+_\d+$/;
  const labelOf = el => {
    if (el.labels && el.labels.length) return Array.from(el.labels).map(l => l.innerText).join(" ").trim();
    const wrap = el.closest("label");
    if (wrap) return wrap.innerText.trim();
    const ids = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean);
    if (ids.length) return ids.map(id => (document.getElementById(id) || {}).innerText || "").join(" ").trim();
    return (el.parentElement ? el.parentElement.innerText : "").trim();
  };
  const take = () => {
    const panel = document.querySelector(panelSel);
    if (!panel) return null;
    const editors = Array.from(panel.querySelectorAll(editorSel)).filter(
      (el, i, list) => !list.some(other => other !== el && other.contains(el)));  // outermost editors only
    const editor = editors.length === 1 ? editors[0] : null;
    let aceValue = "";
    if (editor && window.ace) { try { aceValue = window.ace.edit(editor).getValue(); } catch (e) {} }
    const all = Array.from(panel.querySelectorAll("input, select, textarea"));
    const answers = all.filter(el => ANSWER_NAME.test(el.name || ""));
    return {
      snapshot: {
        text: panel.innerText,
        inputs: all.map(el => ({
          type: el.type || el.tagName.toLowerCase(), name: el.name || "", id: el.id || "",
          label: (el.type === "radio" || el.type === "checkbox") ? labelOf(el) : ""})),
        ace: !!editor,
        ace_value: aceValue,
        editors: editors.length,
        images: panel.querySelectorAll("img, canvas, object").length,
        frames: panel.querySelectorAll("iframe").length,
      },
      exerciseId: ((panel.innerText.match(/^Exercise\s+(\d+)\b/m) || [])[1]) || "",
      // What is in the answer controls right now, to spot edits made while the draft is being written.
      state: {
        ace: aceValue,
        values: answers.map(el => (el.type === "radio" || el.type === "checkbox") ? (el.checked ? "x" : "") : el.value),
      },
    };
  };
  let got = take();
  const end = Date.now() + 8000;  // a slow page can show the text before the answer controls
  while (got && !(got.snapshot.ace || got.state.values.length) && Date.now() < end) {
    await new Promise(r => setTimeout(r, 400));
    got = take();
  }
  if (!got) return {error: "No CodeLab exercise is open in this tab. Open one, then click the icon again."};
  if (got.snapshot.editors > 1) {
    return {snapshot: got.snapshot, error: `This exercise has ${got.snapshot.editors} code editors (several files). ` +
                   "The extension fills one editor only, so nothing was filled in."};
  }
  if (!got.exerciseId) return {error: "I couldn't find the exercise number on the page, so nothing was filled in."};
  return got;
}

// Puts the draft in the answer control after checking the page, then reads it back.
// Returns {ok: true, message} or {ok: false, message}.
async function pageInsert(panelSel, editorSel, before, draft, auto = false) {
  // auto: part of an auto run. Replaces what is in the box without asking, and the run shows the messages.
  const toast = auto ? () => {} : window.__codelabDraftToast;
  const fail = message => { toast(message, "error"); return {ok: false, message}; };
  const panel = document.querySelector(panelSel);
  if (!panel) return fail("The exercise is no longer on the page. Nothing was filled in.");
  const nowId = ((panel.innerText.match(/^Exercise\s+(\d+)\b/m) || [])[1]) || "";
  if (nowId !== before.exerciseId || draft.exercise !== before.exerciseId) {
    return fail(`You moved from exercise ${before.exerciseId} to ${nowId || "another page"} while the draft ` +
                "was being written, so nothing was filled in. Click the icon again on this exercise.");
  }
  const ANSWER_NAME = /^\d+-\d+_\d+$/;
  const editors = Array.from(panel.querySelectorAll(editorSel)).filter(
    (el, i, list) => !list.some(other => other !== el && other.contains(el)));
  const editor = editors.length === 1 ? editors[0] : null;
  const answers = Array.from(panel.querySelectorAll("input, select, textarea")).filter(el => ANSWER_NAME.test(el.name || ""));
  let aceValue = "";
  if (editor && window.ace) { try { aceValue = window.ace.edit(editor).getValue(); } catch (e) {} }
  const values = answers.map(el => (el.type === "radio" || el.type === "checkbox") ? (el.checked ? "x" : "") : el.value);
  if (aceValue !== before.state.ace || JSON.stringify(values) !== JSON.stringify(before.state.values)) {
    toast("You changed the answer while the draft was being written, so I left your answer as it is.", "error");
    return {ok: false, changed: true, message: "You changed the answer while it was working, so it stopped."};
  }
  const hasAnswer = aceValue.trim() !== "" || values.some(v => v !== "");
  if (hasAnswer && !auto) {
    document.getElementById("codelab-draft-toast")?.remove();
    if (!window.confirm(`CodeLab Draft: exercise ${nowId} already has an answer in the box.\n\n` +
                        "Replace it with the draft?")) {
      toast("Kept your answer. Nothing was changed.", "work");
      return {ok: false, message: "kept"};
    }
  }

  const a = draft.answer;
  if (draft.kind === "code") {
    if (!editor || !window.ace) return fail("I couldn't find CodeLab's code editor. Nothing was filled in.");
    const ed = window.ace.edit(editor);
    ed.setValue(a, 1);
    const back = ed.getValue().replace(/\r\n/g, "\n");
    if (back.trimEnd() !== a.replace(/\r\n/g, "\n").trimEnd()) {
      return fail("The draft did not show up correctly in the code editor. Check the box before submitting.");
    }
  } else if (draft.kind === "fill") {
    const names = (draft.answer_names && draft.answer_names.length) ? draft.answer_names : [draft.answer_name];
    const texts = names.length === 1 ? [a] : a.split("\n");
    if (texts.length !== names.length) return fail(`The draft has ${texts.length} answers for ${names.length} boxes. Nothing was filled in.`);
    const boxes = names.map(n => answers.filter(el => el.name === n && el.type !== "radio" && el.type !== "checkbox"));
    if (boxes.some(b => b.length !== 1)) return fail("I couldn't find every answer box. Nothing was filled in.");
    boxes.forEach(([box], i) => {
      const proto = box.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, "value").set.call(box, texts[i]);  // so the page's own code sees it
      box.dispatchEvent(new Event("input", {bubbles: true}));
      box.dispatchEvent(new Event("change", {bubbles: true}));
    });
    if (boxes.some(([box], i) => box.value !== texts[i])) return fail("The draft did not show up in the answer boxes. Nothing was filled in.");
  } else if (draft.kind === "choice") {
    const group = answers.filter(el => el.name === draft.answer_name);
    if (group.length !== (draft.options || []).length) {
      return fail(`The page shows ${group.length} choices, but ${draft.options.length} were read. Nothing was selected.`);
    }
    const picks = new Set(String(a).split(",").map(s => parseInt(s, 10)));
    group.forEach((el, i) => {
      const want = picks.has(i + 1);
      if (el.checked === want || (!want && !draft.multi)) return;  // picking a radio clears the others
      const target = (el.labels && el.labels[0]) || el.closest("label") || el;
      target.click();
      if (el.checked !== want) el.click();
    });
    const state = group.map(el => el.checked);
    if (state.some((c, i) => c !== picks.has(i + 1))) {
      return fail(`Choice ${a} did not end up selected. Check the choices before submitting.`);
    }
  } else {
    return fail("Unknown answer type. Nothing was filled in.");
  }
  const which = draft.kind === "choice" ? `Selected choice ${a}` : "Draft is in the answer box";
  const message = `Draft ready for exercise ${nowId}. ${which}. Review it, then press Submit yourself.` +
                  (draft.warning ? `\n\nNote: ${draft.warning}` : "");
  toast(message, draft.warning ? "work" : "ok");
  return {ok: true, message};
}

// ---------- extension side ----------

async function inPage(tabId, func, args = []) {
  const [res] = await chrome.scripting.executeScript({target: {tabId}, world: "MAIN", func, args});
  return res ? res.result : undefined;
}

async function badge(tabId, text, color) {
  try {
    await chrome.action.setBadgeText({tabId, text});
    if (color) await chrome.action.setBadgeBackgroundColor({tabId, color});
  } catch (e) {}
}

async function say(tabId, text, kind) {
  try {
    await inPage(tabId, pageInstallToast);
    await inPage(tabId, pageToast, [text, kind]);
  } catch (e) {}  // pages such as chrome:// cannot show a message; the badge still shows "!"
}

async function draftForTab(tab) {
  const tabId = tab.id;
  if (busyTabs.has(tabId)) return {ok: false, message: "busy"};
  busyTabs.add(tabId);
  await badge(tabId, "…", "#2f4f8f");
  try {
    if (!(tab.url || "").startsWith(SITE)) {
      await say(tabId, "Open a CodeLab exercise in this tab, then click the CodeLab Draft icon.", "error");
      await badge(tabId, "!", "#b3261e");
      return {ok: false, message: "not codelab"};
    }
    await inPage(tabId, pageInstallToast);
    const read = await inPage(tabId, pageRead, [PANEL, EDITOR]);
    if (!read || read.error) {
      const message = (read && read.error) || "I couldn't read this page. Nothing was filled in.";
      await say(tabId, message, "error");
      await badge(tabId, "!", "#b3261e");
      return {ok: false, message};
    }
    await inPage(tabId, pageToast, [`Writing a draft for exercise ${read.exerciseId}…`, "work"]);
    let reply;
    try {
      reply = await chrome.runtime.sendNativeMessage(HOST, {action: "draft", snapshot: read.snapshot});
    } catch (e) {
      reply = {ok: false, problem: "The CodeLab helper on this Mac didn't answer. Double-click " +
               "\"Install CodeLab Helper\" in the CodeLab Assistant folder once, then try again. " +
               `(Chrome said: ${e && e.message ? e.message : e})`};
    }
    if (!reply || !reply.ok) {
      const message = `Nothing was filled in. ${(reply && reply.problem) || "The helper gave no draft."}`;
      await say(tabId, message, "error");
      await badge(tabId, "!", "#b3261e");
      return {ok: false, message};
    }
    const result = await inPage(tabId, pageInsert, [PANEL, EDITOR, read, reply]);
    await badge(tabId, result && result.ok ? "✓" : "!", result && result.ok ? "#1e7d3a" : "#b3261e");
    return result;
  } catch (e) {
    const message = `Nothing was filled in. ${e && e.message ? e.message : e}`;
    await say(tabId, message, "error");
    await badge(tabId, "!", "#b3261e");
    return {ok: false, message};
  } finally {
    busyTabs.delete(tabId);
    setTimeout(() => badge(tabId, ""), 15000);
  }
}

// ---------- auto run ----------

const sleep = ms => new Promise(r => setTimeout(r, ms));
const MAX_TRIES = 2;            // first answer, then one retry with CodeLab's feedback
const MAX_SKIPS_IN_A_ROW = 5;   // something is probably wrong with the page; stop instead of skipping on
const GRADE_TIMEOUT_MS = 90000;
const MOVE_TIMEOUT_MS = 20000;

async function native(msg) {
  try {
    return await chrome.runtime.sendNativeMessage(HOST, msg);
  } catch (e) {
    return {ok: false, problem: "The CodeLab helper on this Mac didn't answer. Double-click \"Install CodeLab " +
            `Helper\" in the CodeLab Assistant folder once, then try again. (Chrome said: ${e && e.message ? e.message : e})`};
  }
}

// Waits until the work area has changed from `before` and has finished loading. Returns the status or null.
async function waitForChange(tabId, before, needGrade, timeoutMs) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    await sleep(500);
    const st = await inPage(tabId, pageStatus, [PANEL]);
    if (st && st.text !== before && !st.busy && (!needGrade || st.graded)) {
      await sleep(300);  // let the rest of the page settle
      return await inPage(tabId, pageStatus, [PANEL]);
    }
  }
  return null;
}

// Answers one exercise: draft, fill, submit, grade, and one retry. Returns
// {result: "correct" | "skipped" | "stopped" | "fatal", why}.
async function solveOne(tabId, exerciseId, run, show) {
  let previous = null;
  for (let attempt = 1; attempt <= MAX_TRIES; attempt++) {
    if (await inPage(tabId, pageShowWorkArea, [WORK_AREA])) await sleep(1000);  // results showing: back to the question
    const read = await inPage(tabId, pageRead, [PANEL, EDITOR]);
    if (read && read.snapshot) run.lastSnapshot = read.snapshot;  // so even a skip records the question
    if (!read || read.error) return {result: "skipped", why: (read && read.error) || "couldn't read the page"};
    if (read.exerciseId !== exerciseId) return {result: "fatal", why: `the page moved to exercise ${read.exerciseId}`};
    await show(`Exercise ${exerciseId}: writing an answer${attempt > 1 ? " (second try)" : ""}…`);
    const reply = await native({action: "draft", snapshot: read.snapshot, previous});
    if (!reply || !reply.ok) {
      return {result: "skipped", why: (reply && reply.problem) || "no draft", answer: reply && reply.failed_answer};
    }
    if (await stopRequested(tabId, run)) return {result: "stopped", why: "stopped before filling in the answer"};
    const put = await inPage(tabId, pageInsert, [PANEL, EDITOR, read, reply, true]);
    if (!put || !put.ok) return {result: put && put.changed ? "fatal" : "skipped", why: (put && put.message) || "couldn't fill in the answer"};
    if (await stopRequested(tabId, run)) return {result: "stopped", why: "answer filled in but not submitted"};

    await show(`Exercise ${exerciseId}: submitting${attempt > 1 ? " the second try" : ""}…`);
    const before = (await inPage(tabId, pageStatus, [PANEL])).text;
    let pressed = "missing";
    for (const end = Date.now() + 15000; Date.now() < end; await sleep(500)) {
      pressed = await inPage(tabId, pageSubmit, [PANEL, SUBMIT]);
      if (pressed === "clicked") break;
    }
    if (pressed !== "clicked") {
      return {result: "skipped", why: `the Submit button was ${pressed === "disabled" ? "still disabled" : "not there"} ` +
                                      "after 15 seconds (the answer is in the box, not submitted)"};
    }
    const graded = await waitForChange(tabId, before, true, GRADE_TIMEOUT_MS);
    if (!graded) return {result: "fatal", why: "no grade came back within 90 seconds"};
    const g = await native({action: "grade", text: graded.text, exercise: exerciseId, answer: reply.answer,
                            try: attempt, run: run.id});  // the helper also records the attempt
    if (g.ok && g.verdict === "correct") return {result: "correct"};
    if (/^correct/.test(graded.status)) return {result: "correct"};
    previous = {answer: reply.answer, feedback: (g && g.explanation) || "CodeLab did not accept it."};
    if (attempt === MAX_TRIES) {
      return {result: "skipped", why: `not accepted after ${MAX_TRIES} tries. CodeLab: ${previous.feedback.split("\n")[0]}`};
    }
  }
  return {result: "skipped", why: "not accepted"};
}

async function stopRequested(tabId, run) {
  if (run.stop) return true;
  // Only your Stop press or icon click stops a run. A moment when the page can't be reached (it is
  // re-rendering) is not a stop; the next step that needs the page reports any real problem.
  try { return !!(await inPage(tabId, pageAutoFlags, [true, false])); } catch (e) { return false; }
}

async function autoRun(tab) {
  const tabId = tab.id;
  if (!(tab.url || "").startsWith(SITE)) {
    await say(tabId, "Open a CodeLab exercise in this tab, then click the CodeLab Draft icon.", "error");
    return {ok: false, message: "not codelab"};
  }
  const run = {stop: false};
  runs.set(tabId, run);
  const correct = [], skipped = [];
  let ending = "";
  let skipsInRow = 0;
  const seen = new Set();
  const tally = () => `${correct.length} correct, ${skipped.length} skipped`;
  const show = async text => inPage(tabId, pageToast, [`Auto run: ${text}\n(${tally()})`, "work"]);
  await badge(tabId, "▶", "#2f4f8f");
  try {
    await inPage(tabId, pageInstallToast);
    await inPage(tabId, pageAutoFlags, [true, true]);
    run.id = (await native({action: "run_start"})).run_id || null;
    for (let step = 0; step < 1000; step++) {
      if (await stopRequested(tabId, run)) { ending = "Stopped."; break; }
      const st = await inPage(tabId, pageStatus, [PANEL]);
      if (!st) { ending = "No CodeLab work area on this page."; break; }
      if (st.exerciseId) {
        if (seen.has(st.exerciseId)) { ending = "Reached an exercise it already visited, so the run is over."; break; }
        seen.add(st.exerciseId);
        if (/^correct/.test(st.status)) {
          await show(`exercise ${st.exerciseId} is already correct, moving on…`);
        } else {
          run.lastSnapshot = null;
          const out = await solveOne(tabId, st.exerciseId, run, show);
          if (out.result !== "correct") {  // record every exercise that didn't end correct, and why
            const verdict = {skipped: "skipped", stopped: "stopped", fatal: "error"}[out.result] || "error";
            await native({action: "skip", verdict, exercise: st.exerciseId, reason: out.why, run: run.id,
                          snapshot: run.lastSnapshot, answer: out.answer || null});
          }
          if (out.result === "correct") { correct.push(st.exerciseId); skipsInRow = 0; }
          else if (out.result === "skipped") {
            skipped.push(`${st.exerciseId}: ${out.why}`); skipsInRow++;
          }
          else if (out.result === "stopped") { ending = `Stopped at exercise ${st.exerciseId} (${out.why}).`; break; }
          else { ending = `Stopped at exercise ${st.exerciseId}: ${out.why}.`; break; }
          if (skipsInRow >= MAX_SKIPS_IN_A_ROW) { ending = `${MAX_SKIPS_IN_A_ROW} exercises in a row were skipped, so it stopped to be safe.`; break; }
        }
      }
      if (await stopRequested(tabId, run)) { ending = "Stopped."; break; }
      const before = (await inPage(tabId, pageStatus, [PANEL])).text;
      if (!(await inPage(tabId, pageClick, [NEXT]))) { ending = "No next exercise. The run is over."; break; }
      if (!(await waitForChange(tabId, before, false, MOVE_TIMEOUT_MS))) { ending = "The Next button didn't move the page, so it stopped."; break; }
    }
  } catch (e) {
    ending = `Stopped by an error: ${e && e.message ? e.message : e}`;
  } finally {
    runs.delete(tabId);
    try { await inPage(tabId, pageAutoFlags, [false, true]); } catch (e) {}
    if (run.id) await native({action: "run_end", run: run.id, ending, correct: correct.length, skipped: skipped.length});
  }
  const summary = `Auto run finished. ${tally()}.\n${ending}` +
    (skipped.length ? `\n\nSkipped (do these yourself):\n${skipped.map(s => "• " + s).join("\n")}` : "");
  await say(tabId, summary, skipped.length || !/over\.$/.test(ending) ? "error" : "ok");
  await badge(tabId, skipped.length ? "!" : "✓", skipped.length ? "#b3261e" : "#1e7d3a");
  return {ok: true, correct, skipped, ending};
}

chrome.action.onClicked.addListener(async tab => {
  const run = runs.get(tab.id);
  if (run) {  // a second click stops the run after the current step
    run.stop = true;
    try { await inPage(tab.id, pageAutoFlags, [true, false]); await inPage(tab.id, pageToast, ["Stopping after this step…", "work"]); } catch (e) {}
    return;
  }
  autoRun(tab);
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({id: "draft-only", title: "Draft this question only (don't submit)", contexts: ["action"]});
});
chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === "draft-only" && tab && !runs.has(tab.id)) draftForTab(tab);
});
