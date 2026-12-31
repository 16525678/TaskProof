"use strict";
// Share the local theme with the repair workspace. No model calls on this page.
(()=>{
  const button=document.getElementById("theme");
  function apply(theme){
    document.documentElement.dataset.theme=theme;
    button.title=theme==="light"?"切换为深色":"切换为浅色";
    button.setAttribute("aria-label",button.title);
  }
  let initial="dark";
  try{if(localStorage.getItem("tp.color")==="light")initial="light";}catch{}
  apply(initial);
  button.onclick=()=>{
    const next=document.documentElement.dataset.theme==="light"?"dark":"light";
    apply(next);try{localStorage.setItem("tp.color",next)}catch{}
  };
})();
const $ = id => document.getElementById(id);
const states = {
  awaiting_approval: ["等待审批", "amber"],
  passed: ["修复通过", "good"],
  unchanged: ["原件通过", "good"],
  failed: ["验收失败", "bad"],
  rejected: ["已拒绝", "muted"]
};
const cases = {bug: "边界错误", clean: "正确原件", cap: "多余限制"};
const suites = {before: "原件公开测试", after: "候选公开复测", holdout: "独立保留测试"};
let tasks = [], jobs = [], selected = "", submission, loading = 0, detailRequest = 0;

// No API string is interpreted as markup, including imported CLI records.
function el(tag, cls, ...items) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...items);
  return node;
}
function icon(id) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "#" + id);
  svg.append(use);
  return svg;
}
function action(text, cls, fn, graphic) {
  const btn = el("button", cls, text);
  btn.type = "button";
  if (graphic) btn.prepend(icon(graphic));
  btn.addEventListener("click", fn);
  return btn;
}
function badge(status) {
  const [label, tone] = states[status] || ["待核对", "muted"];
  return el("span", "badge " + tone, label);
}
function notice(id, message = "") {
  $(id).hidden = !message;
  $(id).textContent = message;
}
function link(job) {
  return "/api/jobs/" + encodeURIComponent(job);
}
async function api(path, body) {
  const opts = body ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  } : {};
  let res, obj;
  try {
    res = await fetch(path, {...opts, cache: "no-store", redirect: "error"});
    obj = await res.json();
  } catch {
    throw new Error("无法确认服务响应。请检查本地服务并刷新，再决定是否重试。");
  }
  if (!res.ok) {
    const err = new Error(typeof obj.detail === "string" ? obj.detail : "请求失败，请刷新。");
    err.status = res.status;
    throw err;
  }
  return obj;
}
function fillCounts() {
  $("total").textContent = jobs.length;
  for (const [id, choices] of [["pending", ["awaiting_approval"]], ["success", ["passed", "unchanged"]], ["failed", ["failed"]]]) {
    $(id).textContent = jobs.filter(s => choices.includes(s.status)).length;
  }
}
function visible() {
  const status = $("filter").value;
  const term = $("query").value.trim().toLowerCase();
  return jobs.filter(s => (!status || s.status === status) &&
    [s.id, s.name, s.task_id].some(t => t.toLowerCase().includes(term)));
}
function empty(title, text, btn) {
  const pane = el("div", "empty", icon("jobs"), el("h2", "", title), el("p", "", text));
  if (btn) pane.append(btn);
  $("detail").replaceChildren(pane);
}
function drawList(items) {
  $("count").textContent = items.length + " / " + jobs.length;
  const nodes = items.map(job => {
    const btn = action("", "job", () => show(job.id, true));
    btn.setAttribute("aria-current", String(job.id === selected));
    const identifier = el("b", "id", job.id);
    identifier.title = job.id;
    btn.append(
      el("div", "section-head", identifier, badge(job.status)),
      el("div", "meta", el("span", "", job.name + " · " + cases[job.case]), el("span", "", "修订 " + job.rev))
    );
    return btn;
  });
  $("list").replaceChildren(...(nodes.length ? nodes : [el("div", "empty", jobs.length ? "无匹配任务" : "暂无任务记录")]));
}
function clearFilters() {
  $("query").value = "";
  $("filter").value = "";
}
function filterList(force = false) {
  const items = visible();
  if (!items.length) {
    detailRequest++;
    selected = "";
    drawList(items);
    if (jobs.length) {
      empty("没有匹配的任务", "尝试其他关键词或状态。", action("清除筛选", "", () => {clearFilters(); filterList();}));
    } else {
      empty("从一次边界修复开始", "载入满额免邮示例，检查差异后再决定是否批准。", action("载入演示示例", "primary", () => openCreate(true), "add"));
    }
    return;
  }
  const choice = items.find(s => s.id === selected) || items.find(s => s.status === "awaiting_approval") || items[0];
  if (force || choice.id !== selected) return show(choice.id);
  drawList(items);
}
/*@@CONDITION@@*/

async function reload(prefer = "") {
  const token = ++loading;
  $("refreshBtn").disabled = true;
  notice("banner");
  try {
    const [catalog, records, archived] = await Promise.all([
      api("/api/tasks?extended=true"), api("/api/jobs"), api("/api/condition-records")
    ]);
    if (token !== loading) return;
    tasks = catalog;
    jobs = records;
    loadOriginals(archived);
    if (prefer) { selected = prefer; clearFilters(); }
    $("connection").textContent = "服务已连接";
    $("connection").className = "connection online";
    $("newBtn").disabled = false;
    fillCounts();
    await filterList(true);
  } catch (e) {
    if (token !== loading) return;
    detailRequest++;
    $("connection").textContent = "连接失败";
    $("connection").className = "connection offline";
    $("newBtn").disabled = true;
    $("recordPick").disabled = $("recordNew").disabled = true;
    jobs = [];
    selected = "";
    $("list").replaceChildren();
    for (const id of ["total", "pending", "success", "failed", "count"]) $(id).textContent = "—";
    empty("暂时无法读取任务", e.message, action("重新连接", "", () => reload(), "refresh"));
  } finally {
    if (token === loading) $("refreshBtn").disabled = false;
  }
}
async function show(id, focus = false) {
  const token = ++detailRequest;
  selected = id;
  notice("banner");
  drawList(visible());
  $("detail").replaceChildren(el("div", "empty", "读取任务中…"));
  try {
    const state = await api(link(id));
    if (token !== detailRequest) return;
    const previous = jobs.find(j => j.id === id);
    if (previous && previous.rev !== state.rev) {
      Object.assign(previous, state);
      fillCounts();
      drawList(visible());
      notice("banner", "此任务已在其他窗口更新，已载入最新修订。");
    }
    render(state);
    if (focus && matchMedia("(max-width:790px)").matches) {
      $("detail").focus({preventScroll: true});
      $("detail").scrollIntoView({block:"start"});
    }
  } catch (e) {
    if (token === detailRequest) empty("任务无法读取", e.message, action("刷新", "", () => reload(), "refresh"));
  }
}
function patch(state) {
  const pre = el("pre", "patch");
  const code = el("code");
  if (state.diff) {
    for (const line of state.diff.trimEnd().split("\n")) {
      const cls = /^(---|\+\+\+|@@)/.test(line) ? "mark" : line[0] === "+" ? "added" : line[0] === "-" ? "removed" : "";
      code.append(el("span", cls, line));
    }
  } else {
    code.append(el("span", "", state.source.trimEnd()));
  }
  pre.append(code);
  return pre;
}
function testSection(state) {
  const cards = el("div", "checks");
  const blocks = [cards];
  for (const [key, label] of Object.entries(suites)) {
    const result = state[key];
    const line = el("div", "scoreline");
    if (result) {
      const tone = result.failed ? "bad" : "good";
      line.append(el("b", "", result.passed + " / " + result.cases.length), icon(result.failed ? "alert" : "ok"));
      line.classList.add(tone);
      const table = el("table", "", el("thead", "", el("tr", "", ...["输入 n", "预期", "实际", "结果"].map(k => el("th", "", k)))));
      const tbody = el("tbody");
      for (const item of result.cases) {
        tbody.append(el("tr", item.ok ? "" : "miss", ...[item.input, item.expected, item.actual, item.ok ? "通过" : "失败"].map(v => el("td", "", String(v)))));
      }
      table.append(tbody);
      const panel = el("details", "", el("summary", "", label + " · " + result.passed + " 通过，" + result.failed + " 失败"), el("div", "tablebox", table));
      panel.open = result.failed > 0 && (key !== "before" || !state.after);
      blocks.push(panel);
    } else {
      line.append(el("small", "", "未执行"));
    }
    cards.append(el("div", "score", el("span", "muted", label), line));
  }
  return blocks;
}
function render(s) {
  const root = $("detail");
  const evidence = el("a", "button", icon("download"), "下载证据");
  evidence.href = link(s.id) + "/evidence";
  evidence.download = "";
  const identity = el("div", "identity", el("h2", "", s.name), badge(s.status));
  const meta = el("div", "meta", el("span", "id", s.id), el("span", "", cases[s.case]), el("span", "", "修订 " + s.rev), el("span", "", "来源：" + s.origin));
  const heading = el("div", "heading", el("div", "", identity, meta), evidence);
  const title = el("div", "section-head", el("h3", "", icon("diff"), s.diff ? "候选补丁" : "原件 · 无变更"),
    el("small", "", s.diff ? "Unified diff" : "无需审批"));
  root.replaceChildren(heading, el("p", "spec", s.spec), provenance(s), title, patch(s));
  if (s.status === "awaiting_approval") {
    const controls = el("div", "actions", action("拒绝", "", () => confirmChoice(s, false)), action("批准并复测", "primary", () => confirmChoice(s, true), "tick"));
    root.append(el("div", "decision", el("p", "", "当前仅运行了原件。审批只允许在临时目录复测这份副本。"), controls));
  } else {
    root.append(el("p", "outcome " + states[s.status][1], s.detail));
  }
  const log = el("ol", "", ...s.events.map(e => el("li", "", e.detail)));
  const hashes = el("details", "", el("summary", "", "文件摘要 · SHA-256"));
  for (const [k, title] of [["source", "原件"], ["candidate", "候选"], ["patch", "补丁"]]) {
    hashes.append(el("div", "digest", title, el("code", "", s[k + "_sha256"])));
  }
  root.append(boundaryResult(s), ...testSection(s), el("details", "", el("summary", "", "执行记录 · " + s.events.length + " 步"), log), hashes,
    el("small", "", "更新于 " + new Date(s.updated_at).toLocaleString("zh-CN", {hour12:false})));
}

function updateSpec(resetCases) {
  const task = tasks.find(t => t.id === $("scenario").value);
  if (resetCases) $("example").replaceChildren(...Object.keys(task.sources).map(key => new Option(cases[key], key)));
  $("spec").textContent = task.spec;
  $("original").textContent = task.sources[$("example").value];
  $("expression").value = "";
}
function demo(fail) {
  $("scenario").value = "shipping";
  updateSpec(true);
  $("expression").value = fail ? "10000 <= n <= 50000" : "n >= 10000";
  notice("createError");
}
function openCreate(preset) {
  if (!tasks.length) return;
  $("createForm").reset();
  notice("createError");
  $("job").value = "task-" + Date.now().toString(36);
  $("scenario").replaceChildren(...tasks.map(t => new Option(t.name, t.id)));
  if (preset) demo(false);
  else updateSpec(true);
  $("createBox").showModal();
}
function confirmChoice(state, approve) {
  submission = {id:state.id, rev:state.rev, approve};
  notice("confirmError");
  $("confirmTitle").textContent = approve ? "确认批准这份补丁？" : "确认拒绝这份补丁？";
  $("ident").textContent = state.id + " · " + state.name + " · 修订 " + state.rev;
  $("confirmPatch").textContent = state.diff.trimEnd();
  $("warning").textContent = approve ? "只运行此修订的候选副本，测试结果决定是否通过。审批后不能撤销。" : "候选代码不会运行。拒绝后本任务不能再次审批。";
  $("authorize").textContent = approve ? "确认批准" : "确认拒绝";
  $("authorize").className = approve ? "primary" : "danger";
  $("authorize").disabled = false;
  $("confirmBox").showModal();
}
async function write(dialog, path, payload, button, feedback) {
  if (dialog.dataset.busy) return;
  dialog.dataset.busy = "yes";
  const label = button.textContent;
  for (const field of dialog.querySelectorAll("button,input,select")) field.disabled = true;
  button.textContent = "处理中…";
  notice(feedback);
  let conflict = false;
  try {
    const result = await api(path, payload);
    dialog.close();
    await reload(result.id);
  } catch (e) {
    conflict = e.status === 409 && dialog === $("confirmBox");
    notice(feedback, e.message);
    if (conflict) await reload();
  } finally {
    delete dialog.dataset.busy;
    for (const field of dialog.querySelectorAll("button,input,select")) field.disabled = false;
    button.textContent = label;
    button.disabled = conflict;
  }
}
$("createForm").addEventListener("submit", e => {
  e.preventDefault();
  const payload = {id:$("job").value, task_id:$("scenario").value, case:$("example").value, expression:$("expression").value.trim()};
  write($("createBox"), "/api/jobs", payload, $("submitBtn"), "createError");
});
$("confirmForm").addEventListener("submit", e => {
  e.preventDefault();
  const {id, rev, approve} = submission;
  write($("confirmBox"), link(id) + "/decision", {rev, approve}, $("authorize"), "confirmError");
});
document.querySelectorAll("[data-dismiss]").forEach(btn => btn.addEventListener("click", () => btn.closest("dialog").close()));
document.querySelectorAll("dialog").forEach(box => box.addEventListener("cancel", e => {if (box.dataset.busy) e.preventDefault();}));
$("demoFix").onclick = () => demo(false);
$("demoFail").onclick = () => demo(true);
$("scenario").onchange = () => updateSpec(true);
$("example").onchange = () => updateSpec(false);
$("refreshBtn").onclick = () => reload();
$("newBtn").onclick = () => openCreate(false);
$("filter").onchange = () => filterList();
$("query").oninput = () => filterList();
reload();
