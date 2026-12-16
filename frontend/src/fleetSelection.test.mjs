import {test} from 'node:test';
import assert from 'node:assert/strict';
import {connectedAgents,connectedIds,planningIds,assignedAgentsReady,buildControlFleet,quickActionAvailable} from './fleetSelection.js';
const agent=(extra={})=>({online:true,fc_connected:true,ready:true,battery_pct:90,gps_fix:3,...extra});
const state=agents=>({mode:'monitor',drones:[],hardware:{agents}});
for(const count of [1,3,12,50,100])test(`dynamic FC discovery and ALL selection for ${count} identities`,()=>{
 const agents=Object.fromEntries(Array.from({length:count},(_,n)=>[`device-${1000+n}`,agent()]));
 const s=state(agents);assert.equal(connectedAgents(s).length,count);
 assert.deepEqual(planningIds(s,'ALL',true),Object.keys(agents));
 assert.equal(new Set(connectedIds(s)).size,count);
});
test('companion without FC, disconnected aircraft and selected target are handled independently',()=>{
 const s=state({phone:agent(),jetson:agent(),pi:agent({fc_connected:false,ready:false}),old:agent({online:false})});
 assert.deepEqual(connectedIds(s),['phone','jetson']);
 assert.deepEqual(planningIds(s,'jetson',false),['jetson']);
 assert.deepEqual(planningIds(s,'pi',false),[]);
 assert.deepEqual(planningIds(s,'ALL',false),['phone','jetson']);
});
test('arrival, departure, empty fleet and reconnect do not assume fixed IDs or reuse labels as IDs',()=>{
 const s=state({['arbitrary-companion-id']:agent()});
 assert.deepEqual(connectedIds(s),['arbitrary-companion-id']);
 s.hardware.agents['new-join']=agent();assert.equal(connectedIds(s).length,2);
 s.hardware.agents['arbitrary-companion-id'].online=false;
 assert.deepEqual(connectedIds(s),['new-join']);
 delete s.hardware.agents['new-join'];assert.deepEqual(connectedIds(s),[]);
 s.hardware.agents['arbitrary-companion-id'].online=true;
 assert.deepEqual(connectedIds(s),['arbitrary-companion-id']);
});
test('start requires every assigned FC even if unassigned aircraft are ready',()=>{
 const s=state({a:agent(),b:agent(),extra:agent()});const plan={assignments:[{drone_id:'a'},{drone_id:'b'}]};
 assert.equal(assignedAgentsReady(s,plan),true);
 for(const field of ['online','fc_connected','ready']){
  s.hardware.agents.b[field]=false;assert.equal(assignedAgentsReady(s,plan),false);s.hardware.agents.b[field]=true;
 }
 delete s.hardware.agents.b;assert.equal(assignedAgentsReady(s,plan),false);
 assert.equal(assignedAgentsReady(s,{assignments:[]}),false);
});
test('selected planning keeps low battery and missing GPS out of physical scope',()=>{
 const s=state({a:agent(),b:agent({battery_pct:20}),c:agent({gps_fix:1})});
 assert.deepEqual(planningIds(s,'ALL',false),['a']);
});
test('simulation discovery and selection uses live snapshot instead of fixed three drones',()=>{
 const s={mode:'simulation',drones:Array.from({length:17},(_,n)=>({id:`sim-${n}`,online:n!==4,telemetry:{battery_pct:80,gps_fix:3}}))};
 assert.equal(connectedIds(s).length,16);
 assert.deepEqual(planningIds(s,'sim-16',false),['sim-16']);
});

test('signed status alone populates map coordinates, instruments and camera target without phantom duplicates',()=>{
 const s=state({phone:agent({name:'Drone 1',fleet_number:1,mode:'GUIDED',armed:true,roll_deg:12,pitch_deg:-4,heading_deg:90,navigation:{valid:true,lat:16.5,lon:80.6}})});
 const [d]=buildControlFleet(s);
 assert.equal(d.id,'phone');assert.equal(d.map_position_valid,true);assert.equal(d.telemetry.lat,16.5);
 assert.equal(d.telemetry.mode,'GUIDED');assert.equal(d.telemetry.armed,true);
 assert.equal(d.telemetry.roll_deg,12);assert.equal(d.telemetry.pitch_deg,-4);
 s.drones=[{id:'phone',telemetry:{lat:0,lon:0},links:{mqtt:{},radio:{healthy:true}}}];
 assert.equal(buildControlFleet(s).length,1);assert.equal(buildControlFleet(s)[0].telemetry.lon,80.6);
 s.hardware.agents.phone.navigation.valid=false;assert.equal(buildControlFleet(s)[0].map_position_valid,false);
 s.hardware.agents.phone.fc_connected=false;assert.equal(buildControlFleet(s)[0].online,false);
});
test('100 signed agents appear in backend label order without using labels as command IDs',()=>{
 const s=state(Object.fromEntries(Array.from({length:100},(_,n)=>['uid-'+n,agent({name:'Drone '+(100-n),fleet_number:100-n,navigation:{valid:true,lat:16.5+n/10000,lon:80.6}})])));
 const fleet=buildControlFleet(s);assert.equal(fleet.length,100);assert.equal(fleet[0].id,'uid-99');
 assert.equal(fleet[0].name,'Drone 1');assert.equal(fleet.filter(d=>d.map_position_valid).length,100);
});

test('quick controls do not enable for offline, FC-less, indoor or unprepared fleet targets',()=>{
 const s=state({a:agent({actions:['takeoff','prepare-takeoff','rtl']}),b:agent({actions:['takeoff','prepare-takeoff','rtl']})});s.hardware.enabled=true;
 assert.equal(quickActionAvailable(s,'ALL','takeoff',true),false);
 s.hardware.phase='prepared';assert.equal(quickActionAvailable(s,'ALL','takeoff',true),true);
 assert.equal(quickActionAvailable(s,'a','rtl',false),false);
 s.hardware.agents.a.indoor_bench=true;assert.equal(quickActionAvailable(s,'a','rtl',true),false);
 s.hardware.agents.a.indoor_bench=false;s.hardware.agents.a.fc_connected=false;
 assert.equal(quickActionAvailable(s,'a','rtl',true),false);
 s.hardware.busy=true;assert.equal(quickActionAvailable(s,'ALL','rtl',true),true);assert.equal(quickActionAvailable(s,'ALL','takeoff',true),false);
});
