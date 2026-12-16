const {chromium}=require('/opt/browser/node_modules/playwright-core');
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:1050}}),errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.goto('http://127.0.0.1:5056/#control');
 await page.getByText('Drones connected: 1',{exact:true}).waitFor();
 await page.locator('.original-gps-hud').getByText('16.500000, 80.600000',{exact:false}).waitFor();
 if(await page.locator('.map-drone-label').count()!==1)throw Error('Fresh GPS marker missing');
 await page.evaluate(()=>fetch('/fixture/move',{method:'POST'}));
 await page.locator('.original-gps-hud').getByText('16.501000, 80.601000',{exact:false}).waitFor();
 await page.evaluate(()=>fetch('/fixture/stale',{method:'POST'}));
 await page.getByText('Position unavailable · waiting for GPS/EKF',{exact:true}).waitFor();
 if(await page.locator('.map-drone-label').count())throw Error('Stale marker still rendered');
 await page.getByText('Drones connected: 1',{exact:true}).waitFor();
 await page.locator('.flight-deck details summary').click();
 await page.getByText('Recovery blocked: Saved bench record belongs to another FC',{exact:true}).waitFor();
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify({passed:true,fixture_only:true,physical_commands:0,checks:['Fresh GPS marker shown','Moving GPS coordinates update HUD','Stale coordinates removed from map','Connected count independent of valid position','Foreign recovery error visible'],page_errors:errors},null,2));await browser.close();
})().catch(e=>{console.error(e.stack);process.exit(1)});
