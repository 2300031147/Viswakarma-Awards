import React,{useEffect,useRef,useState} from 'react';
import {ArrowRight,X} from 'lucide-react';

export default function ConfirmationSlider({prompt,busy=false,onConfirm,onCancel}){
 const [value,setValue]=useState(0);
 const holdRef=useRef(null);
 const firedRef=useRef(false);

 useEffect(()=>{
  setValue(0);
  firedRef.current=false;
 },[prompt?.title,prompt?.subtitle]);

 function trigger(){
  if(firedRef.current||busy)return;
  firedRef.current=true;
  setValue(100);
  onConfirm();
 }

 useEffect(()=>{
  function onKeyDown(e){
   if(e.key==='Escape'){e.preventDefault();onCancel();return}
   if(e.code==='Space'&&!e.repeat&&document.activeElement?.tagName!=='INPUT'&&document.activeElement?.tagName!=='TEXTAREA'){
    e.preventDefault();
    clearInterval(holdRef.current);
    holdRef.current=setInterval(()=>{
     setValue(v=>{
      const next=Math.min(100,v+10);
      if(next>=100){clearInterval(holdRef.current);trigger()}
      return next;
     });
    },45);
   }
  }
  function onKeyUp(e){
   if(e.code==='Space'){
    clearInterval(holdRef.current);
    if(!firedRef.current)setValue(0);
   }
  }
  window.addEventListener('keydown',onKeyDown);
  window.addEventListener('keyup',onKeyUp);
  return()=>{
   clearInterval(holdRef.current);
   window.removeEventListener('keydown',onKeyDown);
   window.removeEventListener('keyup',onKeyUp);
  };
 },[busy,onCancel,onConfirm]);

 function handleChange(e){
  const next=Number(e.target.value);
  setValue(next);
  if(next>=92)trigger();
 }

 function handleRelease(){
  if(!firedRef.current&&value<92)setValue(0);
 }

 return <div className="hud-confirm-bar" role="dialog" aria-label={prompt.title}>
  <p className="hud-confirm-title">{prompt.title}</p>
  {prompt.subtitle&&<p className="hud-confirm-sub">{prompt.subtitle}</p>}
  <div className="hud-slider-row">
   <div className="hud-slider-track">
    <div className="hud-slider-fill" style={{width:`${value}%`}}/>
    <span className="hud-slider-thumb" style={{left:`calc(${value}% * 0.82)`}} aria-hidden="true"><ArrowRight size={17}/></span>
    <span className="hud-slider-label">{busy?'Sending command…':'Slide or hold spacebar'}</span>
    <input aria-label="Slide to confirm action" type="range" min="0" max="100" value={value} disabled={busy} onChange={handleChange} onMouseUp={handleRelease} onTouchEnd={handleRelease}/>
   </div>
   <button className="hud-confirm-close" aria-label="Cancel action" onClick={onCancel}><X size={17}/></button>
  </div>
 </div>;
}
