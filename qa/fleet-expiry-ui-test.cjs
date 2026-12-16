const {chromium}=require('/opt/browser/node_modules/playwright-core');
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage(),errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.goto('http://127.0.0.1:5056/#control');
 await page.getByText('Pi script: up to date',{exact:true}).waitFor();
 await page.getByText('Pi script: update required',{exact:true}).waitFor();
 await page.getByRole('button',{name:'Drone 1',exact:true}).click();
 await page.evaluate(()=>fetch('/fixture/expire',{method:'POST'}));
 await page.getByText('Awaiting registered telemetry. Open Connections for input status.',{exact:true}).waitFor();
 if(await page.locator('.original-unit').count())throw Error('Expired fleet card remains');
 if(await page.getByRole('button',{name:'Drone 1',exact:true}).count())throw Error('Expired command target remains');
 if(!await page.getByRole('button',{name:'ALL SWARM',exact:true}).evaluate(e=>e.classList.contains('primary')))throw Error('Expired target did not reset to ALL');
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify({passed:true,fixture_only:true,checks:['Current/update-required script labels','Expired cards removed','Expired command targets removed','Scope resets to ALL'],page_errors:errors},null,2));await browser.close();
})().catch(e=>{console.error(e.stack);process.exit(1)});
