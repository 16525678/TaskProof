"use strict";
// node ui/check10.cjs http://127.0.0.1:PORT inspect <output> .  (empty --root only)
const {chromium}=require("playwright"),assert=require("node:assert/strict");
const fs=require("node:fs"),path=require("node:path"),crypto=require("node:crypto");
const {pathToFileURL}=require("node:url");
const [origin,mode,out]=process.argv.slice(2);
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
assert.equal(mode,"inspect");
const root=path.resolve(__dirname,"..");
const trace=JSON.parse(fs.readFileSync(path.join(root,"experiment10","trace.json"),"utf8"));
const offline=pathToFileURL(path.join(root,"DeepSeek-演示.html")).href;
const widths=[1440,1280,1100,960,921,920,880,802,790,775,768,700,590,571,570,510,460,420,393,360,320];
const errors=[],requests=[],actions=[];
fs.mkdirSync(out,{recursive:true});
function watch(p,file=false){
  p.setDefaultTimeout(45000);
  p.on("pageerror",e=>errors.push(e.message));
  p.on("request", r=>{
    const u=r.url();
    if(file?u!==offline:!u.startsWith(origin+"/"))errors.push("Network "+u.slice(0,80));
    if(r.method()==="POST"){
      const body=r.postDataJSON(),pathname=new URL(u).pathname;
      if(pathname==="/api/condition-records")
        assert.deepEqual(Object.keys(body).sort(),["id","record_id"]);
      requests.push(pathname);
    }
  });
}
const size=(p,width=1440)=>p.setViewportSize({width,height:width<570?912:1000});
const snap=async(p,name)=>p.screenshot({path:path.join(out,name+".jpg"),type:"jpeg",quality:90,animations:"disabled"});
const align=async(p,s)=>p.locator(s).evaluate(e=>e.scrollIntoView({block:"start",behavior:"instant"}));
async function fit(p,scope,selector){
  for(const width of widths){
    await size(p,width);
    const issues=await p.evaluate(sel=>{
      const broken=[];
      const max=document.documentElement.clientWidth;
      if(document.documentElement.scrollWidth>max+1)broken.push("root "+document.documentElement.scrollWidth+"/"+max);
      for(const el of document.querySelectorAll(sel)){
        if(!el.getClientRects().length)continue;
        const r=el.getBoundingClientRect();
        if(r.right>max+1||r.left< -1||el.scrollWidth>el.clientWidth+2)
          broken.push([el.id||el.className||el.tagName,el.scrollWidth,el.clientWidth,Math.round(r.right)].join("/"));
      }
      return broken;
    },selector);
    assert.deepEqual(issues,[],scope+" "+width+": "+issues.join(" "));
  }
  console.log(scope, widths.length, "widths, 320–1440, no overflow");
  await size(p);
}
const cases=["04-source-page","04-spec-page","05-page-clean","06-pixel-both-3","06-pixel-tests-1","cap-01","zero","hole"];
async function reviewArchive(browser){
  const ctx=await browser.newContext({locale:"zh-CN",offline:true,reducedMotion:"reduce"});
  const p=await ctx.newPage();watch(p,true);
  const get=s=>p.locator(s),click=s=>get(s).click(),text=s=>get(s).textContent();
  await size(p);
  await p.goto(offline);
  await click("#reviewLink");
  await align(p,"#review10");
  assert.match(await text("#r10Score"),/105 → 108 \/ 110/);
  assert.equal(await get("#r10Choices button").count(),8);
  await snap(p,"review10");
  for(const id of cases){
    const x=trace[id];
    await click('[data-key="'+id+'"]');
    assert.equal(await get("#r10Flow code").first().textContent(),x.raw);
    assert.equal(await get(".r10Pts span").count(),x.gate?x.gate.checked:0);
    if(x.gate){
      assert.equal(await get(".r10Path code").count(),x.patch?2:1);
      assert.equal(await get(".r10Path code").last().textContent(),x.effective);
    }
    if(x.witness)assert((await text(".r10Witness")).includes("n="+x.witness.n));
    if(x.group==="first"){
      await click("#r10Open");
      await get("#recordModal[open]").waitFor();
      assert((await text("#payload")).includes(x.raw));
      assert((await text("#payload")).includes(id));
      await p.keyboard.press("Escape");
      await get("#recordModal").waitFor({state:"hidden"});
    }else assert(await get("#r10Open").isHidden());
    if(id.includes("pixel")){
      await click("#r10Retry");
      assert((await text("#r10Id")).startsWith("08-feedback-"+id));
      assert.equal(await text("#r10Verdict"),"修复通过");
      assert.equal(await get("#r10Flow code").first().textContent(),"n <= 1536");
      await click("#r10Retry");
      assert((await text("#r10Id")).startsWith(id));
    }
    if(id==="cap-01"){
      await click("#theme");await align(p,"#review10");await snap(p,"counterexample-light");
      await click("#theme");
    }
  }
  await fit(p,"archive-1.0","#review10,.r10Rail button,.r10Stats,.r10Path,.r10Meter,.r10Flow,.r10Scores,.r10Pts,.r10Row,.r10Witness,.r10Reason");
  await size(p,393);await align(p,"#review10");await snap(p,"review10-phone");
  await click('[data-key="06-pixel-tests-1"]');await click("#r10Retry");
  await fit(p,"archive-feedback","#review10,.r10Body,.r10Row,#r10Id,.r10Flow,.r10Scores");
  await ctx.close();
  console.log("offline 8 examples, 5 original answers, 2 paired reviews; no network");
}
async function reviewLocal(browser){
  const ctx=await browser.newContext({locale:"zh-CN",reducedMotion:"reduce",acceptDownloads:true});
  const p=await ctx.newPage();watch(p);
  const get=s=>p.locator(s),click=s=>get(s).click(),text=s=>get(s).textContent();
  await size(p);
  const existing=await p.request.get(origin+"/api/jobs");
  assert.deepEqual(await existing.json(),[],"Use an empty temporary review directory");
  await p.goto(origin+"/");
  await get("#recordPick:enabled").waitFor();
  assert.equal(await get("#recordPick option").count(),120);
  async function add(id,choose=true){
    if(choose)await p.selectOption("#recordPick",id);
    assert.equal(await get("#recordPick").inputValue(),id);
    assert.equal(await text("#recordRaw"),trace[id].raw);
    const resp=p.waitForResponse(r=>r.url().endsWith("/api/condition-records")&&r.request().method()==="POST");
    await click("#recordNew");
    const res=await resp;
    if(id==="06-pixel-both-3"){
      assert.equal(res.status(),422);
      await get("#recordIssue .suggest10").waitFor();
      assert((await text("#recordIssue")).includes("不自动补写"));
      return null;
    }
    assert.equal(res.status(),201);
    const obj=await res.json();
    await get("#recordNew:enabled").waitFor();
    await get("#detail .id").filter({hasText:obj.id}).waitFor();
    assert((await text("#detail .path10")).includes(id));
    if(obj.diff){
      assert.equal(obj.status,"awaiting_approval");
      assert.deepEqual([obj.gate,obj.after,obj.holdout],[null,null,null]);
      assert.equal(await get("#detail .decision").count(),1);
      assert.equal(await get("#detail .pts10").count(),0);
    }else assert.equal(await get("#detail .decision").count(),0);
    return obj;
  }
  async function decide(ok){
    await get("#detail").getByRole("button",{name:ok?"批准并复测":"拒绝",exact:true}).click();
    await click("#authorize");
    await get("#confirmBox").waitFor({state:"hidden"});
    await get("#detail .outcome").waitFor();
  }
  async function check(key,deny=false){
    const id=await text("#detail .id"),expected=trace[key];
    const d=p.waitForEvent("download");
    await click("#detail a[download]");
    const file=await d,bytes=fs.readFileSync(await file.path()),result=JSON.parse(bytes.toString("utf8"));
    assert.equal(result.id,id);
    assert.equal(result.status,deny?"rejected":expected.status);
    assert.deepEqual(result.gate,deny?null:expected.gate);
    assert.equal(result.intake.raw,expected.raw);
    if(expected.group==="first"||expected.group==="retry")assert.equal(result.intake.source.record_id,key);
    const receipt=await p.request.get(origin+"/api/jobs/"+id+"/evidence");
    assert.equal(receipt.headers()["x-content-sha256"],crypto.createHash("sha256").update(bytes).digest("hex"));
    if(result.gate){
      assert.equal(await get(".pts10 span").count(),result.gate.checked);
      if(expected.witness)assert((await text(".witness10")).includes("n="+expected.witness.n));
    }
    actions.push([key,result.status]);
  }
  for(const id of cases.slice(0,3)){
    const initial=await add(id);
    if(initial.diff)await decide(true);
    await check(id);
  }
  await add(cases[3]);
  assert.equal(await text("#total"),"3");
  await click("#recordIssue .suggest10");
  await add("08-feedback-"+cases[3],false);
  await decide(true);
  await check("08-feedback-"+cases[3]);
  await add(cases[4]);await check(cases[4]);
  await click(".witness10 .suggest10");
  await add("08-feedback-"+cases[4],false);
  await decide(true);await check("08-feedback-"+cases[4]);
  await add(cases[0]);await decide(false);await check(cases[0],true);
  for(const [key,preset] of [["cap-01","demoFar"],["zero","demoZero"],["hole","demoHole"]]){
    await click("#newBtn");await click("#"+preset);
    assert.equal(await get("#expression").inputValue(),trace[key].raw);
    await get("#job").fill("qa-"+key);
    await click("#submitBtn");
    await get("#detail .id").filter({hasText:"qa-"+key}).waitFor();
    await decide(true);await check(key);
    if(key==="cap-01"){await align(p,".columns");await snap(p,"review-queue");}
  }
  await p.reload();await get(".witness10").waitFor();
  assert.equal(await text("#total"),"10");
  assert.equal(await text("#success"),"5");
  assert.equal(await text("#failed"),"4");
  await fit(p,"condition-1.0",".intake10,.pick10,.path10,.gate10,.pts10,.witness10,.outcome,.identity");
  await size(p,393);await align(p,".gate10");await snap(p,"queue-phone");
  await size(p);await click("#theme");await align(p,".columns");await snap(p,"queue-light");
  await ctx.close();
  assert.equal(requests.length,19);
  console.log("receipts:",JSON.stringify(actions),"one 422, 10 downloads, 19 local writes including rejected request, no inference");
}
(async()=>{
  const browser=await chromium.launch({headless:true,channel:"chrome",args:["--disable-background-networking","--no-first-run"]});
  try{
    await reviewArchive(browser);
    await reviewLocal(browser);
    assert.deepEqual(errors,[]);
    console.log("Chrome",browser.version(),"release 1.0 verified");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
