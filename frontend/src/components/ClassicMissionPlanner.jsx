import React,{useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';

export function appendDraftPoint(points,p,type){
 if(type!=='area')return [...points,p];
 if(points.length!==1)return [p];
 const a=points[0];if(a[0]===p[0]||a[1]===p[1])throw Error('Choose two different diagonal corners for the box');
 return [[Math.min(a[0],p[0]),Math.min(a[1],p[1])],[Math.max(a[0],p[0]),Math.min(a[1],p[1])],[Math.max(a[0],p[0]),Math.max(a[1],p[1])],[Math.min(a[0],p[0]),Math.max(a[1],p[1])]];
}

export function parseMissionFile(text,name){
 let type,points;
 if(name.toLowerCase().endsWith('.kml')){
  const xml=new DOMParser().parseFromString(text,'application/xml');
  if(xml.getElementsByTagName('parsererror').length)throw Error('Invalid KML XML');
  if(xml.getElementsByTagName('innerBoundaryIs').length)throw Error('Polygon holes are unsupported');
  const polygon=xml.getElementsByTagName('Polygon')[0],line=xml.getElementsByTagName('LineString')[0];
  if(polygon||line){type=polygon?'area':'points';points=(polygon||line).getElementsByTagName('coordinates')[0]?.textContent.trim().split(/\s+/).map(s=>s.split(',').slice(0,2).map(Number))}
  else{type='points';points=[...xml.getElementsByTagName('Point')].map(p=>p.getElementsByTagName('coordinates')[0]?.textContent.trim().split(',').slice(0,2).map(Number))}
 }else{const raw=JSON.parse(text),g=raw.type==='Feature'?raw.geometry:raw;if(g.type==='Polygon'&&g.coordinates.length===1){type='area';points=g.coordinates[0]}else if(g.type==='LineString'||g.type==='MultiPoint'){type='points';points=g.coordinates}else throw Error('Import Polygon, LineString or MultiPoint geometry')}
 if(!Array.isArray(points)||points.some(p=>!Array.isArray(p)||p.length!==2||p.some(v=>!Number.isFinite(v))||Math.abs(p[0])>180||Math.abs(p[1])>75))throw Error('Invalid waypoint coordinates');
 if(type==='area'&&points.length>1&&points[0][0]===points.at(-1)[0]&&points[0][1]===points.at(-1)[1])points=points.slice(0,-1);
 if(points.length<(type==='area'?3:1)||points.length>(type==='area'?64:600))throw Error('Use 1–600 waypoints or 3–64 polygon corners');
 return {planType:type==='area'?'polygon':type,boundary:points,drawing:false};
}

async function api(path,data){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});const d=await r.json();if(!r.ok)throw Error(d.error||'Mission request failed');return d}

export default function ClassicMissionPlanner({state,target,draft:d,onDraft,onChange,notify,connected,onPreview,startTarget}){
 const [lat,setLat]=useState(''),[lon,setLon]=useState(''),[saved,setSaved]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[review,setReview]=useState(false),[confirm,setConfirm]=useState('');const file=useRef();
 const [allFleet,setAllFleet]=useState(true),[autoGrid,setAutoGrid]=useState(true);
 const connectedIds=state.mode==='monitor'?Object.entries(state.hardware?.agents||{}).filter(([,a])=>a.online&&a.fc_connected).map(([id])=>id):state.drones.filter(a=>a.online).map(a=>a.id);
 const fleetKey=JSON.stringify(connectedIds.slice().sort());
 const isArea=d.planType!=='points';
 const physical=state.mode==='monitor',h=state.hardware||{};
 useEffect(()=>{setSaved(null);setReview(false);setConfirm('');onPreview?.(null)},[JSON.stringify(d.boundary),d.planType,d.speed,d.altitude,d.spacing,d.layer,d.stagger,target,allFleet,fleetKey,autoGrid]);
 function add(){try{if(!lat.trim()||!lon.trim())throw Error('Enter latitude and longitude');const p=[Number(lon),Number(lat)];if(p.some(x=>!Number.isFinite(x))||Math.abs(p[0])>180||Math.abs(p[1])>75)throw Error('Invalid latitude/longitude');if(d.boundary.length>=600)throw Error('Maximum 600 waypoints');onDraft({boundary:appendDraftPoint(d.boundary,p,d.planType),drawing:true});setLat('');setLon('');setError('')}catch(e){setError(e.message)}}
 async function buildPlan(){
  const ids=allFleet?connectedIds:state.drones.filter(a=>a.online&&a.telemetry.gps_fix>=3&&a.telemetry.battery_pct>=25&&(target==='ALL'||target===a.id)).map(a=>a.id);
  if(!ids.length)throw Error('Connect at least one aircraft before allocating the box');
  const plan=await api('/api/missions',{name:d.planType==='points'?'Waypoint mission':'Fleet area search',auto_grid:autoGrid,fleet_mode:allFleet?'connected':'selected',route_type:d.planType==='points'?'points':'area',points:d.boundary,boundary:d.boundary,drone_ids:ids,altitude_m:Number(d.altitude),speed_mps:Number(d.speed),spacing_m:Number(d.spacing),altitude_step_m:Number(d.layer),stagger_s:Number(d.stagger),end_action:'RTL'});
  setSaved(plan);onPreview?.(plan);return plan;
 }
 async function upload(){setBusy(true);setError('');try{
  const plan=saved||await buildPlan();onDraft({drawing:false});
  if(physical)await api('/api/hardware/prepare',{mission_id:plan.id});
  await onChange();notify(physical?'Mission upload queued. Wait for FC readback verification.':'Simulation mission saved.');
 }catch(e){setError(e.message)}finally{setBusy(false)}}
 async function start(){if(physical&&confirm.trim().toUpperCase()!=='LAUNCH')return;setBusy(true);setError('');try{if(physical)await api('/api/hardware/launch',{mission_id:saved.id,confirmation:'LAUNCH '+saved.id});else await api('/api/missions/'+saved.id+'/start',{direct_start:true});setReview(false);await onChange();notify(physical?'Fleet launch queued. Follow each FC acknowledgement.':'Virtual mission started.')}catch(e){setError(e.message)}finally{setBusy(false)}}
 async function clearFC(){setBusy(true);setError('');try{if(physical)await api('/api/hardware/action',{action:'clear-mission',target});else await api('/api/simulation/clear-mission',{mission_id:saved?.id||state.mission?.id});setSaved(null);await onChange();notify(physical?'FC mission clear queued; watch acknowledgement.':'Virtual FC mission cleared.')}catch(e){setError(e.message)}finally{setBusy(false)}}
 async function importFile(e){try{const f=e.target.files[0];if(!f)return;if(f.size>1024*1024)throw Error('Mission file must be below 1 MB');onDraft(parseMissionFile(await f.text(),f.name));setError('');notify('Mission coordinates imported. Ready to upload.')}catch(e){setError(e.message)}finally{e.target.value=''}}
 const selectedAgents=Object.entries(h.agents||{}).filter(([id,a])=>a.online&&(allFleet||target==='ALL'||target===id));
 const canUpload=connected&&!busy&&connectedIds.length>0&&(!physical||h.enabled&&!h.busy&&selectedAgents.length>0&&selectedAgents.every(([,a])=>a.ready))&&d.boundary.length>=(isArea?3:1);
 const hoverReady=physical&&h.phase==='guided-hover'&&saved&&saved.assignments.every(a=>{const x=h.agents?.[a.drone_id];return x?.online&&x.armed&&x.mode==='GUIDED'&&x.phase==='manual-flight'&&x.navigation?.valid&&x.altitude_m>=a.altitude_m*.9});
 const canStart=connected&&!busy&&saved&&(!physical||h.mission_id===saved.id&&!h.busy&&(h.phase==='prepared'&&selectedAgents.every(([,a])=>a.ready)||hoverReady));
 useEffect(()=>{if(review){const input=document.getElementById('mission-launch-confirmation');input?.scrollIntoView({block:'nearest'});input?.focus({preventScroll:true})}},[review]);
 const startReason=!connected?'GCS connection unavailable':!saved?'Upload Mission first':physical&&h.busy?'Wait for the current fleet operation':physical&&!['prepared','guided-hover'].includes(h.phase)?'Upload Mission has not been verified by the FCs':physical&&selectedAgents.some(([,a])=>!a.ready)?'An assigned aircraft is not ready':'';
 const startButton=<><button className="button primary full" disabled={!canStart} title={startReason||'Start the uploaded mission for assigned aircraft'} onClick={()=>physical?setReview(true):start()}>Start Mission</button>{(error||physical&&h.error||!canStart&&startReason)&&<p className={error||physical&&h.error?'error-message':'deck-hint'} role="status">{error||physical&&h.error||startReason}</p>}</>;

 const canClear=connected&&!busy&&(!physical||h.enabled&&selectedAgents.length>0&&selectedAgents.every(([,a])=>a.online&&!a.armed&&a.actions?.includes('clear-mission')));
 return <section className="original-panel original-planner classic-planner">{startTarget&&createPortal(startButton,startTarget)}<h3>FLEET SEARCH PLANNER</h3><label className="classic-follow">Use all connected drones<input type="checkbox" checked={allFleet} onChange={e=>setAllFleet(e.target.checked)}/></label><p className="deck-hint">{connectedIds.length} connected · {selectedAgents.filter(([,a])=>a.ready).length} ready for physical search. New joins require a fresh allocation.</p>
 <div className="form-row"><label className="field">SPEED (M/S)<input aria-label="Mission speed" type="number" min="1" max={physical?5:12} step="0.1" value={Number(d.speed)} onChange={e=>onDraft({speed:Number(e.target.value)})}/></label><label className="field">BASE HEIGHT (FT)<input aria-label="Mission height in feet" type="number" min="3.3" max={physical?196:328} step="1" value={Number((Number(d.altitude)/.3048).toFixed(2))} onChange={e=>onDraft({altitude:Number(e.target.value)*.3048})}/></label></div>
 <p className="deck-hint">{(Number(d.altitude)/.3048).toFixed(1)} ft relative to launch; each next aircraft uses the chosen layer gap</p>
 <p className="deck-hint">Horizontal route minimum: 5 ft. Intersecting routes stay blocked; physical clearance is unvalidated.</p>
 <div className="draw-tools">{[['area','Box'],['polygon','Polygon'],['freehand','Freehand'],['points','Points']].map(([kind,label])=><button key={kind} aria-pressed={d.planType===kind} className={'button '+(d.planType===kind?'primary':'')} onClick={()=>onDraft({planType:kind,boundary:[],drawing:true})}>{label}</button>)}</div>
 <p className="deck-hint">{d.boundary.length} {isArea?'boundary vertices':'waypoints'} ready. {d.drawing?(d.planType==='freehand'?'Drag to trace a closed outline.':d.planType==='polygon'?'Click each corner, then Finish outline.':d.planType==='area'?'Drag a box or click two corners.':'Click to add waypoints.'):''}</p>
 <button className="button full" disabled={d.drawing&&isArea&&d.boundary.length<3} onClick={()=>onDraft({drawing:!d.drawing})}>{d.drawing?'Finish outline':'Continue drawing'}</button>
 {isArea&&<label className="classic-follow">Automatic grid density<input type="checkbox" checked={autoGrid} onChange={e=>setAutoGrid(e.target.checked)}/></label>}
 <div className="classic-add"><h4>ADD WAYPOINT (LAT, LNG)</h4><div className="form-row"><input aria-label="Waypoint latitude" placeholder="Latitude" inputMode="decimal" value={lat} onChange={e=>setLat(e.target.value)}/><input aria-label="Waypoint longitude" placeholder="Longitude" inputMode="decimal" value={lon} onChange={e=>setLon(e.target.value)}/></div><button className="button full" onClick={add}>+ Add WP</button></div>
 {d.boundary.length>0&&<details><summary>Coordinates · {d.boundary.length}</summary><ol className="boundary-points">{d.boundary.map((p,i)=><li key={i}><span>{p[1].toFixed(6)}, {p[0].toFixed(6)}</span><button aria-label={'Remove waypoint '+(i+1)} onClick={()=>onDraft({boundary:d.boundary.filter((_,j)=>i!==j)})}>×</button></li>)}</ol></details>}
 <details><summary>Swarm spacing</summary><div className="form-row"><label className="field">Layer separation (ft)<input aria-label="Layer separation in feet" type="number" min="5" max="65" step="0.5" value={Number((Number(d.layer)/.3048).toFixed(2))} onChange={e=>onDraft({layer:Number(e.target.value)*.3048})}/></label><label className="field">{physical?'Launch: staged together':'Stagger (s)'}<input disabled={physical} type="number" min="1" max="30" value={d.stagger} onChange={e=>onDraft({stagger:e.target.value})}/></label></div>{isArea&&<label className="field">Grid spacing (ft)<input disabled={autoGrid} type="number" min="3.3" max="328" value={Number((Number(d.spacing)/.3048).toFixed(1))} onChange={e=>onDraft({spacing:Number(e.target.value)*.3048})}/></label>}</details>
 <button className="button primary full" disabled={!canUpload} onClick={upload}>Upload Mission</button>
 {!startTarget&&startButton}
 {review&&saved&&<div className="deck-clearance"><p>Launch {saved.assignments.length} real aircraft: All drones: GUIDED/ARM readiness → coordinated climb → all at height → AUTO search → native RTL. Liftoff timing can differ.</p><label className="field">Type LAUNCH<input id="mission-launch-confirmation" aria-label="Fleet launch confirmation" value={confirm} onChange={e=>setConfirm(e.target.value)}/></label><button className="button primary full" disabled={busy||confirm.trim().toUpperCase()!=='LAUNCH'} onClick={start}>Confirm fleet launch</button><button className="button full" onClick={()=>setReview(false)}>Cancel</button></div>}
 <button className="button danger full" disabled={!canClear} onClick={clearFC}>Clear Mission (FC)</button><button className="button full" onClick={()=>onDraft({boundary:[],drawing:false})}>Clear Points</button>
 <div className="classic-import"><span>- OR -</span><button className="button full" onClick={()=>file.current.click()}>Import KML File</button><input ref={file} type="file" hidden accept=".kml,.json,.geojson" onChange={importFile}/></div>
{saved?.grid_layout&&<div className="grid-allocation-summary"><p className="deck-hint">Grid: {saved.grid_layout.columns} columns × {saved.grid_layout.rows} rows · parallel {saved.grid_layout.partition_axis==='column'?'north/south':'east/west'} sweeps · first heading {saved.grid_layout.first_heading}. Launch and return connectors are dashed.</p>{saved.assignments.map(a=><p className="deck-hint" key={'lane-'+a.drone_id}><b>{h.agents?.[a.drone_id]?.name||a.drone_id}</b>: lane {a.lane_index} · columns {a.grid_columns?.join('–')} · rows {a.grid_rows?.join('–')} · {a.cell_count} cells · {(a.altitude_m/.3048).toFixed(1)} ft</p>)}</div>}
{saved&&<p className="deck-hint">Saved: {saved.name} · {saved.assignments.length} aircraft</p>}{physical&&<p className="deck-hint">{h.phase} · {Object.keys(h.prepared||{}).length} FC uploads verified. Startup never launches aircraft.</p>}{(error||physical&&h.error)&&<p className="error-message" role="alert">{error||h.error}</p>}
 </section>
}
