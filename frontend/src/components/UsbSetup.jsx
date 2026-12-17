import React,{useEffect,useState} from 'react';
import {requestApi} from '../backendClient.js';
import Devices from './Devices.jsx';
import logo from '../aerovhyn.png';

export default function UsbSetup(){
 const [manage,setManage]=useState(false);
 const [info,setInfo]=useState({}),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
 const refresh=()=>requestApi('/api/desktop',undefined,'GET').then(setInfo).catch(e=>setMessage(e.message));
 useEffect(()=>{refresh();const timer=setInterval(refresh,5000);return()=>clearInterval(timer)},[]);
 async function action(name){
  setBusy(true);
  try{setMessage((name==='usb'?await window.aerovhyn.createUSB():await requestApi('/api/desktop/'+name,{})).message);await refresh()}
  catch(e){setMessage(e.message)}finally{setBusy(false)}
 }
 if(manage)return <Devices back={()=>setManage(false)}/>;
 return <section className="original-panel">
  <img src={logo} width="150" alt="Aerovhyn"/>
  <h2>Edge USB setup</h2>
  <p>{info.host?'Paired station · '+info.host+' · '+info.fingerprint:info.error||'Checking Tailscale…'}</p>
  <p>Choose a mounted drive. Files will be added in a new Aerovhyn folder. The drive will not be formatted.</p>
  <button className="button primary" disabled={!info.host||busy} onClick={()=>action('usb')}>Create USB installer</button>
  <button className="button" disabled={!info.expires||busy} onClick={()=>action('revoke')}>Revoke pairing</button>
  <button className="button" onClick={()=>setManage(true)}>Device management</button>
  <p role="status">{message}</p>
  <p>{info.expires?'New devices can join until '+new Date(info.expires*1000).toLocaleString():'Creating the installer opens a 24-hour pairing window.'}</p>
  <p>On each grounded node, open the Aerovhyn folder in a terminal and run <code>bash install.sh</code>. Enter the administrator password once. Keep the drive connected until installation finishes.</p>
  <p>Requires internet and Tailscale on both devices. Existing paired nodes reconnect at boot without the USB.</p>
 </section>
}
