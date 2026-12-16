import React, {useEffect, useMemo, useRef, useState} from 'react';
import {io} from 'socket.io-client';
import {requestApi as api, subscribeState} from './backendClient.js';
import {MapContainer, TileLayer, Polygon, Polyline, Circle, CircleMarker, Marker, Popup, useMap, useMapEvents} from 'react-leaflet';
import L from 'leaflet';
import FlightDeck from './components/FlightDeck.jsx';
import ClassicMissionPlanner,{appendDraftPoint} from './components/ClassicMissionPlanner.jsx';
import RecoveryPanel from './components/RecoveryPanel.jsx';
import NavigationLab from './components/NavigationLab.jsx';
import CameraWall from './components/CameraWall.jsx';
import DockerLogs from './components/DockerLogs.jsx';
import AttitudeCompass from './components/AttitudeCompass.jsx';
import ConfirmationSlider from './components/ConfirmationSlider.jsx';
import VideoSwitcher from './components/VideoSwitcher.jsx';
import {Activity, Radio, Wifi, WifiOff, MapPinned, ScanEye, ShieldCheck, ChevronRight, Plus, Search, Pause, Play, Download, X, Crosshair, Flame, UserRound, Check, AlertTriangle, Settings2, Battery, Satellite, Navigation, Maximize2, Camera, ArrowUpRight, RotateCcw, CircleDot, FileJson, Menu, Route, Clock3, ArrowLeft, Terminal, LayoutDashboard, Sliders, Compass, ArrowDown, PlaneTakeoff} from 'lucide-react';

const COLORS=['#ffffff','#c4c4c4','#919191'];
const initialBoundary=[[80.6448,16.5082],[80.6506,16.5082],[80.6510,16.5047],[80.6450,16.5047]];
const navItems=[['home',Compass,'Fly'],['cameras',Camera,'Cameras'],['detections',ScanEye,'Detections'],['docker-logs',Terminal,'Docker logs'],['log',Activity,'Mission log'],['connections',Radio,'Connections'],['replay',Route,'Flight replay'],['recovery',ShieldCheck,'Recovery'],['navigation',Navigation,'Nav lab']];
const prettyKind=d=>['person','survivor'].includes(d.kind)?'Person candidate':({fire:'Thermal hotspot',hazard:'Hazard',obstacle:'Obstacle'}[d.kind]||d.kind);
const at=t=>new Date(typeof t==='number'?t*1000:t).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});
const point=g=>g.coordinates[0].map(([lon,lat])=>[lat,lon]);
const pct=n=>`${Math.round(n||0)}%`;
function IconButton({label,children,...props}){return <button className="icon-button" aria-label={label} title={label} {...props}>{children}</button>}
function Badge({children,tone='neutral'}){return <span className={`badge ${tone}`}>{children}</span>}
function Empty({icon:Icon=ScanEye,title,children}){return <div className="empty"><Icon size={32}/><strong>{title}</strong><p>{children}</p></div>}
function Modal({title,subtitle,onClose,children,wide=false}){
 const ref=useRef();useEffect(()=>{ref.current.showModal();return()=>ref.current?.close()},[]);
 function keepFocus(e){if(e.key!=='Tab')return;const elements=[...ref.current.querySelectorAll('button:not([disabled]),a[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex="0"]')].filter(el=>el.getClientRects().length);const first=elements[0],last=elements.at(-1);if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus()}}
 return <dialog onKeyDown={keepFocus} aria-label={title} ref={ref} className={`modal ${wide?'wide':''}`} onCancel={e=>{e.preventDefault();onClose()}} onClick={e=>{if(e.target===ref.current)onClose()}}><header><div><span className="eyebrow">APEXSENTINEL / OPERATIONS</span><h2>{title}</h2>{subtitle&&<p>{subtitle}</p>}</div><IconButton label="Close dialog" onClick={onClose}><X size={20}/></IconButton></header>{children}</dialog>
}
function Fit({boundary,trigger}){
 const map=useMap();const key=JSON.stringify(boundary);
 useEffect(()=>{let frame;const resize=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{map.invalidateSize({animate:false,pan:false});if(boundary?.length>2)map.fitBounds(boundary.map(([lon,lat])=>[lat,lon]),{padding:[35,35],maxZoom:20,animate:false})})};const observer=new ResizeObserver(resize);observer.observe(map.getContainer());resize();return()=>{observer.disconnect();cancelAnimationFrame(frame)}},[map,trigger,key]);return null
}
function Draw({enabled,onPoint,onBox,onOutline}){
 const anchor=useRef(null),stroke=useRef([]),suppress=useRef(0);const [tip,setTip]=useState(null),[trace,setTrace]=useState([]);
 const map=useMapEvents({
  mousedown:e=>{if(enabled&&(onBox||onOutline)&&e.originalEvent.button===0){anchor.current=e.latlng;stroke.current=[map.latLngToContainerPoint(e.latlng)];setTip(e.latlng);setTrace([e.latlng]);map.dragging.disable()}},
  mousemove:e=>{if(anchor.current){setTip(e.latlng);if(onOutline){const p=map.latLngToContainerPoint(e.latlng);if(p.distanceTo(stroke.current.at(-1))>=3&&stroke.current.length<3000){stroke.current.push(p);setTrace(stroke.current.map(q=>map.containerPointToLatLng(q)))}}}},
  mouseup:e=>{const a=anchor.current;anchor.current=null;setTip(null);setTrace([]);map.dragging.enable();if(!a)return;
   if(onOutline){suppress.current=Date.now()+300;let tolerance=1.5,points=stroke.current;while(points.length>64&&tolerance<128){points=L.LineUtil.simplify(stroke.current,tolerance);tolerance*=1.5}if(points.length>1&&points[0].distanceTo(points.at(-1))<5)points=points.slice(0,-1);onOutline(points.map(p=>{const q=map.containerPointToLatLng(p);return [q.lng,q.lat]}))}
   else if(map.latLngToContainerPoint(a).distanceTo(map.latLngToContainerPoint(e.latlng))>8){suppress.current=Date.now()+300;const b=e.latlng;onBox([[Math.min(a.lng,b.lng),Math.min(a.lat,b.lat)],[Math.max(a.lng,b.lng),Math.min(a.lat,b.lat)],[Math.max(a.lng,b.lng),Math.max(a.lat,b.lat)],[Math.min(a.lng,b.lng),Math.max(a.lat,b.lat)]])}},
  click:e=>{if(enabled&&!onOutline&&Date.now()>suppress.current)onPoint([e.latlng.lng,e.latlng.lat])}
 });
 useEffect(()=>{const cancel=e=>{if(anchor.current&&!map.getContainer().contains(e.target)){anchor.current=null;setTip(null);setTrace([]);map.dragging.enable()}};window.addEventListener('mouseup',cancel);if(!enabled){anchor.current=null;setTip(null);setTrace([]);map.dragging.enable()}return()=>{window.removeEventListener('mouseup',cancel);map.dragging.enable()}},[enabled,map]);
 if(onOutline&&trace.length>1)return <Polyline positions={trace} pathOptions={{color:'#ddd',weight:2}} interactive={false}/>;
 return anchor.current&&tip?<Polygon positions={[[anchor.current.lat,anchor.current.lng],[anchor.current.lat,tip.lng],[tip.lat,tip.lng],[tip.lat,anchor.current.lng]]} pathOptions={{color:'#ddd',weight:2,fillOpacity:.12}} interactive={false}/>:null;
}
function SearchRoute({assignment,color,label}){
 const points=assignment.route.map(w=>[w.coordinate[1],w.coordinate[0]]);
 if(!points.length)return null;
 // Remove only collinear display vertices. The uploaded waypoints are unchanged.
 const corners=[];
 for(const p of points){
  while(corners.length>1){const a=corners.at(-2),b=corners.at(-1),cross=(b[0]-a[0])*(p[1]-b[1])-(b[1]-a[1])*(p[0]-b[0]),dot=(b[0]-a[0])*(p[0]-b[0])+(b[1]-a[1])*(p[1]-b[1]);if(Math.abs(cross)>1e-16||dot<0)break;corners.pop()}
  corners.push(p);
 }
 const stride=Math.max(1,Math.ceil((corners.length-1)/16));
 return <>
 <Polyline positions={corners} pathOptions={{color:'#111',weight:6,opacity:.9}} interactive={false}/>
 <Polyline positions={corners} pathOptions={{color,weight:3,opacity:1}}><Popup>{label} · {assignment.cell_count} cells · {(assignment.altitude_m/.3048).toFixed(1)} ft</Popup></Polyline>
 {corners.slice(1).map((p,i)=>{if(i%stride)return null;const a=corners[i],angle=Math.atan2((p[1]-a[1])*Math.cos(p[0]*Math.PI/180),p[0]-a[0])*180/Math.PI;return <Marker key={i} position={[(p[0]+a[0])/2,(p[1]+a[1])/2]} interactive={false} icon={L.divIcon({className:'route-direction',html:`<span style="transform:rotate(${angle}deg);color:${color}">▲</span>`,iconSize:[18,18],iconAnchor:[9,9]})}/>})}
 <Marker position={points[0]} interactive={false} icon={L.divIcon({className:'route-endpoint',html:'<span>S</span>',iconSize:[19,19],iconAnchor:[9,9]})}/>
 {points.length>1&&<Marker position={points.at(-1)} interactive={false} icon={L.divIcon({className:'route-endpoint route-finish',html:'<span>E</span>',iconSize:[19,19],iconAnchor:[9,9]})}/>}
 </>
}
function MapView({state,selected,onSelect,findings,onFinding,planning=false,boundary=[],setBoundary,plan=null,showFleetWhilePlanning=false,follow=false,followTarget=null,draftType='area',setBoxBoundary,setOutlineBoundary,draftVisible=false}){
 const [layers,setLayers]=useState({grid:true,paths:true,transit:false,tracks:false,findings:true,basemap:true});const [showLayers,setShowLayers]=useState(false);const [fit,setFit]=useState(0);const [tileError,setTileError]=useState(false);
 useEffect(()=>{if(plan){setLayers(l=>({...l,grid:true,paths:true}));setFit(f=>f+1)}},[plan]);
 const mission=(planning||draftVisible)?plan:(plan||state?.mission);const ring=(planning||draftVisible)?boundary:mission?.boundary?.coordinates?.[0]||[];
 const fleet=(state?.drones||[]).filter(d=>d.map_position_valid!==false&&Number.isFinite(d.telemetry?.lat)&&Number.isFinite(d.telemetry?.lon));const fitBoundary=ring.length>2?ring:(!planning&&fleet.length?[[Math.min(...fleet.map(d=>d.telemetry.lon))-.0003,Math.min(...fleet.map(d=>d.telemetry.lat))-.0003],[Math.max(...fleet.map(d=>d.telemetry.lon))+.0003,Math.min(...fleet.map(d=>d.telemetry.lat))-.0003],[Math.max(...fleet.map(d=>d.telemetry.lon))+.0003,Math.max(...fleet.map(d=>d.telemetry.lat))+.0003]]:[]);const color=id=>fleet.find(d=>d.id===id)?.color||COLORS[Math.max(0,mission?.assignments?.findIndex(a=>a.drone_id===id)??0)%COLORS.length];
 return <div className={`map-shell ${planning?'drawing':''}`}>
  <MapContainer zoomSnap={0.25} zoomAnimation={false} fadeAnimation={false} markerZoomAnimation={false} center={[16.5065,80.6478]} zoom={16} zoomControl={false} preferCanvas attributionControl={true}>
   {layers.basemap&&<><TileLayer maxNativeZoom={19} maxZoom={20} url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}" attribution='Imagery &copy; <a href="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer">Esri</a>, Vantor, Earthstar Geographics, GIS User Community' eventHandlers={{tileerror:()=>setTileError(true)}}/><TileLayer maxNativeZoom={19} maxZoom={20} url="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}" attribution="Labels © Esri"/></>}
   <FollowFleet enabled={follow} fleet={fleet} selected={followTarget||selected}/><Fit boundary={planning?[]:fitBoundary} trigger={`${planning?'planner':mission?.id}-${fit}`}/><Draw enabled={planning} onBox={draftType==='area'?setBoxBoundary:undefined} onOutline={draftType==='freehand'?setOutlineBoundary:undefined} onPoint={p=>setBoundary([...boundary,p])}/>
   {ring.length>2&&!(planning&&draftType==='points')&&<Polygon positions={ring.map(([lon,lat])=>[lat,lon])} pathOptions={{color:'#c4c4c4',weight:1.5,dashArray:'6 6',fillColor:'#949494',fillOpacity:.035}}/>}
   {planning&&draftType==='points'&&boundary.length>1&&<Polyline positions={boundary.map(([lon,lat])=>[lat,lon])} pathOptions={{color:'#ddd',weight:2,dashArray:'4 4'}}/>}
   {planning&&boundary.map(([lon,lat],i)=><CircleMarker key={i} center={[lat,lon]} radius={5} pathOptions={{color:'#ffffff',fillColor:'#a1a1a1',fillOpacity:1,weight:2}}/>) }
   {layers.grid&&mission?.cells.map(c=><Polygon key={c.id} positions={point(c.geometry)} pathOptions={{color:color(c.drone_id),weight:.65,opacity:.35,fillColor:color(c.drone_id),fillOpacity:c.status==='searched'?.20:.04}}><Popup><b>{c.id}</b><br/>{c.drone_id} · {c.status}<br/>Grid column {(c.column??0)+1}, row {(c.row??0)+1}<br/>{Math.round(c.area_m2)} m²</Popup></Polygon>)}
   {layers.paths&&mission?.assignments.map(a=><SearchRoute key={a.drone_id} assignment={a} color={color(a.drone_id)} label={fleet.find(d=>d.id===a.drone_id)?.name||a.drone_id}/>)}
   {mission&&layers.transit&&!planning&&mission.assignments.map(a=>{const air=state.hardware?.agents?.[a.drone_id];const home=(air?.online&&air.navigation?.valid?air.launch_coordinate:null)||(()=>{const d=fleet.find(d=>d.id===a.drone_id);return d?[d.telemetry.lat,d.telemetry.lon]:null})();const first=a.route[0]?.coordinate,last=a.route.at(-1)?.coordinate;if(!home||!home.every(Number.isFinite)||!first||!last)return null;return <React.Fragment key={'transit-'+a.drone_id}><Polyline positions={[home,[first[1],first[0]]]} pathOptions={{color:color(a.drone_id),weight:1.5,opacity:.8,dashArray:'7 5'}}/><Polyline positions={[[last[1],last[0]],home]} pathOptions={{color:color(a.drone_id),weight:1.5,opacity:.8,dashArray:'7 5'}}/></React.Fragment>})}
   {(!planning||showFleetWhilePlanning)&&fleet.map(d=><React.Fragment key={d.id}>
    {d.navigation?.error_bound_m>0&&d.telemetry.gps_fix<3&&<Circle center={[d.telemetry.lat,d.telemetry.lon]} radius={d.navigation.error_bound_m} pathOptions={{color:'#ffffff',weight:1.5,dashArray:'5 5',fillOpacity:.04}}/>}
    {layers.tracks&&d.track.length>1&&<Polyline positions={d.track} pathOptions={{color:d.color,weight:selected===d.id?3:2,opacity:d.online?.9:.3}}/>}
    <CircleMarker center={[d.telemetry.lat,d.telemetry.lon]} radius={selected===d.id?12:8} pathOptions={{color:'#f9f9f9',weight:2,fillColor:d.color,fillOpacity:d.online?1:.25}} interactive={!planning} eventHandlers={planning?{}:{click:()=>onSelect(d.id)}}><Popup><b>{d.name}</b><br/>{d.telemetry.mode} · {pct(d.telemetry.battery_pct)} battery<br/>{d.navigation?.source||'GPS'}{d.navigation?.error_bound_m!=null?(' · model bound '+(d.navigation.error_bound_m/.3048).toFixed(1)+' ft'):''}<br/>{d.source==='simulation'?'Simulated aircraft':d.source}</Popup></CircleMarker>
    <Marker position={[d.telemetry.lat,d.telemetry.lon]} interactive={false} icon={L.divIcon({className:`map-drone-label ${selected===d.id?'selected':''}`,html:`<span style="--unit-color:${COLORS.includes(d.color)?d.color:COLORS[0]}">${String(d.name||d.id).replace(/[^a-zA-Z0-9_ -]/g,'')}</span>`,iconSize:[72,20],iconAnchor:[36,-15]})}/>
   </React.Fragment>)}
   {layers.findings&&!planning&&findings.filter(d=>d.lat!==null&&d.status!=='dismissed').map(d=><CircleMarker key={d.id} center={[d.lat,d.lon]} radius={9} pathOptions={{color:d.kind==='fire'?'#aeaeae':'#cccccc',weight:2,fillColor:'#212121',fillOpacity:1}} eventHandlers={{click:()=>onFinding(d.id)}}><Popup><b>{prettyKind(d)}</b><br/>{pct(d.confidence*100)} confidence · {d.status}</Popup></CircleMarker>)}
  </MapContainer>
  <div className="map-corner top-left"><span className="map-tag"><span className="status-dot"/> {planning?(draftType==='points'?'DRAW WAYPOINT ROUTE':'DRAW SEARCH BOUNDARY'):'OPERATING PICTURE'}</span><span className="map-subtag">{planning?`${boundary.length} boundary vertices`:(state?.mode==='simulation'?'Training area / Vijayawada':'Mission coordinates / WGS84')}</span></div>
  <div className="map-tools"><IconButton label="Fit search area" onClick={()=>setFit(v=>v+1)}><Maximize2 size={18}/></IconButton><IconButton label="Map layers" onClick={()=>setShowLayers(!showLayers)} aria-expanded={showLayers}><Settings2 size={18}/></IconButton>{showLayers&&<div className="layer-menu">{Object.keys(layers).map(k=><label key={k}><input type="checkbox" checked={layers[k]} onChange={()=>setLayers({...layers,[k]:!layers[k]})}/>{{grid:'Search grid',paths:'Search routes',transit:'Launch / return connectors',tracks:'Recorded flight tracks',findings:'Detections',basemap:'Satellite imagery'}[k]}</label>)}</div>}</div>
  {planning&&<div className="draw-hint">Click the map to add {draftType==='points'?'waypoints':'boundary vertices'} <button onClick={()=>setBoundary(boundary.slice(0,-1))} disabled={!boundary.length}>Undo point</button></div>}
  {!planning&&<div className="map-legend">{mission&&<span className="route-key">S → E: search direction · transit {layers.transit?'shown':'hidden'}</span>}{fleet.map(d=><span key={d.id}><i style={{background:d.color}}/>{d.name}</span>)}{findings?.some(d=>d.lat!==null)&&<span><i className="finding-key"/>Finding</span>}</div>}
  {(!layers.basemap||tileError)&&<div className="map-network-note">{tileError?'Satellite tiles unavailable. Mission geometry remains available.':'Satellite imagery off · local geometry only'}</div>}
 </div>
}
function Fleet({state,selected,onSelect,onSensors}){
 return <section className="fleet-panel"><div className="section-heading"><h2>Aircraft</h2><Badge tone="green">{state.drones.filter(d=>d.online).length} connected</Badge></div><p className="panel-subtitle">Assigned fleet / shared ground control</p>
  {state.drones.length===0?<Empty title="Awaiting aircraft" icon={Radio}>Start the telemetry adapter to register a vehicle.</Empty>:state.drones.map((d,i)=><button className={`aircraft ${selected===d.id?'selected':''}`} key={d.id} onClick={()=>onSelect(d.id)} style={{'--unit-color':d.color}} aria-pressed={selected===d.id}>
   <div className="aircraft-title"><span className="unit-number">{String(i+1).padStart(2,'0')}</span><div><strong>{d.name}</strong><small>{d.id.toUpperCase()} / {d.telemetry.mode}</small></div><span className={`health-dot ${d.health}`}/></div>
   <div className="battery-line"><Battery size={14}/><span>{pct(d.telemetry.battery_pct)}</span><div className="battery-track"><i style={{width:pct(d.telemetry.battery_pct)}}/></div><span className="muted">{d.telemetry.voltage_v.toFixed(1)} V</span></div>
   <div className="aircraft-stats"><span><b>{Math.round(d.telemetry.altitude_m/.3048)}</b> ft REL</span><span><b>{d.telemetry.speed_mps.toFixed(1)}</b> m/s</span><span><Satellite size={12}/> {d.telemetry.gps_sats}</span></div>
   <div className="aircraft-links"><span className={d.links.mqtt.healthy?'good':'warn'}><Wifi size={12}/> IP {d.links.mqtt.healthy?'online':d.links.radio.healthy?'lost':'stale'}</span><span className={d.links.radio.healthy?'good':'warn'}><Radio size={12}/> RF {d.links.radio.healthy?'online':'stale'}</span></div>
  </button>)}
  <div className="fleet-bottom"><div><ShieldCheck size={18}/><span><b>Operator oversight</b><small>{state.mode==='simulation'?'Virtual sortie / no hardware commands':'Telemetry monitoring / actuation disabled'}</small></span></div><button className="text-button" disabled={!state.drones.length} onClick={onSensors}>Inspect selected aircraft <ArrowUpRight size={14}/></button></div>
 </section>
}
function DetectionCard({d,selected,onClick}){return <button className={`finding ${selected?'selected':''}`} onClick={onClick}><span className={`finding-icon ${d.kind==='fire'?'fire':''}`}>{['person','survivor'].includes(d.kind)?<UserRound size={18}/>:<Flame size={18}/>}</span><span className="finding-main"><strong>{prettyKind(d)}</strong><small>{d.drone_id.toUpperCase()} <span>·</span> {d.sensor.toUpperCase()}</small><span className="finding-status">{d.status==='new'?'Needs operator review':d.status}</span></span><span className="finding-score"><b>{pct(d.confidence*100)}</b><small>{at(d.timestamp).slice(0,5)}</small></span></button>}
function Review({d,onClose,onChange}){
 const [note,setNote]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 async function run(fn){setBusy(true);setError('');try{await fn();await onChange()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <Modal title={prettyKind(d)} subtitle={`${d.drone_id.toUpperCase()} / ${d.sensor.toUpperCase()} / ${at(d.timestamp)}`} onClose={onClose}>
  <div className="modal-body"><div className="review-summary"><div className={`finding-icon big ${d.kind==='fire'?'fire':''}`}>{['person','survivor'].includes(d.kind)?<UserRound size={30}/>:<Flame size={30}/>}</div><div><Badge tone={d.status==='confirmed'?'green':'amber'}>{d.status==='new'?'Candidate · unreviewed':d.status}</Badge><h3>{pct(d.confidence*100)} model confidence</h3><p>{d.source==='simulation'?'Scenario-generated finding.':'AI candidate. Independent field confirmation required.'}</p></div></div>
  <dl className="detail-grid"><div><dt>Coordinates</dt><dd>{d.lat!==null?`${d.lat.toFixed(6)}, ${d.lon.toFixed(6)}`:'Unlocated'}</dd></div><div><dt>Position uncertainty</dt><dd>{d.uncertainty_m!==null?`± ${d.uncertainty_m} m`:'Not available'}</dd></div><div><dt>Location basis</dt><dd>{d.location_basis}</dd></div><div><dt>Environment</dt><dd>{d.environment}</dd></div></dl>
  <div className="notice"><Camera size={18}/><span>Detection images are not attached to this event. Confidence alone does not confirm a survivor.</span></div>
  <label className="field">Operator review note<textarea value={note} onChange={e=>setNote(e.target.value)} placeholder="Record what was checked and the next action…" rows={3}/></label>{d.review_note&&<p className="previous-note">Previous review: {d.review_note}</p>}
  <div className="review-actions"><button className="button" disabled={busy||!note.trim()} onClick={()=>run(()=>api(`/api/detections/${encodeURIComponent(d.id)}/review`,{status:'dismissed',note}))}>Dismiss candidate</button><button className="button primary" disabled={busy||!note.trim()} onClick={()=>run(()=>api(`/api/detections/${encodeURIComponent(d.id)}/review`,{status:'confirmed',note}))}><Check size={16}/>Confirm detection</button></div>
  {error&&<p role="alert" className="error-message">{error}</p>}</div>
 </Modal>
}
function MissionPlanner({state,onClose,onChange,notify,defaults={}}){
 const [boundary,setBoundary]=useState(defaults.boundary||[]),[name,setName]=useState(defaults.plan?.name||'New search sector'),[spacing,setSpacing]=useState(defaults.spacing_m||55),[altitude,setAltitude]=useState(defaults.altitude_m||5*.3048),[speed,setSpeed]=useState(defaults.speed_mps||5),[ids,setIds]=useState(defaults.plan?.assignments.map(a=>a.drone_id)||state.drones.filter(d=>d.online).slice(0,Math.max(1,Math.floor((120-(defaults.altitude_m||5*.3048))/(defaults.altitude_step_m||5*.3048))+1)).map(d=>d.id)),[plan,setPlan]=useState(defaults.plan||null),[checks,setChecks]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const file=useRef();const [layer,setLayer]=useState(defaults.altitude_step_m||5*.3048),[stagger,setStagger]=useState(defaults.stagger_s||5),[endAction,setEndAction]=useState('RTL'),[landingClear,setLandingClear]=useState(false);
 useEffect(()=>setChecks([]),[plan?.id]);
 async function save(){setBusy(true);setError('');try{setPlan(await api('/api/missions',{name,boundary,spacing_m:Number(spacing),altitude_m:Number(altitude),speed_mps:Number(speed),drone_ids:ids,altitude_step_m:Number(layer),stagger_s:Number(stagger),end_action:endAction,landing_sites_clear:landingClear}));notify('Mission plan saved.');await onChange()}catch(e){setError(e.message)}finally{setBusy(false)}}
 async function launch(){setBusy(true);setError('');try{await api(`/api/missions/${plan.id}/start`,{checks});await onChange();notify('Simulation mission started.');onClose()}catch(e){setError(e.message)}finally{setBusy(false)}}
 async function importBoundary(e){try{const geo=JSON.parse(await e.target.files[0].text());const g=geo.type==='Feature'?geo.geometry:geo;if(g.type!=='Polygon')throw new Error('Import one GeoJSON Polygon or Polygon Feature');if(g.coordinates?.length!==1)throw new Error('Polygon holes are unsupported. Plan separate search regions around exclusions.');setBoundary(g.coordinates[0]);setPlan(null);setError('')}catch(e){setError(e.message)}}
 return <Modal wide title={plan?'Review mission plan':'Plan a search mission'} subtitle={state.mode==='monitor'?'Define the real search area and review every route before upload.':'Define a boundary, allocate the fleet and review the route before a virtual sortie.'} onClose={onClose}>
  <label className="field saved-plans">Open a saved draft<select defaultValue="" onChange={async e=>{if(!e.target.value)return;try{const p=await api(`/api/missions/${e.target.value}`,undefined,'GET');setPlan(p);setBoundary(p.boundary.coordinates[0]);setName(p.name);setSpacing(p.spacing_m);setAltitude(p.altitude_m);setSpeed(p.speed_mps);setLayer(p.altitude_step_m||5);setStagger(p.stagger_s||5);setEndAction(p.end_action||'RTL');setLandingClear(p.landing_sites_clear||false);setIds(p.assignments.map(a=>a.drone_id));setChecks([]);setError('')}catch(err){setError(err.message)}}}><option value="">Choose a draft…</option>{state.missions.filter(m=>m.status==='draft').map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
  <div className="planner-layout"><div className="planner-map"><MapView state={state} planning boundary={boundary} setBoundary={b=>{setBoundary(b);setPlan(null)}} plan={plan}/><div className="planner-shortcuts"><button className="button" onClick={()=>{setBoundary(initialBoundary);setPlan(null)}}>Use training boundary</button><button className="button" onClick={()=>file.current.click()}><FileJson size={15}/>Import GeoJSON</button><button className="button" onClick={()=>{setBoundary([]);setPlan(null)}}>Clear</button><input ref={file} type="file" accept=".json,.geojson" hidden onChange={importBoundary}/></div></div>
  <div className="planner-fields"><label className="field">Mission name<input value={name} maxLength={90} onChange={e=>{setName(e.target.value);setPlan(null)}}/></label><div className="form-row"><label className="field">Cell size · ft<input type="number" min="33" max="328" value={Number((Number(spacing)/.3048).toFixed(1))} onChange={e=>{setSpacing(Number(e.target.value)*.3048);setPlan(null)}}/></label><label className="field">Base height · ft<input type="number" min="3.3" max="328" value={Number((Number(altitude)/.3048).toFixed(1))} onChange={e=>{setAltitude(Number(e.target.value)*.3048);setPlan(null)}}/></label></div><label className="field">Survey speed · m/s<input type="number" min="1" max="12" step="0.1" value={Number(speed)} onChange={e=>{setSpeed(Number(e.target.value));setPlan(null)}}/></label>
  <div className="form-row"><label className="field">Layer separation · ft<input type="number" min="5" max="65" value={Number((Number(layer)/.3048).toFixed(1))} onChange={e=>{setLayer(Number(e.target.value)*.3048);setPlan(null)}}/></label><label className="field">Launch stagger · s<input type="number" min="1" max="30" value={stagger} onChange={e=>{setStagger(e.target.value);setPlan(null)}}/></label></div><label className="field">Mission end action<select value={endAction} onChange={e=>{setEndAction(e.target.value);setPlan(null)}}><option value="RTL">Return to launch & land</option><option value="LAND_AT_END">Land at last sector point</option></select></label>{endAction==='LAND_AT_END'&&<label className="clearance-check"><input type="checkbox" checked={landingClear} onChange={e=>{setLandingClear(e.target.checked);setPlan(null)}}/>Simulated landing sites reviewed and clear</label>}
  <fieldset className="fleet-select"><legend>Assigned aircraft · {ids.length} / {state.drones.length}</legend>{state.drones.map(d=><label key={d.id}><input type="checkbox" checked={ids.includes(d.id)} disabled={!d.online} onChange={()=>{setIds(ids.includes(d.id)?ids.filter(id=>id!==d.id):[...ids,d.id]);setPlan(null)}}/><i style={{background:d.color}}/>{d.name}<small>{pct(d.telemetry.battery_pct)}</small></label>)}</fieldset>
  {!plan?<button className="button primary full" onClick={save} disabled={busy||boundary.length<3||!ids.length}><Route size={16}/>{busy?'Calculating…':'Generate & save plan'}</button>:<><div className="plan-summary"><b>{(plan.area_m2/10000).toFixed(1)} ha</b><span>{plan.cells.length} cells / {plan.assignments.length} aircraft</span>{plan.assignments.map(a=><small key={a.drone_id}>{a.drone_id} · {a.cell_count} cells · {(a.altitude_m/.3048).toFixed(1)} ft / +{a.launch_delay_s}s</small>)}</div>{state.mode==='simulation'&&<fieldset className="preflight"><legend>Virtual preflight review</legend>{state.preflight_checks.map(c=><label key={c}><input type="checkbox" checked={checks.includes(c)} onChange={()=>setChecks(checks.includes(c)?checks.filter(v=>v!==c):[...checks,c])}/>{c}</label>)}</fieldset>}{state.mode==='monitor'?<button className="button primary full" onClick={onClose}>Review physical launch in flight deck</button>:<button className="button primary full" disabled={busy||checks.length!==state.preflight_checks.length||state.mode!=='simulation'} onClick={launch}><Play size={16}/>Start virtual mission</button>}<small className="muted">Saved as a draft. Return the active fleet before starting a different mission.</small></>}
  {error&&<p className="error-message" role="alert">{error}</p>}
  </div></div>
 </Modal>
}
function Sensors({drone,mode,onClose}){
 const [sensor,setSensor]=useState('rgb'),[frame,setFrame]=useState(null),[tick,setTick]=useState(0);
 useEffect(()=>{if(mode==='simulation')return;const id=setInterval(()=>setTick(v=>v+1),1000);return()=>clearInterval(id)},[mode]);
 useEffect(()=>{let active=true;setFrame(null);if(mode==='simulation')return;const controller=new AbortController();fetch(`/api/drones/${drone.id}/frame?sensor=${sensor}&t=${tick}`,{signal:controller.signal}).then(r=>{if(!r.ok)throw new Error('No frame');return r.blob()}).then(b=>{if(active)setFrame(URL.createObjectURL(b))}).catch(()=>{});return()=>{active=false;controller.abort()}},[drone.id,sensor,tick,mode]);
 useEffect(()=>()=>{if(frame)URL.revokeObjectURL(frame)},[frame]);
 return <Modal title={`${drone.name} / sensors`} subtitle="C12 RGB and thermal inputs · VENTUNO Q edge processing" onClose={onClose}><div className="modal-body"><div className="segmented">{['rgb','thermal'].map(s=><button className={s===sensor?'active':''} key={s} onClick={()=>setSensor(s)}>{s==='rgb'?'RGB camera':'Thermal camera'}</button>)}</div><div className="sensor-view">{frame?<img src={frame} alt={`${sensor} camera frame from ${drone.name}`}/>:<Empty icon={Camera} title={mode==='simulation'?'No physical camera in this exercise':'Awaiting a fresh camera frame'}>{mode==='simulation'?'The training scenario simulates telemetry and findings. Camera imagery is never fabricated.':'Start the C12 edge capture adapter. Frames older than 5 seconds are unavailable.'}</Empty>}</div><dl className="detail-grid"><div><dt>Platform</dt><dd>Arduino VENTUNO Q</dd></div><div><dt>Payload</dt><dd>Skydroid C12</dd></div><div><dt>Navigation</dt><dd>GPS / VIO deferred</dd></div><div><dt>Input state</dt><dd>{frame?'Fresh frame':'Unavailable'}</dd></div></dl></div></Modal>
}
function FlightReplay(){
 const [run,setRun]=useState(null),[error,setError]=useState(''),[cursor,setCursor]=useState(0),[playing,setPlaying]=useState(false),[selected,setSelected]=useState('sitl-1');
 useEffect(()=>{let active=true;api('/api/simulation/sitl-run',undefined,'GET').then(r=>{if(active)setRun(r)}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[]);
 const start=run?Math.min(...run.tracks.flat().map(p=>p.time)):0,end=run?Math.max(...run.tracks.flat().map(p=>p.time))-start:0;
 useEffect(()=>{if(!playing)return;const id=setInterval(()=>setCursor(v=>{if(v>=end){setPlaying(false);return end}return Math.min(end,v+.5)}),100);return()=>clearInterval(id)},[playing,end]);
 if(error)return <Empty icon={Route} title="No recorded flight available">{error}</Empty>;
 if(!run)return <Empty icon={Route} title="Loading recorded flight">Reading actual ArduPilot simulator telemetry…</Empty>;
 const drones=run.tracks.map((track,i)=>{const visited=track.filter(p=>p.time<=start+cursor&&p.gps_fix>=3),row=visited.at(-1)||track.find(p=>p.gps_fix>=3)||track[0];return {id:`sitl-${i+1}`,name:`SITL Sentinel ${i+1}`,color:COLORS[i%COLORS.length],source:'Recorded ArduPilot SITL',online:visited.length>0,telemetry:{...row,speed_mps:0,battery_pct:0,heading_deg:0},track:visited.map(p=>[p.lat,p.lon])}});
 const chart=run.tracks.map((track,i)=>({color:COLORS[i%COLORS.length],points:track.map(p=>`${(p.time-start)/end*1000},${175-p.altitude_m/40*160}`).join(' ')}));
 return <div className="replay-workspace"><div className="section-heading"><h2>Recorded autopilot validation</h2><Badge tone={run.report.passed?'green':'amber'}>{run.report.passed?`${run.tracks.length} / ${run.tracks.length} passed`:'Review failures'}</Badge></div><p className="section-description">Actual ArduCopter 4.7.2 telemetry from {run.tracks.length} independent virtual aircraft. Scrub through takeoff, planned routes, pause/resume and automatic return. Generic quad dynamics; the custom 750 mm frame is not modelled.</p>
 <div className="replay-summary">{run.report.vehicles.map(v=><article key={v.drone_id}><h3>{v.drone_id.toUpperCase()}<Badge tone={v.passed?'green':'amber'}>{v.passed?'Passed':'Failed'}</Badge></h3><dl><div><dt>Peak altitude</dt><dd>{v.max_altitude_m??'—'} m</dd></div><div><dt>Landing error</dt><dd>{v.landing_error_m??'—'} m</dd></div><div><dt>Recorded packets</dt><dd>{v.telemetry_packets??0}</dd></div></dl>{v.error&&<p className="error-message">{v.error}</p>}</article>)}</div>
 <div className="replay-controls"><button className="button primary" onClick={()=>{if(cursor>=end)setCursor(0);setPlaying(!playing)}}>{playing?<Pause size={15}/>:<Play size={15}/>} {playing?'Pause replay':'Play replay'}</button><label>Recorded time<input aria-label="Flight replay time" type="range" min="0" max={end} step=".25" value={cursor} onChange={e=>{setCursor(Number(e.target.value));setPlaying(false)}}/></label><b>{cursor.toFixed(1)} / {end.toFixed(1)} s</b></div>
 <div className="replay-map"><MapView state={{mission:run.report.mission,drones,mode:'sitl'}} selected={selected} onSelect={setSelected} findings={[]} onFinding={()=>{}}/></div>
 <div className="replay-chart"><div className="section-heading"><h3>Relative altitude / metres</h3><small>Recorded wall time · simulator ran at 4×</small></div><svg viewBox="0 0 1000 200" role="img" aria-label="Recorded altitude traces for three SITL aircraft"><text x="0" y="12" fill="#aeaeae" fontSize="11">40</text><text x="0" y="92" fill="#aeaeae" fontSize="11">20</text><text x="0" y="172" fill="#aeaeae" fontSize="11">0</text><path d="M0 15H1000M0 95H1000M0 175H1000" stroke="#454545" fill="none"/>{chart.map((line,i)=><polyline key={i} points={line.points} stroke={line.color} strokeWidth="2.5" fill="none"/>)}<path d={`M${cursor/end*1000} 0V190`} stroke="#d3d3d3" strokeWidth="2"/></svg></div><p className="muted">Map cells show the uploaded plan. Tracks and altitude use recorded MAVLink positions; map tracks omit samples before GPS fix. These runs do not validate physical thrust, RF range, thermal detection or navigation without GPS.</p></div>
}
function FollowFleet({enabled,fleet,selected}){const map=useMap();const key=fleet.map(d=>`${d.id}:${d.telemetry.lat}:${d.telemetry.lon}`).join('|');useEffect(()=>{if(!enabled||!fleet.length)return;if(selected==='ALL'){map.fitBounds(fleet.map(d=>[d.telemetry.lat,d.telemetry.lon]),{padding:[70,70],maxZoom:19,animate:false})}else{const d=fleet.find(d=>d.id===selected);if(d)map.panTo([d.telemetry.lat,d.telemetry.lon],{animate:false})}},[enabled,selected,key,map]);return null}
function OriginalWorkspace({state,selected,onSelect,onPage,onPlanner,onSensors,onFinding,onChange,notify,connected,page='home',children}){
 const [target,setTarget]=useState('ALL'),[fleetQuery,setFleetQuery]=useState(''),[drawing,setDrawing]=useState(false),[boundary,setBoundary]=useState([]),[follow,setFollow]=useState(false);
 const [planType,setPlanType]=useState('area'),[speed,setSpeed]=useState(5),[altitude,setAltitude]=useState(5*.3048),[spacing,setSpacing]=useState(55),[layer,setLayer]=useState(5*.3048),[stagger,setStagger]=useState(5);
 const [previewPlan,setPreviewPlan]=useState(null);
 const [missionStartTarget,setMissionStartTarget]=useState(null);
 const [drawer,setDrawer]=useState(null);
 const [confirmPrompt,setConfirmPrompt]=useState(null);
 const [confirmBusy,setConfirmBusy]=useState(false);
 useEffect(()=>{setConfirmPrompt(null)},[connected,target,page]);
 const mission=state.mission,recovery=mission?.recovery||{};
 const controlFleet=[...state.drones,...Object.entries(state.hardware?.agents||{}).filter(([id])=>!state.drones.some(d=>d.id===id)).map(([id,a])=>({id,name:a.name||id,join_order:a.join_order,joined_at:a.joined_at,fleet_number:a.fleet_number,agent_update_status:a.agent_update_status,color:'#aaa',online:!!a.online,health:a.online?'FC connected · waiting for position':'offline',telemetry:{mode:a.mode||'UNKNOWN',armed:!!a.armed,altitude_m:a.altitude_m??null,speed_mps:a.speed_mps??null,battery_pct:a.battery_pct??null,gps_sats:a.gps_sats??null,gps_fix:a.gps_fix??0,voltage_v:a.voltage_v??null,current_a:a.current_a??null,heading_deg:a.heading_deg??null,roll_deg:a.roll_deg??null,pitch_deg:a.pitch_deg??null,rc:a.rc,telemetry_fresh:a.telemetry_fresh},links:{mqtt:{healthy:!!a.online},radio:{healthy:false}}}))].map(d=>{const a=state.hardware?.agents?.[d.id];if(!a?.online)return d;const fields=['altitude_m','speed_mps','battery_pct','voltage_v','current_a','heading_deg','gps_sats','gps_fix','roll_deg','pitch_deg','rc'];return {...d,name:a.name||d.name,fleet_number:a.fleet_number,agent_update_status:a.agent_update_status,online:!!a.fc_connected,health:a.navigation?.valid?'FC connected':'FC connected · waiting for position',telemetry:{...d.telemetry,...Object.fromEntries(fields.map(k=>[k,a[k]??null]))},links:{...d.links,mqtt:{...d.links.mqtt,healthy:true}}}}).sort((a,b)=>(a.fleet_number??Infinity)-(b.fleet_number??Infinity)||(a.join_order??Infinity)-(b.join_order??Infinity));
 useEffect(()=>{if(target!=='ALL'&&!controlFleet.some(d=>d.id===target))setTarget('ALL')},[target,controlFleet.map(d=>d.id).join('|')]);
 const visibleFleet=controlFleet.filter(d=>`${d.id} ${d.name}`.toLowerCase().includes(fleetQuery.toLowerCase()));
 const defaults=()=>({boundary,spacing_m:Number(spacing),altitude_m:Number(altitude),speed_mps:Number(speed),altitude_step_m:Number(layer),stagger_s:Number(stagger)});
 const choose=id=>{setTarget(id);if(id!=='ALL')onSelect(id)};
 async function send(payload){const r=await api('/api/simulation/command',payload);await onChange();return r}
 async function action(a){try{await api('/api/mission/action',{action:a});await onChange()}catch(e){notify(e.message)}}
 const draft={boundary,planType,drawing,speed,altitude,spacing,layer,stagger};
 function updateDraft(patch){const setters={boundary:setBoundary,planType:setPlanType,drawing:setDrawing,speed:setSpeed,altitude:setAltitude,spacing:setSpacing,layer:setLayer,stagger:setStagger};for(const [key,value] of Object.entries(patch))setters[key]?.(value)}
 function mapPoint(points){try{setBoundary(appendDraftPoint(boundary,points.at(-1),planType))}catch(e){notify(e.message)}}
 const affected=(recovery.awaiting_confirmation?.length||0)+(recovery.excluded_ids?.length||0);
 const onlineCount=state.connected_drone_count??controlFleet.filter(d=>d.online).length;
 const pendingDetections=(state.detections||[]).filter(d=>d.status==='new').length;
 const activeDrone=(target!=='ALL'?controlFleet.find(d=>d.id===target):null)||controlFleet.find(d=>d.id===selected)||controlFleet.find(d=>d.online)||controlFleet[0]||null;
 const physical=state.mode==='monitor';

 function toggleDrawer(name){setDrawer(prev=>prev===name?null:name)}

 async function runQuickAction(kind){
  setConfirmBusy(true);
  try{
   if(!connected)throw Error('Reconnect to mission control before sending commands');
   if(physical&&!state.hardware_commands_enabled)throw Error('Hardware command channel is unavailable');
   if(physical){
    const extra=kind==='land'?{landing_area_clear:true}:kind==='takeoff'?{altitude_m:Number(altitude)}:{};
    const r=await api('/api/hardware/action',{action:kind,target,...extra});
    notify(`${kind.toUpperCase()} queued for ${(r.targets||[]).join(', ')||'fleet'}.`);
   }else{
    if(kind==='hold'||kind==='resume'){
     if(mission&&['active','paused'].includes(mission.status)){
      await api('/api/mission/action',{action:kind==='hold'?'pause':'resume'});
     }else{
      await api('/api/simulation/command',{command:'set-mode',target,mode:kind==='hold'?'LOITER':'AUTO'});
     }
    }else if(kind==='land'){
     await api('/api/simulation/command',{command:'land',target,landing_area_clear:true});
    }else if(kind==='rtl'){
     if(mission&&['active','paused'].includes(mission.status)){
      await api('/api/mission/action',{action:'return'});
     }else{
      await api('/api/simulation/command',{command:'rtl',target});
     }
    }else if(kind==='takeoff'){
     await api('/api/simulation/command',{command:'takeoff',target,altitude_m:Number(altitude)});
    }
    await onChange();
    notify(`${kind.toUpperCase()} acknowledged.`);
   }
   setConfirmPrompt(null);
  }catch(e){
   notify(e.message);
   setConfirmPrompt(null);
  }finally{
   setConfirmBusy(false);
  }
 }

 function askConfirm(kind){
  const scopeLabel=target==='ALL'?'all connected aircraft':(activeDrone?.name||target);
  const meta={
   takeoff:{title:`Arm and take off (${scopeLabel})`,subtitle:`Climb to ${(Number(altitude)/.3048).toFixed(1)} ft in GUIDED mode.`,action:()=>runQuickAction('takeoff')},
   land:{title:`Land ${scopeLabel} at current position`,subtitle:'Confirm ground landing area is clear before sliding.',action:()=>runQuickAction('land')},
   rtl:{title:`Return to launch (${scopeLabel})`,subtitle:'Command RTL and abort active search sweep.',action:()=>runQuickAction('rtl')},
   hold:{title:`Hold position (${scopeLabel})`,subtitle:'Pause active sweep and switch aircraft to LOITER/HOLD.',action:()=>runQuickAction('hold')},
   resume:{title:`Resume mission (${scopeLabel})`,subtitle:'Continue autonomous search from the current waypoint.',action:()=>runQuickAction('resume')},
  }[kind];
  if(meta)setConfirmPrompt(meta);
 }

 const t=activeDrone?.telemetry||{};
 const drawerTitles={fleet:'Fleet Status',plan:'Search Planner',actions:'Flight Deck & Safety'};

 return <div className="app-shell-full">
  <header className="topbar qgc-topbar">
   <button className="topbar-brand" onClick={()=>onPage('home')}>
    <ShieldCheck size={22}/>
    <div>
     <h1>ApexSentinel<span>.SWARM</span></h1>
     <p>{state.mode==='simulation'?'SIMULATION · 4×':physical?'HARDWARE MONITOR':state.mode.toUpperCase()}</p>
    </div>
   </button>

   <nav aria-label="Workspace navigation" className="topbar-nav">
    {navItems.map(([id,Icon,label])=><button key={id} aria-label={label} className={id===page?'active':''} aria-current={id===page?'page':undefined} onClick={()=>onPage(id)}><Icon size={15}/><span>{label}</span>{id==='detections'&&pendingDetections>0&&<em className="nav-count">{pendingDetections}</em>}{id==='recovery'&&affected>0&&<em className="nav-count warn">{affected}</em>}</button>)}
   </nav>

   <div className="topbar-status">
    <span className="badge amber">{page==='replay'?'SITL · RECORDED':state.mode==='simulation'?'SIM · 4×':state.mode.toUpperCase()}</span>
   </div>
  </header>
  {!connected&&<div className="original-recovery-banner" role="status"><WifiOff size={16}/>GCS connection lost. Telemetry may be stale; commands are unavailable.</div>}
  {affected>0&&<button className="original-recovery-banner" onClick={()=>onPage('recovery')}><AlertTriangle size={17}/>{recovery.awaiting_confirmation?.length?'Contact lost — search held for clearance':recovery.blocked_reason?'Recovery blocked — review unassigned cells':`${recovery.excluded_ids?.length} aircraft left search · coverage recovery revision ${recovery.revision||0}`}<ChevronRight size={17}/></button>}

  <div className={`fly-stage ${page==='home'?'':'hidden'}`}>
   <div className="fly-map-canvas">
    <MapView state={state} selected={selected} onSelect={choose} findings={state.detections} onFinding={onFinding} planning={drawing} draftType={planType} plan={previewPlan} draftVisible={boundary.length>0&&!previewPlan} setOutlineBoundary={points=>{if(points.length<3||points.length>64){notify('Trace a closed outline with at least three corners; review the boundary before allocating.');return}setBoundary(points);setDrawing(false)}} setBoxBoundary={setBoundary} showFleetWhilePlanning boundary={boundary} setBoundary={mapPoint} follow={follow} followTarget={target}/>
   </div>

   <aside className="hud-left-rail" aria-label="Fly tools">
    <button className={drawer==='fleet'?'active':''} onClick={()=>toggleDrawer('fleet')} title="Fleet status and drone list"><Radio size={19}/><span>Fleet</span></button>
    <button className={drawer==='plan'?'active':''} onClick={()=>toggleDrawer('plan')} title="Search boundary and mission planner"><Compass size={19}/><span>Plan</span></button>
    <button disabled={!connected||!controlFleet.length} onClick={()=>askConfirm('takeoff')} title="Arm and takeoff"><PlaneTakeoff size={19}/><span>Takeoff</span></button>
    <button disabled={!connected||!controlFleet.length} onClick={()=>askConfirm('land')} title="Land at current position"><ArrowDown size={19}/><span>Land</span></button>
    <button disabled={!connected||!controlFleet.length} onClick={()=>askConfirm('rtl')} title="Return to launch"><RotateCcw size={19}/><span>Return</span></button>
    <button disabled={!connected||!controlFleet.length} onClick={()=>askConfirm(mission?.status==='paused'?'resume':'hold')} title={mission?.status==='paused'?'Resume mission':'Hold position'}>{mission?.status==='paused'?<Play size={19}/>:<Pause size={19}/> }<span>{mission?.status==='paused'?'Resume':'Hold'}</span></button>
    <button className={drawer==='actions'?'active':''} onClick={()=>toggleDrawer('actions')} title="Full flight deck, indoor bench, RC and servo"><Sliders size={19}/><span>Actions</span></button>
   </aside>

   <aside className={`hud-drawer ${drawer?'':'hidden'}`} aria-label={drawerTitles[drawer]||'Panel'}>
    <header className="hud-drawer-head">
     <h3>{drawerTitles[drawer]||'Controls'}</h3>
     <button className="icon-button" aria-label="Close drawer" onClick={()=>setDrawer(null)}><X size={18}/></button>
    </header>
    <div className="hud-drawer-body">
     <div className={drawer==='fleet'?'':'hidden'}>
      <section className="original-fleet">
       <div className="section-heading"><h3>Connected fleet</h3><small>{onlineCount} / {controlFleet.length}</small></div>
       {controlFleet.length>4&&<input className="fleet-search" aria-label="Find aircraft" placeholder="Find aircraft by name or ID…" value={fleetQuery} onChange={e=>setFleetQuery(e.target.value)}/>}
       {visibleFleet.map(d=><button className={`original-unit ${target===d.id||target==='ALL'?'selected':''}`} style={{'--unit-color':d.color}} key={d.id} onClick={()=>choose(d.id)}><div><b>{d.name}</b><span className="badge">{d.mission_state==='unavailable'?'UNAVAILABLE':d.telemetry.mode}</span><small>{d.telemetry.armed?'ARMED':'DISARMED'}</small></div><dl><div><dt>ALT REL</dt><dd>{d.telemetry.altitude_m==null?'—':(d.telemetry.altitude_m/.3048).toFixed(1)+' ft'}</dd></div><div><dt>SPEED</dt><dd>{d.telemetry.speed_mps==null?'—':d.telemetry.speed_mps.toFixed(1)+' m/s'}</dd></div><div><dt>BATTERY</dt><dd>{d.telemetry.battery_pct==null?'—':Math.round(d.telemetry.battery_pct)+'%'}</dd></div><div><dt>GPS SATS</dt><dd>{d.telemetry.gps_sats??'—'}</dd></div><div><dt>VOLTAGE</dt><dd>{d.telemetry.voltage_v==null?'—':d.telemetry.voltage_v.toFixed(2)+' V'}</dd></div><div><dt>CURRENT</dt><dd>{d.telemetry.current_a==null?'—':d.telemetry.current_a.toFixed(2)+' A'}</dd></div><div><dt>HEADING</dt><dd>{d.telemetry.heading_deg==null?'—':Math.round(d.telemetry.heading_deg)+'°'}</dd></div><div><dt>GPS FIX</dt><dd>{d.telemetry.gps_fix==null?'—':(['No GPS','No fix','2D','3D','DGPS','RTK float','RTK fixed'][d.telemetry.gps_fix]||d.telemetry.gps_fix)}</dd></div></dl><p><span className={d.links.mqtt.healthy?'good':'warn'}>IP {d.links.mqtt.healthy?'online':'stale'}</span><span className={d.links.radio.healthy?'good':'warn'}>RF {d.links.radio.healthy?'online':'stale'}</span><span>{d.telemetry.gps_fix<3?(d.health+' · GPS unavailable'):d.health}</span></p>{d.agent_update_status&&<p className="deck-hint">Pi script: {d.agent_update_status==='current'?'up to date':d.agent_update_status==='update-required'?'update required':'offline · version unverified'}</p>}</button>)}
       {controlFleet.length>0&&!visibleFleet.length&&<p className="deck-hint">No matching aircraft.</p>}
       {!controlFleet.length&&<div className="dash-empty-card"><Radio size={20}/><div><strong>Awaiting registered telemetry</strong><p className="deck-hint">Connect a companion agent or switch to simulation mode.</p><div className="deck-row"><button className="button small" onClick={()=>onPage('connections')}>Connections</button><button className="button small" onClick={()=>onPage('docker-logs')}>Docker logs</button></div></div></div>}
      </section>
      <div className="hud-drawer-links">
       <button className="button small" onClick={()=>onPage('recovery')}>Recovery{affected>0?` (${affected})`:''}</button>
       <button className="button small" onClick={()=>onPage('navigation')}>Nav lab</button>
       <button className="button small" onClick={()=>onPlanner(defaults())}>Modal planner</button>
      </div>
     </div>
     <div className={drawer==='plan'?'':'hidden'}>
      <div className="original-start-control" ref={setMissionStartTarget}/>
      <ClassicMissionPlanner startTarget={missionStartTarget} state={state} target={target} draft={draft} onDraft={updateDraft} onChange={onChange} notify={notify} connected={connected} onPreview={setPreviewPlan}/>
     </div>
     <div className={drawer==='actions'?'':'hidden'}>
      <FlightDeck follow={follow} onFollow={()=>setFollow(!follow)} state={state} target={target} onSend={send} onPlanner={()=>onPlanner(defaults())} connected={connected} context={page} onMissionAction={()=>action(mission?.status==='paused'?'resume':'pause')}/>
     </div>
    </div>
   </aside>

   {confirmPrompt&&<div className="hud-confirm-anchor"><ConfirmationSlider prompt={confirmPrompt} busy={confirmBusy} onConfirm={confirmPrompt.action} onCancel={()=>setConfirmPrompt(null)}/></div>}

   <div className="hud-right-top">
    <AttitudeCompass rollDeg={t.roll_deg} pitchDeg={t.pitch_deg} headingDeg={t.heading_deg} valid={Boolean(activeDrone?.online)}/>
   </div>

   <aside className="hud-right-drones" aria-label="Drones telemetry">
    <header className="hud-right-drones-head">
     <div>
      <h3>Drones</h3>
      <small>{onlineCount} / {controlFleet.length} connected</small>
     </div>
     <div className="hud-right-drones-actions">
      <button className={`button small ${target==='ALL'?'primary':''}`} onClick={()=>choose('ALL')}>ALL</button>
      <button className={`button small ${follow?'primary':''}`} aria-pressed={follow} onClick={()=>setFollow(!follow)}>{follow?'Follow ON':'Follow OFF'}</button>
     </div>
    </header>
    {controlFleet.length>4&&<input className="fleet-search" aria-label="Filter drones" placeholder="Search drone name or ID…" value={fleetQuery} onChange={e=>setFleetQuery(e.target.value)}/>}
    <div className="hud-right-drones-list">
     {visibleFleet.length?visibleFleet.map(d=>{
      const dt=d.telemetry||{};
      const isSelected=target===d.id||(target==='ALL'&&activeDrone?.id===d.id);
      const isFollowing=follow&&(target===d.id||target==='ALL');
      const fixName=dt.gps_fix==null?'—':(['No GPS','No fix','2D','3D','DGPS','RTK float','RTK fixed'][dt.gps_fix]||dt.gps_fix);
      return <article key={d.id} className={`hud-drone-card ${isSelected?'selected':''}`} style={{'--unit-color':d.color}} onClick={()=>choose(d.id)}>
       <div className="hud-drone-head">
        <div>
         <strong>{d.name}</strong>
         <small>{d.id.toUpperCase()} · {d.mission_state==='unavailable'?'UNAVAILABLE':(dt.mode||'UNKNOWN')} · {dt.armed?'ARMED':'DISARMED'}</small>
        </div>
        <button type="button" className={`button small ${isFollowing?'primary':''}`} aria-pressed={isFollowing} onClick={e=>{e.stopPropagation();if(target!==d.id){choose(d.id);setFollow(true)}else{setFollow(!follow)}}}>{isFollowing?'Following':'Follow'}</button>
       </div>
       <dl className="hud-drone-grid">
        <div><dt>ALTITUDE</dt><dd>{dt.altitude_m==null?'—':`${dt.altitude_m.toFixed(1)} m`}</dd></div>
        <div><dt>GPS SATS</dt><dd>{dt.gps_sats??'—'} <small>({fixName})</small></dd></div>
        <div><dt>SPEED</dt><dd>{dt.speed_mps==null?'—':`${dt.speed_mps.toFixed(1)} m/s`}</dd></div>
        <div><dt>VOLT / BAT</dt><dd>{dt.voltage_v==null?'—':`${dt.voltage_v.toFixed(1)} V`} · {dt.battery_pct==null?'—':`${Math.round(dt.battery_pct)}%`}</dd></div>
        <div className="span-2"><dt>GPS</dt><dd>{d.map_position_valid!==false&&Number.isFinite(dt.lat)&&Number.isFinite(dt.lon)?`${dt.lat.toFixed(5)}, ${dt.lon.toFixed(5)}`:'Awaiting fix'}</dd></div>
       </dl>
      </article>;
     }):<div className="dash-empty-card"><Radio size={18}/><div><strong>{controlFleet.length?'No matching drones':'Awaiting drones'}</strong><p className="deck-hint">Drone 1, 2, 3… altitude (m), GPS satellites, speed, voltage and coordinates appear here once connected.</p></div></div>}
    </div>
    <footer className="hud-right-drones-foot">
     <button className="button small" onClick={()=>onPlanner(defaults())}><Plus size={14}/>Mission</button>
     <a className="button small" href="/api/export/handover.json" download><Download size={14}/>Handover</a>
    </footer>
   </aside>

   <div className="hud-bottom-left">
    <VideoSwitcher drone={activeDrone} mode={state.mode} onExpand={onSensors} onCameras={()=>onPage('cameras')}/>
   </div>
  </div>

  {page!=='home'&&<main className="full-page"><div className="original-content">{children}</div></main>}
 </div>;
}

export default function App(){
 const [state,setState]=useState(null),[connected,setConnected]=useState(false),[page,setPage]=useState(()=>navItems.some(n=>n[0]===window.location.hash.slice(1))?window.location.hash.slice(1):'home'),[selected,setSelected]=useState(null),[finding,setFinding]=useState(null),[planner,setPlanner]=useState(false),[sensors,setSensors]=useState(false),[query,setQuery]=useState(''),[filter,setFilter]=useState('all'),[toast,setToast]=useState(null),[error,setError]=useState(null),[busy,setBusy]=useState(false);
 const latestSnapshot=useRef(-Infinity);
 const notify=message=>setToast(message);
 function acceptSnapshot(s){if(!Number.isFinite(s?.server_time)||!Array.isArray(s.drones))throw Error('Invalid mission control state');if(s.server_time<latestSnapshot.current)return;latestSnapshot.current=s.server_time;setState({...s,drones:s.drones.map((d,i)=>({...d,color:COLORS[i%COLORS.length]}))});setError(null)}
 async function refresh(){const s=await api('/api/state',undefined,'GET');acceptSnapshot(s);return s}
 useEffect(()=>subscribeState(io({transports:['websocket','polling']}),{onConnected:setConnected,onError:e=>setError(e.message),onState:acceptSnapshot}),[]);
 useEffect(()=>{if(!toast)return;const id=setTimeout(()=>setToast(null),4500);return()=>clearTimeout(id)},[toast]);
 async function execute(fn,success){setBusy(true);try{await fn();await refresh();if(success)notify(success)}catch(e){notify(e.message)}finally{setBusy(false)}}
 const findings=useMemo(()=>state?.detections.filter(d=>(filter==='all'||(filter==='people'?['person','survivor'].includes(d.kind):filter==='hazards'?!['person','survivor'].includes(d.kind):d.status==='new'))&&(`${prettyKind(d)} ${d.drone_id} ${d.status}`).toLowerCase().includes(query.toLowerCase()))||[],[state,query,filter]);
 const activeFinding=state?.detections.find(d=>d.id===finding);const drone=state?.drones.find(d=>d.id===selected)||state?.drones[0];const mission=state?.mission;
 if(!state)return <div className="loading-screen"><Crosshair size={42}/><h1>ApexSentinel</h1><p>{error||'Connecting to mission control…'}</p>{error&&<button className="button primary" onClick={()=>refresh().catch(e=>setError(e.message))}>Reconnect</button>}</div>;
 const dialogs=<>{planner&&<MissionPlanner defaults={typeof planner==='object'?planner:{}} state={state} onClose={()=>setPlanner(false)} onChange={refresh} notify={notify}/>}{activeFinding&&<Review d={activeFinding} onClose={()=>setFinding(null)} onChange={refresh}/>}{sensors&&drone&&<Sensors drone={drone} mode={state.mode} onClose={()=>setSensors(false)}/>} {toast&&<div className="toast" role="status">{toast}<IconButton label="Dismiss notification" onClick={()=>setToast(null)}><X size={15}/></IconButton></div>}</>;
 const content=(
  <section className="data-workspace">
   {page==='cameras'&&<CameraWall state={state}/>}
   {page==='replay'&&<FlightReplay/>}
   {page==='navigation'&&<NavigationLab state={state} onResume={async()=>{await api('/api/mission/action',{action:'resume'});await refresh();notify('GPS-valid scenario resumed.')}} onFault={async data=>{await api('/api/simulation/navigation',data);await refresh();notify(data.enabled?'GPS outage injected. Position is now estimated from motion.':'GPS restored. Review held missions before resuming.')}}/>}
   {page==='recovery'&&<RecoveryPanel state={state} Modal={Modal} onRetry={async()=>{await api('/api/simulation/replan',{});await refresh();notify('Remaining fleet re-evaluated.')}} onEvent={async data=>{await api('/api/simulation/aircraft-event',data);await refresh();notify('Recovery state updated.')}}/>}
   {page==='detections'&&<><div className="data-toolbar"><div className="search-field"><Search size={16}/><input aria-label="Search findings" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search class, aircraft or review state…"/></div><select aria-label="Filter findings" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">All findings</option><option value="people">People</option><option value="hazards">Hazards</option><option value="new">Unreviewed</option></select><a className="button" href="/api/export/report.csv" download><Download size={15}/>Findings CSV</a><a className="button" href="/api/export/geojson" download><FileJson size={15}/>GeoJSON</a></div><div className="detection-grid">{findings.map(d=><article className="finding-record" key={d.id}><DetectionCard d={d} onClick={()=>setFinding(d.id)}/><dl><div><dt>Location</dt><dd>{d.lat!==null?`${d.lat.toFixed(5)}, ${d.lon.toFixed(5)}`:'Not geolocated'}</dd></div><div><dt>Uncertainty</dt><dd>{d.uncertainty_m!==null?`± ${d.uncertainty_m} m`:'Unknown'}</dd></div></dl><button className="button full" onClick={()=>setFinding(d.id)}>Review finding <ChevronRight size={15}/></button></article>)}</div>{!findings.length&&<Empty title="No matching findings">Change the filter or wait for a new detection.</Empty>}</>}
   {page==='docker-logs'&&<DockerLogs/>}
   {page==='log'&&<><div className="section-heading"><h2>Persistent incident record</h2><a className="button" href="/api/export/handover.json" download><Download size={15}/>Export handover</a></div><div className="log-table"><div className="log-row heading"><span>Time</span><span>Event</span><span>Details</span></div>{state.audit.map(e=><div className="log-row" key={e.id}><time>{at(e.timestamp)}</time><Badge tone={e.level==='warning'?'amber':'neutral'}>{e.kind}</Badge><span>{e.message}</span></div>)}</div></>}
   {page==='connections'&&<><div className="section-heading"><h2>Communication resilience</h2><Badge tone={state.mode==='simulation'?'amber':'blue'}>{state.mode==='simulation'?'Virtual fault injection':'Telemetry input status'}</Badge></div><p className="section-description">Each path tracks its own last-received packet. A healthy RF link preserves compact telemetry when the primary network drops. Both paths can still fail.</p><div className="link-grid">{state.drones.map(d=><article className="link-unit" key={d.id}><div className="section-heading"><h3>{d.name}</h3><Badge tone={d.online?'green':'amber'}>{d.health}</Badge></div>{['mqtt','radio'].map(path=><div className="link-row" key={path}><span>{path==='mqtt'?<Wifi size={18}/>:<Radio size={18}/>}<b>{path==='mqtt'?'MQTT / IP':'Dedicated RF'}</b><small>{d.links[path].healthy?'Receiving':'No fresh packets'} / {d.links[path].age_s>999?'—':d.links[path].age_s+' s'}</small></span><button className={`button small ${state.faults[d.id]?.[path]?'primary':''}`} disabled={busy||state.mode!=='simulation'} onClick={()=>execute(()=>api('/api/simulation/fault',{drone_id:d.id,path,enabled:!state.faults[d.id]?.[path]}),'Link scenario updated.')}>{state.faults[d.id]?.[path]?'Restore':'Interrupt'}</button></div>)}</article>)}</div><div className="notice"><ShieldCheck size={20}/><span>{state.hardware_commands_enabled?'Signed physical mission control is enabled. Review each agent’s readiness in the flight deck.':'Physical control is awaiting setup. MQTT, RF and C12 telemetry adapters remain available.'}</span></div></>}
  </section>
 );
 function navigate(id){setPage(id);window.history.replaceState(null,'','#'+id)}
 return <><OriginalWorkspace state={state} selected={selected} onSelect={setSelected} onPage={navigate} page={page} onPlanner={setPlanner} onSensors={()=>setSensors(true)} onFinding={setFinding} onChange={refresh} notify={notify} connected={connected}>{content}</OriginalWorkspace>{dialogs}</>;
}
