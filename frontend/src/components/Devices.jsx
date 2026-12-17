import React,{useEffect,useRef,useState} from 'react';
import {requestApi} from '../backendClient.js';
import './Devices.css';

export default function Devices({back}){
 const [fleet,setFleet]=useState({devices:[]}),[dialog,setDialog]=useState(null);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[offline,setOffline]=useState(true);
 const serial=useRef(0);
 async function refresh(){
   const id=++serial.current;
   try{
     const data=await requestApi('/api/desktop/devices',undefined,'GET',{signal:AbortSignal.timeout(6000)});
     if(serial.current===id){setFleet(data);setOffline(false)}
   }catch{if(serial.current===id)setOffline(true)}
 }
 useEffect(()=>{
   let stop=false,timer;
   async function tick(){await refresh();if(!stop)timer=setTimeout(tick,2500)}
   tick();return ()=>{stop=true;serial.current++;clearTimeout(timer)};
 },[]);
 useEffect(()=>{if(dialog)document.querySelector('.device-form')?.scrollIntoView({block:'nearest'})},[dialog]);
 const current=fleet.devices.find(d=>d.id===dialog?.id);
 const running=fleet.devices.some(d=>d.job?.running);
 const locked=offline||busy||running;
 async function submit(id,action,extra={}){
   setError('');setBusy(true);
   try{
     const r=await requestApi('/api/desktop/devices/'+encodeURIComponent(id),{action,...extra});
     setDialog(action==='inspect'?{id,...r}:null);
     await refresh();
   }catch(e){setError(e.message)}finally{setBusy(false)}
 }
 function confirm(e){
   e.preventDefault();
   const form=e.currentTarget;
   const data=Object.fromEntries(new FormData(form));
   form.reset();
   if(dialog.revoke)submit(dialog.id,'revoke',{confirm:data.confirm});
   else submit(dialog.id,'update',{user:data.user,password:data.password,pin:dialog.pin,address:dialog.address,confirmed:data.check==='on'});
 }
 return <section className="device-manager">
   <div className="section-heading"><h2>Device management</h2><button className="button small" onClick={back}>Back to Edge USB</button></div>
   <p>{offline?'Waiting for station…':fleet.devices.length+' paired records · '+fleet.devices.filter(d=>d.online&&!d.revoked).length+' online · Release '+fleet.version}</p>
   {error&&<p role="alert">{error}</p>}
   {!offline&&!fleet.devices.length&&<article><h3>No paired devices yet</h3><p>Install the Edge USB kit on a node. After registration, its permanent ID and software status will appear here.</p></article>}
   {fleet.devices.map(d=><article key={d.id}>
     <div className="device-row"><div><strong>{d.name}</strong><p>{d.id} · {d.address||'No live address'}</p></div>
       <div>{d.revoked?'Revoked':d.online?'Online':'Offline'}<p>{d.online&&d.connected?'FC connected':d.age!=null&&d.build?'Last contact '+Math.round(d.age)+'s ago':'No live status'}</p></div>
       <div>{d.current?'Current release':d.build?'Update available':'Build unavailable'}<p>Agent {d.build||'—'}</p></div>
       {!d.revoked&&<div><button className="button primary small" disabled={locked||!!d.reason||!d.address} onClick={()=>submit(d.id,'inspect')}>{d.current?'Reinstall scripts':'Update scripts'}</button>
       <button className="button small" disabled={locked} onClick={()=>{setError('');setDialog({id:d.id,revoke:true})}}>Revoke</button></div>}
     </div>
     {d.reason&&!d.revoked&&<small>{d.reason}</small>}
     {d.job&&<div role="status">{d.job.running&&<progress max="100" value={d.job.progress}/>} {d.job.message}</div>}
   </article>)}
   {running&&<p>Keep Aerovhyn open until verification finishes.</p>}
   {current&&dialog&&<form onSubmit={confirm} autoComplete="off" className="device-form" key={current.id+String(dialog.revoke)}>
     {dialog.revoke?<><h3>Revoke {current.id}?</h3><p>This permanently removes the device credential and disconnects its sessions. Verify that the aircraft is grounded. Close USB pairing separately if the kit was lost.</p>
       <label>Enter {current.id} to confirm<input name="confirm" required/></label></>:
       <><h3>Update {current.id} · {dialog.address}</h3>
       <p>{dialog.pinned?'Saved SSH fingerprint matched.':'Verify this SSH fingerprint on the node before entering credentials.'}</p>
       <code>{dialog.kind} · {dialog.pin}</code>
       <p>Use an SSH account with sudo access and the same login and sudo password. Credentials are used for this update only.</p>
       <label>Linux user<input name="user" required autoComplete="off"/></label>
       <label>Password<input name="password" type="password" required autoComplete="new-password"/></label>
       <label><input type="checkbox" name="check" required/> I verified the host and the aircraft is grounded, disarmed and clear for a service restart.</label>
       </>}
     <button className="button primary" disabled={locked||(!dialog.revoke&&(!!current.reason||dialog.address!==current.address))}>{dialog.revoke?'Revoke device':'Install and verify'}</button>
     <button className="button" type="button" onClick={()=>setDialog(null)}>Cancel</button>
   </form>}
 </section>
}
