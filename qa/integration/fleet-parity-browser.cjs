const {chromium}=require(process.env.PLAYWRIGHT_MODULE);
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/google-chrome-stable',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],sent=[];
 page.on('pageerror',e=>errors.push(e.message));
 const base='http://127.0.0.1:5056';
 await page.route('**/api/hardware/**',async route=>{
  if(route.request().method()!=='POST')return route.continue();
  const data=route.request().postDataJSON();sent.push({path:new URL(route.request().url()).pathname,...data});
  await route.fulfill({json:{request_id:'browser-fixture-only',targets:data.target==='ALL'?['fixture-uid-000','fixture-uid-001','fixture-uid-002']:[data.target]}});
 });
 await page.request.post(base+'/_qa/fleet',{data:{count:3,expire:Array.from({length:97},(_,n)=>'fixture-uid-'+String(n+3).padStart(3,'0'))}});
 await page.goto(base+'/#home');await page.waitForFunction(()=>document.querySelectorAll('.hud-drone-card').length===3);
 await page.waitForFunction(()=>document.querySelectorAll('.map-drone-label').length===3);
 // No legacy telemetry is injected: every marker comes from signed FC status.
 for(const count of [12,50,100]){
  const r=await page.request.post(base+'/_qa/fleet',{data:{count,expire:Array.from({length:100-count},(_,n)=>'fixture-uid-'+String(n+count).padStart(3,'0'))}});if(!r.ok())throw Error('Fixture update failed');
  await page.waitForFunction(n=>document.querySelectorAll('.hud-drone-card').length===n,count);
  await page.waitForFunction(n=>document.querySelectorAll('.map-drone-label').length===n,count);
 }
 await page.getByLabel('Filter drones',{exact:true}).fill('fixture-uid-099');
 if(await page.locator('.hud-drone-card').count()!==1)throw Error('Large fleet search failed');
 await page.locator('.hud-drone-card').click();
 await page.getByRole('button',{name:'Actions',exact:true}).click();
 await page.getByRole('button',{name:'ARM',exact:true}).click();
 if(sent.at(-1).target!=='fixture-uid-099'||sent.at(-1).action!=='arm')throw Error('Selected FC identity was not preserved');
 await page.getByLabel('Filter drones',{exact:true}).fill('');
 const expire=Array.from({length:97},(_,n)=>'fixture-uid-'+String(n+3).padStart(3,'0'));
 await page.request.post(base+'/_qa/fleet',{data:{count:3,no_fc:['fixture-uid-002'],expire}});
 await page.waitForFunction(()=>document.querySelectorAll('.hud-drone-card').length===3);
 await page.waitForFunction(()=>document.querySelectorAll('.map-drone-label').length===2);
 // Selection of the expired ID resets to ALL instead of dispatching to a stale target.
 await page.getByRole('button',{name:'DISA',exact:true}).click();
 if(sent.at(-1).target!=='ALL'||sent.at(-1).action!=='disarm')throw Error('Expired target was not cleared');
 for(const [label,action] of [['HOLD','hold'],['Resume AUTO','resume'],['RTL','rtl']]){
  await page.locator('.flight-deck').getByRole('button',{name:label,exact:true}).click();if(sent.at(-1).action!==action)throw Error(label+' not wired');
 }
 await page.getByRole('button',{name:'LAND',exact:true}).click();await page.getByRole('button',{name:'Area clear · Confirm LAND',exact:true}).click();
 if(sent.at(-1).action!=='land'||!sent.at(-1).landing_area_clear)throw Error('LAND clearance missing');
 await page.getByLabel('Flight mode',{exact:true}).selectOption('GUIDED');await page.getByRole('button',{name:'SET',exact:true}).click();
 if(sent.at(-1).action!=='set-mode'||sent.at(-1).mode!=='GUIDED')throw Error('Mode control not wired');
 await page.getByText('Manual RC override & payload servo',{exact:true}).click();
 for(const [label,action] of [['Open Servo','servo-open'],['Close Servo','servo-close'],['TEST SEND','rc-test'],['RELEASE','rc-release']]){
  await page.locator('.flight-deck').getByRole('button',{name:label,exact:true}).click();if(sent.at(-1).action!==action)throw Error(label+' not wired');
 }
 await page.getByRole('button',{name:'Indoor ON',exact:true}).click();
 await page.getByText('All propellers removed; aircraft on ground; operator beside hardware',{exact:true}).click();
 await page.getByRole('button',{name:'Confirm Indoor ON',exact:true}).click();
 if(!sent.at(-1).enabled||sent.at(-1).path!=='/api/hardware/indoor'||!sent.at(-1).props_removed)throw Error('Indoor control contract mismatch');
 await page.getByRole('button',{name:'Plan',exact:true}).click();
 await page.locator('.classic-planner input[type=file]').setInputFiles({name:'boundary.kml',mimeType:'application/vnd.google-earth.kml+xml',buffer:Buffer.from('<kml><Placemark><Polygon><outerBoundaryIs><LinearRing><coordinates>80.645,16.505 80.647,16.505 80.647,16.507 80.645,16.507 80.645,16.505</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></kml>')});
 await page.waitForFunction(()=>[...document.querySelectorAll('.classic-planner button')].some(b=>b.textContent==='Upload Mission'&&!b.disabled));
 await page.getByRole('button',{name:'Mission',exact:true}).click();
 const modal=page.getByRole('dialog');await modal.waitFor();
 if(await modal.locator('.fleet-select input:not([disabled])').count()!==2)throw Error('Signed FCs missing from secondary planner');
 if(await modal.getByLabel('Mission end action').inputValue()!=='RTL')throw Error('Planner does not default to RTL');
 await page.keyboard.press('Escape');
 const nav=page.getByRole('navigation',{name:'Workspace navigation'});await nav.getByRole('button',{name:'Connections',exact:true}).click();if(await page.locator('.link-unit').count()!==3)throw Error('Signed-only companions missing from Connections');await nav.getByRole('button',{name:'Cameras',exact:true}).click();
 const inventory=await(await page.request.get(base+'/api/cameras')).json();
 if(!inventory.feeds.some(f=>f.drone_id==='fixture-uid-000'&&f.sensor==='rgb')||!inventory.feeds.some(f=>f.drone_id==='fixture-uid-000'&&f.sensor==='thermal'))throw Error('Discovered camera slots missing');
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify({passed:true,physical_commands:0,command_requests_mocked:sent.length,maximum_browser_fleet:100,checks:['Signed status discovers map and fleet without legacy telemetry','3 → 12 → 50 → 100 drones','Search and stable command identity','Expired IDs disappear and selection resets','No-FC companion excluded from upload scope','ARM/DISARM/HOLD/RESUME/RTL/LAND/mode/servo/RC payloads','Props-off indoor request contract','KML import','Dynamic RGB and thermal camera inventory'],page_errors:errors}));
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
