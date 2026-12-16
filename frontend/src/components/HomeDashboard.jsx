import React from 'react';
import {
 Activity,
 AlertTriangle,
 ArrowUpRight,
 Battery,
 Camera,
 Download,
 MapPinned,
 Navigation,
 Plus,
 Radio,
 Route,
 Satellite,
 ScanEye,
 ShieldCheck,
 Terminal,
 Wifi,
} from 'lucide-react';

const at=t=>new Date(typeof t==='number'?t*1000:t).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit',second:'2-digit'});

export default function HomeDashboard({state,fleet,onlineCount,affected,onPage,onPlanner,onSensors}){
 const mission=state.mission;
 const detections=state.detections||[];
 const newDetections=detections.filter(d=>d.status==='new').length;
 const confirmedDetections=detections.filter(d=>d.status==='confirmed').length;
 const recentAudit=(state.audit||[]).slice(0,5);
 const mqttHealthy=fleet.filter(d=>d.links?.mqtt?.healthy).length;
 const rfHealthy=fleet.filter(d=>d.links?.radio?.healthy).length;

 const modules=[
  {id:'control',icon:MapPinned,title:'Mission control',meta:mission?`${mission.status} · ${(mission.coverage_pct||0).toFixed(0)}%`:'Map & flight deck',desc:'Interactive satellite map, boundary drawing, grid planner, and live aircraft commands.'},
  {id:'cameras',icon:Camera,title:'Cameras',meta:`${onlineCount} active`,desc:'Live RGB and thermal camera previews with frame-age and inference indicators.'},
  {id:'detections',icon:ScanEye,title:'Detections',meta:`${newDetections} new · ${confirmedDetections} confirmed`,desc:'Review person and hotspot candidates, record notes, and export CSV/GeoJSON.'},
  {id:'docker-logs',icon:Terminal,title:'Docker logs',meta:'gcs · mqtt · init',desc:'Live container stdout, stderr, initialization, and Mosquitto broker logs.'},
  {id:'connections',icon:Radio,title:'Connections',meta:`MQTT ${state.connections?.mqtt||'—'}`,desc:'Inspect primary IP/MQTT and dedicated RF link freshness or inject link faults.'},
  {id:'recovery',icon:ShieldCheck,title:'Fleet recovery',meta:affected>0?`${affected} alert`:'Nominal',desc:'Handle unavailable aircraft, contact-loss holds, and pending-cell handovers.'},
  {id:'replay',icon:Route,title:'Flight replay',meta:'SITL tracks',desc:'Play and scrub recorded ArduCopter 4.7.2 tracks and altitude traces.'},
  {id:'navigation',icon:Navigation,title:'Navigation lab',meta:'GPS loss',desc:'Exercise bounded dead reckoning during simulated GPS outages and log replay.'},
  {id:'log',icon:Activity,title:'Mission log',meta:`${state.audit?.length||0} events`,desc:'Persistent incident audit trail and full JSON handover export.'},
 ];

 return <div className="home-dashboard">
  <header className="home-hero">
   <div>
    <span className="eyebrow">APEXSENTINEL · GROUND CONTROL HOME</span>
    <h2>Operations Dashboard</h2>
    <p>Monitor fleet readiness, plan search sectors, inspect live telemetry & cameras, and review container logs from one workspace.</p>
   </div>
   <div className="home-hero-actions">
    <button className="button primary" onClick={()=>onPage('control')}><MapPinned size={16}/>Open Mission map</button>
    <button className="button" onClick={onPlanner}><Plus size={16}/>New mission</button>
    <a className="button" href="/api/export/handover.json" download><Download size={16}/>Handover JSON</a>
   </div>
  </header>

  <section className="home-kpis" aria-label="System summary">
   <article className="home-kpi-card">
    <span className="eyebrow">CONNECTED FLEET</span>
    <strong>{onlineCount}<small> / {fleet.length} registered</small></strong>
    <p>{state.mode==='simulation'?'4× virtual scenario fleet':'Live hardware monitoring mode'}</p>
   </article>
   <article className="home-kpi-card">
    <span className="eyebrow">ACTIVE MISSION</span>
    <strong>{mission?`${(mission.coverage_pct||0).toFixed(1)}%`:'Idle'}<small>{mission?` · ${mission.status}`:' · no plan'}</small></strong>
    <p>{mission?`${mission.name} (${mission.cells?.length||0} cells)`:'Create a search area or import KML/GeoJSON'}</p>
   </article>
   <article className="home-kpi-card">
    <span className="eyebrow">TELEMETRY LINKS</span>
    <strong>IP {mqttHealthy} · RF {rfHealthy}</strong>
    <p>Broker: {state.connections?.mqtt||'disconnected'} · Radio: {state.connections?.radio||'awaiting'}</p>
   </article>
   <article className="home-kpi-card">
    <span className="eyebrow">DETECTIONS & ALERTS</span>
    <strong>{detections.length}<small> findings · {affected} recovery</small></strong>
    <p>{newDetections>0?`${newDetections} candidate(s) awaiting operator review`:'No unreviewed detections'}</p>
   </article>
  </section>

  <div className="home-columns">
   <section className="home-section">
    <div className="section-heading">
     <h3>Workspaces</h3>
     <span className="muted">Select any module to open full view</span>
    </div>
    <div className="home-module-grid">
     {modules.map(m=>{
      const Icon=m.icon;
      return <button key={m.id} className="home-module-card" onClick={()=>onPage(m.id)}>
       <div className="home-module-top">
        <span className="home-module-icon"><Icon size={18}/></span>
        <span className="badge">{m.meta}</span>
       </div>
       <strong>{m.title}</strong>
       <p>{m.desc}</p>
       <span className="home-module-link">Open <ArrowUpRight size={14}/></span>
      </button>;
     })}
    </div>
   </section>

   <aside className="home-side">
    <section className="home-panel">
     <div className="section-heading">
      <h3>Fleet overview</h3>
      <button className="text-button" onClick={()=>onPage('control')}>Open flight deck <ArrowUpRight size={14}/></button>
     </div>
     {fleet.length?<div className="home-fleet-list">
      {fleet.map(d=><article key={d.id} className="home-aircraft-card" style={{'--unit-color':d.color}}>
       <div className="home-aircraft-head">
        <div>
         <strong>{d.name}</strong>
         <small>{d.id.toUpperCase()} · {d.telemetry.mode}</small>
        </div>
        <span className="badge">{d.telemetry.armed?'ARMED':'DISARMED'}</span>
       </div>
       <div className="home-aircraft-metrics">
        <span><Battery size={14}/> {d.telemetry.battery_pct==null?'—':`${Math.round(d.telemetry.battery_pct)}%`}</span>
        <span>ALT {d.telemetry.altitude_m==null?'—':`${(d.telemetry.altitude_m/.3048).toFixed(1)} ft`}</span>
        <span>SPD {d.telemetry.speed_mps==null?'—':`${d.telemetry.speed_mps.toFixed(1)} m/s`}</span>
        <span><Satellite size={14}/> {d.telemetry.gps_sats??'—'}</span>
       </div>
       <div className="home-aircraft-links">
        <span className={d.links?.mqtt?.healthy?'good':'warn'}><Wifi size={13}/> IP {d.links?.mqtt?.healthy?'online':'stale'}</span>
        <span className={d.links?.radio?.healthy?'good':'warn'}><Radio size={13}/> RF {d.links?.radio?.healthy?'online':'stale'}</span>
        <button className="text-button" onClick={()=>onSensors(d.id)}>Sensors</button>
       </div>
      </article>)}
     </div>:<div className="home-empty">
      <Radio size={26}/>
      <strong>No aircraft connected yet</strong>
      <p>Waiting for telemetry or enrolled companion agents in <code>{state.mode}</code> mode.</p>
      <div className="home-empty-actions">
       <button className="button small" onClick={()=>onPage('connections')}>Check connections</button>
       <button className="button small" onClick={()=>onPage('docker-logs')}>View Docker logs</button>
      </div>
     </div>}
    </section>

    <section className="home-panel">
     <div className="section-heading">
      <h3>Active sortie</h3>
      <span className="badge">{mission?.status||'standby'}</span>
     </div>
     {mission?<>
      <p className="home-panel-text"><strong>{mission.name}</strong> · {mission.cells?.length||0} cells across {mission.assignments?.length||0} aircraft.</p>
      <div className="dash-progress"><i style={{width:`${Math.min(100,mission.coverage_pct||0)}%`}}/></div>
      <div className="home-panel-actions">
       <button className="button small primary" onClick={()=>onPage('control')}>Control on map</button>
       <button className="button small" onClick={()=>onPage('recovery')}>Recovery</button>
      </div>
     </>:<>
      <p className="home-panel-text">No search mission planned yet. Draw a search boundary on the map or import a KML/GeoJSON area.</p>
      <div className="home-panel-actions">
       <button className="button small primary" onClick={onPlanner}>Create mission</button>
       <button className="button small" onClick={()=>onPage('replay')}>View SITL replay</button>
      </div>
     </>}
    </section>

    <section className="home-panel">
     <div className="section-heading">
      <h3>Recent activity</h3>
      <button className="text-button" onClick={()=>onPage('log')}>All events <ArrowUpRight size={14}/></button>
     </div>
     {recentAudit.length?<ul className="home-audit-list">
      {recentAudit.map(e=><li key={e.id}><time>{at(e.timestamp)}</time><span className="badge">{e.kind}</span><span>{e.message}</span></li>)}
     </ul>:<p className="home-panel-text">No mission events recorded yet.</p>}
    </section>
   </aside>
  </div>
 </div>;
}
