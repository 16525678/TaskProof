// Read-only release receipts, separate from the unchanged historical scores.
(() => {
  const {summary, trace}=data.release;
  const first=summary.first;
  by("r10Score").textContent=first.previous+" → "+first.accepted+" / "+first.n;
  const choices=[
    ["04-source-page","分页 · 源码","修正一处边界","原件把请求 50 条判成了超限。输入为非负整数，去掉冗余的 0 ≤ n 后，提案恰好补回等号。"],
    ["04-spec-page","分页 · 规格","相同的答案，也应通过","这一次模型看到的是业务规格。答案和源码组相同，仍需独立审批和复测，不能把它算成第二种规则。"],
    ["05-page-clean","分页 · 正确原件","原件正确，不生成补丁","原件已经允许 0 到 50 条。化简后没有代码差异，因此只验收原件，不要求审批，也不计作一次修复。"],
    ["06-pixel-both-3","像素 · 缺变量","缺少变量，不猜答案","这条回答只有比较符和常数，无法确定要比较的对象。入口拒绝创建任务，没有生成补丁，也没有执行候选。"],
    ["06-pixel-tests-1","像素 · 差一个等号","1536 像素不应被拒绝","这个条件与错误原件相同。宽度恰好为 1536 时应返回 1，实际却返回 0。未通过公开测试，停止验收。"],
    ["cap-01","运费 · 多设上限","十个样例全过，仍然错误","达到 10000 分即可免运费，没有金额上限。旧样例没覆盖 50002 分，新的验收发现从这里起会多收 800 分。"],
    ["zero","分页 · 漏掉零","不能删掉真正的限制","1 ≤ n 排除了合法的空页。即使公开样例全部通过，保留测试与边界复核都会在 0 处发现错误。"],
    ["hole","分页 · 单点缺口","四点也可能全过","手工输入允许不等号连比。这个条件只错在 n=2，四个固定点都会放行。再检查候选常数和相邻点，才能发现这个缺口。"]
  ];
  const keys=["首答 · 分页","首答 · 像素","压力样例"];
  const rail=by("r10Choices"),buttons=[];
  choices.forEach(([id,label],i)=>{
    if(i===0||i===3||i===5)rail.append(el("span",keys[i===0?0:i===3?1:2]));
    const b=el("button",label);
    b.type="button";b.dataset.key=id;b.onclick=()=>select(i,false);
    rail.append(b);buttons.push(b);
  });
  function cell(label,text) {
    const box=el("div");
    box.append(el("small",label),el("code",text));
    return box;
  }
  function select(i,retried) {
    const [id,,title,description]=choices[i];
    const key=retried?"08-feedback-"+id:id, row=trace[key];
    const real=lookup.has(key), ok=row.status==="passed"||row.status==="unchanged";
    const clean=row.status==="unchanged",gate=row.gate,formError=row.status==="invalid";
    buttons.forEach((b,j)=>b.setAttribute("aria-pressed",String(j===i)));
    by("r10Id").textContent=real ? key+" · 原评："+legend[row.history] : "非模型回答　/　手工构造";
    by("r10Open").hidden=!real;
    by("r10Open").onclick=real?()=>openRecord(lookup.get(key)):null;
    by("r10Name").textContent=retried?"反馈后的新提案":title;
    by("r10Reason").textContent=retried?
      "这是同一题归档的反馈重试，不是系统补写的答案。新任务单独确认了补丁，1536 处返回 1。首次错误仍保留在原记录里。":description;
    const result=by("r10Verdict");
    result.textContent=clean?"原件通过":ok?"修复通过":formError?"入口拦截":"验收失败";
    result.className=ok?"r10Good":"r10Error";
    by("r10Flow").replaceChildren(cell(real?"模型原答":"手工输入",row.raw),
      cell("实际验收条件",row.effective||"未生成"),
      cell("审批结果",row.approved?"已批准副本":formError?"未建任务":"无差异 · 免审批"));
    const tests=by("r10Tests");
    tests.replaceChildren();
    if(gate){
      const group=el("div",undefined,"r10Scores");
      const count=z=>z===null?"未执行":z+"/5";
      group.append(el("span",(row.approved?"公开 "+count(row.before)+" → ":"原件公开 ")+count(row.public)),
        el("span","保留 "+count(row.holdout)),el("span","四点 "+gate.four_passed+"/4"),
        el("span","含断点 "+gate.passed+"/"+gate.checked));
      const pts=el("div",undefined,"r10Pts");
      for(const item of gate.cases) {
        const p=el("span",item.input+(item.ok?" ✓":" ×"),item.ok?"r10Good":"r10Error");
        p.title=(gate.probes.includes(item.input)?"四点":"候选断点")+" · 预期 "+item.expected+" · 实际 "+item.actual;
        pts.append(p);
      }
      const v=data.bounds.tasks[row.task];
      const old=data.release.originals[key];
      const path=el("div",undefined,"r10Path");
      path.append(el("small",row.patch?"条件变更":"保留原件"), el("code",old));
      if(row.patch)path.append(" → ",el("code",row.effective,"r10New"));
      path.title=v.label;
      tests.append(path,group,pts);
      if(gate.witness){
        const w=gate.witness;
        tests.append(el("p","最小反例 n="+w.n+"　预期 "+w.expected+"，实际 "+w.actual,"r10Witness"));
      }
    } else tests.append(el("p","未进入测试队列 · 未自动补写 n","r10Witness"));
    const retry=by("r10Retry");
    retry.hidden=!trace["08-feedback-"+id]||i<3;
    retry.textContent=retried?"← 返回错误首答":"对照反馈重试 →";
    retry.onclick=()=>select(i,!retried);
  }
  select(0,false);
})();
