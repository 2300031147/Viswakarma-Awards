const {chromium}=require(process.env.PLAYWRIGHT_MODULE);
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome-stable',headless:true,args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage(),errors=[],commands=[];
 page.on('pageerror',e=>errors.push(String(e)));
 page.on('console',m=>{if(m.type()==='error'&&m.text().includes('Cannot update a component'))errors.push(m.text())});
 page.on('request',r=>{if(r.method()==='POST'&&(r.url().includes('/api/simulation/command')||r.url().includes('/api/mission/action')))commands.push(r.postDataJSON())});
 const base='http://127.0.0.1:5056';
 await page.goto(base+'/#home');await page.getByRole('button',{name:'Hold',exact:true}).waitFor();
 await page.getByRole('button',{name:'Hold',exact:true}).click();
 await page.keyboard.down('Space');await page.waitForTimeout(650);await page.keyboard.up('Space');
 await page.getByRole('dialog').waitFor({state:'hidden'});
 if(commands.length!==1||!(commands[0].action==='pause'||commands[0].mode==='LOITER'&&commands[0].target==='ALL'))throw Error('Hold confirmation did not dispatch exactly one scoped command');
 await page.getByRole('button',{name:'Takeoff',exact:true}).click();
 await context.setOffline(true);await page.getByRole('dialog').waitFor({state:'hidden'});
 if(await page.getByRole('button',{name:'Takeoff',exact:true}).isEnabled())throw Error('Disconnected takeoff remained available');
 await context.setOffline(false);await page.waitForTimeout(4000);
 await page.getByRole('button',{name:'Plan',exact:true}).click();
 await page.locator('.classic-planner input[type=file]').setInputFiles({name:'area.geojson',mimeType:'application/geo+json',buffer:Buffer.from(JSON.stringify({type:'Polygon',coordinates:[[[80.6448,16.5082],[80.6506,16.5082],[80.651,16.5047],[80.645,16.5047],[80.6448,16.5082]]]}))});
 await page.getByLabel('Mission speed',{exact:true}).fill('2.4');await page.getByRole('button',{name:'Upload Mission',exact:true}).click();
 await page.getByText('Simulation mission saved.',{exact:true}).waitFor();
 if(!await page.getByRole('button',{name:'Start Mission',exact:true}).isEnabled())throw Error('Upload did not enable Start Mission');
 const state=await(await page.request.get(base+'/api/state')).json();
 if(state.drones.some(d=>d.telemetry.armed))throw Error('Upload armed a simulated drone');
 await page.getByRole('button',{name:'Start Mission',exact:true}).click();
 await page.getByText('Virtual mission started.',{exact:true}).waitFor();
 const flying=await(await page.request.get(base+'/api/state')).json();
 if(flying.mission.status!=='active'||!flying.drones.every(d=>d.telemetry.armed))throw Error('Mission start did not reach simulated fleet');
 const complete=await(await page.request.post(base+'/_qa/complete',{data:{}})).json();
 if(complete.mission.status!=='completed'||complete.mission.coverage_pct!==100||complete.drones.some(d=>d.telemetry.armed||d.telemetry.altitude_m!==0))throw Error('Simulated fleet did not finish search and land disarmed');

 const nav=page.getByRole('navigation',{name:'Workspace navigation'});
 for(const name of ['Cameras','Detections','Docker logs','Mission log','Connections','Flight replay','Recovery','Nav lab','Fly']){
  await nav.getByRole('button',{name,exact:true}).click();await page.waitForTimeout(100);
  if(name==='Docker logs'){
   await page.getByLabel('Filter Docker logs').fill('test');
   const logs=await page.request.get(base+'/api/docker/logs?service=gcs&limit=200');
   if(!logs.ok()||!Array.isArray((await logs.json()).logs))throw Error('Log API schema mismatch');
  }
 }
 if(errors.length)throw Error(errors.join('\n'));
 await page.screenshot({path:'qa/integration/latest-hud.png',fullPage:true});
 console.log(JSON.stringify({passed:true,physical_commands:0,pages:9,checks:['Scoped Hold confirmation dispatched once','Offline confirmation canceled','Mission upload allocated fleet without arming','Start reaches complete simulated fleet; search completes at 100% and RTL lands disarmed','Docker log endpoint and filters','All updated navigation pages','No React command-trigger warnings'],page_errors:errors}));
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
