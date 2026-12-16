const{chromium}=require(process.env.PLAYWRIGHT_MODULE||'/opt/browser/node_modules/playwright-core');
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROME_BIN||'/usr/bin/google-chrome-stable',headless:true,args:['--no-sandbox']});
 const p=await b.newPage({viewport:{width:1440,height:1000}}),errors=[];p.on('pageerror',e=>errors.push(String(e)));
 await p.goto('http://127.0.0.1:5056/#control');await p.getByRole('button',{name:'Polygon',exact:true}).click();
 for(const [lat,lon] of [[16.5082,80.6448],[16.5082,80.6506],[16.5047,80.651],[16.5047,80.645]]){
 await p.getByLabel('Waypoint latitude').fill(String(lat));await p.getByLabel('Waypoint longitude').fill(String(lon));await p.getByRole('button',{name:'+ Add WP',exact:true}).click();}
 if(await p.getByRole('button',{name:'Review Plan',exact:true}).count())throw Error('Review button remains');
 if(await p.locator('.classic-planner .preflight').count())throw Error('Upload checklist remains');
 await p.getByLabel('Mission speed',{exact:true}).fill('2.4');
 const upload=p.getByRole('button',{name:'Upload Mission',exact:true});await upload.click();
 await p.getByText('Simulation mission saved.',{exact:true}).waitFor();
 const s=await(await p.request.get('http://127.0.0.1:5056/api/state')).json();
 const drafts=s.missions.filter(m=>m.status==='draft');if(drafts.length!==1)throw Error('Upload did not save exactly one draft');
 const plan=await(await p.request.get('http://127.0.0.1:5056/api/missions/'+drafts[0].id)).json();
 if(plan.assignments.length!==3)throw Error('Allocation missing');
 if(plan.speed_mps!==2.4)throw Error('Speed input was not preserved in m/s');
 if(s.drones.some(d=>d.telemetry.armed))throw Error('Upload armed an aircraft');
 if(!await p.getByRole('button',{name:'Start Mission',exact:true}).isEnabled())throw Error('Start remains checklist-gated');
 const start=p.getByRole('button',{name:'Start Mission',exact:true});
 if(!await start.evaluate(el=>!el.closest('.original-scroll')))throw Error('Start Mission remains inside scroll area');
 if((await start.boundingBox()).y>200)throw Error('Start Mission is not at top of sidebar');
 if(!await p.locator('.route-direction').count())throw Error('Direction arrows missing');
 if(!await p.locator('.route-endpoint').count())throw Error('Search endpoints missing');
 await p.getByRole('button',{name:'Map layers',exact:true}).click();
 if(await p.getByLabel('Launch / return connectors',{exact:true}).isChecked())throw Error('Transit clutter enabled by default');
 if(await p.getByLabel('Recorded flight tracks',{exact:true}).isChecked())throw Error('Track clutter enabled by default');
 await p.getByLabel('Launch / return connectors',{exact:true}).check();
 await p.getByLabel('Launch / return connectors',{exact:true}).uncheck();
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify({passed:true,fixture_only:true,physical_commands:0,checks:['No Review Plan button or upload checklist','Single Upload creates and allocates three-drone plan','Upload leaves all aircraft disarmed','Start Mission is enabled after upload and stays above sidebar scrolling','Search arrows and S/E endpoints visible','Transit and historical tracks hidden by default, layer toggle works'],page_errors:errors}));
 await b.close();
})().catch(e=>{console.error(e);process.exit(1)});
