import React,{useEffect,useState} from 'react';
async function post(path,data){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});const d=await r.json();if(!r.ok)throw Error(d.error||'Flight request failed');return d}
export default function HardwareFlightPanel({state,target,onPlanner,connected}){
 const h=state.hardware||{},[mission,setMission]=useState(''),[checks,setChecks]=useState([]),[confirm,setConfirm]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[land,setLand]=useState(false);
 useEffect(()=>{if(!mission&&state.missions.length)setMission(state.missions[0].id)},[state.missions,mission]);
 useEffect(()=>{setChecks([]);setConfirm('')},[mission]);
 async function act(path,data){setBusy(true);setError('');try{await post(path,data)}catch(e){setError(e.message)}finally{setBusy(false)}}
 const enabled=h.enabled&&connected, agents=Object.entries(h.agents||{}),ready=agents.filter(([,a])=>a.ready).length;
 return <section className="original-panel flight-deck"><h3>Real fleet mission <small>{enabled?'HARDWARE':'SETUP REQUIRED'}</small></h3>
 <p className="deck-hint">{agents.filter(([,a])=>a.online).length} agents online · {ready} ready · {h.phase||'disabled'}</p>
 <button className="button full" onClick={onPlanner}>Plan / review search area</button>
 <label className="field">Saved mission<select aria-label="Physical mission" value={mission} onChange={e=>setMission(e.target.value)}><option value="">Select mission…</option>{state.missions.map(m=><option value={m.id} key={m.id}>{m.name} · {m.status}</option>)}</select></label>
 <details open><summary>Aircraft readiness</summary>{agents.length?agents.map(([id,a])=><div key={id} className="deck-clearance"><b>{id} · {a.online?(a.phase||'online'):'offline'}</b><p className="deck-hint">{a.online?`${a.mode||'—'} · ${a.armed?'ARMED':'DISARMED'} · ${((a.altitude_m||0)/.3048).toFixed(1)} ft`:'Awaiting signed flight-agent status'}</p>{a.online&&a.rc&&<p className="deck-hint">RC {a.rc.fresh?(a.rc.receiver_healthy===false?'receiver unhealthy':'frames received'):'awaiting fresh frames'}{a.rc.fresh&&a.rc.channels_pwm?.length?' · CH1–4 '+a.rc.channels_pwm.slice(0,4).map(v=>v??'—').join(' / '):''}</p>}{a.online&&a.blockers?.map(x=><p className="deck-hint" key={x}>{x}</p>)}{a.error&&<p role="status">{a.error}</p>}</div>):<p className="deck-hint">Flight agents have not been provisioned.</p>}</details>
 <fieldset className="preflight"><legend>Physical preflight review</legend>{(h.checks||[]).map(c=><label key={c}><input type="checkbox" checked={checks.includes(c)} onChange={()=>setChecks(checks.includes(c)?checks.filter(x=>x!==c):[...checks,c])}/>{c}</label>)}</fieldset>
 <button className="button full" disabled={!enabled||busy||h.busy||!mission||!ready||checks.length!==(h.checks||[]).length} onClick={()=>act('/api/hardware/prepare',{mission_id:mission,checks})}>1 · Upload & verify mission</button>
 <p className="deck-hint">Uploaded: {Object.keys(h.prepared||{}).join(', ')||'none'}</p>
 <label className="field">Type LAUNCH {mission||'mission ID'}<input aria-label="Fleet launch confirmation" autoComplete="off" value={confirm} onChange={e=>setConfirm(e.target.value)}/></label>
 <button className="button primary full" disabled={!enabled||busy||h.busy||h.phase!=='prepared'||h.mission_id!==mission||confirm!==`LAUNCH ${mission}`} onClick={()=>act('/api/hardware/launch',{mission_id:mission,confirmation:confirm})}>START MISSION · Launch fleet</button>
 <p className="deck-hint">ARM → GUIDED → TAKEOFF → AUTO search → RTL → land. Each aircraft confirms takeoff before the next starts, with the planned stagger.</p>
 <div className="deck-row"><button className="button" disabled={!enabled||busy} onClick={()=>act('/api/hardware/action',{action:'hold',target})}>HOLD</button><button className="button" disabled={!enabled||busy} onClick={()=>act('/api/hardware/action',{action:'rtl',target})}>RTL</button></div>
 <div className="deck-row"><button className="button" disabled={!enabled||busy} onClick={()=>act('/api/hardware/action',{action:'resume',target})}>Resume AUTO</button><button className="button danger" disabled={!enabled||busy} onClick={()=>setLand(!land)}>LAND</button></div>
 {land&&<div className="deck-clearance"><p>Land {target==='ALL'?'the selected fleet':target} at its current position. Confirm the ground area is clear.</p><button className="button danger" disabled={busy} onClick={()=>act('/api/hardware/action',{action:'land',target,landing_area_clear:true})}>Confirm landing area clear · LAND</button></div>}
 <p className="deck-hint">{h.test_limits}</p>{(error||h.error)&&<p className="error-message" role="alert">{error||h.error}</p>}
 </section>
}
