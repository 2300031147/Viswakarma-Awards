import React,{useEffect,useRef,useState} from 'react';
import {Camera} from 'lucide-react';

function CameraFeed({feed,paused,findings}){
 const element=useRef(null),[visible,setVisible]=useState(false),[failed,setFailed]=useState(false);
 useEffect(()=>{const observer=new IntersectionObserver(entries=>setVisible(entries[0].isIntersecting),{rootMargin:'150px'});observer.observe(element.current);return()=>observer.disconnect()},[]);
 useEffect(()=>setFailed(false),[feed.received_at]);
 const live=feed.status==='connected',show=live&&visible&&!failed;
 const label=paused?'PREVIEW PAUSED':feed.status.toUpperCase();
 return <article ref={element} className="camera-feed" aria-label={`${feed.drone_name} ${feed.sensor} feed`}>
  <header><div><h3>{feed.drone_name} · {feed.sensor==='rgb'?'RGB':'Thermal'}</h3><small>{feed.drone_id}</small></div><span className="badge">{label}</span></header>
  <div className="camera-preview">{show?<img src={`/api/drones/${encodeURIComponent(feed.drone_id)}/frame?sensor=${feed.sensor}&t=${feed.received_at}`} alt={`${feed.sensor} camera from ${feed.drone_name}`} onError={()=>setFailed(true)}/>:<div className="camera-missing"><Camera size={28}/><strong>{failed?'Preview unavailable':feed.status==='stale'?'Camera feed stale':'No fresh camera frame'}</strong><span>Waiting for the drone’s {feed.sensor==='rgb'?'RGB':'thermal'} camera.</span></div>}</div>
  <div className="camera-details"><span>Frame: {feed.frame_age_s==null?'not received':`${feed.frame_age_s.toFixed(1)} s ago`}</span><span>Detection: {feed.inference_enabled===true?'enabled':feed.inference_enabled===false?'off':'unreported'}</span>{feed.model_name&&<span>Model: {feed.model_name}</span>}</div>
  <div className="camera-findings"><strong>Detection candidates</strong>{findings.length?findings.slice(0,3).map(d=><p key={d.id}>{d.kind} · {Math.round(d.confidence*100)}% · {d.status}</p>):<p>No reported candidates for this camera.</p>}</div>
 </article>
}

export default function CameraWall({state}){
 const [inventory,setInventory]=useState(null),[error,setError]=useState(''),[paused,setPaused]=useState(false),[search,setSearch]=useState(''),[sensor,setSensor]=useState('all');
 useEffect(()=>{
  if(paused)return;
  let stopped=false,timer;const controller=new AbortController();
  async function poll(){
   try{if(document.visibilityState!=='hidden'){const r=await fetch('/api/cameras',{signal:controller.signal,cache:'no-store'});if(!r.ok)throw Error('Camera inventory unavailable');const d=await r.json();if(!stopped){setInventory(d);setError('')}}}
   catch(e){if(!stopped&&e.name!=='AbortError'){setError(e.message);setInventory(null)}}
   finally{if(!stopped)timer=setTimeout(poll,2000)}
  }
  poll();return()=>{stopped=true;clearTimeout(timer);controller.abort()}
 },[paused]);
 const feeds=(inventory?.feeds||[]).filter(f=>(sensor==='all'||f.sensor===sensor)&&`${f.drone_name} ${f.drone_id}`.toLowerCase().includes(search.toLowerCase()));
 return <section className="camera-wall"><div className="section-heading"><h2>All drone cameras</h2><span className="badge">{inventory?.connected_count??0} receiving / {inventory?.feeds.length??0} camera slots</span></div>
  <p className="section-description">RGB and thermal detection inputs from every drone, together in one view. Previews refresh every two seconds; missing or stale cameras are labelled. Candidates require human review.</p>
  <div className="data-toolbar camera-toolbar"><label>Find drone<input aria-label="Find camera drone" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Drone name or ID"/></label><label>Camera type<select aria-label="Camera type" value={sensor} onChange={e=>setSensor(e.target.value)}><option value="all">All cameras</option><option value="rgb">RGB</option><option value="thermal">Thermal</option></select></label><button className="button" aria-pressed={paused} onClick={()=>setPaused(!paused)}>{paused?'Resume previews':'Pause previews'}</button></div>
  {paused&&<p className="notice" role="status">Preview paused. Displayed images and ages are frozen; drone-side detection continues.</p>}
  {error&&<p className="error-message" role="alert">{error}</p>}
  {state.mode==='simulation'&&<p className="notice">Simulation has no physical camera feeds. Camera images are never fabricated.</p>}
  <div className="camera-grid">{feeds.map(f=><CameraFeed key={`${f.drone_id}-${f.sensor}`} feed={f} paused={paused} findings={state.detections.filter(d=>d.drone_id===f.drone_id&&d.sensor===f.sensor)}/>)}</div>
  {!feeds.length&&<p className="camera-empty">{inventory?.feeds.length?'No cameras match the selected filter.':'No recent drones or camera feeds. Connected drones will appear here with RGB and thermal camera slots.'}</p>}
 </section>
}
