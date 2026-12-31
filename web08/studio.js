"use strict";
const by = id => document.getElementById(id);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const fmt = n => Number(n).toLocaleString("zh-CN");
function icon(id,small=false) {
  const ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg"),use=document.createElementNS(ns,"use");
  svg.setAttribute("class",small?"i sm":"i"); svg.setAttribute("aria-hidden","true");
  use.setAttribute("href","#i-"+id); svg.append(use);return svg;
}
function getLocal(k){try{return localStorage.getItem(k)}catch{return null}}
function setLocal(k,value){try{localStorage.setItem(k,value)}catch{}}
function theme(value){
  const now=value==="light"?"light":"dark";
  document.documentElement.dataset.theme=now;
  const msg=now==="light"?"切换为深色":"切换为浅色";
  by("theme").setAttribute("aria-label",msg);by("theme").dataset.tip=msg;
}
theme(getLocal("tp.color"));
by("theme").onclick=()=>{
  theme(document.documentElement.dataset.theme==="light"?"dark":"light");setLocal("tp.color",document.documentElement.dataset.theme);
};
let toastTimer;
function toast(msg) {
  const t=by("toast");
  t.hidden=false;t.textContent=msg;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.hidden=true,2200);
}
function cmd(id,title,fn){
  const b=el("button",undefined,"icon-btn");b.type="button";
  b.setAttribute("aria-label",title);b.dataset.tip=title;
  b.append(icon(id,true));b.onclick=fn;return b;
}
async function copyText(text,button){
  try{
    await navigator.clipboard.writeText(text);
    if(button){
      button.replaceChildren(icon("check",true));button.dataset.tip="已复制";
      setTimeout(()=>{button.replaceChildren(icon("copy",true));button.dataset.tip=button.getAttribute("aria-label")},1450);
    }
    toast("已复制到剪贴板");
  }catch{
    toast("未获得剪贴板权限，可选中文字手动复制。");
  }
}
function copyButton(value,title="复制代码"){
  const b=cmd("copy",title,()=>copyText(typeof value==="function"?value():value,b));return b;
}
function mark(seg,pos) {
  seg.dataset.pos=String(pos);
  seg.querySelectorAll("button").forEach((btn,i)=>btn.setAttribute("aria-pressed",String(pos===i)));
}
document.querySelectorAll(".seg").forEach(group=>{
  group.addEventListener("keydown",e=>{
    if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
    const opts=[...group.querySelectorAll("button:not(:disabled)")]; if(!opts.length)return;
    e.preventDefault();
    const idx=e.key==="Home"?0:e.key==="End"?opts.length-1:(opts.indexOf(e.target)+(e.key==="ArrowLeft"?-1:1)+opts.length)%opts.length;
    opts[idx].focus(); opts[idx].click();
  });
});
function simpleCode(text){
  const frag=document.createDocumentFragment();
  const lexical=/("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|#[^\n]*|\b(?:def|if|else|elif|in|return|for|raise|try|except|and|not|or|from|import|as|pass|while|True|False|None)\b|\b\d+\b|[a-zA-Z_]\w*(?=\s*\())/g;
  text.split(lexical).forEach((s,i)=>{
    if(i%2===0){frag.append(document.createTextNode(s));return;}
    const cls=/^[\d]/.test(s)?"num":/^['"]/.test(s)?"str":s.startsWith("#")?"comment":
      /^(?:def|if|else|elif|in|return|for|raise|try|except|and|not|or|from|import|as|pass|while|True|False|None)$/.test(s)?"key":"fn";
    frag.append(el("span",s,"syn-"+cls));
  });
  return frag;
}
function editor(name,lines,copy){
  const box=el("div",undefined,"editor");
  const head=el("div",undefined,"editor-head spread"),left=el("div",undefined,"row");
  left.append(icon("code",true),el("span",name));head.append(left,copyButton(copy));
  const pre=el("pre",undefined,"diff");
  for(const [n,text,kind] of lines){
    const line=el("span",undefined,"code-line "+(kind||""));
    const no=el("span",n,"lineno"),sign=el("span",kind==="plus"?"+":kind==="minus"?"−":kind==="issue"?"!":" ","sign");
    no.setAttribute("aria-hidden","true");sign.setAttribute("aria-hidden","true");
    const code=el("code");code.append(simpleCode(text||" "));
    line.append(no,sign,code);pre.append(line);
  }
  box.append(head,pre);
  return box;
}
document.querySelectorAll("dialog").forEach(d=>d.addEventListener("click",e=>{
  if(e.target!==d)return;
  const r=d.getBoundingClientRect();
  if(e.clientY<r.top||e.clientY>r.bottom||e.clientX<r.left||e.clientX>r.right)d.close();
}));

const previews={"sheet":{"index":1,"title":"工作表引用","goal":"用单引号包裹工作表名，名称内每个英文单引号都要写两次。其他字符不变。","rows":[[5,"    if \"'\" in sheetname:",""],[6,"        sheetname = sheetname.replace(\"'\", \"'\")","issue"],[7,"",""]],"func":"quote_sheetname","before":3,"count":5,"fail":{"actual":"'O'Neil'","expected":"'O''Neil'","input":["O'Neil"],"ok":false}},"index":{"index":2,"title":"列名转序号","goal":"列名不区分大小写。将输入转换为适合全大写字典的文本，再逆序换算列号。","rows":[[12,"    idx = 0",""],[13,"    col = reversed(col)","issue"],[14,"    for letter, power in zip(col, __powers):",""]],"func":"column_index_from_string","before":3,"count":5,"fail":{"actual":{"error":"ValueError"},"expected":2,"input":["b"],"ok":false}},"letters":{"index":3,"title":"序号转列名","goal":"把正数列号转成由 A 至 Z 的全部字母组成的 Excel 列名。修复 divmod 的除数。","rows":[[23,"    while col_idx:",""],[24,"        col_idx, remainder = divmod(col_idx, 25)","issue"],[25,"        result.insert(0, __decimal_to_alpha[remainder])",""]],"func":"get_column_letter","before":1,"count":5,"fail":{"actual":"AA","expected":"Z","input":[26],"ok":false}},"pixels":{"index":4,"title":"字号转像素","goal":"根据输入的 DPI 换算像素数；一英寸等于 72 磅，结果有小数时必须向上取整。","rows":[[1,"def points_to_pixels(value, dpi=96):",""],[2,"    return int(math.floor(value * dpi / 72))","issue"]],"func":"points_to_pixels","before":3,"count":5,"fail":{"actual":13,"expected":14,"input":[10],"ok":false}},"iso":{"index":5,"title":"时间戳精度","goal":"有小数秒的日期时间导出 ISO 字符串时，固定保留三位小数，不要做四舍五入。","rows":[[3,"    if hasattr(dt, \"microsecond\") and dt.microsecond:",""],[4,"        return dt.isoformat(timespec=\"microseconds\")","issue"],[5,"    return dt.isoformat()",""]],"func":"to_ISO8601","before":1,"count":5,"fail":{"actual":"2025-03-12T13:20:55.123456","expected":"2025-03-12T13:20:55.123","input":[2025,3,12,13,20,55,123456],"ok":false}},"clock":{"index":6,"title":"时间转日比例","goal":"将一天内的时间写成天数的小数。加总秒数时，先将 microsecond 换成秒。","rows":[[6,"        + value.second",""],[7,"        + value.microsecond / 10**3","issue"],[8,"        ) / SECS_PER_DAY",""]],"func":"time_to_days","before":2,"count":5,"fail":{"actual":0.005798611111111111,"expected":1.736111111111111e-05,"input":[0,0,1,500000],"ok":false}}};
const modes = {recorded:"DeepSeek 回放",online:"DeepSeek 在线"};
const stateText = {
  ready:"等待提案",awaiting_approval:"等待审批",needs_retry:"可以重试",
  exhausted:"预算用完",passed:"通过验收",repeated:"重复停止",invalid:"格式无效",
  rejected:"已拒绝",public_failed:"公开失败",hidden_failed:"保留集拦截",
  grid_failed:"网格拦截",unchanged_error:"未产生改动"
};
const advice = {
  ready:"先读取修改建议。只有你批准后，程序才会复测补丁。",
  awaiting_approval:"请先核对差异。批准后，只在临时副本中复测当前补丁，不会替换上游代码。",
  exhausted:"三轮均未解决问题，不再自动追加尝试。可以导出证据分析原因。",
  passed:"公开样例、保留样例和扩展网格均通过。结果只对当前任务和检查范围有效。",
  repeated:"候选与前一轮或更早的答案相同，已停止，没有重复运行该补丁。",
  invalid:"输出被截断或不符合该位置的语法，没有运行此候选。",
  rejected:"已拒绝该提案。本轮没有执行补丁，会话已结束。",
  hidden_failed:"公开样例都通过，但保留样例发现反例。会话终止，不将它反馈给模型。",
  grid_failed:"保留样例通过，但扩展网格发现反例。会话终止，不将它反馈给模型。"
};
const label = s => stateText[s] || s;
const tone = s => s === "passed" ? "good" : ["needs_retry","awaiting_approval","unchanged_error"].includes(s) ? "attention" : s === "ready" ? "" : "bad";
const endpoint="/api/studio";
let current=null, catalog=null, busy=false;
function notice(text="", kind=""){
  by("banner").textContent=text; by("banner").className=kind; by("banner").hidden=!text;
}
async function get(path,payload){
  const opts=payload === undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)};
  const res=await fetch(path,opts);
  const data=await res.json();
  if(!res.ok) throw new Error(typeof data.detail==="string"?data.detail:"请求未完成，请刷新。");
  return data;
}
async function guard(prefix,fn){
  if(busy) return;
  busy=true;
  document.querySelectorAll("button:not(#theme),select").forEach(n=>n.disabled=true);
  by("main").setAttribute("aria-busy","true");
  notice(prefix,"working");
  try{await fn();notice();}
  catch(e){notice(e.message||"连接失败，请刷新。","error");}
  finally{
    busy=false;
    by("main").setAttribute("aria-busy","false");
    document.querySelectorAll("button,select").forEach(n=>n.disabled=false);
    describe();
  }
}
function config(){
  const mode=by("mode").value;
  return {mode,arm:"deepseek-flash",task:by("task").value,first:mode==="online"?1:Number(by("seed").value),policy:by("policy").value};
}
function valueText(x){
  if(x&&typeof x==="object"&&x.error)return x.error;
  return JSON.stringify(x);
}
function preview(){
  const d=previews[by("task").value];
  if(!d)return;
  by("sceneNo").textContent=String(d.index).padStart(2,"0")+" · 06";
  by("previewHeading").textContent=d.title;by("previewGoal").textContent=d.goal;
  by("previewPass").textContent="公开样例已通过 "+d.before+" / "+d.count;
  by("previewCode").replaceChildren(editor(d.func+"()",d.rows,d.rows.map(r=>r[1]).join("\n")));
  const {input,actual,expected}=d.fail;
  const facts=[["失败输入",input.map(valueText).join(", "),""],["当前返回",valueText(actual),"neg"],["预期结果",valueText(expected),"pos"]];
  by("specChecks").replaceChildren(...facts.map(([name,text,cls])=>{
    const box=el("div");box.append(el("small",name),el("code",text,cls));return box;
  }));
}
function describe(){
  const online=by("mode").value==="online";
  by("create").classList.toggle("online",online);
  by("repeatBox").hidden=online;
  by("configMode").textContent=!online?"免计费":catalog?.online?"按量计费":"未开启";
  by("sourceHelp").textContent=!online?"使用已保存的回答，批准后在本机复测。":
    catalog?.online?"创建不计费。点击「调用 DeepSeek」才会发出请求，本次启动还可调用 "+catalog.remaining+" 次。":
    "实时 API 未开启。请用 Start-DeepSeek.cmd 启动，在终端中输入密钥。";
  if(online&&catalog?.online&&catalog.remaining<=0)by("sourceHelp").textContent="本次启动的调用额度已用完，可切换到已保存的回放。";
  if(current?.config.mode==="online"&&!by("next").hidden){
    by("next").disabled=busy||!catalog?.online||catalog.remaining<=0;
    if(!catalog?.online||catalog.remaining<=0)by("advice").textContent="当前没有可用的实时调用额度。不会自动发送请求或切换模型。";
  }
  by("new").disabled=busy||!catalog||Boolean(online&&(!catalog.online||catalog.remaining<=0));
  const arrow=icon("right");arrow.classList.add("arrow");
  by("new").replaceChildren(document.createTextNode(online?"创建在线会话":"创建回放会话"),arrow);
  by("pathHint").textContent=online?"手动发起调用":"复用真实回答";
  for(const field of document.querySelectorAll("[data-field]")){
    const sel=by(field.dataset.field);
    mark(field.querySelector(".seg"),sel.selectedIndex);
  }
}
for(const field of document.querySelectorAll("[data-field]")){
  const sel=by(field.dataset.field);
  for(const btn of field.querySelectorAll("button")){
    btn.onclick=()=>{sel.value=btn.dataset.value;sel.dispatchEvent(new Event("change",{bubbles:true}));};
  }
  sel.onchange=()=>{
    if(current){
      const next=config(),prior=current.config;
      if(next.mode!==prior.mode||next.first!==prior.first||next.policy!==prior.policy)resetView();
    }
    describe();
  };
}
function resetView(){
  current=null;setLocal("tp.studio.latest","");
  by("detail").hidden=true;by("intro").hidden=false;fillList();preview();notice();
}
by("task").onchange=()=>{if(current)resetView();else preview();};
by("resetView").onclick=()=>{
  resetView();
  by("task").focus({preventScroll:true});by("create").scrollIntoView({block:"start"});
};
function fillList(){
  const root=by("history");root.replaceChildren();
  by("total").textContent=String(catalog.runs.length);
  if(!catalog.runs.length) root.append(el("p","完成首次创建后，可在这里恢复进度。","hint"));
  for(const item of catalog.runs){
    const btn=el("button"), r=el("span",undefined,"row");
    btn.type="button";btn.setAttribute("aria-current",String(item.id===current?.id));
    r.append(el("span",item.title),el("span",label(item.status),"tag mini "+tone(item.status)));
    btn.append(r,el("small",modes[item.config.mode]+" · "+item.id.slice(0,6)));
    btn.onclick=()=>guard("正在恢复会话…",async()=>{draw(await get(endpoint+"/"+item.id));fillList();focusDetail();});
    root.append(btn);
  }
}
async function refresh(){
  catalog=await get(endpoint);
  if(!by("task").options.length){
    for(const t of catalog.tasks) by("task").add(new Option(t.label,t.key));
    by("task").value="index";preview();
  }
  describe();fillList();
}
function grid(headers,rows,miss=[]){
  const table=el("table"),tr=el("tr"),head=el("thead"),body=el("tbody");
  for(const h of headers){const cell=el("th",h);cell.scope="col";tr.append(cell);}
  head.append(tr);
  rows.forEach((values,i)=>{
    const row=el("tr",undefined,miss[i]?"miss":"");
    for(const v of values)row.append(el("td",String(v)));
    body.append(row);
  }); table.append(head,body);const outer=el("div",undefined,"scr");outer.append(table);return outer;
}
function cases(suite){
  const a=suite.cases;
  return grid(["输入","参考值","实际值","判定"],a.map(x=>[JSON.stringify(x.input),valueText(x.expected),valueText(x.actual),x.ok?"通过":"失败"]),a.map(x=>!x.ok));
}
function fold(title,body,open=false){
  const d=el("details");d.open=open;d.append(el("summary",title),body);return d;
}
function metric(name,passed,n){
  const div=el("div",undefined,"metric"+(n===undefined?"":passed===n?" hit":" fail"));
  const heading=el("span");heading.append(icon(n===undefined?"clock":passed===n?"check":"close",true),document.createTextNode(name));
  div.append(heading,el("strong",n===undefined?"未运行":fmt(passed)+" / "+fmt(n)));
  return div;
}
function formatPatch(p){
  let before=0,after=0;
  const rows=[];
  for(const line of p.diff.trimEnd().split("\n")){
    const hunk=line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
    if(hunk){before=Number(hunk[1]);after=Number(hunk[2]);continue;}
    if(!before||line.startsWith("\\ No newline"))continue;
    if(line.startsWith("-"))rows.push([before++,line.slice(1),"minus"]);
    else if(line.startsWith("+"))rows.push([after++,line.slice(1),"plus"]);
    else{rows.push([after++,line.slice(1),""]);before++;}
  }
  return editor("subject.py  ·  补丁差异",rows,p.diff);
}
function round(t,i){
  const a=el("article"),header=el("div",undefined,"roundHead"),r=t.result,p=t.proposal;
  const timing=(t.source==="deepseek:online"?"实时":"原记录")+" · "+t.meta.model+" · "+(t.answer.ms/1000).toFixed(3)+" 秒 · "+t.meta.total_tokens+" tokens";
  header.append(el("h3","第 "+(i+1)+" 轮　"+label(r.status)),el("small",timing));
  a.append(header);
  if(t.feedback.length){
    const rows=t.feedback.flatMap(entry=>entry.public_errors.map(x=>[entry.candidate,JSON.stringify(x.args),JSON.stringify(x.expected),JSON.stringify(x.actual)]));
    a.append(fold("本轮输入中的公开反例",grid(["前次候选","参数","期望","实际"],rows)));
  }
  if(p?.diff) a.append(formatPatch(p));
  else a.append(el("pre",t.answer.text||"（空输出）"));
  if(r.public){
    const m=el("div",undefined,"metrics");
    m.append(metric("公开样例",r.public.passed,r.public.cases.length),metric("保留样例",r.holdout?.passed,r.holdout?.cases.length),metric("扩展网格",r.grid?r.grid.n-r.grid.failed:0,r.grid?.n));
    a.append(m);
    a.append(fold("公开样例明细"+(r.status==="unchanged_error"?" · 沿用故障基线":""),cases(r.public),r.public.passed<5));
    if(r.holdout)a.append(fold("保留样例明细",cases(r.holdout),r.holdout.passed<5));
    if(r.grid?.counterexample) a.append(el("pre",JSON.stringify(r.grid.counterexample,null,2)));
  }
  const ids=el("div",undefined,"details");
  ids.append(el("p",t.meta.model+" · HTTP "+t.meta.http_status+" · 输入 "+t.answer.input_tokens+" / 输出 "+t.answer.output_tokens+" tokens","note"));
  ids.append(el("p","生成时间 "+t.meta.at,"hint"),el("p","提示 SHA-256："+t.prompt,"hint"),el("p","请求体 SHA-256："+t.meta.body,"hint"));
  if(p)ids.append(el("p","补丁 SHA-256："+p.patch_sha256,"hint"));
  a.append(fold("来源与摘要",ids));
  return a;
}
function draw(s){
  current=s;setLocal("tp.studio.latest",s.id);by("intro").hidden=true;by("detail").hidden=false;by("detail").dataset.state=s.status;
  const c=s.config, count=s.steps.length, last=s.steps.at(-1);
  by("task").value=c.task;
  by("mode").value=c.mode;by("policy").value=c.policy;by("seed").value=String(c.first);
  describe();preview();
  by("origin").textContent=modes[c.mode]+"　/　"+(c.policy==="feedback"?"带反例":"不反馈");
  by("download").href=endpoint+"/"+s.id+"/evidence";
  by("title").textContent=s.title;by("goal").textContent=s.goal;
  by("badge").textContent=label(s.status); by("badge").className="tag "+tone(s.status);
  by("identity").textContent="会话 "+s.id.slice(0,8)+" · 版本 "+s.rev+" · 已用 "+count+"/3 轮"+(c.mode==="recorded"?" · 首轮记录 #"+c.first:" · 真实 API");
  by("progress").replaceChildren(...[0,1,2].map(i=>el("span","第 "+(i+1)+" 轮"+(s.steps[i]?" · "+label(s.steps[i].result.status):""),s.steps[i]?"on":"")));
  by("beforeTitle").textContent="故障源码与公开检查 · 初始通过 "+s.before.passed+" / "+s.before.cases.length;
  by("baseline").open=!count;
  const source=s.source_code.trimEnd().split("\n").map((t,i)=>[i+1,t,""]);
  const code=editor("subject.py  ·  故障副本",source,s.source_code);
  by("code").replaceChildren(code);by("before").replaceChildren(cases(s.before));
  const turns=by("rounds"); turns.replaceChildren();
  s.steps.forEach((t,i)=>turns.append(i===count-1?round(t,i):fold("第 "+(i+1)+" 轮 · "+label(t.result.status)+"　查看详情",round(t,i))));
  let desc=advice[s.status]||"";
  if(s.status==="needs_retry"){
    desc=last.result.status==="unchanged_error"?"候选没有改动，保留原来的公开失败。":"当前候选未过公开检查。";
    desc+=c.policy==="feedback"?"下一轮会带上每轮最多两个公开反例。":"下一轮只更换种子，不追加前一次的失败信息。";
  }
  by("advice").textContent=desc;
  by("next").classList.toggle("billable",c.mode==="online");
  by("next").hidden=!["ready","needs_retry"].includes(s.status);
  by("next").replaceChildren(icon(c.mode==="online"?"bolt":"replay"),document.createTextNode(c.mode==="online"?"调用 DeepSeek（计费）":(count?"读取下一轮提案":"读取首轮提案")));
  if(c.mode==="online"&&!by("next").hidden)by("advice").textContent+=" 点击后将发送预设函数、需求与公开样例；不发送保留集。";
  by("approve").hidden=by("reject").hidden=s.status!=="awaiting_approval";
  document.querySelector(".actions").hidden=by("next").hidden&&by("approve").hidden;
}
function focusDetail(){
  const d=by("detail");
  d.focus({preventScroll:true});
  if(window.innerWidth<=800||d.getBoundingClientRect().top<65){
    if(window.innerWidth<=800)d.scrollIntoView({block:"start"});else window.scrollTo({top:0,behavior:"instant"});
  }
  if(current?.status==="ready"){
    const pre=d.querySelector("#code pre");
    const start=previews[current.config.task]?.rows[0][0]||1;
    pre.scrollTop=Math.max(0,(start-3)*parseFloat(getComputedStyle(pre).lineHeight));
  }
}
function change(what){
  const snapshot=current, isNext=what==="next";
  const msg=isNext?(snapshot.config.mode==="online"?"正在向 DeepSeek 请求一个表达式…":"正在准备下一轮提案…"):(what==="approve"?"正在临时副本上复测…":"正在记录拒绝决定…");
  return guard(msg,async()=>{
    const body={rev:snapshot.rev};
    if(!isNext){body.approve=what==="approve";body.patch_sha256=snapshot.steps.at(-1).proposal.patch_sha256;}
    draw(await get(endpoint+"/"+snapshot.id+(isNext?"/next":"/decision"),body));await refresh();focusDetail();
  });
}
async function stats(){
  const [d,records]=await Promise.all([get("/api/study"),get("/api/records")]);
  const root=by("studies");root.replaceChildren();
  const st=d.stages,a=st.retries,c=d.total,fmt=n=>n.toLocaleString("zh-CN");
  const summary=el("div",undefined,"summary");
  for(const [name,value] of [["真实生成",fmt(c.generations)],["总 tokens",fmt(c.input_tokens+c.output_tokens)],["开源函数首轮",st.functions.passed+" / "+st.functions.total]]){
    const group=el("div");group.append(el("small",name),el("b",value));summary.append(group);
  }
  const links=el("div",undefined,"subnav");
  const jump=el("button","检索全部回答","smallbtn");jump.prepend(icon("search",true));jump.type="button";
  jump.onclick=()=>{by("searchRecords").focus();by("searchRecords").scrollIntoView({block:"center"});};
  links.append(jump);
  for(const v of [6,7,8]){
    const link=el("a","v0."+v+" 报告","smallbtn");link.href="/api/report/"+v;link.download="";link.append(icon("save",true));links.append(link);
  }
  root.append(summary,el("p",d.model+" · 主实验 "+d.usage.all.generations+" 次、定向补测 "+d.followup.usage.generations+" 次、单独的工作台实测 1 次。回放不重复计数。"),links);

  const rows=[["0.2 工具选择",st.tools],["0.3 选择候选",st.choice],["0.4 生成条件",st.condition],["0.6 输入对照",st.factors],["0.7 受限修复",st.functions]];
  root.append(grid(["阶段","通过","实际生成"],rows.map(([label,r],i)=>[label,r.passed+" / "+r.total,d.usage.by_stage[["02","03","04","06","07"][i]].generations])));
  root.append(el("p","v0.5 为审批流程验证，含主动拒绝，复用两次之前的输出，另有 "+d.usage.by_stage["05"].generations+" 次生成。"));
  root.append(el("h3","v0.8　同一首轮，比较两种重试方式"));
  root.append(grid(["首轮通过","无反馈","带反例","新增调用"],[[a.first_pass+"/18",a.blind.passed+"/18",a.feedback.passed+"/18",a.feedback.fresh]]));
  root.append(el("p","v0.7 首轮的两条失败都被格式检查拦下，未进入重试。下方的定向补测另行统计。"));
  root.append(el("h3","v0.8 追加对照 · 只选有公开错误的记录"));
  root.append(grid(["样本","原样重试","补充错误信息"],[["8 条",d.followup.passed.blind+" / 8",d.followup.passed.feedback+" / 8"]]));
  const explain=t=>t==="passed"?"通过":t==="unchanged"?"保留正确原件":t==="wrong"?"不符":"格式无效";
  root.append(fold("查看八组配对结果",grid(["首轮编号","原样重试","带反馈"],d.recovery.map(r=>[r.id,explain(r.blind),explain(r.feedback)]))));
  root.append(el("h3","v0.6　四种输入各 24 次"));
  root.append(grid(["仅需求","加原件","加公开测试","两者都加"],[["spec","source","tests","both"].map(k=>st.factors.groups[k]+"/24")]));

  root.append(el("h3","逐条核对生成记录"));
  const input=el("input");input.type="search";input.id="searchRecords";input.placeholder="按编号或原始回答筛选，例如 07-index";input.setAttribute("aria-label","筛选调用记录");
  const count=el("p",undefined,"note"),box=el("div",undefined,"recordTable");
  const search=el("div",undefined,"search");search.append(icon("search"),input);
  const top=el("button","回到汇总","as-link");top.type="button";top.id="backStudy";top.onclick=()=>{by("results").scrollTop=0;by("close").focus({preventScroll:true});};
  root.append(search,count,box,top);
  const update=()=>{
    const q=input.value.toLowerCase().trim();
    const chosen=records.filter(r=>(r.id+" "+r.text).toLowerCase().includes(q));
    count.textContent=chosen.length+" / "+records.length+" 条 · 每次生成只记录一次";
    box.replaceChildren(grid(["调用编号","原始回答","输入 / 输出","耗时 ms"],chosen.map(r=>[r.id,r.text,r.input+" / "+r.output,r.ms])).firstChild);
    box.scrollTop=0;
  };
  input.oninput=update;update();
  by("results").showModal();by("results").scrollTop=0;
}
by("research").onclick=()=>guard("读取已发布结果…",stats);
by("close").onclick=()=>by("results").close();
by("results").addEventListener("keydown",e=>{if(e.key==="Escape"&&!e.isComposing){e.preventDefault();by("results").close();}});
by("results").addEventListener("close",()=>{
  if(location.hash==="#records")history.replaceState(null,"",location.pathname);
  by("research").focus({preventScroll:true});
});

by("create").onsubmit=evt=>{
  evt.preventDefault();if(by("new").disabled)return;
  guard("正在核对故障函数与基线…",async()=>{draw(await get(endpoint,config()));await refresh();focusDetail();});
};
for(const what of ["next","approve","reject"])by(what).onclick=()=>change(what);
by("refresh").onclick=()=>guard("正在刷新会话…",async()=>{if(current) draw(await get(endpoint+"/"+current.id));await refresh();});
guard("正在读取本机记录…",async()=>{
  await refresh();
  const id=getLocal("tp.studio.latest");
  if(id&&catalog.runs.some(r=>r.id===id)){draw(await get(endpoint+"/"+id));fillList();}
  if(location.hash==="#records")await stats();
});

/* Off by default when accessibility settings or platform capabilities require it. */
;(() => {
  "use strict";
  const root=document.documentElement, toggle=document.getElementById("glassToggle");
  const reduce=matchMedia("(prefers-reduced-motion: reduce)");
  const opacity=matchMedia("(prefers-reduced-transparency: reduce)");
  const contrast=matchMedia("(forced-colors: active)");
  const supported=CSS.supports("backdrop-filter","blur(1px)")||CSS.supports("-webkit-backdrop-filter","blur(1px)");
  const key="tp.glass";
  let wanted=true, motion=false, last=null, frame=0, point=null;
  try{wanted=localStorage.getItem(key)!=="off"}catch{}
  function leave(){
    if(frame)cancelAnimationFrame(frame);
    if(last)for(const prop of ["--mx","--my","--ax","--ay","--slip"])last.style.removeProperty(prop);
    frame=0;last=null;point=null;
  }
  function apply(){
    const locked=opacity.matches||contrast.matches||!supported;
    const on=wanted&&!locked;
    root.dataset.glass=on?"on":"off";
    toggle.setAttribute("aria-pressed",String(on));
    toggle.setAttribute("aria-disabled",String(locked));
    const title=locked?(supported?"系统已要求降低透明度或使用高对比度":"浏览器不支持背景模糊"):
        on?"关闭液态玻璃":"开启液态玻璃";
    toggle.dataset.tip=title;toggle.setAttribute("aria-label","液态玻璃");
    toggle.setAttribute("aria-description",title);
    motion=on&&!reduce.matches;
    if(!motion)leave();
  }
  toggle.addEventListener("click",()=>{
    if(toggle.getAttribute("aria-disabled")==="true")return;
    wanted=!wanted;
    try{localStorage.setItem(key,wanted?"on":"off")}catch{}
    apply();
  });
  for(const pref of [reduce,opacity,contrast])pref.addEventListener("change",apply);
  window.addEventListener("storage",e=>{
    if(e.key===key||e.key===null){wanted=e.newValue!=="off";apply()}
  });
  apply();

  // Keep the active lens under the actual text width, including zoom and wrapping.
  const nav=document.querySelector(".navgroup");
  let lensFrame=0;
  function measure(){
    lensFrame=0;
    const selected=nav.querySelector("[aria-current]");
    if(!selected){delete nav.dataset.lens;return}
    const x=selected.offsetLeft+"px",w=selected.offsetWidth+"px";
    if(x!==nav.style.getPropertyValue("--lx"))nav.style.setProperty("--lx",x);
    if(w!==nav.style.getPropertyValue("--lw"))nav.style.setProperty("--lw",w);
    nav.dataset.lens="";
  }
  function schedule(){if(!lensFrame)lensFrame=requestAnimationFrame(measure)}
  new MutationObserver(schedule).observe(nav,{subtree:true,attributes:true,attributeFilter:["aria-current"]});
  if("ResizeObserver" in window){
    const ro=new ResizeObserver(schedule);ro.observe(nav);
    for(const child of nav.children)ro.observe(child);
  }
  window.addEventListener("resize",schedule,{passive:true});measure();
  if(document.fonts)document.fonts.ready.then(schedule);

  // One animation frame per pointer sample group. Nothing runs while idle.
  function draw(){
    frame=0;if(!motion||!last||!point)return;
    const r=last.getBoundingClientRect();
    if(!r.width||!r.height)return;
    const scale=(v,start,size)=>Math.min(1,Math.max(0,(v-start)/size));
    const x=scale(point.x,r.left,r.width),y=scale(point.y,r.top,r.height);
    if(last.matches(".hero-art,.visual")){
      last.style.setProperty("--ax",((.5-y)*12).toFixed(2)+"deg");
      last.style.setProperty("--ay",((x-.5)*16).toFixed(2)+"deg");
      last.style.setProperty("--slip",((x-.5)*163).toFixed(1)+"px");
    }else{
      last.style.setProperty("--mx",(x*100).toFixed(1)+"%");
      last.style.setProperty("--my",(y*100).toFixed(1)+"%");
    }
  }
  document.addEventListener("pointermove",e=>{
    if(!motion||e.pointerType==="touch")return;
    const hit=e.target.closest(".navline,.hero-art,.visual,.primary,.main-actions .btn,.smallbtn");
    if(last!==hit){leave();last=hit}
    if(!last)return;
    point={x:e.clientX,y:e.clientY};
    if(!frame)frame=requestAnimationFrame(draw);
  },{passive:true});
  document.documentElement.addEventListener("pointerleave",leave);
  window.addEventListener("blur",leave);
  window.addEventListener("scroll",leave,{passive:true});
  document.addEventListener("visibilitychange",leave);
  document.addEventListener("click",e=>{
    const pressed=e.target.closest(".seg button,.navtools .icon-btn");
    if(!pressed||!motion||typeof pressed.animate!=="function")return;
    pressed.animate([{scale:".95"},{scale:"1.036",offset:.62},{scale:"1"}],
        {duration:330,easing:"cubic-bezier(.16,.76,.32,1)"});
  });
})();
