// Text from visitors and callers is only ever set as text, never as HTML.
const EVERY = 3000;
const MOST_LINES = 1500;
const JOBS = {
  READ_MESSAGE: "Turn a message into facts",
  READ_FILE: "Read a receipt or police report",
  CHECK_FILE: "Read a scan's numbers a second time",
  COPY_DOCUMENT: "Copy a scanned bank document",
  READ_RULE: "Understand a changed rule",
  CHOOSE_DOCUMENTS: "Pick documents for a question",
  ANSWER_QUESTION: "Answer a question",
  CHECK_STORY: "Check a story before a release",
  SECOND_OPINION: "Say how likely a theft is (advice)",
};
const at = (id) => document.getElementById(id);
const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Dhaka", timeStyle: "medium" });
const time = (seconds) => clock.format(new Date(seconds * 1000));
const usd = (amount) => `$${amount.toFixed(amount < 1 ? 5 : 2)}`;
const seen = { started: null, visit: 0, call: 0, step: 0 };
let lines = [];
let paused = false;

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

function newLines(data) {
  const visits = data.visits.map((v) => ({
    at: v.at,
    kind: "Request",
    state: v.status >= 500 ? "fail" : v.status >= 400 || v.action.startsWith("Scanned") ? "look" : "ok",
    check: v.action.startsWith("Checked"),
    text: `${v.status} ${v.address} (${v.place}) ${v.action}. ${v.method} ${v.path}, ${Math.round(v.seconds * 1000)} ms, ${v.agent}`,
  }));
  const about = (row) => (row.case_key ? `case ${row.case_key}` : "no case yet");
  const calls = data.calls.map((c) => ({
    at: c.at,
    kind: "AI",
    state: c.error ? "fail" : "ok",
    text: `${about(c)}: ${JOBS[c.task] ?? c.task}, by ${c.model}, ${c.took_ms} ms, ${usd(c.usd)}${c.error ? `. Failed: ${c.error}` : ""}`,
  }));
  const steps = data.steps.map((s) => ({
    at: s.at,
    kind: "Step",
    state: (s.result ?? "").startsWith("REJECTED") ? "look" : "ok",
    text: `${about(s)}: ${s.kind}. ${s.summary}${s.result ? `. Result: ${s.result}` : ""}`,
  }));
  return [...visits, ...calls, ...steps];
}

function showLog() {
  if (paused) return;
  const words = at("find").value.trim().toLowerCase();
  const wanted = lines
    .filter((line) => (at("checks").checked || !line.check) && `${line.kind} ${line.text}`.toLowerCase().includes(words))
    .slice(0, 300);
  at("log").replaceChildren(
    ...(wanted.length ? wanted : [{ empty: true }]).map((line) => {
      if (line.empty) return make("div", "Nothing here yet.");
      const row = make("div");
      row.append(make("time", time(line.at)), make("b", line.kind), make("span", line.text, `mark ${line.state}`));
      return row;
    }),
  );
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
  showRates(data.rates);
  const total = data.jobs.reduce((sum, job) => sum + job.usd, 0);
  const calls = data.jobs.reduce((sum, job) => sum + job.calls, 0);
  at("spent").textContent = `${usd(total)} for ${calls.toLocaleString()} calls. Code makes the final decision, never a model.`;
  table("jobs", [["Job", (r) => JOBS[r.task] ?? r.task], ["Model", (r) => r.model], ["Calls", (r) => r.calls, 1], ["Failed", (r) => r.failed, 1], ["Typical ms", (r) => r.ms, 1], ["Cost", (r) => usd(r.usd), 1]], data.jobs, "No AI calls in this time.");
  table("cases", [["Case", caseButton], ["Run", (r) => r.run_id], ["Bank", (r) => r.bank], ["Kind", (r) => r.kind], ["Outcome", (r) => r.outcome ?? "Open"], ["Unsure about", (r) => r.unsure], ["AI calls", (r) => r.ai_calls, 1], ["AI cost", (r) => usd(r.usd), 1]], data.cases, "No cases in this time.");
  table("problems", [["Time", (r) => time(Date.parse(r.at) / 1000)], ["What", (r) => r.what], ["Why", (r) => r.why], ["Recovered", (r) => (r.recovered === null ? "Next model tried" : r.recovered ? "Yes" : "Not yet")]], data.problems, "No problems in this time.");
  table("visitors", [["Address", (r) => r.address], ["Country", (r) => r.place], ["Requests", (r) => r.requests, 1], ["Refused", (r) => r.refused, 1], ["Mostly", (r) => r.mostly], ["Last seen", (r) => time(r.last)]], data.visitors, "Nobody in this time.");
}

async function refresh() {
  try {
    const wanted = new URLSearchParams({ minutes: at("minutes").value, visit: seen.visit, call: seen.call, step: seen.step });
    const answer = await fetch(`${location.origin}/data?${wanted}`);
    if (!answer.ok) throw new Error(`The server said ${answer.status}`);
    const data = await answer.json();
    if (seen.started !== null && seen.started !== data.started) {
      Object.assign(seen, { started: null, visit: 0, call: 0, step: 0 });
      lines = [];
      return refresh();
    }
    seen.started = data.started;
    seen.visit = Math.max(seen.visit, ...data.visits.map((v) => v.number));
    seen.call = Math.max(seen.call, ...data.calls.map((c) => c.key));
    seen.step = Math.max(seen.step, ...data.steps.map((s) => s.key));
    lines = [...newLines(data), ...lines].sort((a, b) => b.at - a.at).slice(0, MOST_LINES);
    show(data);
    showLog();
    at("state").className = "mark ok";
    at("state").textContent = `Live, ${time(data.now)}`;
  } catch (error) {
    at("state").className = "mark fail";
    at("state").textContent = `Not updating: ${error.message}. Trying again.`;
  }
}

async function keepRefreshing() {
  if (!document.hidden) await refresh();
  setTimeout(keepRefreshing, EVERY);
}

at("minutes").addEventListener("change", refresh);
at("find").addEventListener("input", showLog);
at("checks").addEventListener("change", showLog);
at("pause").addEventListener("click", () => {
  paused = !paused;
  at("pause").textContent = paused ? "Continue" : "Pause";
  showLog();
});
keepRefreshing();
