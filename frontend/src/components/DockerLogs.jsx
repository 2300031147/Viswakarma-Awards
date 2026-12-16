import React,{useEffect,useRef,useState} from 'react';
import {Download,Pause,Play,RefreshCw,Search,Terminal} from 'lucide-react';

export default function DockerLogs(){
 const [service,setService]=useState('all');
 const [search,setSearch]=useState('');
 const [limit,setLimit]=useState(500);
 const [paused,setPaused]=useState(false);
 const [autoScroll,setAutoScroll]=useState(true);
 const [data,setData]=useState({logs:[],counts:{all:0,gcs:0,mqtt:0,init:0},total_buffered:0});
 const [error,setError]=useState('');
 const [refreshTick,setRefreshTick]=useState(0);
 const viewportRef=useRef(null);

 useEffect(()=>{
  let stopped=false,timer;
  const controller=new AbortController();
  async function load(){
   try{
    if(document.visibilityState!=='hidden'||refreshTick>0){
     const params=new URLSearchParams({service,search,limit:String(limit)});
     const r=await fetch(`/api/docker/logs?${params.toString()}`,{signal:controller.signal,cache:'no-store'});
     const body=await r.json();
     if(!r.ok)throw new Error(body.error||'Unable to load Docker logs');
     if(!stopped){setData(body);setError('')}
    }
   }catch(e){
    if(!stopped&&e.name!=='AbortError')setError(e.message);
   }finally{
    if(!stopped&&!paused)timer=setTimeout(load,2000);
   }
  }
  load();
  return()=>{stopped=true;clearTimeout(timer);controller.abort()};
 },[service,search,limit,paused,refreshTick]);

 useEffect(()=>{
  if(autoScroll&&viewportRef.current){
   viewportRef.current.scrollTop=viewportRef.current.scrollHeight;
  }
 },[data.logs,autoScroll]);

 function downloadLogs(){
  const text=data.logs.map(l=>`${l.timestamp} [${l.service}/${l.stream}] ${l.message}`).join('\n');
  const blob=new Blob([text],{type:'text/plain;charset=utf-8'});
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;a.download=`apexsentinel-docker-${service}.log`;
  document.body.appendChild(a);a.click();a.remove();
  URL.revokeObjectURL(url);
 }

 const counts=data.counts||{all:0,gcs:0,mqtt:0,init:0};
 return <section className="docker-logs-workspace">
  <div className="section-heading">
   <h2><Terminal size={17}/> Docker container logs</h2>
   <span className="badge">{data.logs.length} shown / {counts.all||0} buffered</span>
  </div>
  <p className="section-description">Live stdout, stderr, initialization, and MQTT broker logs from the Docker Compose stack (<code>gcs</code>, <code>mqtt</code>, and <code>init</code>).</p>
  <div className="data-toolbar docker-logs-toolbar">
   <div className="segmented" role="group" aria-label="Container filter">
    {[['all',`All (${counts.all||0})`],['gcs',`gcs (${counts.gcs||0})`],['mqtt',`mqtt (${counts.mqtt||0})`],['init',`init (${counts.init||0})`]].map(([key,label])=>(
     <button key={key} className={service===key?'active':''} onClick={()=>setService(key)}>{label}</button>
    ))}
   </div>
   <div className="search-field">
    <Search size={16}/>
    <input aria-label="Filter Docker logs" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Search log output, IP, topic, or status…"/>
   </div>
   <select aria-label="Log line limit" value={limit} onChange={e=>setLimit(Number(e.target.value))}>
    <option value={200}>Last 200</option>
    <option value={500}>Last 500</option>
    <option value={1000}>Last 1000</option>
    <option value={2500}>Last 2500</option>
   </select>
   <button className="button" aria-pressed={paused} onClick={()=>setPaused(!paused)}>{paused?<><Play size={14}/>Resume live</>:<><Pause size={14}/>Pause live</>}</button>
   <button className="button" onClick={()=>setRefreshTick(v=>v+1)}><RefreshCw size={14}/>Refresh</button>
   <button className="button" disabled={!data.logs.length} onClick={downloadLogs}><Download size={14}/>Export .log</button>
  </div>
  <label className="docker-logs-autoscroll"><input type="checkbox" checked={autoScroll} onChange={e=>setAutoScroll(e.target.checked)}/>Auto-scroll to latest log lines</label>
  {error&&<p className="error-message" role="alert">{error}</p>}
  <div ref={viewportRef} className="docker-logs-viewer" role="log" aria-live={paused?'off':'polite'}>
   {data.logs.length?data.logs.map(entry=>(
    <div key={entry.seq} className={`docker-log-line ${entry.level==='error'||entry.stream==='stderr'?'is-error':entry.level==='warning'?'is-warn':''}`}>
     <time>{entry.timestamp.replace('T',' ').replace('Z','')}</time>
     <span className={`badge docker-svc-${entry.service}`}>{entry.service}</span>
     <span className="docker-log-msg">{entry.message}</span>
    </div>
   )):<div className="empty"><Terminal size={28}/><strong>No matching Docker logs</strong><p>Waiting for container output or clear the active filter.</p></div>}
  </div>
 </section>;
}
