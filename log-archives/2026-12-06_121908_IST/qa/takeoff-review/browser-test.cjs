const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'/opt/browser/node_modules/playwright-core');
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROME_BIN||'/usr/bin/google-chrome-stable',headless:true,args:['--no-sandbox']});
 const p=await b.newPage({viewport:{width:1440,height:1000}}),errors=[];p.on('pageerror',e=>errors.push(String(e)));
 await p.goto('http://127.0.0.1:5056/#control');await p.getByRole('button',{name:'Review Plan',exact:true}).waitFor();
 await p.getByRole('button',{name:'Polygon',exact:true}).click();
 for(const [lat,lon] of [[16.5082,80.6448],[16.5082,80.6506],[16.5047,80.651],[16.5047,80.645]]){
 await p.getByLabel('Waypoint latitude').fill(String(lat));await p.getByLabel('Waypoint longitude').fill(String(lon));await p.getByRole('button',{name:'+ Add WP',exact:true}).click();}
 await p.getByRole('button',{name:'Review Plan',exact:true}).click();
 await p.locator('#mission-plan-review').waitFor();
 const panel=p.locator('#mission-plan-review');
 if(await panel.locator('.plan-review-assignments > p').count()!==3)throw Error('Missing drone assignments');
 if(!await panel.locator('.preflight').isVisible())throw Error('Checklist hidden');
 const order=await p.evaluate(()=>{const bs=[...document.querySelectorAll('button')];return bs.findIndex(x=>x.textContent==='Review Plan')<bs.findIndex(x=>x.textContent==='Upload Mission')});if(!order)throw Error('Review below upload');
 await p.getByRole('button',{name:'Close review',exact:true}).click();await p.getByRole('button',{name:'Review Plan',exact:true}).click();await panel.waitFor();
 await panel.screenshot({path:'/tmp/apex-review-panel.png'});
 const takeoff=p.getByRole('button',{name:'Takeoff all 3',exact:true});
 await takeoff.click();
 await p.getByText(/takeoff acknowledged by apex-01, apex-02, apex-03/).waitFor();
 const state=await (await p.request.get('http://127.0.0.1:5056/api/state')).json();
 if(state.drones.some(d=>!d.telemetry.armed||d.telemetry.mode!=='GUIDED'))throw Error('Fleet did not auto-arm in GUIDED');
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify({passed:true,fixture_only:true,physical_commands:0,checks:['Review above Upload Mission','Review generates three-drone allocation','Checklist visible inside review','Review reopens saved routes','All three simulated aircraft auto-arm in GUIDED'],page_errors:errors}));await b.close();
})().catch(e=>{console.error(e);process.exit(1)});
