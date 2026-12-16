const {chromium}=require('/opt/browser/node_modules/playwright-core');
(async()=>{
 const browser=await chromium.launch({executablePath:'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 const page=await browser.newPage({viewport:{width:1440,height:1050}}),errors=[];page.on('pageerror',e=>errors.push(String(e)));
 await page.goto('http://127.0.0.1:5056/#control');
 await page.getByRole('button',{name:'Drone 1',exact:true}).waitFor();
 await page.getByText('Drones connected: 1',{exact:true}).waitFor();
 const first=await page.locator('.original-unit').first().locator('b').first().textContent();if(first!=='Drone 1')throw Error('Live fleet is not sorted first');
 if(await page.getByRole('button',{name:'Drone 3',exact:true}).count())throw Error('Permanent enrollment number leaked into live target label');
 await page.getByRole('button',{name:'Drone 1',exact:true}).click();
 await page.getByRole('heading',{name:'CONTROL: Drone 1',exact:true}).waitFor();
 const state=await page.evaluate(()=>fetch('/api/state').then(r=>r.json()));
 if(state.hardware.agents['phone-permanent-3'].name!=='Drone 1'||state.hardware.agents['phone-permanent-3'].registered_name!=='Drone 3')throw Error('Display numbering changed permanent identity');
 if(errors.length)throw Error(errors.join('\n'));
 console.log(JSON.stringify({passed:true,fixture_only:true,checks:['Only connected phone displays as Drone 1','Offline registrations excluded from live numbering','Live fleet sorted before offline cards','Selected control heading uses live label','Permanent command identity preserved'],page_errors:errors},null,2));await browser.close();
})().catch(e=>{console.error(e.stack);process.exit(1)});
