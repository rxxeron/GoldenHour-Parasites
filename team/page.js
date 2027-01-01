// Text from visitors and callers is only ever set as text, never as HTML.
const EVERY = 3000;
const JOBS = {
  READ_MESSAGE: "Turn a message into facts",
  READ_FILE: "Read a receipt or police report",
  CHECK_FILE: "Read a scan's numbers a second time",
  COPY_DOCUMENT: "Copy a scanned bank document",
  READ_RULE: "Understand a changed rule",
  CHOOSE_DOCUMENTS: "Pick documents for a question",
  ANSWER_QUESTION: "Answer a question",
  CHECK_STORY: "Check a story before a release",
  CHECK_NOTE: "Compare a story with a payment note",
  SECOND_OPINION: "Say how likely a theft is (advice)",
};
const at = (id) => document.getElementById(id);
const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", timeStyle: "medium" });
const time = (seconds) => clock.format(new Date(seconds * 1000));
const day = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", day: "numeric", month: "short" });
const taka = (amount) => (amount === null ? "" : amount.toLocaleString("en-IN"));
const usd = (amount) => `$${amount.toFixed(amount < 1 ? 5 : 2)}`;
const CATEGORIES = ["City events", "Case steps", "AI calls", "Portal", "Sign-ins", "Suspicious", "Health checks"];
let runs = [];
let chosenRun = null; // The newest run, until somebody picks another
let lines = [];
let older = null;
let paused = false;
let asked = 0;

function make(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

function table(id, columns, rows, empty) {
  const head = make("tr");
  columns.forEach(([name, , number]) => head.append(make("th", name, number ? "n" : "")));
  const body = rows.map((row) => {
    const line = make("tr");
    columns.forEach(([, value, number]) => {
      const cell = make("td", "", number ? "n" : "");
      cell.append(value(row) ?? "");
      line.append(cell);
    });
    return line;
  });
  at(id).replaceChildren(...(rows.length ? [head, ...body] : [make("caption", empty, "soft")]));
}

function showRates(rates) {
  at("rates").replaceChildren(
    ...rates.map(({ name, good, total, note }) => {
      const share = total ? (100 * good) / total : null;
      // An open case is not a failure
      const state = share === null || (name === "Cases closed" && share < 100) ? "none" : share >= 99 ? "ok" : share >= 90 ? "look" : "fail";
      // Never round up to 100%
      const text = share === null ? "No data" : good === total ? "100%" : `${(Math.floor(share * 10) / 10).toFixed(1)}%`;
      const tile = make("div", "", "tile");
      const counts = `${good.toLocaleString()} of ${total.toLocaleString()}. ${note}`;
      tile.append(make("span", name), make("b", text, `mark ${state}`), make("span", counts, "soft"));
      return tile;
    }),
  );
}

function options(id, choices) {
  const select = at(id);
  const before = select.value;
  // Changing an open list closes it, so only change what is different
  choices.forEach(([value, text], n) => {
    const option = select.options[n] ?? select.appendChild(make("option"));
    if (option.value !== value) option.value = value;
    if (option.textContent !== text) option.textContent = text;
  });
  while (select.options.length > choices.length) select.lastChild.remove();
  if (choices.some(([value]) => value === before)) select.value = before;
}

function showRuns() {
  options("run", runs.map((r) => [String(r.run_key), `${r.city}, ${r.run_id}, ${day.format(r.began * 1000)} ${time(r.began)}`]));
  if (chosenRun) at("run").value = chosenRun;
  const run = runs.find((r) => String(r.run_key) === at("run").value) ?? runs[0];
  at("snapshot").hidden = !run;
  if (!run) {
    at("run-about").textContent = "No run has been played yet.";
    return;
  }
  if (!chosenRun) at("run").value = String(run.run_key);
  const going = run.status !== "ENDED";
  const measured = run.checks.filter((c) => c.total);
  const passed = measured.filter((c) => c.good === c.total).length;
  const all = measured.length > 0 && passed === measured.length;
  at("run-state").className = `mark ${all ? "ok" : going || !measured.length ? "none" : "look"}`;
  at("run-state").textContent = `${going ? "Running" : "Ended"}: ${passed} of ${measured.length} checks passed`;
  at("run-about").textContent = `${run.cases} cases, ${run.ai_calls} AI calls for ${usd(run.usd)}. ${run.saved ? "Its snapshot is saved." : "Its snapshot is saved when it ends."}`;
  at("snapshot").href = `${location.origin}/runs/${run.run_key}/snapshot`;
  const state = (c) => (!c.total ? "none" : c.good === c.total ? "ok" : going ? "none" : "fail");
  const words = { ok: "Yes", fail: "No", none: "Not yet" };
  table("run-checks", [["What judges expect", (c) => c.expected], ["Result", (c) => `${c.good} of ${c.total}`, 1], ["Passed", (c) => make("span", c.total || going ? words[state(c)] : "Nothing to check", `mark ${state(c)}`)]], run.checks, "");
}

function asLine(row) {
  const about = row.case_key ? `case ${row.case_key}` : "no case yet";
  if (row.category === "AI calls") {
    const failed = row.error ? `. Failed: ${row.error}` : "";
    return { ...row, state: row.error ? "fail" : "ok", text: `${about}: ${JOBS[row.task] ?? row.task}, by ${row.model}, ${row.took_ms} ms, ${usd(row.usd)}${failed}` };
  }
  if (row.category === "Case steps") {
    const result = row.result ? `. Result: ${row.result}` : "";
    return { ...row, state: (row.result ?? "").startsWith("REJECTED") ? "look" : "ok", text: `${about}: ${row.kind}. ${row.summary}${result}` };
  }
  return {
    ...row,
    state: row.status >= 500 ? "fail" : row.status >= 400 || row.category === "Suspicious" ? "look" : "ok",
    text: `${row.status} ${row.address} (${row.place}) ${row.action}. ${row.method} ${row.path}, ${Math.round(row.seconds * 1000)} ms, ${row.agent}`,
  };
}

function showLog() {
  at("log").replaceChildren(
    ...lines.map(asLine).map((line) => {
      const row = make("div");
      row.append(make("time", `${day.format(line.at * 1000)} ${time(line.at)}`), make("b", line.category), make("span", line.text, `mark ${line.state}`));
      return row;
    }),
  );
  if (!lines.length) at("log").append(make("div", "Nothing here in this time."));
  at("older").hidden = older === null;
  at("log-state").textContent = `${lines.length.toLocaleString()} lines shown${older === null ? ", and that is all of them" : ""}.${paused ? " Paused: new lines wait until you press Continue." : ""}`;
}

async function readLog(before = null) {
  const turn = ++asked;
  const wanted = new URLSearchParams({ minutes: at("minutes").value, category: at("category").value, words: at("find").value, problems: at("only-problems").checked });
  if (before !== null) wanted.set("before", before);
  const answer = await fetch(`${location.origin}/log?${wanted}`);
  if (!answer.ok) throw new Error(`The server said ${answer.status}`);
  const page = await answer.json();
  if (turn !== asked) return; // Something newer was asked meanwhile
  lines = before === null ? page.lines : [...lines, ...page.lines];
  older = page.older;
  showLog();
}

function setPaused(now) {
  paused = now;
  at("pause").textContent = paused ? "Continue" : "Pause";
}

async function openCase(row) {
  const answer = await fetch(`${location.origin}/cases/${row.case_key}`);
  if (!answer.ok) return;
  const story = await answer.json();
  at("story-title").textContent = `${row.case_id} in ${row.run_id}, ${row.bank}: ${row.outcome ?? "still open"}, AI cost ${usd(row.usd)}`;
  at("story-steps").replaceChildren(
    ...story.map((part) => {
      const item = make("li");
      if (part.what === "ai") {
        item.append(make("strong", `${time(part.at)} AI: ${JOBS[part.name] ?? part.name}`));
        item.append(make("p", `${part.summary}, ${part.ms} ms, ${usd(part.usd)}${part.result ? `. Failed: ${part.result}` : ""}`, "soft"));
        return item;
      }
      item.append(make("strong", `${time(part.at)} ${part.name}: ${part.summary}`));
      const details = [["Result", part.result], ["Reason", part.reason], ["Unsure", part.unsure]];
      details.push(["Documents", part.documents.join(", ")], ["Evidence", part.evidence.join(", ")]);
      details.filter(([, text]) => text).forEach(([name, text]) => item.append(make("p", `${name}: ${text}`)));
      return item;
    }),
  );
  at("story").showModal();
}

function caseButton(row) {
  const button = make("button", row.case_id);
  button.type = "button";
  button.addEventListener("click", () => openCase(row));
  return button;
}

function show(data) {
  runs = data.runs;
  showRuns();
  showRates(data.rates);
  const many = (name) => (data.categories[name] ?? 0).toLocaleString();
  options("category", [["", "Everything except health checks"], ...CATEGORIES.map((name) => [name, `${name} (${many(name)})`])]);
  const total = data.jobs.reduce((sum, job) => sum + job.usd, 0);
  const calls = data.jobs.reduce((sum, job) => sum + job.calls, 0);
  at("spent").textContent = `${usd(total)} for ${calls.toLocaleString()} calls. Code makes the final decision, never a model.`;
  table("jobs", [["Job", (r) => JOBS[r.task] ?? r.task], ["Model", (r) => r.model], ["Calls", (r) => r.calls, 1], ["Failed", (r) => r.failed, 1], ["Typical ms", (r) => r.ms, 1], ["Cost", (r) => usd(r.usd), 1]], data.jobs, "No AI calls in this time.");
  table("cases", [["Case", caseButton], ["Run", (r) => r.run_id], ["Bank", (r) => r.bank], ["Kind", (r) => r.kind], ["Outcome", (r) => r.outcome ?? "Open"], ["Stolen Tk", (r) => taka(r.stolen), 1], ["Frozen Tk", (r) => taka(r.frozen), 1], ["Unsure about", (r) => r.unsure], ["AI calls", (r) => r.ai_calls, 1], ["AI cost", (r) => usd(r.usd), 1]], data.cases, "No cases in this time.");
  table("problems", [["Time", (r) => time(Date.parse(r.at) / 1000)], ["What", (r) => r.what], ["Why", (r) => r.why], ["Recovered", (r) => (r.recovered === null ? "Next model tried" : r.recovered ? "Yes" : "Not yet")]], data.problems, "No problems in this time.");
  table("visitors", [["Address", (r) => r.address], ["Country", (r) => r.place], ["Requests", (r) => r.requests, 1], ["Refused", (r) => r.refused, 1], ["Mostly", (r) => r.mostly], ["Last seen", (r) => time(r.last)]], data.visitors, "Nobody in this time.");
}

async function refresh() {
  try {
    const answer = await fetch(`${location.origin}/data?${new URLSearchParams({ minutes: at("minutes").value })}`);
    if (!answer.ok) throw new Error(`The server said ${answer.status}`);
    const data = await answer.json();
    show(data);
    if (!paused) await readLog();
    at("state").className = "mark ok";
    at("state").textContent = `Live, ${time(data.now)}`;
  } catch (error) {
    at("state").className = "mark fail";
    at("state").textContent = `Not updating: ${error.message}. Trying again.`;
  }
}

// Another choice starts at the newest line again
function startAgain() {
  setPaused(false);
  return refresh();
}

async function keepRefreshing() {
  if (!document.hidden) await refresh();
  setTimeout(keepRefreshing, EVERY);
}

let typing;
at("find").addEventListener("input", () => {
  clearTimeout(typing);
  typing = setTimeout(startAgain, 300);
});
["minutes", "category", "only-problems"].forEach((id) => at(id).addEventListener("change", startAgain));
at("run").addEventListener("change", () => {
  chosenRun = at("run").value === String(runs[0]?.run_key) ? null : at("run").value;
  showRuns();
});
at("pause").addEventListener("click", () => {
  setPaused(!paused);
  if (paused) showLog();
  else refresh();
});
at("older").addEventListener("click", () => {
  setPaused(true); // Otherwise the next refresh would take the older lines away
  readLog(older).catch((error) => (at("log-state").textContent = `Can't read older lines: ${error.message}`));
});
keepRefreshing();
