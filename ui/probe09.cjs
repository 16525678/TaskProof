const {chromium}=require("playwright");
const fs=require("node:fs"),path=require("node:path"),{pathToFileURL}=require("node:url"),assert=require("node:assert/strict");
(async()=>{
  const browser=await chromium.launch({channel:"chrome",headless:true,args:["--disable-background-networking","--no-first-run"]});
  try{
    const p=await browser.newPage({offline:true,locale:"zh-CN",reducedMotion:"reduce",viewport:{width:1360,height:900}});
    const outside=[],errors=[];
    const file=pathToFileURL(path.resolve("DeepSeek-演示.html")).href;
    p.on("request",r=>{if(r.url()!==file)outside.push(r.url().slice(0,40))});
    p.on("pageerror",e=>errors.push(e.message));
    await p.goto(file);
    const q=process.argv[2],scope=process.argv[3];
    const count=()=>p.locator(".trace tbody tr:visible").count();
    const total=await count();assert.equal(total,226);
    await p.locator("#q").fill(q);
    const matches=await count();assert.equal(matches,7);
    await p.locator("#scope").selectOption(scope);
    const selected=await count();assert.equal(selected,3);
    const stages=await p.locator("#phase button").count();
    const dark=await p.locator("#theme").count();
    const seg=(fs.readFileSync("web08/index.html","utf8").match(/data-field="/g)||[]).length;
    console.log("offline query="+q+" scope="+scope+" records="+total+" matched="+matches+" filtered="+selected);
    console.log("title="+await p.title()+" | replay-steps="+stages+" | theme-toggle="+dark+" | source-seed-policy-groups="+seg);
    if(stages){
      assert.equal(stages,3);assert.equal(dark,1);assert.equal(seg,3);
      await p.locator("#phase button").first().click();
      const before=await p.locator("#caseTable .miss").count();
      await p.locator("#advance").click();
      const proposal=await p.locator("#caseTable .miss").count();
      await p.locator("#advance").click();
      const after=await p.locator("#caseTable .miss").count();
      assert.deepEqual([before,proposal,after],[2,2,0]);
      console.log("public failures before/proposal/verified="+before+"/"+proposal+"/"+after);
    }
        const glass=await p.locator('button#glassToggle').count(), experiment=await p.locator('#bounds').count();
    let effects='none';
    if(glass){
      const read=()=>p.evaluate(()=>[document.documentElement.dataset.glass,getComputedStyle(document.querySelector('.navline')).backdropFilter]);
      const on=await read();await p.locator('button#glassToggle').click();const off=await read();await p.locator('button#glassToggle').click();const back=await read();
      assert.notEqual(on[1],'none');assert.equal(off[1],'none');assert.deepEqual(on,back);
      effects=on[0]+'>'+off[0]+'>'+back[0];
    }
    console.log('glass-toggle='+glass+' effects='+effects+' bounds-experiment='+experiment);
    const receipts=await p.locator("#r10Choices button").count();
    let result="none";
    if(receipts){
      assert.equal(receipts,8);
      const readStatus=()=>p.locator("#r10Verdict").textContent();
      const fixed=await readStatus();
      await p.locator('[data-key="05-page-clean"]').click();
      const clean=await readStatus();
      await p.locator('[data-key="cap-01"]').click();
      assert((await p.locator(".r10Witness").textContent()).includes("n=50002"));
      result=[fixed,clean,await readStatus()].join("/");
    }
    console.log("release-choices="+receipts+" outcomes="+result);
    assert.deepEqual(errors,[]);assert.deepEqual(outside,[]);
    console.log("remote=0 errors=0");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});


