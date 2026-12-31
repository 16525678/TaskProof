const data = JSON.parse(by("bundle").textContent);
const {overview,example,pairs,records}=data;
const lookup=new Map(records.map(r=>[r.id,r]));
const legend={invalid:"格式无效",tool:"工具决策",passed:"通过",unchanged:"正确保留",wrong:"错误",rejected:"已拒绝",failed:"未通过"};
const countAll=overview.total,st=overview.stages,follow=overview.followup;
const asText=x=>x&&typeof x==="object"&&x.error?x.error:JSON.stringify(x);

const chip=key=>el("span",legend[key]||key,"tag mini "+key);
function summary(){
 const stats=[
   ["server","真实生成",fmt(countAll.generations),"主实验 209 · 补测 16 · 实测 1"],
   ["coin","Token 用量",fmt(countAll.input_tokens+countAll.output_tokens),"输入 "+fmt(countAll.input_tokens)+" · 输出 "+fmt(countAll.output_tokens)],
   ["code","开源函数首轮",st.functions.passed+" / "+st.functions.total,"6 个函数，各生成 3 次"],
   ["fork","重试通过数",follow.passed.blind+" → "+follow.passed.feedback,"8 组配对 · 原样与带反馈"]
 ];
 for(const [ico,name,value,sub] of stats){
   const item=el("div",undefined,"stat");
   const nameRow=el("span",undefined,"stat-name");nameRow.append(icon(ico,true),document.createTextNode(name));
   const val=el("strong");
   const parts=value.split(" ");
   val.append(document.createTextNode(parts[0]));
   if(parts.length>1)val.append(el("span"," "+parts[1]+" ","stat-div"),el("span",parts[2],parts[1]==="→"?"pos":""));
   item.append(nameRow,val,el("small",sub));by("totals").append(item);
 }
 const groups=[["02","工具选择","tools"],["03","选择候选","choice"],["04","生成条件","condition"],["06","输入因素","factors"],["07","开源函数","functions"]];
 for(const [no,name,key] of groups){
   const row=el("button",undefined,"rate"),rate=st[key];
   row.type="button";row.setAttribute("aria-label","筛选"+name+"的记录，通过 "+rate.passed+" / "+rate.total);
   const progress=el("progress");progress.max=rate.total;progress.value=rate.passed;progress.setAttribute("aria-label",name+"通过率");
   row.append(el("span","v0."+no[1],"version"),el("span",name),progress,el("b",rate.passed+" / "+rate.total,"mono"),icon("link",true));
   row.onclick=()=>search("",no+"-");by("rates").append(row);
 }
}
const sample=example.source.trimEnd().split("\n");
const broken=sample.findIndex(txt=>txt.includes("reversed(col)"));
const proposed=example.patch.split("\n").find(s=>s.startsWith("+")&&!s.startsWith("+++")).substring(1);
let where=1;
function stage(n){
 where=n;mark(by("phase"),n);
 const show=n===2, diff=n===1;
 const lines=[];
 for(let i=broken-2;i<=broken+2;i++){
   if(i!==broken)lines.push([i+1,sample[i],""]);
   else{
     if(!show)lines.push([i+1,sample[i],diff?"minus":"issue"]);
     if(n>0)lines.push([i+1,proposed,"plus"]);
   }
 }
 const source=sample.map((line,i)=>i===broken&&show?proposed:line).join("\n");
 by("diffArea").replaceChildren(editor("column_index_from_string()",lines,diff?example.patch:source));
 const grid=el("table"),thead=el("thead"),tr=el("tr"),tbody=el("tbody");
 for(const k of ["输入","预期",show?"复测结果":"原始结果","判定"]){const th=el("th",k);th.scope="col";tr.append(th);}
 thead.append(tr);
 const checks=show?example.result.public:example.before;
 for(const row of checks.cases){
    const r=el("tr",undefined,row.ok?"":"miss");
    r.append(el("td",row.input[0]),el("td",asText(row.expected)),el("td",asText(row.actual),row.ok?"":"neg"));
    const status=el("td"),inside=el("span",undefined,row.ok?"pos":"neg");
    inside.append(icon(row.ok?"check":"close",true),document.createTextNode(row.ok?"通过":"失败"));
    status.append(inside);r.append(status);tbody.append(r);
 }
 grid.append(thead,tbody);by("caseTable").replaceChildren(grid);
 const info=el("button",undefined,"as-link");
 info.type="button";info.append(document.createTextNode("08-web-live"),icon("link",true));
 info.onclick=()=>openRecord(lookup.get("08-web-live"));
 by("traceLine").replaceChildren(info,el("span",n===0?"故障副本 · 第 "+(broken+1)+" 行":"HTTP "+example.meta.http_status+" · "+example.answer.ms/1000+" s · "+example.meta.total_tokens+" tokens"));
 by("caseNote").replaceChildren(el("b","公开样例 "+checks.passed+" / "+checks.cases.length,show?"pos":""),el("span",show?"保留 "+example.result.holdout.passed+" / 5　·　网格 "+fmt(example.result.grid.n-example.result.grid.failed)+" / "+fmt(example.result.grid.n):diff?"提案尚未执行":"公开输入包含两种大小写"));
 const steps=[
   "原函数直接用大写字典查表，遇到小写字母就报错。先看故障，再看模型建议。",
   "DeepSeek 提议先转大写，再逆序查表。表格仍是原始结果，切到验收后再比较。",
   "批准后，临时副本把 b 转为 2、tX 转为 544。扩展网格仅覆盖 1–3 位全大写或全小写列名。"
 ];
 by("stepExplanation").textContent=steps[n];
 by("advance").replaceChildren(document.createTextNode(["查看提案","查看验收","从头回放"][n]),icon(show?"replay":"right",true));
}
by("advance").onclick=()=>stage((where+1)%3);
by("phase").querySelectorAll("button").forEach(b=>b.onclick=()=>stage(+b.dataset.stage));
by("start").onclick=()=>stage(0);
by("snapshot").onclick=()=>{by("viewer").showModal();by("viewer").scrollTop=0;};
document.querySelectorAll("[data-dismiss]").forEach(b=>b.onclick=()=>by(b.dataset.dismiss).close());
function pairsList(){
 for(const [mode,name] of [["blind","原样重试"],["feedback","带反馈"]]){
   const band=el("div",undefined,"band "+mode);
   const rail=el("div",undefined,"rail");
   for(let i=0;i<pairs.length;i++){
     const r=lookup.get(pairs[i][mode]);
     const btn=el("button",undefined,["passed","unchanged"].includes(r.status)?"hit":"");
     btn.type="button";btn.title=pairs[i].id+" · "+legend[r.status];btn.setAttribute("aria-label",btn.title);
     btn.onclick=()=>choosePair(i);rail.append(btn);
   }
   band.append(el("span",name),rail,el("b",follow.passed[mode]+" / "+pairs.length,"mono"));by("twins").append(band);
 }
 pairs.forEach((r,i)=>by("pair").add(new Option(r.id,i)));
 by("pair").onchange=()=>choosePair(+by("pair").value);
 by("lastPair").onclick=()=>choosePair((+by("pair").value+pairs.length-1)%pairs.length);
 by("nextPair").onclick=()=>choosePair((+by("pair").value+1)%pairs.length);
 choosePair(Math.max(0,pairs.findIndex(r=>r.id==="06-pixel-tests-1")));
}
function choosePair(i){
 const p=pairs[i];
 by("pair").value=String(i);by("pairNum").textContent=i+1+" / "+pairs.length;
 by("triptych").replaceChildren();
 for(const [k,t] of [["id","首轮回答"],["blind","原样重试"],["feedback","带反馈重试"]]){
   const record=lookup.get(p[k]);
   const cell=el("button",undefined,"sample-btn");cell.type="button";
   const head=el("span",undefined,"spread");head.append(el("b",t),chip(record.status));
   const id=el("span",undefined,"under");id.append(document.createTextNode("查看原记录"),icon("link",true));
   cell.append(head,el("code",record.text||"（空回答）"),id);
   cell.onclick=()=>openRecord(record);by("triptych").append(cell);
 }
 const stories={
    "06-pixel-tests-1":"恰好 1536 也合法。原样重试仍缺少等号，补充公开反例后改为小于等于。",
    "05-page-clean":"原代码已经满足需求。带反馈的回答选择保留原件，这次通过不计为新增修复。",
    "03-delay-bug-0":"首轮未通过公开样例。对同一任务重问仍答错，加入公开错误信息后通过。",
 };
 by("pairNote").textContent=stories[p.id]||(p.reason==="format"?"首轮没有通过输出格式检查。格式被拒绝，不等于已经执行并证实算法错误。":"该记录未通过公开样例。补测只给出了公开反馈，不提供保留样例。");
 document.querySelectorAll(".rail").forEach(r=>r.querySelectorAll("button").forEach((b,j)=>b.setAttribute("aria-pressed",String(i===j))));
}
let order=0,visible=[];
const tableRows=new Map();
function openRecord(r){
 const modal=by("recordModal"),box=by("payload"),row=el("div",undefined,"spread record-name");
 row.append(el("strong",r.id,"mono"),chip(r.status));
 const text=el("pre",r.text||"（空回答）");
 const sub=el("div",undefined,"spread");
 sub.append(el("h3","模型原始回答"),copyButton(r.text,"复制回答"));
 const dl=el("dl");
 for(const [name,value] of [["模型",r.model],["生成时间",r.at],["输入 / 输出",r.input+" / "+r.output+" tokens"],["生成耗时",fmt(r.ms)+" ms"],["停止原因",r.reason],["提示 SHA-256",r.prompt]]){
    dl.append(el("dt",name),el("dd",value));
 }
 const save=el("button","导出本条","smallbtn");save.type="button";save.prepend(icon("save",true));save.onclick=()=>download([r],r.id);
 box.replaceChildren(row,sub,text,dl,save);modal.showModal();modal.scrollTop=0;
}
function download(arr,name){
 const raw=JSON.stringify(arr,null,2)+"\n";
 const url=URL.createObjectURL(new Blob([raw],{type:"application/json;charset=utf-8"}));
 const a=el("a");a.href=url;a.download="TaskProof-"+name+".json";document.body.append(a);a.click();a.remove();
 setTimeout(()=>URL.revokeObjectURL(url),2000);
}
function makeRows(){
 for(const s of new Set(records.map(r=>r.status)))by("verdict").add(new Option(legend[s],s));
 const frag=document.createDocumentFragment();
 for(const record of records){
    const tr=el("tr"),id=el("td"),open=el("button",record.id,"open-record");
    open.type="button";open.onclick=()=>openRecord(record);
    id.append(open);
    const ans=el("td");ans.append(el("code",record.text||"（空回答）"));
    const verdict=el("td");verdict.append(chip(record.status));
    tr.append(id,ans,verdict,el("td",record.input+" / "+record.output,"mono"),el("td",fmt(record.ms)+" ms","mono"));
    tableRows.set(record.id,tr);frag.append(tr);
 }
 by("rows").append(frag);
 by("q").oninput=filter;by("scope").onchange=filter;by("verdict").onchange=filter;
 by("sort").onclick=()=>{order=order===1?-1:order===-1?0:1;sort();filter()};
 by("clear").onclick=by("showAll").onclick=()=>{order=0;sort();search("","",false);by("q").focus({preventScroll:true})};
 by("export").onclick=()=>{if(visible.length)download(visible,"records-"+visible.length)};
 by("findPage").onclick=()=>search("03-page-cap","03-");
 by("jumpSearch").onclick=()=>search("","");
 document.addEventListener("keydown",e=>{
    if(e.key!=="/"||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey||document.querySelector("dialog[open]")||e.target.closest("input,select,textarea,[contenteditable]"))return;
    e.preventDefault();focusSearch();
 });
 filter();
}
function focusSearch(){
 by("records").scrollIntoView({block:"start"});by("q").focus({preventScroll:true});by("q").select();
}
function search(text,scope,go=true){
 by("q").value=text;by("scope").value=scope;by("verdict").value="";filter();if(go)focusSearch();
}
function sort(){
 by("sort").querySelector("span").textContent=order>0?"↑":order<0?"↓":"↕";
 by("timeHeader").setAttribute("aria-sort",order>0?"ascending":order<0?"descending":"none");
 const frag=document.createDocumentFragment();
 for(const it of records.slice().sort((a,b)=>order*(a.ms-b.ms)))frag.append(tableRows.get(it.id));
 by("rows").replaceChildren(frag);
}
function filter(){
 const q=by("q").value.trim().toLowerCase(),start=by("scope").value,status=by("verdict").value;
 visible=[];
 for(const r of records){
   const found=r.id.startsWith(start)&&(!status||r.status===status)&&(r.id+" "+r.text).toLowerCase().includes(q);
   tableRows.get(r.id).hidden=!found;
   if(found)visible.push(r);
 }
 if(order)visible.sort((a,b)=>order*(a.ms-b.ms));
 by("count").textContent=visible.length+" / "+records.length+" 条记录";
 by("export").disabled=!visible.length;by("empty").hidden=!!visible.length;
 document.querySelector(".scrollbox").scrollTop=0;
}
const nav=Array.from(document.querySelectorAll(".navgroup a"));
function syncNav(){
 const selected=nav.filter(a=>by(a.hash.slice(1)).getBoundingClientRect().top<=145).at(-1)||nav[0];
 for(const a of nav)if(a===selected)a.setAttribute("aria-current","location");else a.removeAttribute("aria-current");
}
summary();stage(1);pairsList();makeRows();syncNav();
window.addEventListener("scroll",syncNav,{passive:true});
window.addEventListener("resize",syncNav,{passive:true});

