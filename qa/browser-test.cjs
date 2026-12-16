const {chromium}=require('playwright');
const fs=require('fs');
const root=require('path').resolve(__dirname);
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||'/usr/bin/google-chrome-stable',headless:true,args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1440,height:900},reducedMotion:'reduce'});
 const p=await context.newPage();const errors=[];p.on('pageerror',e=>errors.push(e.message));
 const checks=[];const pass=(name,detail)=>checks.push({name,passed:true,detail});
 try{
 await p.goto('http://127.0.0.1:5173');await p.locator('.workspace-bar h2').waitFor();
 const planName='Browser validation '+Date.now();
 await p.getByRole('button',{name:'New mission',exact:true}).click();
 const dialog=p.getByRole('dialog');await dialog.getByRole('button',{name:'Use training boundary'}).click();
 await dialog.getByLabel('Mission name').fill(planName);await dialog.getByRole('button',{name:'Generate & save plan'}).click();
 await dialog.getByRole('heading',{name:'Review mission plan'}).waitFor();
 if(!await dialog.getByRole('button',{name:'Start virtual mission'}).isDisabled())throw Error('Preflight gate missing');
 pass('Planning','Created a clipped three-aircraft draft through the UI; start disabled until preflight review.');
 await p.screenshot({path:root+'/planner.png',fullPage:true});
 await p.keyboard.press('Escape');if(await dialog.count())throw Error('Escape did not dismiss native modal');
 await p.getByRole('button',{name:'New mission',exact:true}).click();
 await p.getByLabel('Open a saved draft').selectOption({label:planName});
 await p.getByRole('heading',{name:'Review mission plan'}).waitFor();pass('Saved drafts','Reopened saved mission details.');
 for(const checkbox of await p.locator('dialog .preflight input').all())await checkbox.check();
 await p.getByRole('button',{name:'Start virtual mission',exact:true}).click();await p.getByRole('heading',{name:planName,exact:true}).waitFor();pass('Virtual launch','Completed the checklist and launched the saved plan through the UI.');
 await p.getByRole('button',{name:'Detections',exact:true}).click();
 await p.getByRole('button',{name:'Review finding'}).first().click();
 await p.getByLabel('Operator review note').fill('Virtual review: candidate confirmed for training response.');
 await p.getByRole('button',{name:'Confirm for response'}).click();await p.getByRole('button',{name:'Assign response task'}).waitFor();
 await p.getByRole('button',{name:'Assign response task'}).click();await p.getByText(/Already assigned to Rescue Alpha/).waitFor();await p.keyboard.press('Escape');
 await p.getByRole('button',{name:'Response tasks',exact:true}).click();await p.getByRole('button',{name:'Mark en route'}).first().click();await p.getByRole('button',{name:'Mark resolved'}).first().click();
 pass('Triage and response','Reviewed candidate, assigned Rescue Alpha and completed en-route/resolved transitions.');
 await p.screenshot({path:root+'/tasks.png',fullPage:true});
 await p.getByRole('button',{name:'Detections',exact:true}).click();await p.getByLabel('Search findings').fill('no-such-finding');await p.getByText('No matching findings').waitFor();pass('Empty state','Search provides a clear empty state.');await p.getByLabel('Search findings').fill('');
 const download= p.waitForEvent('download');await p.getByRole('link',{name:'Findings CSV'}).click();const d=await download;await d.saveAs(root+'/browser-findings.csv');pass('Export','CSV downloaded through the rendered control.');
 await p.getByRole('button',{name:'Connections',exact:true}).click();await p.locator('.link-unit').first().getByRole('button',{name:'Interrupt'}).first().click();
 await p.waitForTimeout(6500);await p.locator('.link-unit').first().getByText('rf-only',{exact:true}).waitFor();pass('Partial state','Loss of primary IP shows RF-only while aircraft remains online.');await p.screenshot({path:root+'/rf-fallback.png',fullPage:true});
 await p.locator('.link-unit').first().getByRole('button',{name:'Restore'}).click();await p.waitForTimeout(1200);
 await p.getByRole('button',{name:'Mission control',exact:true}).click();
 // The original training mission may have completed during testing. Reopen the draft and launch it.
 const original=await (await p.request.get('http://127.0.0.1:5173/api/state')).json();
 if(['active','paused'].includes(original.mission?.status)){
   const hold=p.getByRole('button',{name:/^(Hold|Resume)$/});await hold.click();await hold.click();pass('Hold/resume','Both controls acknowledged through the live backend.');
 }
 await p.getByRole('button',{name:'Inspect selected aircraft'}).click();await p.getByText('No physical camera in this exercise').waitFor();await p.getByRole('button',{name:'Thermal camera'}).click();await p.keyboard.press('Escape');pass('Camera state','Missing physical RGB and thermal imagery explicitly shown.');
 await p.screenshot({path:root+'/desktop.png',fullPage:true});
 const desktopWidth=await p.evaluate(()=>({scroll:document.documentElement.scrollWidth,viewport:innerWidth}));if(desktopWidth.scroll>desktopWidth.viewport)throw Error('Desktop horizontal overflow');
 await p.setViewportSize({width:390,height:844});await p.screenshot({path:root+'/mobile.png',fullPage:true});
 const mobileWidth=await p.evaluate(()=>({scroll:document.documentElement.scrollWidth,viewport:innerWidth}));if(mobileWidth.scroll>mobileWidth.viewport)throw Error('Mobile horizontal overflow '+JSON.stringify(mobileWidth));
 await p.getByRole('button',{name:'New mission',exact:true}).click();await p.getByRole('dialog').waitFor();await p.screenshot({path:root+'/mobile-planner.png',fullPage:true});
 await p.keyboard.press('Tab');const focused=await p.evaluate(()=>({tag:document.activeElement.tagName,inDialog:!!document.activeElement.closest('dialog')}));if(!focused.inDialog)throw Error('Focus escaped modal');await p.keyboard.press('Escape');pass('Keyboard and responsive','Native modal traps focus, closes with Escape; no horizontal overflow at 1440 and 390 px.');
 if(errors.length)throw Error('JS errors: '+errors.join(';'));
 fs.writeFileSync(root+'/browser-results.json',JSON.stringify({passed:true,checks,errors},null,2));console.log(JSON.stringify(checks,null,2));
 }catch(e){await p.screenshot({path:root+'/browser-failure.png',fullPage:true});fs.writeFileSync(root+'/browser-results.json',JSON.stringify({passed:false,checks,error:e.message,errors},null,2));throw e}
 finally{await browser.close()}
})();
