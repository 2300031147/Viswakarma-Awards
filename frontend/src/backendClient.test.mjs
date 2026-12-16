import {test} from 'node:test';
import assert from 'node:assert/strict';
import {requestApi, subscribeState} from './backendClient.js';

class Socket {
 connected = true;
 handlers = new Map();
 on(event, fn) { this.handlers.set(event, fn); }
 off(event, fn) { if(this.handlers.get(event) === fn) this.handlers.delete(event); }
 emit(event, value) { this.handlers.get(event)?.(value); }
 disconnect() { this.connected = false; }
}
const tick = () => new Promise(resolve => setTimeout(resolve, 0));

test('API preserves method, units and backend rejection; never retries commands', async () => {
 const original = globalThis.fetch, calls = [];
 try {
  globalThis.fetch = async (...args) => {calls.push(args); return {ok:false,status:400,json:async()=>({error:'FC not ready'})};};
  await assert.rejects(requestApi('/api/hardware/action',{action:'takeoff',altitude_m:6.096}),/FC not ready/);
  assert.equal(calls.length,1);
  assert.equal(calls[0][0],'/api/hardware/action');
  assert.deepEqual(JSON.parse(calls[0][1].body),{action:'takeoff',altitude_m:6.096});
  assert.equal(calls[0][1].method,'POST');
 } finally { globalThis.fetch = original; }
});

test('API reports non-JSON backend errors without leaking parser errors', async () => {
 const original = globalThis.fetch;
 try {
  globalThis.fetch=async()=>({ok:false,status:502,json:async()=>{throw Error('HTML page')}});
  await assert.rejects(requestApi('/api/state',undefined,'GET'),/invalid response \(502\)/);
 } finally {globalThis.fetch=original;}
});

test('late HTTP snapshot cannot overwrite newer socket fleet or resurrect removed drone', async () => {
 const socket=new Socket(),states=[];let resolve;
 const cleanup=subscribeState(socket,{onState:s=>states.push(s),onConnected:()=>{},onError:()=>{}},{read:()=>new Promise(r=>{resolve=r}),intervalMs:100000});
 socket.emit('state',{server_time:20,drones:[]});
 resolve({server_time:10,drones:[{id:'disconnected-drone'}]});await tick();
 assert.deepEqual(states,[{server_time:20,drones:[]}]);
 cleanup();assert.equal(socket.handlers.size,0);
});

test('HTTP read recovers missed socket updates without enabling disconnected controls', async () => {
 const socket=new Socket(),states=[],connected=[];socket.connected=false;
 const cleanup=subscribeState(socket,{onState:s=>states.push(s),onConnected:v=>connected.push(v),onError:()=>{}},{read:async()=>({server_time:30,drones:[{id:'new-join'}]}),intervalMs:100000});
 await tick();assert.equal(states[0].drones[0].id,'new-join');assert.deepEqual(connected,[false]);
 cleanup();
});

test('unmount aborts pending read and ignores its late completion', async () => {
 const socket=new Socket(),states=[];let resolve,signal;
 const cleanup=subscribeState(socket,{onState:s=>states.push(s),onConnected:()=>{},onError:()=>{}},{read:s=>{signal=s;return new Promise(r=>{resolve=r})},intervalMs:100000});
 cleanup();assert.equal(signal.aborted,true);
 resolve({server_time:40,drones:[]});await tick();assert.equal(states.length,0);
});
