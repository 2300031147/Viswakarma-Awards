import React, {useEffect, useState} from 'react';

async function request(url, data) {
  const response = await fetch(url, {
    method: data ? 'POST' : 'GET', headers: {'Content-Type': 'application/json'},
    ...(data ? {body: JSON.stringify(data)} : {})
  });
  const body = await response.json();
  if (!response.ok) throw Error(body.error || 'Request failed');
  return body;
}

function ReplayPlot({samples}) {
  const coords = samples.flatMap(s => [[s.estimated_lon, s.estimated_lat], [s.reference_lon, s.reference_lat]]);
  const xs = coords.map(p => p[0]), ys = coords.map(p => p[1]);
  const minx = Math.min(...xs), miny = Math.min(...ys);
  const dx = Math.max(1e-6, Math.max(...xs) - minx), dy = Math.max(1e-6, Math.max(...ys) - miny);
  const points = estimated => samples.map(s =>
    (20 + ((estimated ? s.estimated_lon : s.reference_lon) - minx) / dx * 660) + ',' +
    (220 - ((estimated ? s.estimated_lat : s.reference_lat) - miny) / dy * 190)
  ).join(' ');
  return <svg className="navigation-plot" viewBox="0 0 700 250" role="img" aria-label="Estimated path compared with withheld recorded GPS reference">
    <polyline points={points(false)} stroke="#999" strokeWidth="3" fill="none" strokeDasharray="7 5"/>
    <polyline points={points(true)} stroke="#fff" strokeWidth="2" fill="none"/>
    <circle cx={20+(samples.at(-1).estimated_lon-minx)/dx*660} cy={220-(samples.at(-1).estimated_lat-miny)/dy*190} r="4" fill="#fff"/>

  </svg>;
}

export default function NavigationLab({state, onFault, onResume}) {
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [loadingEvidence,setLoadingEvidence]=useState(true);
  const [reports, setReports] = useState({}), [profile, setProfile] = useState('normal');
  const [aircraft, setAircraft] = useState('1'), [start, setStart] = useState(60);
  const [duration, setDuration] = useState(10), [replay, setReplay] = useState(null);
  useEffect(() => {
    request('/api/navigation/evidence').then(d => setReports(d.reports)).catch(e => setError(e.message)).finally(()=>setLoadingEvidence(false));
  }, []);
  async function fault(d) {
    setBusy(true); setError('');
    try {
      await onFault({drone_id: d.id, enabled: !state.faults[d.id]?.gps,
        profile: {wind_e_mps: profile === 'wind' ? 1.5 : 0, imu_bias_mps2: profile === 'bias' ? .12 : .02}});
    } catch (e) {setError(e.message)} finally {setBusy(false)}
  }
  async function runReplay() {
    setBusy(true); setError('');
    try {
      setReplay(await request('/api/navigation/replay', {aircraft: Number(aircraft), start_s: Number(start), duration_s: Number(duration)}));
    } catch (e) {setError(e.message)} finally {setBusy(false)}
  }
  const mission = state.mission;
  const active = ['active', 'paused', 'returning'].includes(mission?.status), sim = state.mode === 'simulation';
  return <div className="navigation-workspace">
    <div className="section-heading"><h2>In-flight GPS loss & motion-based navigation</h2><span className="badge">{sim ? 'Scenario only' : 'Telemetry monitor'}</span></div>
    <p className="section-description">Start with a trusted GPS fix. After launch, an outage can switch an assigned aircraft to bounded dead reckoning. Motion advances its estimated position; short, nearby tasks may finish. The scenario holds when its position or time budget is exhausted.</p>
    <div className="navigation-policy">
      <p><strong>Activation:</strong> assigned airborne aircraft, current-flight GPS anchor and recorded motion. Launch without GPS stays blocked.</p>
      <p><strong>Continuation:</strong> simulated IMU integration, up to 20 simulated seconds and a 15 m model error bound, kept inside the search boundary. These are exercise assumptions, not calibrated aircraft accuracy or a replacement for ArduPilot/VIO.</p>
      <p><strong>Coverage:</strong> visits made without GPS retain their estimated-position provenance. No generated position is sent as GPS to an aircraft. Resume the scenario before exercising motion.</p>
    </div>
    {sim && mission?.status==='paused' && <button className="button" disabled={busy||state.drones.some(d=>mission.assignments.some(a=>a.drone_id===d.id)&&d.telemetry.gps_fix<3)} onClick={async()=>{setBusy(true);setError('');try{await onResume()}catch(e){setError(e.message)}finally{setBusy(false)}}}>Resume GPS-valid scenario</button>}
    <label className="field navigation-profile">Outage exercise<select aria-label="Outage exercise" value={profile} onChange={e => setProfile(e.target.value)}>
      <option value="normal">Default motion / small IMU bias</option><option value="wind">1.5 m/s crosswind disturbance</option><option value="bias">Larger IMU bias · 0.12 m/s²</option>
    </select></label>
    <div className="navigation-fleet">{state.drones.map(d => {
      const nav = d.navigation || {}, failed = state.faults[d.id]?.gps;
      const assigned = mission?.assignments.some(a => a.drone_id === d.id);
      const eligible = active && assigned && d.online && d.navigation_ready;
      return <article className="navigation-unit" key={d.id}>
        <div className="section-heading"><h3>{d.name}</h3><span className="badge">{nav.source || 'GPS anchor pending'}</span></div>
        <dl>
          <div><dt>GPS fix</dt><dd>{d.telemetry.gps_fix >= 3 ? 'Available' : 'Unavailable'}</dd></div>
          <div><dt>Model error bound</dt><dd>{nav.error_bound_m != null ? nav.error_bound_m.toFixed(1) + ' m' : 'Not supplied'}</dd></div>
          <div><dt>Outage · simulation time</dt><dd>{nav.outage_s != null ? nav.outage_s.toFixed(1) + ' s' : '—'}</dd></div>
          <div><dt>Speed / heading</dt><dd>{d.telemetry.speed_mps.toFixed(1)} m/s · {Math.round(d.telemetry.heading_deg)}°</dd></div>
        </dl>
        <p>{nav.reason || 'Resume a GPS-valid scenario to establish current-flight motion history.'}</p>
        <button className="button full" disabled={!sim || busy || (!failed && !eligible)} onClick={() => fault(d)}>{failed ? 'Restore GPS' : 'Lose GPS in flight'}</button>
        {d.navigation_hold && <p role="alert">Navigation budget exhausted. Restore GPS, review the fleet, then explicitly resume.</p>}
      </article>;
    })}</div>
    {!state.drones.length && <p className="notice">Awaiting registered aircraft. Physical GPS failure injection is unavailable.</p>}
    {error && <p className="error-message" role="alert">{error}</p>}
    <section className="navigation-history">
      <h3>Replay a GPS outage using the previous flight logs</h3>
      <p className="section-description">The original three SITL recordings contain GPS positions and modes, but no IMU, attitude or thrust. This baseline uses only fixes before the cut to estimate velocity. Later recorded GPS is withheld for error scoring. It cannot infer an unmeasured turn.</p>
      <div className="navigation-replay-form">
        <label className="field">Recorded aircraft<select value={aircraft} onChange={e => setAircraft(e.target.value)}>{[1,2,3].map(i => <option key={i} value={i}>SITL {i}</option>)}</select></label>
        <label className="field">Cut after · simulated seconds<input aria-label="Cut after · simulated seconds" type="number" min="5" value={start} onChange={e => setStart(e.target.value)}/></label>
        <label className="field">Outage duration · seconds<input aria-label="Outage duration · seconds" type="number" min="1" max="60" value={duration} onChange={e => setDuration(e.target.value)}/></label>
        <button className="button primary" disabled={busy} onClick={runReplay}>{busy ? 'Working…' : 'Run log replay'}</button>
      </div>
      {replay && <div className="navigation-replay">
        <p><strong>{replay.method}</strong> · maximum reference error {replay.max_error_m.toFixed(1)} m · final {replay.final_error_m.toFixed(1)} m</p>
        <ReplayPlot samples={replay.samples}/><p>White: estimated path / endpoint · dashed gray: withheld GPS reference. Axes scaled to fit.</p>
        <details><summary>Inspect time, drift and model bounds</summary><table><thead><tr><th>Time</th><th>Actual error</th><th>Model bound</th><th>Within budget</th></tr></thead><tbody>{replay.samples.map((r,i) => <tr key={i}><td>{r.elapsed_s.toFixed(1)} s</td><td>{r.error_m.toFixed(1)} m</td><td>{r.bound_m.toFixed(1)} m</td><td>{r.usable ? 'Yes' : 'No'}</td></tr>)}</tbody></table></details>
      </div>}
    </section>
    <section className="navigation-evidence"><h3>Genuine ArduPilot outage tests</h3>
      <p className="section-description">Owned SITL processes record IMU samples, roll/pitch/yaw, normalized throttle, autopilot estimates and separate simulator truth. Throttle is not measured thrust. Onboard failsafes remain enabled. These results do not validate the custom aircraft.</p>
      {loadingEvidence?<p role="status">Loading recorded outage tests…</p>:reports['sitl-results.json']?.cases?.map(c => <article key={c.case}>
        <div className="section-heading"><strong>{c.case}</strong><span className="badge">{c.passed ? (c.completion_verified_against_simulator_truth?'Completed · truth checked':'Expected failsafe observed') : 'Review failure'}</span></div>
        <p>{c.search_waypoints_reached?.length || 0} / 4 search waypoints acknowledged · {c.imu_samples || 0} IMU samples · {c.landed_disarmed ? 'Landed and disarmed' : 'Recovery not verified'}</p>
        <p>Maximum autopilot position error over the outage: {c.max_autopilot_error_during_outage_m?.toFixed(1) ?? '—'} m. {c.completion_verified_against_simulator_truth ? 'Route completion checked against simulator truth.' : 'Acknowledgements alone do not establish actual search coverage.'}</p>
        {c.landing_policy&&<p>Test conditions: {c.landing_policy}.</p>}
        {c.error && <p role="alert">{c.error}</p>}
      </article>) || <p>No recorded outage test yet. Run the dedicated SITL test harness.</p>}
    </section>
  </div>;
}
