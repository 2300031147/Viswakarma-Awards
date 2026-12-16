import React,{useEffect,useState} from 'react';
import {Camera,Maximize2,Video} from 'lucide-react';

export default function VideoSwitcher({drone,mode,onExpand,onCameras}){
 const [sensor,setSensor]=useState('rgb');
 const [frameUrl,setFrameUrl]=useState(null);
 const [tick,setTick]=useState(0);

 useEffect(()=>{
  if(mode==='simulation'||!drone?.id)return;
  const id=setInterval(()=>setTick(v=>v+1),2000);
  return()=>clearInterval(id);
 },[mode,drone?.id]);

 useEffect(()=>{
  let active=true;
  if(mode==='simulation'||!drone?.id){setFrameUrl(null);return}
  const controller=new AbortController();
  fetch(`/api/drones/${encodeURIComponent(drone.id)}/frame?sensor=${sensor}&t=${tick}`,{signal:controller.signal,cache:'no-store'})
   .then(r=>{if(!r.ok)throw new Error('no frame');return r.blob()})
   .then(blob=>{if(active)setFrameUrl(URL.createObjectURL(blob))})
   .catch(()=>{if(active)setFrameUrl(null)});
  return()=>{active=false;controller.abort()};
 },[drone?.id,sensor,tick,mode]);

 useEffect(()=>()=>{if(frameUrl)URL.revokeObjectURL(frameUrl)},[frameUrl]);

 return <section className="hud-video-pip" aria-label="Video preview">
  <header className="hud-video-head">
   <span><Video size={13}/> {drone?drone.name:'Video'}</span>
   <div className="hud-video-tabs">
    <button className={sensor==='rgb'?'active':''} onClick={()=>setSensor('rgb')}>RGB</button>
    <button className={sensor==='thermal'?'active':''} onClick={()=>setSensor('thermal')}>THM</button>
    <button title="Inspect sensors" aria-label="Expand camera view" onClick={drone?onExpand:onCameras}><Maximize2 size={12}/></button>
   </div>
  </header>
  <button className="hud-video-frame" onClick={drone?onExpand:onCameras}>
   {frameUrl?<img src={frameUrl} alt={`${sensor} preview`}/>:
   <div className="hud-video-wait">
    <Camera size={20}/>
    <span>{mode==='simulation'?'SIMULATION · NO VIDEO':'WAITING FOR VIDEO'}</span>
   </div>}
  </button>
 </section>;
}
