"use strict";
// Run against a fresh loopback server with live calls disabled, using a temporary --root.
const {chromium}=require("playwright"), {pathToFileURL}=require("node:url");
const path=require("node:path"),fs=require("node:fs"),assert=require("node:assert/strict");
const [origin,mode,out]=process.argv.slice(2);
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
assert.equal(mode,"check");assert(out);
fs.mkdirSync(out,{recursive:true});
const root=path.resolve(__dirname,".."),pageFile=pathToFileURL(path.join(root,"DeepSeek-演示.html")).href;
const screens=[1440,1120,930,801,768,590,510,390,360,320];
const failures=[],calls=[];
function watch(p,offline){
  p.setDefaultTimeout(15000);
  p.on("pageerror",e=>failures.push(e.message));
  p.on("console",m=>{
    if(m.type()==="error"&&!m.text().includes("404")) failures.push(m.text().slice(0,140));
  });
  p.on("request",r=>{
    const u=r.url();
    if(!(offline?u===pageFile:u.startsWith(origin+"/")))failures.push("Unexpected resource: "+u.slice(0,80));
    if(r.method()==="POST")calls.push(r.url().slice(origin.length));
  });
}
async function snap(p,name,fullPage=false){
  await p.evaluate(()=>document.fonts.ready);
  await p.mouse.move(0,0);await p.screenshot({path:path.join(out,name+".jpg"),type:"jpeg",quality:92,fullPage,animations:"disabled"});
}
async function fit(p,scope,widths=screens){
  for(const width of widths){
    await p.setViewportSize({width,height:width<500?844:970});
    const errors=await p.evaluate(()=>{
      const problems=[];
      if(document.documentElement.scrollWidth>innerWidth)problems.push("document "+document.documentElement.scrollWidth);
      const h=document.querySelector(".barhead").getBoundingClientRect();
      if(h.height>135)problems.push("header "+h.height);
      for(const n of document.querySelectorAll(".navgroup a,.navgroup>button,.primary,.danger,.seg button,.chapter-title,.stat,.hero,.spotlight,.specimen,.action,.sample-btn,.record-name,.editor,.summary,.filters,.case-head,.case-table,.titlebox,#results,#payload,.setup,.frame,.metric")){
        if(!n.getClientRects().length)continue;
        const rect=n.getBoundingClientRect();
        if(rect.right>innerWidth+1||rect.left< -1||n.scrollWidth>n.clientWidth+2)
          problems.push(String(n.className||n.id)+" "+Math.round(rect.width)+"/"+n.scrollWidth);
      }
      return problems;
    });
    assert.deepEqual(errors,[],scope+" at "+width+": "+errors.join(", "));
  }
  console.log(scope,widths.length,"viewports",widths.join("/"));
}
const size=async(p,width=1440)=>p.setViewportSize({width,height:width<500?844:960});
async function archive(browser){
  const ctx=await browser.newContext({offline:true,acceptDownloads:true,reducedMotion:"reduce",locale:"zh-CN"});
  const p=await ctx.newPage(),loc=s=>p.locator(s),click=s=>loc(s).click();
  watch(p,true);await size(p);await p.goto(pageFile);
  await loc(".trace tbody tr").first().waitFor();
  const rows=()=>loc(".trace tbody tr:visible").count();
  assert.equal(await rows(),226);
  const corpus=await p.evaluate(()=>JSON.parse(document.getElementById("bundle").textContent));
  assert.equal(new Set(corpus.records.map(r=>r.id)).size,226);
  assert(corpus.records.every(r=>r.model==="deepseek-flash"));
  assert.equal(corpus.records.reduce((n,x)=>n+x.input+x.output,0),29612);
  assert.equal(await loc("#caseTable tbody .miss").count(),2);
  await snap(p,"archive");
  await fit(p,"offline");
  await size(p,390);await snap(p,"offline-phone");
  await size(p,1440);await click("#theme");
  assert.equal(await loc("html").getAttribute("data-theme"),"light");
  await p.reload();assert.equal(await loc("html").getAttribute("data-theme"),"light");
  await snap(p,"light");await click("#theme");
  await click("#start");assert.equal(await loc("#phase").getAttribute("data-pos"),"0");
  assert.equal(await loc("#diffArea .issue").count(),1);
  await click("#advance");assert.match(await loc("#diffArea .plus").textContent(),/col\.upper\(\)/);
  assert.equal(await loc("#caseTable tbody .miss").count(),2);
  await click("#advance");assert.equal(await loc("#caseTable tbody .miss").count(),0);
  assert.match(await loc("#caseNote").textContent(),/36,556 \/ 36,556/);
  await snap(p,"playback");
  await loc("#phase button").last().focus();await p.keyboard.press("ArrowLeft");
  assert.equal(await loc("#phase").getAttribute("data-pos"),"1");
  await click("#snapshot");
  assert(await loc("#viewer img").evaluate(img=>img.complete&&img.naturalWidth===1360));
  await p.keyboard.press("Escape");
  await click("#findPage");assert.equal(await rows(),3);
  await click("#clear");assert.equal(await rows(),226);
  for(let i=0;i<8;i++){
    await loc("#pair").selectOption(String(i));
    const pair=corpus.pairs[i];
    const actual=await loc("#triptych code").allTextContents();
    assert.deepEqual(actual,[pair.id,pair.blind,pair.feedback].map(id=>corpus.records.find(r=>r.id===id).text||"（空回答）"));
  }
  await click("#nextPair");assert.equal(await loc("#pair").inputValue(),"0");
  await click("#lastPair");assert.equal(await loc("#pair").inputValue(),"7");
  await loc(".band.feedback button").nth(4).click();
  assert.equal(await loc("#pair").inputValue(),"4");
  await loc("#retry").evaluate(n=>n.scrollIntoView({block:"start"}));
  await snap(p,"comparison");
  await loc(".sample-btn").last().click();
  assert.match(await loc("#payload .record-name").textContent(),/08-feedback-06-pixel-tests-1/);
  await p.keyboard.press("Escape");
  await click("#jumpSearch");
  await loc("#q").fill("07-sheet");assert.equal(await rows(),7);
  await loc("#scope").selectOption("07-");assert.equal(await rows(),3);
  await loc("#verdict").selectOption("invalid");assert.equal(await rows(),2);
  const [d]=await Promise.all([p.waitForEvent("download"),click("#export")]);
  const filtered=JSON.parse(fs.readFileSync(await d.path(),"utf8"));
  assert.deepEqual(filtered.map(x=>x.id),["07-sheet-2","07-sheet-3"]);
  await loc("#q").fill("NO-MATCH-TEST");assert.equal(await rows(),0);assert(await loc("#export").isDisabled());
  await click("#showAll");assert.equal(await rows(),226);
  await loc("#scope").selectOption("08-feedback-");assert.equal(await rows(),8);
  await click("#clear");await click("#sort");
  assert.equal(await loc("#timeHeader").getAttribute("aria-sort"),"ascending");
  const [all]=await Promise.all([p.waitForEvent("download"),click("#export")]);
  const exported=JSON.parse(fs.readFileSync(await all.path(),"utf8"));
  assert.deepEqual(exported,corpus.records.slice().sort((a,b)=>a.ms-b.ms));
  await click("#sort");assert.equal(await loc("#timeHeader").getAttribute("aria-sort"),"descending");
  await loc(".open-record").first().click();
  await fit(p,"record-modal",[1120,768,390,320]);
  await p.keyboard.press("Escape");await loc("#recordModal").waitFor({state:"hidden"});await size(p);
  await p.keyboard.press("/");assert.equal(await p.evaluate(()=>document.activeElement.id),"q");
  await loc("#q").fill("07-sheet");await snap(p,"records");
  await ctx.close();assert.deepEqual(failures,[]);
  console.log("archive: 3 stages, 8 triplets, screenshot, filter, sort, JSON, key navigation, 226 unique calls, offline OK");
}
async function studio(browser){
  const ctx=await browser.newContext({reducedMotion:"reduce",locale:"zh-CN"});
  const p=await ctx.newPage(),loc=s=>p.locator(s),click=s=>loc(s).click();
  watch(p,false);
  const ready=()=>p.waitForFunction(()=>document.querySelector("#task").options.length===6&&!document.querySelector("#new").disabled);
  const state=async txt=>p.waitForFunction(t=>document.querySelector("#banner").hidden&&document.querySelector("#badge").textContent===t&&!document.querySelector("#new").disabled,txt);
  await size(p);await p.goto(origin+"/studio");await ready();
  const inventory=await (await ctx.request.get(origin+"/api/studio")).json();
  assert.equal(inventory.online,false,"Use a test server without live calls.");
  assert.equal(inventory.runs.length,0,"Use a fresh test directory.");
  await snap(p,"studio");await fit(p,"studio");
  await size(p,390);await snap(p,"studio-phone");
  await size(p);
  for(const task of inventory.tasks){
    await loc("#task").selectOption(task.key);
    assert.equal(await loc("#previewHeading").textContent(),task.label);
    assert.equal(await loc("#previewCode .issue").count(),1);
  }
  await loc("#task").selectOption("index");
  await click('[data-value="online"]');
  assert(await loc("#new").isDisabled());assert(!(await loc("#repeatBox").isVisible()));
  assert.match(await loc("#sourceHelp").textContent(),/未开启/);
  await snap(p,"offline-guard");
  await click('[data-value="recorded"]');
  await click('[data-value="blind"]');assert.equal(await loc("#policy").inputValue(),"blind");
  await click('[data-value="feedback"]');await click('[data-value="2"]');assert.equal(await loc("#seed").inputValue(),"2");
  await click('[data-value="1"]');assert.equal(calls.length,0);
  await click("#theme");await snap(p,"studio-light");
  await p.goto(origin+"/");await loc("#newBtn:not([disabled])").waitFor({state:"attached"});
  assert.equal(await loc("html").getAttribute("data-theme"),"light");
  await click("#theme");await snap(p,"conditions");
  await fit(p,"conditions");await size(p);
  await click('a[href="/studio#records"]');await loc("#results").waitFor({state:"visible"});
  await loc("#searchRecords").fill("07-index");assert.equal(await loc(".recordTable tbody tr").count(),3);
  await fit(p,"study-modal",[1440,768,390,320]);await p.keyboard.press("Escape");await loc("#results").waitFor({state:"hidden"});await size(p);
  await ready();
  await click("#new");await state("等待提案");
  await click("#next");await state("等待审批");
  assert.equal(await loc("#rounds .metrics").count(),0);assert.equal(await loc("#rounds .plus").count(),1);
  await fit(p,"review",[1440,930,801,768,580,390,320]);await size(p,390);await snap(p,"review-phone");
  await size(p);await click("#approve");await state("通过验收");
  assert.match(await loc("#rounds .metrics").textContent(),/36,556 \/ 36,556/);
  await click("#resetView");assert(await loc("#intro").isVisible());
  await click("#history button");await state("通过验收");
  assert.equal(calls.length,3);
  await ctx.close();assert.deepEqual(failures,[]);
  console.log("studio: 6 cases, guarded online mode, theme, record search, restored session, 3 local POSTs, no live model call");
}
(async()=>{
  const browser=await chromium.launch({channel:"chrome",headless:true,args:["--disable-background-networking","--no-first-run"]});
  try{
    await archive(browser);
    await studio(browser);
    console.log("Chrome",browser.version(),"OK");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});

