const {chromium}=require('/opt/browser/node_modules/playwright-core');
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:1050}}),errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.goto('http://127.0.0.1:5056/#control');await page.getByText('Drones connected: 12',{exact:true}).waitFor();
 const results=[];
 for(const mode of ['Polygon','Freehand']){
  await page.getByRole('button',{name:mode,exact:true}).click();
  const b=await page.locator('.leaflet-container').boundingBox();
  const points=[[.22,.22],[.72,.22],[.72,.42],[.43,.42],[.43,.72],[.22,.72]].map(([x,y])=>[b.x+b.width*x,b.y+b.height*y]);
  if(mode==='Polygon'){
   for(const [x,y] of points)await page.mouse.click(x,y);
   await page.getByText(/6 boundary vertices ready/).waitFor();
   await page.getByRole('button',{name:'Finish outline',exact:true}).click();
  }else{
   await page.mouse.move(...points[0]);await page.mouse.down();
   for(const p of [...points.slice(1),points[0]])await page.mouse.move(...p,{steps:12});
   await page.mouse.up();
  }
  await page.getByRole('button',{name:'Auto-allocate to 12 connected drones',exact:true}).click();
  await page.getByText('Allocation · 12 drones',{exact:true}).waitFor();
  const plan=await page.evaluate(async()=>{const s=await fetch('/api/state').then(r=>r.json());return fetch('/api/missions/'+s.missions[0].id).then(r=>r.json())});
  if(plan.boundary.coordinates[0].length<7)throw Error(mode+' lost its concave outline');
  if(plan.assignments.length!==12||plan.cells.some(c=>!c.drone_id))throw Error(mode+' failed fleet allocation');
  results.push({mode,vertices:plan.boundary.coordinates[0].length-1,assigned:plan.assignments.length,cells:plan.cells.length});
 }
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify({passed:true,results,page_errors:errors},null,2));await browser.close();
})().catch(e=>{console.error(e.stack);process.exit(1)});
