// A picker never supplies an expression, task, result, or authorization.
let originals = new Map(), takingRecord = false;
const focusCases = new Map([
  ["04-source-page", "分页 · 提供源码"],
  ["04-spec-page", "分页 · 提供规格"],
  ["05-page-clean", "分页 · 正确原件"],
  ["06-pixel-both-3", "像素 · 缺少变量"],
  ["08-feedback-06-pixel-both-3", "像素 · 补全变量后"],
  ["06-pixel-tests-1", "像素 · 边界差一"],
  ["08-feedback-06-pixel-tests-1", "像素 · 修正边界后"]
]);
function showOriginal() {
  const item = originals.get($("recordPick").value);
  if (!item) return;
  const name = tasks.find(t => t.id === item.task_id).name;
  $("recordCase").textContent = name + " · " + cases[item.case];
  $("recordRaw").textContent = item.text;
  $("recordRaw").title = item.record_id;
  $("recordIssue").hidden = true;
}
function chooseOriginal(id) {
  $("recordPick").value = id;
  showOriginal();
  $("recordPick").focus();
  $("recordPick").scrollIntoView({block:"center"});
}
function retryFor(parent) {
  const next = originals.get("08-feedback-" + parent);
  return next && next.parent === parent ? action("查看反馈重试", "suggest10",
    () => chooseOriginal(next.record_id)) : null;
}
function loadOriginals(items) {
  const last = $("recordPick").value;
  originals = new Map(items.map(x => [x.record_id, x]));
  const groups = [];
  for (const label of ["重点复核","其他首答","其他重试"]) {
    const g = el("optgroup");
    g.label = label;
    groups.push(g);
  }
  for (const [id, title] of focusCases) {
    if (originals.has(id)) groups[0].append(new Option(title+"　/　"+id, id));
  }
  for (const [id, item] of originals) {
    if (focusCases.has(id)) continue;
    const task = tasks.find(t => t.id === item.task_id);
    groups[item.parent ? 2 : 1].append(new Option(task.name+"　/　"+id, id));
  }
  $("recordPick").replaceChildren(...groups);
  if (originals.has(last)) $("recordPick").value = last;
  $("recordPick").disabled = $("recordNew").disabled = takingRecord || !items.length;
  $("recordCount").textContent = items.length + " 条归档 · 不发起新调用";
  showOriginal();
}
$("recordPick").onchange = showOriginal;
$("recordNew").onclick = async () => {
  const record_id = $("recordPick").value;
  if (takingRecord || !originals.has(record_id)) return;
  const box = $("recordIssue");
  takingRecord = $("recordPick").disabled = $("recordNew").disabled = true;
  box.hidden = true;
  $("recordNew").setAttribute("aria-busy","true");
  try {
    const state = await api("/api/condition-records", {id:"ds-"+Date.now().toString(36), record_id});
    await reload(state.id);
    if (selected === state.id) $("detail").focus({preventScroll:true});
    if (matchMedia("(max-width:800px)").matches) $("detail").scrollIntoView({block:"start"});
  } catch (e) {
    box.replaceChildren(el("span", "", e.message));
    const retry = e.status === 422 && retryFor(record_id);
    if (retry) box.append(retry);
    box.hidden = false;
  } finally {
    takingRecord = false;
    $("recordPick").disabled = $("recordNew").disabled = $("newBtn").disabled;
    $("recordNew").removeAttribute("aria-busy");
  }
};
function provenance(s) {
  const t = s.intake;
  if (!t) return el("p","path10","旧版记录 · 未按 1.0 复核");
  const block = el("div","path10");
  const label = t.source ? t.source.record_id : t.kind === "literal" ? "旧版提案" : "输入条件";
  block.append(el("span","",label), el("code","",t.raw));
  if (t.changed || t.raw !== t.effective) block.append(" → ",el("code","",t.effective));
  if (t.changed) block.append(el("small","","按非负整数域等价化简"));
  if (t.source && t.source.parent) block.append(el("small","","重试自 "+t.source.parent+" · 独立复核"));
  return block;
}
function boundaryResult(s) {
  const block = el("section","gate10");
  if (!s.contract) return el("div","");
  if (!s.gate) {
    block.append(el("b","","边界复核"), el("span","muted",s.status === "rejected" ?
      "已拒绝，未运行候选。" : "待批准后检查四个边界点和候选断点。"));
    return block;
  }
  const g = s.gate, w = g.witness;
  const head = el("div","section-head",el("h3","",icon(w ? "alert" : "ok"),"边界复核"),
    el("span","badge "+(w?"bad":"good"),w?"不等价":"符合规则"));
  const pts = el("div","pts10");
  for (const row of g.cases) {
    const point = el("span",row.ok ? "ok10" : "err10",row.input+" "+(row.ok?"✓":"×"));
    point.title = (g.probes.includes(row.input) ? "四点" : "候选断点")+
      " · 预期 "+row.expected+" · 实际 "+row.actual;
    pts.append(point);
  }
  block.append(head,el("div","hint","四点 "+g.four_passed+"/4　·　合并候选断点后 "+
    g.passed+"/"+g.checked+"　·　输入 n ≥ 0"),pts);
  if (w) {
    const info = el("div","witness10",el("strong","","最小反例 n="+w.n),
      el("span","","预期 "+w.expected+"，实际 "+w.actual));
    const retry = s.intake.source && retryFor(s.intake.source.record_id);
    if (retry) info.append(retry);
    block.append(info);
  }
  return block;
}
function example10(task, expr) {
  $("scenario").value = task;
  updateSpec(true);
  $("expression").value = expr;
  notice("createError");
}
$("demoFar").onclick = () => example10("shipping", "9999 < n <= 50001");
$("demoZero").onclick = () => example10("page", "1 <= n <= 50");
$("demoHole").onclick = () => example10("page", "2 != n <= 50");
