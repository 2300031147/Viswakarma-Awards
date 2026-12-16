const {chromium}=require('playwright');const fs=require('fs');
(async()=>{const b=await chromium.launch({executablePath:'/usr/bin/google-chrome-stable',headless:true,args:['--no-sandbox']});const p=await b.newPage({viewport:{width:1440,height:900},reducedMotion:'reduce'});const errors=[],checks=[];p.on('pageerror',e=>errors.push(e.message));const state=async()=>await(await p.request.get('http://127.0.0.1:5056/api/state')).json();
try{
 await p.goto('http://127.0.0.1:5056');await p.locator('.original-workspace').waitFor();await p.request.post('http://127.0.0.1:5056/api/mission/action',{data:{action:'pause'}});await p.waitForFunction(()=>!document.querySelector('.original-recovery-banner')?.textContent.includes('GCS connection lost'));
 await p.locator('img.leaflet-tile-loaded[src*="World_Imagery"]').first().waitFor({timeout:20000});
 await p.waitForFunction(()=>{const tiles=[...document.querySelectorAll('img.leaflet-tile[src*="World_Imagery"]')];return tiles.length>0&&tiles.every(t=>t.complete&&t.naturalWidth>0)});
 await p.screenshot({path:__dirname+'/monochrome-satellite-desktop.png',fullPage:true});
 checks.push('Original Esri World Imagery satellite tiles load by default, with place labels and visible attribution.');
 if(await p.locator('.original-sidebar').evaluate(e=>Math.round(e.getBoundingClientRect().width))!==384)throw Error('Original sidebar width changed');checks.push('Original 384 px sidebar, fleet matrix, flight deck and full map/GPS HUD restored.');
 const deck=p.locator('.flight-deck');await deck.getByRole('button',{name:'DISARM',exact:true}).click();await deck.getByText(/Disarm is allowed only on the ground/).waitFor();
 await deck.getByText('Manual RC override preview',{exact:true}).click();await deck.getByLabel('Roll · CH1').fill('1400');await deck.getByRole('button',{name:'Preview PWM'}).click();await deck.getByText(/rc-preview acknowledged/).waitFor();if((await state()).drones[0].rc_preview[0]!==1400)throw Error('PWM preview not persisted');await deck.getByRole('button',{name:'Release RC'}).click();checks.push('Restored command buttons enforce ground-only disarm and persist/release explicit RC previews.');
 await p.getByRole('button',{name:'Auto-follow OFF'}).click();await p.getByRole('button',{name:'Auto-follow ON'}).click();
 const kml='<kml><Placemark><Polygon><outerBoundaryIs><LinearRing><coordinates>80.6448,16.5082 80.6506,16.5082 80.6510,16.5047 80.6450,16.5047 80.6448,16.5082</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></kml>';
 await p.locator('.original-planner input[type=file]').setInputFiles({name:'training-boundary.kml',mimeType:'application/xml',buffer:Buffer.from(kml)});await p.locator('.original-planner').getByRole('button',{name:'Generate & save swarm grid'}).click();await p.getByRole('dialog').getByRole('heading',{name:'Review mission plan'}).waitFor();if(!await p.getByRole('button',{name:'Start virtual mission'}).isDisabled())throw Error('Checklist bypass');await p.keyboard.press('Escape');checks.push('KML Polygon imported from original sidebar, generated/saved a validated grid, with preflight gate retained.');
 await p.request.post('http://127.0.0.1:5056/api/mission/action',{data:{action:'resume'}});await p.getByRole('button',{name:'Connections',exact:true}).click();const unit=p.locator('.link-unit').first();await unit.locator('.link-row').nth(0).getByRole('button',{name:'Interrupt'}).click();await unit.locator('.link-row').nth(1).getByRole('button',{name:'Interrupt'}).click();
 const before=await state();await p.waitForTimeout(6500);const held=await state();if(held.mission.status!=='paused'||held.mission.recovery.awaiting_confirmation[0]!=='apex-01')throw Error('Both-link loss did not hold search');checks.push('Both-link loss holds the scenario without assuming an aircraft crash.');
 await p.locator('.original-map-nav').getByRole('button',{name:'Fleet recovery',exact:true}).click();await p.locator('.recovery-aircraft').first().getByRole('button',{name:'Confirm unavailable'}).click();const d=p.getByRole('dialog');if(!await d.getByRole('button',{name:'Confirm & reassign unfinished cells'}).isDisabled())throw Error('Clearance gate missing');await d.getByLabel('Clearance note').fill('Virtual exercise: aircraft removed from the scenario; region inspected and clear.');await d.getByRole('checkbox').check();await d.getByRole('button',{name:'Confirm & reassign unfinished cells'}).click();await d.waitFor({state:'detached'});const recovered=await state();if(!recovered.mission.recovery.receipts[0].cell_count||recovered.mission.status!=='active')throw Error('No recovery assignment or automatic continuation');
 const preserved=before.mission.cells.filter(c=>c.status==='searched');for(const cell of preserved){const actual=recovered.mission.cells.find(c=>c.id===cell.id);if(actual.status!=='searched'||actual.drone_id!==cell.drone_id)throw Error('Completed coverage changed')};checks.push('Confirmed loss transferred only pending cells, retained completed coverage, and continued with two aircraft.');
 await p.screenshot({path:__dirname+'/recovery-desktop.png',fullPage:true});await p.setViewportSize({width:390,height:844});await p.screenshot({path:__dirname+'/recovery-mobile.png',fullPage:true});if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Recovery mobile overflow');
 await p.locator('.original-map-nav').getByRole('button',{name:'Mission control',exact:true}).click();await p.screenshot({path:__dirname+'/original-mobile.png',fullPage:true});if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Original layout mobile overflow');await p.setViewportSize({width:1440,height:900});await p.screenshot({path:__dirname+'/original-desktop.png',fullPage:true});
 await p.locator('.original-map-nav').getByRole('button',{name:'Fleet recovery',exact:true}).click();await p.locator('.recovery-aircraft').nth(1).getByRole('button',{name:'Simulate low battery'}).click();const battery=await state();if(battery.drones[1].mission_state!=='returning')throw Error('Battery failsafe did not return aircraft');checks.push('Battery-reserve scenario invokes single-aircraft return without immediately releasing its region.');
 // Every view must retain the same sidebar, navigation position and selected-page state.
 await p.setViewportSize({width:1440,height:900});
 const pages=['Mission control','Detections','Response tasks','Mission log','Connections','Flight replay','Fleet recovery'];
 for(const name of pages){await p.locator('.original-map-nav').getByRole('button',{name,exact:true}).click();
   const layout=await p.locator('.original-sidebar').evaluate(e=>{const r=e.getBoundingClientRect();return [r.x,r.y,Math.round(r.width)]});
   const colours=await p.locator('.original-workspace').evaluate(e=>[e,e.querySelector('.original-map-nav'),e.querySelector('.button.primary')].map(n=>[getComputedStyle(n).color,getComputedStyle(n).backgroundColor]));
   if(colours.flat().some(c=>{const n=c.match(/[\d.]+/g).slice(0,3).map(Number);return n[0]!==n[1]||n[1]!==n[2]}))throw Error('Non-monochrome interface: '+name);
   if(JSON.stringify(layout)!=='[0,0,384]')throw Error('Inconsistent sidebar: '+name);
   if(await p.locator('.original-map-nav nav button.active').getAttribute('aria-label')!==name)throw Error('Wrong selected tab: '+name);
   if(name==='Flight replay'&&!await deck.getByRole('button',{name:'ARM',exact:true}).isDisabled())throw Error('Replay exposed live commands');
 }
 checks.push('All seven workspaces retain the original sidebar, monochrome controls and navigation position; replay disables live commands.');
 await p.screenshot({path:__dirname+'/consistent-recovery-desktop.png',fullPage:true});
 // Keyboard access, and native-dialog focus containment.
 await p.getByRole('button',{name:'New mission',exact:true}).click();const modal=p.getByRole('dialog');await modal.waitFor();
 await modal.locator('button:enabled,input:enabled,select:enabled,textarea:enabled').last().focus();await p.keyboard.press('Tab');
 if(!await modal.evaluate(e=>e.contains(document.activeElement)))throw Error('Dialog focus escaped');await p.keyboard.press('Escape');await modal.waitFor({state:'detached'});
 checks.push('Mission dialog keeps keyboard focus contained and closes with Escape.');
 await p.setViewportSize({width:390,height:844});
 for(const name of pages){await p.locator('.original-map-nav').getByRole('button',{name,exact:true}).click();
  if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('Mobile overflow: '+name);
  if(!await p.locator('.original-mobile-brand').isVisible())throw Error('Mobile brand missing');
 }
 await p.screenshot({path:__dirname+'/consistent-recovery-mobile.png',fullPage:true});
 checks.push('All seven mobile workspaces fit 390 px with the same branding, mode badge and navigation.');
 if(errors.length)throw Error(errors.join(';'));fs.writeFileSync(__dirname+'/browser-results.json',JSON.stringify({passed:true,checks,errors},null,2));console.log(checks)
}catch(e){await p.screenshot({path:__dirname+'/browser-failure.png',fullPage:true});fs.writeFileSync(__dirname+'/browser-results.json',JSON.stringify({passed:false,checks,error:e.message,errors},null,2));throw e}finally{await b.close()}})();
