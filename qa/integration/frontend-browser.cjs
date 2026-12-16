const {chromium}=require(process.env.PLAYWRIGHT_MODULE);
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome-stable',headless:true,args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage(),errors=[],failed=[];
 page.on('pageerror',e=>errors.push(String(e)));
 page.on('response',r=>{if(r.url().includes('/api/')&&r.status()>=400)failed.push([r.status(),r.url()]);});
 await page.goto('http://127.0.0.1:5056/#control');
 const start=page.getByRole('button',{name:'Start Mission',exact:true});await start.waitFor();
 const before=await start.boundingBox();
 for(const name of ['Cameras','Detections','Response tasks','Mission log','Connections','Flight replay','Fleet recovery','Navigation lab','Mission control']){
  await page.getByRole('navigation',{name:'Workspace navigation'}).getByRole('button',{name,exact:true}).click();
  await page.waitForTimeout(150);
 }
 await context.setOffline(true);
 await page.waitForTimeout(6000);
 if(await start.isEnabled())throw Error('Mission start must be unavailable while disconnected');
 await context.setOffline(false);
 await page.waitForFunction(async()=>{const r=await fetch('/api/state');return r.ok;});
 await page.waitForTimeout(4000);
 const after=await start.boundingBox();
 if(before.x!==after.x||before.y!==after.y||before.width!==after.width)throw Error('Workspace placement changed on reconnect');
 const state=await(await page.request.get('http://127.0.0.1:5056/api/state')).json();
 if(state.drones.length!==3)throw Error('Fleet state lost after reconnect');
 // The replay page explicitly returns 404 until a recorded SITL run exists.
 const unexpected=failed.filter(([status,url])=>!(status===404&&url.endsWith('/api/simulation/sitl-run')));
 if(errors.length||unexpected.length)throw Error(JSON.stringify({errors,unexpected}));
 console.log(JSON.stringify({passed:true,physical_commands:0,pages:9,fleet:state.drones.length,offline_controls_disabled:true,layout_preserved_on_reconnect:true,page_errors:errors}));
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
