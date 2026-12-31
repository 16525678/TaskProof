// The input is always data: bounded grammar, no dynamic code generation.
function parseBoundary(text){
  if(typeof text!=="string"||!text.length||text.length>64)return null;
  const op={
    "<":(x,y)=>x<y,"<=":(x,y)=>x<=y,">":(x,y)=>x>y,">=":(x,y)=>x>=y,
    "==":(x,y)=>x===y,"!=":(x,y)=>x!==y
  };
  const m=/^n (<=|<|>=|>|==|!=) (0|[1-9][0-9]{0,5})$/.exec(text);
  if(m&&m[0]===text)return {single:true,cuts:[+m[2]],at:x=>op[m[1]](x,+m[2])};
  const c=/^(0|[1-9][0-9]{0,5}) (<=|<) n (<=|<) (0|[1-9][0-9]{0,5})$/.exec(text);
  if(c&&c[0]===text)return {single:false,cuts:[+c[1],+c[4]],at:x=>op[c[2]](+c[1],x)&&op[c[3]](x,+c[4])};
  return null;
}
function analyzeBoundary(spec,points,expression){
  const ref=parseBoundary(spec.reference),pred=parseBoundary(expression);
  const test=x=>pred&&ref.at(x)===pred.at(x);
  const value=(fn,x)=>fn.at(x)?spec.yes:spec.no;
  const passes=xs=>Boolean(pred&&xs.every(test));
  const pub=passes(spec.public);
  const cuts=pred?[0,...ref.cuts,...pred.cuts].flatMap(k=>[k,k+1]):[];
  const fail=cuts.sort((x,y)=>x-y).find(x=>!test(x));
  return {valid:Boolean(pred),single:Boolean(pred&&pred.single&&pub),public:pub,holdout:pub&&passes(spec.hidden),
          four:passes(points),witness:fail===undefined?null:{n:fail,expected:value(ref,fail),actual:value(pred,fail)},
          checks:points.map(n=>({n,expected:value(ref,n),actual:pred?value(pred,n):null,ok:test(n)}))};
}
(function boundaries(){
  const exp=data.bounds,{results,four,tasks,examples}=exp;
  const {first,grid}=results.cohorts;
  const picker=by("bPicker"),task=by("bTask"),input=by("bExpr"),origin=by("bOriginal");
  const score=by("bScore"), chart=by("bChart");
  score.append(el("span",first.single.accepted),icon("right"),el("strong",four.cohorts.first.accepted),el("small","/ "+first.n+" 条"));
  by("bFinding").textContent="首轮回答不变。四点验收比单比较规则多认出 "+results.eligible.length+" 条正确回答，都是同一个分页条件。";
  by("bSynthetic").textContent=fmt(grid.n)+" 条合成条件中，"+fmt(grid.different)+" 条有错。";
  const bars=[["仅公开测试",grid.public.false_accept],["公开＋保留",grid.holdout.false_accept],["四点验收",four.cohorts.grid.false_accept]];
  for(const [title,count] of bars){
    const row=el("div"), track=el("span",undefined,"track"), bar=el("span");
    bar.style.width=count/Math.max(1,...bars.map(x=>x[1]))*100+"%";
    track.setAttribute("aria-hidden","true");track.append(bar);
    row.append(el("span",title),track,el("em",count));chart.append(row);
  }
  by("bScope").textContent="上图比较三种允许连比的验收方式。合成条件用于找漏洞，不计入模型调用。";
  by("bDesign").textContent=Object.keys(tasks).length+" 个单阈值任务，每题从 10 点减到 4 点，总计 "+
    four.public_hidden_points+" → "+four.four_point_total+" 个测试点。只适用于此处的受限语法，不能推断一般程序也只需四个测试。";
  for(const [key,spec] of Object.entries(tasks))task.add(new Option(spec.label,key));
  by("exportBounds").onclick=()=>download(exp,"v0.9-boundaries");
  let chosen=0;
  function show(source){
    const spec=tasks[task.value], group=four.cases[task.value];
    const result=analyzeBoundary(spec,group.probes,input.value);
    const sample=examples[chosen];
    const preset=sample.task===task.value&&sample.expression===input.value;
    mark(picker,preset?chosen:-1);
    origin.hidden=!(preset&&sample.job);
    origin.onclick=()=>{if(preset&&sample.job)openRecord(records.find(r=>r.id===sample.job))};
    by("bSource").textContent=source||(preset?sample.caption:"自定义条件 · 仅在本页验收");
    by("bHint").textContent="n 为非负整数。"+spec.reference+" 时返回 "+spec.yes+"，否则返回 "+spec.no+"。";
    input.setAttribute("aria-invalid",String(!result.valid));
    const routes=by("bRoutes");routes.replaceChildren();
    for(const [label,key] of [["单比较","single"],["仅公开","public"],["公开＋保留","holdout"],["四点验收","four"]]){
      const box=el("div");
      const reject=!result.valid||(key==="single"&&!parseBoundary(input.value).single);
      box.append(el("span",label),el("b",result[key]?"通过":reject?"格式拒绝":"未通过",result[key]?"pos":"neg"));
      routes.append(box);
    }
    const boxes=by("bPoints");boxes.replaceChildren();
    result.checks.forEach(({n,expected,actual,ok},i)=>{
      const btn=el("button"), text=el("span",undefined,ok===null?"":ok?"pos":"neg");
      btn.type="button";btn.dataset.fail=String(ok===false);
      const help="去掉 "+n+"，载入会漏过的条件";
      btn.title=help;btn.setAttribute("aria-label","输入 "+n+"，预期 "+expected+"，实际 "+(actual===null?"未求值":actual)+"。"+help);
      if(ok!==null)text.append(icon(ok?"check":"close",true));
      text.append(ok===null?"未求值":ok?"通过":"不符");
      btn.append(el("code",String(n)),text);
      btn.onclick=()=>{
        const alternative=group.ablation[i];
        input.value=alternative.expression;
        show("去掉 n = "+n+"，另外三点都会通过。");
        boxes.children[i].focus({preventScroll:true});
      };
      boxes.append(btn);
    });
    const verdict=by("bVerdict"),w=result.witness;
    verdict.dataset.kind=!result.valid?"invalid":w?"miss":"pass";
    const caught=result.checks.find(x=>x.ok===false);
    const place=w&&caught&&caught.n!==w.n?"测试点 "+caught.n+" 检出错误。":"";
    const msg=!result.valid?"格式无效。请用 n <= 50 或 0 <= n <= 50 这类写法，保留空格。":
      w?place+"最小反例 n = "+w.n+"：预期 "+w.expected+"，实际 "+w.actual+"。":
      "条件等价。在这条规则下，所有非负整数的返回值都一致。";
    verdict.replaceChildren(icon(!result.valid?"info":w?"close":"check"),el("span",msg));
  }
  function pick(i){
    chosen=i;task.value=examples[i].task;input.value=examples[i].expression;show();
  }
  picker.querySelectorAll("button").forEach((btn,i)=>btn.onclick=()=>pick(i));
  task.onchange=()=>{input.value=tasks[task.value].reference;show()};
  input.addEventListener("input",()=>show());
  by("bRestore").onclick=()=>pick(chosen);
  pick(0);
})();
