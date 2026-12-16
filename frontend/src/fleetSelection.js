export function connectedAgents(state, target = 'ALL') {
 return Object.entries(state.hardware?.agents || {}).filter(([id, a]) =>
  a.online && a.fc_connected && (target === 'ALL' || target === id));
}

export function connectedIds(state) {
 return state.mode === 'monitor' ? connectedAgents(state).map(([id]) => id) :
  state.drones.filter(d => d.online).map(d => d.id);
}

export function planningIds(state, target, allFleet) {
 if (allFleet) return connectedIds(state);
 if (state.mode === 'monitor') return connectedAgents(state, target)
  .filter(([, a]) => a.gps_fix >= 3 && a.battery_pct >= 25).map(([id]) => id);
 return state.drones.filter(d => d.online && (target === 'ALL' || target === d.id) &&
  d.telemetry.gps_fix >= 3 && d.telemetry.battery_pct >= 25).map(d => d.id);
}

export function assignedAgentsReady(state, plan) {
 return Boolean(plan?.assignments?.length) && plan.assignments.every(({drone_id}) => {
  const a = state.hardware?.agents?.[drone_id];
  return a?.online && a.fc_connected && a.ready;
 });
}

// One data model feeds fleet cards, instruments, target selection and map markers.
export function buildControlFleet(state) {
 const fleet=new Map(state.drones.map(d=>[d.id,d]));
 const fields=['altitude_m','speed_mps','battery_pct','voltage_v','current_a','heading_deg','gps_sats','gps_fix','roll_deg','pitch_deg','rc','telemetry_fresh'];
 for(const [id,a] of Object.entries(state.hardware?.agents||{})) {
  let d=fleet.get(id)||{id,name:a.name||id,join_order:a.join_order,joined_at:a.joined_at,
   fleet_number:a.fleet_number,agent_update_status:a.agent_update_status,color:'#aaa',online:false,
   health:'offline',map_position_valid:false,track:[],source:'Signed FC status',telemetry:{},links:{mqtt:{healthy:false,age_s:1000000},radio:{healthy:false,age_s:1000000}}};
  if(a.online) {
   const nav=a.navigation||{};
   const located=Boolean(a.fc_connected&&nav.valid&&Number.isFinite(nav.lat)&&Number.isFinite(nav.lon));
   d={...d,name:a.name||d.name,fleet_number:a.fleet_number,agent_update_status:a.agent_update_status,
    online:Boolean(a.fc_connected),health:!a.fc_connected?'Companion connected · FC unavailable':located?'FC connected':'FC connected · waiting for position',
    map_position_valid:located,navigation:{...nav,source:a.gps_fix>=3?'GPS':'AUTOPILOT_ESTIMATE',usable:located},
    telemetry:{...d.telemetry,mode:a.mode||'UNKNOWN',armed:Boolean(a.armed),
     ...Object.fromEntries(fields.map(k=>[k,a[k]??null])),...(located?{lat:nav.lat,lon:nav.lon}:{})},
    links:{...d.links,mqtt:{...d.links.mqtt,healthy:true,age_s:a.offline_age_s??0}}};
  }
  fleet.set(id,d);
 }
 return [...fleet.values()].sort((a,b)=>(a.fleet_number??Infinity)-(b.fleet_number??Infinity)||(a.join_order??Infinity)-(b.join_order??Infinity));
}

export function quickActionAvailable(state,target,action,connected) {
 if(!connected)return false;
 if(state.mode!=='monitor')return state.mode==='simulation'&&state.drones.some(d=>d.online&&(target==='ALL'||target===d.id));
 const h=state.hardware||{},agents=connectedAgents(state,target);
 if(!h.enabled||!agents.length||h.busy&&action==='takeoff')return false;
 if(!agents.every(([,a])=>!a.indoor_bench&&(a.actions||[]).includes(action)))return false;
 if(action==='takeoff'&&agents.length>1)return h.phase==='prepared'&&agents.every(([,a])=>a.actions.includes('prepare-takeoff'));
 return true;
}
