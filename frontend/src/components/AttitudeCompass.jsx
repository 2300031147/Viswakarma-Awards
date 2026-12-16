import React from 'react';

export default function AttitudeCompass({rollDeg,pitchDeg,headingDeg,valid=false}){
 const roll=Number.isFinite(rollDeg)?rollDeg:0;
 const pitch=Number.isFinite(pitchDeg)?Math.max(-35,Math.min(35,pitchDeg)):0;
 const heading=Number.isFinite(headingDeg)?((Math.round(headingDeg)%360)+360)%360:null;
 const pitchPx=pitch*1.1;

 return <div className="hud-attitude-compass" aria-label="Attitude and heading instruments">
  <div className="hud-gauge" title={valid?`Roll ${roll.toFixed(1)}° · Pitch ${pitch.toFixed(1)}°`:'Attitude telemetry pending'}>
   <svg viewBox="0 0 100 100" role="img" aria-label="Attitude indicator">
    <defs><clipPath id="att-clip"><circle cx="50" cy="50" r="46"/></clipPath></defs>
    <circle cx="50" cy="50" r="48" fill="#141414" stroke="#525252" strokeWidth="2"/>
    <g clipPath="url(#att-clip)">
     <g transform={`translate(50 50) rotate(${-roll}) translate(0 ${pitchPx})`}>
      <rect x="-80" y="-120" width="160" height="120" fill="#2d6ea6"/>
      <rect x="-80" y="0" width="160" height="120" fill="#527d32"/>
      <line x1="-80" y1="0" x2="80" y2="0" stroke="#ffffff" strokeWidth="1.5"/>
      {[-20,-10,10,20].map(deg=>(
       <g key={deg} transform={`translate(0 ${-deg*1.1})`}>
        <line x1="-14" y1="0" x2="-5" y2="0" stroke="#e9eef5" strokeWidth="1.2"/>
        <line x1="5" y1="0" x2="14" y2="0" stroke="#e9eef5" strokeWidth="1.2"/>
        <text x="0" y="3" textAnchor="middle" fill="#e9eef5" fontSize="6.5" fontFamily="monospace">{Math.abs(deg)}</text>
       </g>
      ))}
     </g>
     <path d="M27 50 H41 L50 56 L59 50 H73" fill="none" stroke="#ffd447" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"/>
     <circle cx="50" cy="50" r="2.2" fill="#ffd447"/>
    </g>
    <circle cx="50" cy="50" r="46" fill="none" stroke="#6a6a6a" strokeWidth="1.5"/>
   </svg>
  </div>

  <div className="hud-gauge" title={heading!==null?`Heading ${String(heading).padStart(3,'0')}°`:'Heading telemetry pending'}>
   <svg viewBox="0 0 100 100" role="img" aria-label="Compass indicator">
    <circle cx="50" cy="50" r="48" fill="#141414" stroke="#525252" strokeWidth="2"/>
    <circle cx="50" cy="50" r="43" fill="#1b1b1b" stroke="#3c3c3c" strokeWidth="1"/>
    {[0,30,60,90,120,150,180,210,240,270,300,330].map(deg=>(
     <line key={deg} x1="50" y1="9" x2="50" y2={deg%90===0?16:13} stroke={deg%90===0?'#f0f0f0':'#888'} strokeWidth={deg%90===0?'1.6':'1'} transform={`rotate(${deg} 50 50)`}/>
    ))}
    <text x="50" y="25" textAnchor="middle" fill="#f3f3f3" fontSize="9" fontWeight="700">N</text>
    <text x="80" y="53" textAnchor="middle" fill="#cfcfcf" fontSize="8.5" fontWeight="600">E</text>
    <text x="50" y="83" textAnchor="middle" fill="#cfcfcf" fontSize="8.5" fontWeight="600">S</text>
    <text x="20" y="53" textAnchor="middle" fill="#cfcfcf" fontSize="8.5" fontWeight="600">W</text>
    <g transform={`rotate(${heading??0} 50 50)`}>
     <polygon points="50,16 55,34 50,30 45,34" fill="#e53935"/>
     <polygon points="50,84 54,68 50,71 46,68" fill="#6b6b6b"/>
    </g>
    <rect x="31" y="40" width="38" height="20" rx="3" fill="#101010" stroke="#707070" strokeWidth="1.2"/>
    <text x="50" y="53.5" textAnchor="middle" fill="#ffffff" fontSize="11" fontWeight="700" fontFamily="Consolas,monospace">{heading!==null?String(heading).padStart(3,'0'):'---'}</text>
   </svg>
  </div>
 </div>;
}
