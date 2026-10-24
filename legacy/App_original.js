import React, { useState, useEffect, useMemo, useRef } from 'react';
import { MapContainer, TileLayer, Marker, Popup, useMapEvents, useMap, Polyline, Polygon } from 'react-leaflet';
import axios from 'axios';
import io from 'socket.io-client';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import './App.css';

// --- Fix Leaflet default icon paths ---
delete L.Icon.Default.prototype._getIconUrl;
L.Icon.Default.mergeOptions({
    iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
    iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
    shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
});

// --- Markers & Icons ---
const waypointIcon = new L.Icon({
    iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
    iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
    shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
    iconSize: [25, 41], iconAnchor: [12, 41], popupAnchor: [1, -34],
});

const polyIcon = new L.Icon({
    iconUrl: 'https://raw.githubusercontent.com/pointhi/leaflet-color-markers/master/img/marker-icon-orange.png',
    iconSize: [25, 41], iconAnchor: [12, 41], popupAnchor: [1, -34],
});

// Dynamic Multi-Drone Directional Marker Factory
const createDroneMarkerIcon = (heading = 0, color = '#3b82f6', label = 'Drone') => new L.DivIcon({
    className: 'custom-drone-marker',
    iconSize: [46, 46],
    iconAnchor: [23, 23],
    popupAnchor: [0, -20],
    html: `
        <div style="position: relative; width: 46px; height: 46px; display: flex; align-items: center; justify-content: center;">
            <!-- Outer Pulse Glow -->
            <div style="position: absolute; width: 44px; height: 44px; border-radius: 50%; background: ${color}22; border: 2px solid ${color}88; animation: ping 2s cubic-bezier(0, 0, 0.2, 1) infinite;"></div>
            <!-- Rotating Direction Arrow -->
            <div style="transform: rotate(${heading}deg); width: 38px; height: 38px; display: flex; align-items: center; justify-content: center; filter: drop-shadow(0 2px 4px rgba(0,0,0,0.3));">
                <svg width="34" height="34" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <circle cx="18" cy="18" r="16" fill="${color}" fill-opacity="0.3" stroke="${color}" stroke-width="2.5"/>
                    <polygon points="18,4 27,27 18,21 9,27" fill="${color}" stroke="#ffffff" stroke-width="1.5" stroke-linejoin="round"/>
                </svg>
            </div>
            <!-- Drone Badge Label -->
            <div style="position: absolute; bottom: -10px; background: rgba(15, 23, 42, 0.85); color: #fff; font-size: 9px; font-weight: 700; font-family: monospace; padding: 1px 4px; border-radius: 4px; border: 1px solid ${color}; white-space: nowrap; box-shadow: 0 1px 3px rgba(0,0,0,0.4);">
                ${label}
            </div>
        </div>
    `
});

// --- Config ---
const IP_ADDRESS = window.location.hostname || "100.99.48.29";
const API_BASE = `http://${IP_ADDRESS}:5000`;
const socket = io(API_BASE, { transports: ['websocket'] });

// --- Geometry Helpers ---
function isPointInPoly(pt, vs) {
    let x = pt.lat, y = pt.lng;
    let inside = false;
    for (let i = 0, j = vs.length - 1; i < vs.length; j = i++) {
        let xi = vs[i].lat, yi = vs[i].lng;
        let xj = vs[j].lat, yj = vs[j].lng;
        let intersect = ((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi);
        if (intersect) inside = !inside;
    }
    return inside;
}

function generateGrid(polyPoints) {
    if (polyPoints.length < 3) return [];
    let minLat = 90, maxLat = -90, minLon = 180, maxLon = -180;
    polyPoints.forEach(p => {
        if (p.lat < minLat) minLat = p.lat;
        if (p.lat > maxLat) maxLat = p.lat;
        if (p.lng < minLon) minLon = p.lng;
        if (p.lng > maxLon) maxLon = p.lng;
    });

    const step = 0.00015; // ~15m
    let grid = [];
    let latSteps = Math.ceil((maxLat - minLat) / step);
    let lonSteps = Math.ceil((maxLon - minLon) / step);

    for (let i = 0; i <= latSteps; i++) {
        let currentLat = minLat + (i * step);
        let row = [];
        for (let j = 0; j <= lonSteps; j++) {
            let currentLon = minLon + (j * step);
            if (isPointInPoly({ lat: currentLat, lng: currentLon }, polyPoints)) {
                row.push({ lat: currentLat, lng: currentLon });
            }
        }
        if (i % 2 === 1) row.reverse(); // Zig-zag pattern
        grid.push(...row);
    }
    return grid;
}

// --- UI Reusable Components ---
const Card = ({ children, title, badge, className = "" }) => (
    <div className={`bg-white p-4 rounded-xl shadow-sm border border-slate-200/80 transition-all ${className}`}>
        {(title || badge) && (
            <div className="flex justify-between items-center mb-3">
                {title && <h3 className="text-xs font-bold text-slate-500 uppercase tracking-wider">{title}</h3>}
                {badge && <div>{badge}</div>}
            </div>
        )}
        {children}
    </div>
);

const Button = ({ children, onClick, variant = "primary", className = "", disabled = false }) => {
    const variants = {
        primary: "bg-slate-900 text-white hover:bg-slate-800 active:bg-slate-950",
        secondary: "bg-white text-slate-700 border border-slate-300 hover:bg-slate-50",
        danger: "bg-red-500 text-white hover:bg-red-600 active:bg-red-700",
        success: "bg-emerald-600 text-white hover:bg-emerald-700 active:bg-emerald-800",
        warning: "bg-amber-500 text-white hover:bg-amber-600 active:bg-amber-700",
        purple: "bg-indigo-600 text-white hover:bg-indigo-700 active:bg-indigo-800",
        outline: "bg-transparent text-slate-600 border border-dashed border-slate-300 hover:bg-slate-100"
    };
    return (
        <button
            onClick={onClick}
            disabled={disabled}
            className={`px-3 py-2 rounded-lg text-xs font-semibold tracking-wide transition-all duration-150 disabled:opacity-50 disabled:cursor-not-allowed shadow-sm ${variants[variant]} ${className}`}
        >
            {children}
        </button>
    );
};

const RcSlider = ({ label, val, setVal }) => (
    <div className="flex items-center gap-2">
        <span className="text-[10px] w-12 font-mono text-slate-500">{label}</span>
        <input
            type="range" min="1000" max="2000" step="10"
            value={val} onChange={(e) => setVal(e.target.value)}
            className="w-full h-1.5 bg-slate-200 rounded-lg appearance-none cursor-pointer accent-blue-600"
        />
        <span className="text-[10px] w-9 font-mono text-right text-slate-700">{val}</span>
    </div>
);

// --- Map Click & Auto-Follow Handlers ---
function MapClicker({ addWaypoint, mode }) {
    useMapEvents({
        click(e) {
            addWaypoint(e.latlng);
        },
    });
    return null;
}

function SwarmMapTracker({ drones, selectedTarget, followMode }) {
    const map = useMap();
    const hasCenteredRef = useRef(false);

    useEffect(() => {
        const droneList = Object.values(drones).filter(d => d.data && d.data.lat !== 0 && d.data.lat !== 16.506);
        if (droneList.length === 0) return;

        if (!hasCenteredRef.current && droneList.length > 0) {
            const first = droneList[0];
            map.setView([first.data.lat, first.data.lon], 18, { animate: true });
            hasCenteredRef.current = true;
            return;
        }

        if (followMode) {
            if (selectedTarget !== 'ALL' && drones[selectedTarget]?.data?.lat) {
                const targetDrone = drones[selectedTarget].data;
                map.setView([targetDrone.lat, targetDrone.lon], map.getZoom(), { animate: true });
            } else if (droneList.length > 0) {
                const bounds = L.latLngBounds(droneList.map(d => [d.data.lat, d.data.lon]));
                if (bounds.isValid()) {
                    map.fitBounds(bounds.pad(0.2), { animate: true, maxZoom: 19 });
                }
            }
        }
    }, [drones, selectedTarget, followMode, map]);

    return null;
}

export default function App() {
    // Mission & Area Planning State
    const [waypoints, setWaypoints] = useState([]);
    const [polygonPoints, setPolygonPoints] = useState([]);
    const [drawMode, setDrawMode] = useState('mission'); // 'mission' or 'area'
    const [takeoffAlt, setTakeoffAlt] = useState(10);
    const [speedLimit, setSpeedLimit] = useState(5);
    const [heightLimit, setHeightLimit] = useState(30);
    const [wpLat, setWpLat] = useState('');
    const [wpLng, setWpLng] = useState('');
    const [followMode, setFollowMode] = useState(true);
    const [notification, setNotification] = useState(null);

    // Swarm Collision Avoidance & Auto-Execution State
    const [autoLaunchSwarm, setAutoLaunchSwarm] = useState(true);
    const [swarmEndAction, setSwarmEndAction] = useState('RTL'); // 'RTL' (return to launch point & land) or 'LAND_AT_END'
    const [altitudeStepFt, setAltitudeStepFt] = useState(8); // ~2.5m separation
    const [staggerDelaySec, setStaggerDelaySec] = useState(3); // 3s launch buffer

    // Swarm State: Map of drone_id -> { drone_id, name, color, online, last_seen, data }
    const [drones, setDrones] = useState({
        "drone-1": {
            drone_id: "drone-1",
            name: "Drone 1",
            color: "#3b82f6",
            online: false,
            last_seen: 0,
            data: {
                drone_id: "drone-1", name: "Drone 1",
                lat: 16.5062, lon: 80.6480, alt: 0, bat: 0, bat_voltage: 0,
                bat_current: 0, bat_time_min: 0, gps_sats: 0, status: "DISARMED",
                speed: 0, mode: "STANDBY", heading: 0
            }
        }
    });

    // Target Selection: 'ALL' or a specific 'drone_id'
    const [selectedTarget, setSelectedTarget] = useState('ALL');

    // RC Override State [Roll, Pitch, Thr, Yaw, 0, 0, 0, 0]
    const [rcChannels, setRcChannels] = useState([1500, 1500, 1000, 1500, 0, 0, 0, 0]);

    const showToast = (msg, type = "info") => {
        setNotification({ msg, type });
        setTimeout(() => setNotification(null), 3500);
    };

    const updateRc = (idx, val) => {
        const newCh = [...rcChannels];
        newCh[idx] = parseInt(val);
        setRcChannels(newCh);
    };

    // Socket.IO Telemetry & Swarm Auto-Discovery Listeners
    useEffect(() => {
        socket.on('connect', () => {
            console.log("✅ Socket.IO Connected to GCS Backend!");
            // Fetch initial swarm list
            axios.get(`${API_BASE}/api/swarm/drones`)
                .then(res => {
                    if (res.data?.drones && res.data.drones.length > 0) {
                        const initMap = {};
                        res.data.drones.forEach(d => {
                            initMap[d.drone_id] = d;
                        });
                        setDrones(initMap);
                    }
                })
                .catch(() => {});
        });

        socket.on('telemetry_update', (msg) => {
            const droneId = msg.drone_id || msg.drone || 'drone-1';
            const droneColor = msg.color || '#3b82f6';
            setDrones(prev => ({
                ...prev,
                [droneId]: {
                    ...(prev[droneId] || {}),
                    drone_id: droneId,
                    name: msg.data?.name || droneId.replace("-", " ").toUpperCase(),
                    color: prev[droneId]?.color || droneColor,
                    online: true,
                    last_seen: Date.now(),
                    data: msg.data
                }
            }));
        });

        socket.on('swarm_update', (swarmInfo) => {
            if (swarmInfo?.drones) {
                setDrones(prev => {
                    const next = { ...prev };
                    swarmInfo.drones.forEach(d => {
                        next[d.drone_id] = {
                            ...(next[d.drone_id] || {}),
                            ...d
                        };
                    });
                    return next;
                });
            }
        });

        socket.on('drone_status_change', (statusMsg) => {
            const { drone_id, online } = statusMsg;
            setDrones(prev => {
                if (!prev[drone_id]) return prev;
                return {
                    ...prev,
                    [drone_id]: {
                        ...prev[drone_id],
                        online
                    }
                };
            });
        });

        return () => {
            socket.off('telemetry_update');
            socket.off('swarm_update');
            socket.off('drone_status_change');
        };
    }, []);

    // Active drone list derived from state
    const droneList = useMemo(() => Object.values(drones), [drones]);
    const onlineDroneList = useMemo(() => droneList.filter(d => d.online), [droneList]);
    
    // Currently active drone data for display panels
    const activeDroneData = useMemo(() => {
        if (selectedTarget !== 'ALL' && drones[selectedTarget]) {
            return drones[selectedTarget].data || {};
        }
        // If ALL selected, show primary drone or aggregate
        return onlineDroneList[0]?.data || droneList[0]?.data || {};
    }, [selectedTarget, drones, onlineDroneList, droneList]);

    // Command Dispatcher supporting single drone or Swarm Broadcast
    const sendCommand = (cmd, payload = {}) => {
        const finalPayload = {
            ...payload,
            act: cmd.toUpperCase(),
            target: selectedTarget
        };

        axios.post(`${API_BASE}/api/swarm/command`, finalPayload)
            .then(() => {
                const targetLabel = selectedTarget === 'ALL' ? '🌐 SWARM (ALL)' : `🚁 ${selectedTarget}`;
                showToast(`✅ Command ${cmd} Sent to ${targetLabel}`, "success");
            })
            .catch(() => showToast(`❌ Backend Error Sending ${cmd}`, "error"));
    };

    const sendRcOverride = () => {
        sendCommand('rc_override', { channels: rcChannels });
    };

    const releaseRc = () => {
        setRcChannels([1500, 1500, 1000, 1500, 0, 0, 0, 0]);
        sendCommand('rc_override', { channels: [0, 0, 0, 0, 0, 0, 0, 0] });
        showToast("🎮 RC Override Released", "info");
    };

    // Swarm Grid Auto-Partitioning & Auto-Launch Dispatch
    const distributeSwarmMission = () => {
        if (waypoints.length === 0) return showToast("Generate or add waypoints first!", "warning");

        const targetDrones = selectedTarget === 'ALL' ? undefined : [selectedTarget];
        axios.post(`${API_BASE}/api/swarm/distribute_mission`, {
            waypoints,
            speed_limit: parseFloat(speedLimit),
            height_limit: parseFloat(heightLimit),
            target_drones: targetDrones,
            auto_launch: autoLaunchSwarm,
            end_action: swarmEndAction,
            altitude_step_ft: parseFloat(altitudeStepFt),
            stagger_delay_sec: parseFloat(staggerDelaySec)
        })
        .then(res => {
            const count = res.data.distributed_drones?.length || 1;
            const actionText = autoLaunchSwarm 
                ? `🚀 Swarm Auto-Launched! ${count} Drones Armed, Taking Off, Flying & Landing!` 
                : `📤 Mission Partitioned & Uploaded to ${count} Drones!`;
            showToast(actionText, "success");
        })
        .catch(() => showToast("❌ Mission Upload Failed", "error"));
    };

    const handleKMLUpload = (event) => {
        const file = event.target.files[0];
        if (!file) return;

        const reader = new FileReader();
        reader.onload = (e) => {
            const text = e.target.result;
            try {
                const parser = new DOMParser();
                const xmlDoc = parser.parseFromString(text, "text/xml");
                const coordinates = xmlDoc.getElementsByTagName("coordinates");
                const newPoints = [];

                for (let i = 0; i < coordinates.length; i++) {
                    const coordText = coordinates[i].textContent.trim();
                    const coordPairs = coordText.split(/\s+/);

                    coordPairs.forEach(pair => {
                        const parts = pair.split(',');
                        if (parts.length >= 2) {
                            const lng = parseFloat(parts[0]);
                            const lat = parseFloat(parts[1]);
                            if (!isNaN(lat) && !isNaN(lng)) {
                                const pt = { lat, lng };
                                if (!newPoints.some(wp => wp.lat.toFixed(5) === pt.lat.toFixed(5) && wp.lng.toFixed(5) === pt.lng.toFixed(5))) {
                                    newPoints.push(pt);
                                }
                            }
                        }
                    });
                }

                if (newPoints.length > 0) {
                    setWaypoints(newPoints);
                    showToast(`✅ Loaded ${newPoints.length} points from KML`, "success");
                } else {
                    showToast("❌ No valid coordinates in KML", "error");
                }
            } catch (err) {
                console.error(err);
                showToast("❌ Error parsing KML file", "error");
            }
        };
        reader.readAsText(file);
    };

    const isDuplicateWP = (newPt, list) => {
        return list.some(wp => wp.lat.toFixed(5) === newPt.lat.toFixed(5) && wp.lng.toFixed(5) === newPt.lng.toFixed(5));
    };

    const handleMapClick = (latlng) => {
        if (drawMode === 'mission') {
            if (isDuplicateWP(latlng, waypoints)) return;
            setWaypoints([...waypoints, latlng]);
        } else if (drawMode === 'area') {
            setPolygonPoints([...polygonPoints, latlng]);
        }
    };

    const generatePath = () => {
        if (polygonPoints.length < 3) return showToast("Draw a polygon with at least 3 points!", "warning");
        const grid = generateGrid(polygonPoints);
        setWaypoints(grid);
        setDrawMode('mission');
        showToast(`✅ Generated ${grid.length} survey waypoints!`, "success");
    };

    return (
        <div className="flex h-screen w-screen overflow-hidden bg-slate-900 text-slate-100 font-sans">
            
            {/* TOAST NOTIFICATION */}
            {notification && (
                <div className={`fixed top-4 left-1/2 -translate-x-1/2 z-[2000] px-4 py-2 rounded-lg shadow-xl text-xs font-semibold backdrop-blur-md border animate-bounce ${
                    notification.type === 'success' ? 'bg-emerald-950/90 text-emerald-300 border-emerald-500/50' :
                    notification.type === 'error' ? 'bg-red-950/90 text-red-300 border-red-500/50' :
                    notification.type === 'warning' ? 'bg-amber-950/90 text-amber-300 border-amber-500/50' :
                    'bg-slate-900/90 text-blue-300 border-blue-500/50'
                }`}>
                    {notification.msg}
                </div>
            )}

            {/* SIDEBAR CONTROL PANEL */}
            <aside className="w-96 flex-shrink-0 border-r border-slate-800 bg-slate-950 flex flex-col z-10 shadow-2xl">
                
                {/* Header Branding & Swarm Metric */}
                <div className="p-4 border-b border-slate-800/80 flex justify-between items-center bg-slate-900/60">
                    <div>
                        <h1 className="text-base font-black text-white tracking-tight flex items-center gap-2">
                            <span>🛡️ ApexSentinel<span className="text-blue-500">.SWARM</span></span>
                            <span className="text-[10px] bg-blue-900/60 text-blue-300 px-2 py-0.5 rounded-full border border-blue-500/30">v2.0</span>
                        </h1>
                        <p className="text-[10px] text-slate-400 font-mono">Autonomous Scalable Multi-Agent GCS</p>
                    </div>
                    <div className="text-right">
                        <div className="flex items-center gap-1.5 justify-end">
                            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
                            <span className="text-xs font-mono font-bold text-emerald-400">{onlineDroneList.length}/{droneList.length} Active</span>
                        </div>
                    </div>
                </div>

                {/* SCROLLABLE SIDEBAR BODY */}
                <div className="flex-1 overflow-y-auto p-4 space-y-4 custom-scrollbar">

                    {/* SWARM TARGET SELECTOR */}
                    <div className="bg-slate-900/90 p-3 rounded-xl border border-slate-800">
                        <div className="text-[11px] font-bold text-slate-400 uppercase tracking-wider mb-2 flex justify-between items-center">
                            <span>Command Scope</span>
                            <span className="text-[10px] font-mono text-blue-400">{selectedTarget === 'ALL' ? 'Broadcast Mode' : 'Direct Target'}</span>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                            <button
                                onClick={() => setSelectedTarget('ALL')}
                                className={`px-2.5 py-1.5 rounded-lg text-xs font-bold transition-all flex items-center gap-1.5 ${
                                    selectedTarget === 'ALL' 
                                        ? 'bg-blue-600 text-white shadow-md shadow-blue-500/20 ring-2 ring-blue-400/40' 
                                        : 'bg-slate-800 text-slate-400 hover:bg-slate-700'
                                }`}
                            >
                                <span>🌐</span> ALL SWARM
                            </button>
                            {droneList.map(d => (
                                <button
                                    key={d.drone_id}
                                    onClick={() => setSelectedTarget(d.drone_id)}
                                    className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold transition-all flex items-center gap-1.5 ${
                                        selectedTarget === d.drone_id
                                            ? 'bg-slate-800 text-white ring-2 shadow-sm'
                                            : 'bg-slate-900/80 text-slate-400 hover:bg-slate-800'
                                    }`}
                                    style={{ borderColor: d.color, ringColor: d.color }}
                                >
                                    <span className="w-2 h-2 rounded-full" style={{ backgroundColor: d.color }}></span>
                                    <span>{d.name}</span>
                                    {!d.online && <span className="text-[9px] text-red-400">(off)</span>}
                                </button>
                            ))}
                        </div>
                    </div>

                    {/* DYNAMIC FLEET MATRIX CARDS */}
                    <div className="space-y-2.5">
                        <div className="text-[11px] font-bold text-slate-400 uppercase tracking-wider flex justify-between">
                            <span>Fleet Status</span>
                            <span className="text-[10px] text-slate-500">{droneList.length} Drones Configured</span>
                        </div>

                        {droneList.map(drone => {
                            const isSelected = selectedTarget === drone.drone_id || selectedTarget === 'ALL';
                            const dData = drone.data || {};
                            const isOnline = drone.online;

                            return (
                                <div 
                                    key={drone.drone_id}
                                    onClick={() => setSelectedTarget(drone.drone_id)}
                                    className={`p-3 rounded-xl border transition-all cursor-pointer ${
                                        isSelected 
                                            ? 'bg-slate-900/90 border-slate-700 shadow-md' 
                                            : 'bg-slate-950/60 border-slate-800/80 opacity-70 hover:opacity-100'
                                    }`}
                                    style={{ borderLeftWidth: '4px', borderLeftColor: drone.color }}
                                >
                                    <div className="flex justify-between items-center mb-1.5">
                                        <div className="flex items-center gap-2">
                                            <div className={`w-2.5 h-2.5 rounded-full ${isOnline ? 'bg-emerald-500 animate-pulse' : 'bg-red-500'}`}></div>
                                            <span className="font-bold text-xs text-white tracking-wide">{drone.name}</span>
                                            <span className="text-[9px] font-mono px-1.5 py-0.2 rounded bg-slate-800 text-slate-400">{drone.drone_id}</span>
                                        </div>
                                        <div className="flex gap-1">
                                            <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-blue-950 text-blue-400 border border-blue-800/50">
                                                {dData.mode || 'UNKNOWN'}
                                            </span>
                                            <span className={`px-1.5 py-0.5 rounded text-[9px] font-bold ${dData.status === 'ARMED' ? 'bg-emerald-950 text-emerald-400 border border-emerald-800/50' : 'bg-slate-800 text-slate-400'}`}>
                                                {dData.status || 'DISARMED'}
                                            </span>
                                        </div>
                                    </div>

                                    {/* Telemetry Metrics Grid */}
                                    <div className="grid grid-cols-4 gap-1.5 text-[10px] text-slate-400 font-mono mt-2 bg-slate-950/60 p-2 rounded-lg border border-slate-800/50">
                                        <div>
                                            <div className="text-slate-500 text-[8px] uppercase">ALT</div>
                                            <div className="text-white font-bold">{(dData.alt || 0).toFixed(1)}m</div>
                                        </div>
                                        <div>
                                            <div className="text-slate-500 text-[8px] uppercase">SPD</div>
                                            <div className="text-white font-bold">{dData.speed || 0}m/s</div>
                                        </div>
                                        <div>
                                            <div className="text-slate-500 text-[8px] uppercase">BAT</div>
                                            <div className="text-emerald-400 font-bold">{dData.bat || 0}%</div>
                                        </div>
                                        <div>
                                            <div className="text-slate-500 text-[8px] uppercase">SATS</div>
                                            <div className={`font-bold ${(dData.gps_sats || 0) >= 10 ? 'text-emerald-400' : 'text-amber-400'}`}>
                                                🛰️ {dData.gps_sats || 0}
                                            </div>
                                        </div>
                                    </div>
                                </div>
                            );
                        })}
                    </div>

                    {/* SWARM BROADCAST / DIRECT CONTROL DECK */}
                    <div className="bg-slate-900/90 p-3.5 rounded-xl border border-slate-800 space-y-3">
                        <div className="flex justify-between items-center">
                            <span className="text-[11px] font-bold text-slate-300 uppercase tracking-wider">
                                {selectedTarget === 'ALL' ? '⚡ Swarm Mass Control' : `⚡ Control: ${selectedTarget}`}
                            </span>
                            <span className="text-[9px] px-2 py-0.5 rounded bg-blue-950 text-blue-400 border border-blue-800/40">
                                {selectedTarget}
                            </span>
                        </div>

                        {/* Primary Mass Actions */}
                        <div className="grid grid-cols-4 gap-1.5">
                            <Button variant="success" onClick={() => sendCommand('arm')}>
                                {selectedTarget === 'ALL' ? '⚡ ARM ALL' : '⚡ ARM'}
                            </Button>
                            <Button variant="warning" onClick={() => sendCommand('disarm', { force: true })}>
                                {selectedTarget === 'ALL' ? '🛑 DISARM ALL' : '🛑 DISARM'}
                            </Button>
                            <Button variant="danger" onClick={() => sendCommand('land')}>
                                {selectedTarget === 'ALL' ? '🛬 LAND ALL' : '🛬 LAND'}
                            </Button>
                            <Button variant="primary" onClick={() => sendCommand('rtl')}>
                                {selectedTarget === 'ALL' ? '🏠 RTL ALL' : '🏠 RTL'}
                            </Button>
                        </div>

                        {/* Takeoff Altitude Trigger */}
                        <div className="flex gap-2 items-center bg-slate-950/80 p-2 rounded-lg border border-slate-800">
                            <div className="flex-1">
                                <label className="text-[9px] uppercase font-bold text-slate-400 block mb-0.5">Takeoff Alt (m)</label>
                                <input
                                    type="number"
                                    value={takeoffAlt}
                                    onChange={(e) => setTakeoffAlt(e.target.value)}
                                    className="w-full text-xs bg-slate-900 border border-slate-700 text-white rounded px-2 py-1 outline-none font-mono"
                                />
                            </div>
                            <Button 
                                variant="purple" 
                                className="h-9 px-4 self-end"
                                onClick={() => sendCommand('takeoff', { alt: parseFloat(takeoffAlt) })}
                            >
                                🛫 TAKEOFF
                            </Button>
                        </div>

                        {/* Secondary Hardware & Mode Actions */}
                        <div className="grid grid-cols-2 gap-1.5">
                            <Button variant="secondary" className="bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700" onClick={() => sendCommand('servo_open')}>
                                🔓 Open Servo
                            </Button>
                            <Button variant="secondary" className="bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700" onClick={() => sendCommand('servo_close')}>
                                🔒 Close Servo
                            </Button>
                        </div>

                        <div className="grid grid-cols-2 gap-1.5">
                            <Button variant="outline" className="text-amber-400 border-amber-500/40 hover:bg-amber-950/30" onClick={() => sendCommand('indoor_mode')}>
                                🛡️ INDOOR MODE
                            </Button>
                            <Button variant="danger" className="bg-red-950/60 border border-red-800 text-red-300 hover:bg-red-900" onClick={() => sendCommand('clear_mission')}>
                                🗑️ Clear Mission
                            </Button>
                        </div>

                        {/* Flight Mode Switcher */}
                        <div className="flex gap-1.5 bg-slate-950/80 p-1.5 rounded-lg border border-slate-800">
                            <select
                                id="mode-select"
                                className="flex-1 text-xs bg-slate-900 border border-slate-700 text-white rounded px-2 py-1 outline-none"
                            >
                                <option value="GUIDED">GUIDED</option>
                                <option value="AUTO">AUTO</option>
                                <option value="LOITER">LOITER</option>
                                <option value="STABILIZE">STABILIZE</option>
                                <option value="RTL">RTL</option>
                                <option value="LAND">LAND</option>
                            </select>
                            <Button
                                variant="primary"
                                className="py-1 px-3"
                                onClick={() => sendCommand('set_mode', { mode: document.getElementById('mode-select').value })}
                            >
                                Set Mode
                            </Button>
                        </div>

                        {/* Manual RC Override */}
                        <div className="bg-slate-950/80 p-2.5 rounded-lg border border-slate-800 space-y-2">
                            <div className="text-[10px] font-bold text-slate-400 uppercase">Manual RC Override</div>
                            <RcSlider label="Roll (1)" val={rcChannels[0]} setVal={(v) => updateRc(0, v)} />
                            <RcSlider label="Pitch (2)" val={rcChannels[1]} setVal={(v) => updateRc(1, v)} />
                            <RcSlider label="Thr (3)" val={rcChannels[2]} setVal={(v) => updateRc(2, v)} />
                            <RcSlider label="Yaw (4)" val={rcChannels[3]} setVal={(v) => updateRc(3, v)} />
                            <div className="flex gap-2 pt-1">
                                <Button variant="secondary" className="flex-1 bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700" onClick={sendRcOverride}>
                                    Send PWM
                                </Button>
                                <Button variant="danger" className="flex-1" onClick={releaseRc}>
                                    Release
                                </Button>
                            </div>
                        </div>
                    </div>

                    {/* SMART SWARM MISSION PLANNER */}
                    <div className="bg-slate-900/90 p-3.5 rounded-xl border border-slate-800 space-y-3">
                        <div className="text-[11px] font-bold text-slate-300 uppercase tracking-wider">
                            🗺️ Swarm Mission Planner
                        </div>

                        <div className="grid grid-cols-2 gap-2">
                            <div>
                                <label className="text-[9px] font-bold text-slate-400 uppercase mb-1 block">Speed (m/s)</label>
                                <input type="number" value={speedLimit} onChange={e => setSpeedLimit(e.target.value)} className="w-full text-xs bg-slate-950 border border-slate-800 text-white rounded px-2 py-1 outline-none font-mono" />
                            </div>
                            <div>
                                <label className="text-[9px] font-bold text-slate-400 uppercase mb-1 block">Height (ft)</label>
                                <input type="number" value={heightLimit} onChange={e => setHeightLimit(e.target.value)} className="w-full text-xs bg-slate-950 border border-slate-800 text-white rounded px-2 py-1 outline-none font-mono" />
                            </div>
                        </div>

                        {/* Draw Mode Switcher */}
                        <div className="flex gap-2">
                            <Button
                                variant={drawMode === 'mission' ? 'primary' : 'secondary'}
                                onClick={() => setDrawMode('mission')}
                                className={`flex-1 ${drawMode !== 'mission' ? 'bg-slate-800 text-slate-300 border-slate-700' : ''}`}
                            >
                                Points ({waypoints.length})
                            </Button>
                            <Button
                                variant={drawMode === 'area' ? 'warning' : 'secondary'}
                                onClick={() => setDrawMode('area')}
                                className={`flex-1 ${drawMode !== 'area' ? 'bg-slate-800 text-slate-300 border-slate-700' : ''}`}
                            >
                                Area Grid ({polygonPoints.length})
                            </Button>
                        </div>

                        {drawMode === 'area' ? (
                            <div className="space-y-2 bg-slate-950/80 p-2.5 rounded-lg border border-slate-800">
                                <div className="text-xs text-slate-400">
                                    Click map boundary vertices to define survey zone ({polygonPoints.length} pts).
                                </div>
                                <Button variant="primary" onClick={generatePath} className="w-full">
                                    ⚙️ Generate Swarm Grid
                                </Button>
                                <Button variant="secondary" onClick={() => setPolygonPoints([])} className="w-full bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700">
                                    Clear Boundary
                                </Button>
                            </div>
                        ) : (
                            <div className="space-y-2">
                                {/* Manual Lat/Lng Add */}
                                <div className="bg-slate-950/80 p-2 rounded-lg border border-slate-800">
                                    <div className="grid grid-cols-2 gap-1 mb-1.5">
                                        <input type="number" step="any" placeholder="Latitude" value={wpLat} onChange={e => setWpLat(e.target.value)} className="w-full text-xs bg-slate-900 border border-slate-700 text-white rounded px-2 py-1 outline-none font-mono" />
                                        <input type="number" step="any" placeholder="Longitude" value={wpLng} onChange={e => setWpLng(e.target.value)} className="w-full text-xs bg-slate-900 border border-slate-700 text-white rounded px-2 py-1 outline-none font-mono" />
                                    </div>
                                    <Button variant="secondary" className="w-full bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700" onClick={() => {
                                        const lat = parseFloat(wpLat);
                                        const lng = parseFloat(wpLng);
                                        if (isNaN(lat) || isNaN(lng)) return showToast('Enter valid Lat & Lng', 'error');
                                        if (isDuplicateWP({ lat, lng }, waypoints)) return showToast('Waypoint already exists!', 'warning');
                                        setWaypoints([...waypoints, { lat, lng }]);
                                        setWpLat(''); setWpLng('');
                                    }}>+ Add Waypoint</Button>
                                </div>

                                {/* Collision Avoidance & Auto-Execution Controls */}
                                <div className="bg-slate-950/80 p-2.5 rounded-lg border border-slate-800 space-y-2">
                                    <div className="flex items-center justify-between">
                                        <span className="text-[10px] font-bold text-slate-300 uppercase tracking-wider">⚡ Swarm Auto-Launch</span>
                                        <button
                                            onClick={() => setAutoLaunchSwarm(!autoLaunchSwarm)}
                                            className={`w-9 h-5 rounded-full relative transition-colors ${autoLaunchSwarm ? 'bg-emerald-600' : 'bg-slate-700'}`}
                                        >
                                            <div className={`absolute top-0.5 w-4 h-4 bg-white rounded-full transition-all ${autoLaunchSwarm ? 'left-4.5' : 'left-0.5'}`} />
                                        </button>
                                    </div>
                                    <div className="text-[9px] text-slate-400">
                                        {autoLaunchSwarm ? '✅ Automatic: Arm -> Takeoff -> Fly Sector -> Land' : 'Manual: Upload only, trigger launch manually'}
                                    </div>

                                    {/* Mission End Action (Return to Launch Point vs Land on Site) */}
                                    <div className="pt-1 border-t border-slate-800">
                                        <label className="text-[9px] font-bold text-slate-400 uppercase block mb-1">On Mission Complete</label>
                                        <div className="grid grid-cols-2 gap-1.5">
                                            <button
                                                onClick={() => setSwarmEndAction('RTL')}
                                                className={`py-1 px-2 rounded text-[10px] font-bold transition-all ${
                                                    swarmEndAction === 'RTL' 
                                                        ? 'bg-blue-600 text-white shadow-sm' 
                                                        : 'bg-slate-900 text-slate-400 border border-slate-800 hover:bg-slate-800'
                                                }`}
                                            >
                                                🏠 Return to Launch Point & Land
                                            </button>
                                            <button
                                                onClick={() => setSwarmEndAction('LAND_AT_END')}
                                                className={`py-1 px-2 rounded text-[10px] font-bold transition-all ${
                                                    swarmEndAction === 'LAND_AT_END' 
                                                        ? 'bg-blue-600 text-white shadow-sm' 
                                                        : 'bg-slate-900 text-slate-400 border border-slate-800 hover:bg-slate-800'
                                                }`}
                                            >
                                                🛬 Land at Last Sector Point
                                            </button>
                                        </div>
                                    </div>

                                    {/* Collision Deconfliction Layers */}
                                    <div className="pt-1 border-t border-slate-800 grid grid-cols-2 gap-2 text-[9px]">
                                        <div>
                                            <span className="text-slate-400 block mb-0.5">Alt Layer Buffer</span>
                                            <input 
                                                type="number" 
                                                value={altitudeStepFt} 
                                                onChange={e => setAltitudeStepFt(e.target.value)} 
                                                className="w-full bg-slate-900 border border-slate-700 text-white rounded px-1.5 py-0.5 font-mono"
                                            />
                                            <span className="text-[8px] text-slate-500">ft / drone</span>
                                        </div>
                                        <div>
                                            <span className="text-slate-400 block mb-0.5">Takeoff Stagger</span>
                                            <input 
                                                type="number" 
                                                value={staggerDelaySec} 
                                                onChange={e => setStaggerDelaySec(e.target.value)} 
                                                className="w-full bg-slate-900 border border-slate-700 text-white rounded px-1.5 py-0.5 font-mono"
                                            />
                                            <span className="text-[8px] text-slate-500">sec delay</span>
                                        </div>
                                    </div>
                                    <div className="text-[9px] text-emerald-400/90 font-mono bg-emerald-950/30 p-1.5 rounded border border-emerald-900/40">
                                        🛡️ Collision Avoidance Active: Spatial Sectoring + Vertical Layering
                                    </div>
                                </div>

                                {/* Swarm Distribution & Launch Button */}
                                <Button 
                                    variant={autoLaunchSwarm ? "success" : "purple"} 
                                    onClick={distributeSwarmMission} 
                                    className="w-full py-2.5 font-bold shadow-lg text-xs"
                                >
                                    {autoLaunchSwarm 
                                        ? `🚀 Auto-Arm, Launch & Fly Swarm (${waypoints.length} WPs)` 
                                        : `📤 Distribute Waypoints to Swarm (${waypoints.length} WPs)`}
                                </Button>

                                <div className="flex gap-2">
                                    <Button variant="secondary" onClick={() => sendCommand('start_mission')} className="flex-1 bg-slate-800 text-slate-200 border-slate-700 hover:bg-slate-700">
                                        ▶️ Trigger Start
                                    </Button>
                                    <Button variant="secondary" onClick={() => setWaypoints([])} className="flex-1 bg-slate-800 text-slate-300 border-slate-700 hover:bg-slate-700">
                                        Clear WPs
                                    </Button>
                                </div>
                                <label className="block text-center py-1.5 px-3 border border-dashed border-slate-700 rounded-lg cursor-pointer hover:bg-slate-800 transition-colors text-[11px] text-slate-300 font-semibold">
                                    📂 Import KML Boundary / Path
                                    <input type="file" accept=".kml" className="hidden" onChange={handleKMLUpload} />
                                </label>
                            </div>
                        )}
                    </div>

                </div>
            </aside>

            {/* MAIN MAP VIEWPORT */}
            <main className="flex-1 relative bg-slate-950">
                <MapContainer center={[16.5062, 80.6480]} zoom={18} zoomControl={false} maxZoom={23} style={{ height: "100%", width: "100%" }}>
                    
                    {/* Satellite Imagery Layer */}
                    <TileLayer
                        url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
                        attribution="&copy; Esri"
                        maxZoom={23}
                        maxNativeZoom={19}
                    />
                    
                    {/* Boundaries & Labels Overlay */}
                    <TileLayer
                        url="https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
                        maxZoom={23}
                        maxNativeZoom={19}
                    />

                    <MapClicker addWaypoint={handleMapClick} mode={drawMode} />
                    <SwarmMapTracker drones={drones} selectedTarget={selectedTarget} followMode={followMode} />

                    {/* Mission Waypoints Path */}
                    {waypoints.map((wp, i) => (
                        <Marker key={`wp-${i}`} position={wp} icon={waypointIcon}>
                            <Popup>
                                <div className="font-mono text-xs text-slate-800">
                                    <strong>WP {i + 1}</strong><br/>
                                    {wp.lat.toFixed(6)}, {wp.lng.toFixed(6)}
                                </div>
                            </Popup>
                        </Marker>
                    ))}
                    {waypoints.length > 1 && (
                        <Polyline positions={waypoints} color="#3b82f6" weight={3} dashArray="4, 4" opacity={0.8} />
                    )}

                    {/* Area Polygon */}
                    {polygonPoints.length > 0 && (
                        <>
                            {polygonPoints.map((p, i) => <Marker key={`poly-${i}`} position={p} icon={polyIcon} opacity={0.6} />)}
                            <Polygon positions={polygonPoints} color="#f59e0b" fillOpacity={0.2} dashArray="5, 5" />
                        </>
                    )}

                    {/* Dynamic Multi-Drone Markers on Map */}
                    {droneList.map(d => {
                        const lat = d.data?.lat || 0;
                        const lon = d.data?.lon || 0;
                        if (lat === 0 && lon === 0) return null;

                        return (
                            <Marker 
                                key={d.drone_id} 
                                position={[lat, lon]} 
                                icon={createDroneMarkerIcon(d.data?.heading || 0, d.color, d.name)}
                            >
                                <Popup>
                                    <div className="font-sans text-xs text-slate-900 p-1 min-w-[160px]">
                                        <div className="font-bold border-b pb-1 mb-1 flex items-center justify-between" style={{ color: d.color }}>
                                            <span>{d.name} ({d.drone_id})</span>
                                            <span className="text-[10px] px-1 bg-slate-100 rounded">{d.data?.mode}</span>
                                        </div>
                                        <div className="grid grid-cols-2 gap-1 text-[11px] font-mono">
                                            <div>Alt: <strong>{(d.data?.alt || 0).toFixed(1)}m</strong></div>
                                            <div>Spd: <strong>{d.data?.speed || 0}m/s</strong></div>
                                            <div>Bat: <strong>{d.data?.bat || 0}%</strong></div>
                                            <div>Hdg: <strong>{d.data?.heading || 0}°</strong></div>
                                            <div className="col-span-2">Sats: <strong>{d.data?.gps_sats || 0}</strong></div>
                                        </div>
                                    </div>
                                </Popup>
                            </Marker>
                        );
                    })}

                </MapContainer>

                {/* TOP-RIGHT STATUS BADGE BAR */}
                <div className="absolute top-4 right-4 bg-slate-950/90 backdrop-blur-md px-3.5 py-1.5 rounded-xl shadow-2xl border border-slate-800 text-xs font-mono z-[1000] flex items-center gap-3">
                    <div className="flex items-center gap-2">
                        <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
                        <span className="text-slate-300 font-semibold">Swarm Active</span>
                    </div>
                    <span className="text-slate-600">|</span>
                    <div className="text-blue-400 font-bold">
                        Target: {selectedTarget === 'ALL' ? 'ALL SWARM' : selectedTarget}
                    </div>
                    {drawMode === 'area' && (
                        <span className="px-2 py-0.5 rounded bg-amber-950 text-amber-400 border border-amber-800 text-[10px] font-bold animate-pulse">
                            Drawing Area
                        </span>
                    )}
                </div>

                {/* BOTTOM-LEFT MULTI-DRONE TELEMETRY HUD */}
                <div className="absolute bottom-4 left-4 bg-slate-950/95 backdrop-blur-md p-3 rounded-xl shadow-2xl z-[1000] border border-slate-800 max-w-md">
                    <div className="flex items-center justify-between mb-2">
                        <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Swarm GPS Coordinates HUD</span>
                        <button
                            onClick={() => setFollowMode(!followMode)}
                            className={`px-2 py-0.5 rounded text-[10px] font-semibold transition-colors flex items-center gap-1 ${
                                followMode ? 'bg-blue-600 text-white' : 'bg-slate-800 text-slate-400'
                            }`}
                        >
                            <span>🎯</span> Auto-Follow {followMode ? 'ON' : 'OFF'}
                        </button>
                    </div>

                    <div className="space-y-1.5 max-h-32 overflow-y-auto custom-scrollbar pr-1">
                        {droneList.map(drone => (
                            <div key={drone.drone_id} className="flex items-center justify-between text-xs font-mono bg-slate-900/80 px-2.5 py-1.5 rounded-lg border border-slate-800/80">
                                <div className="flex items-center gap-2">
                                    <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: drone.color }}></span>
                                    <span className="font-bold text-slate-200">{drone.name}:</span>
                                </div>
                                <span className="text-slate-400 text-[11px]">
                                    {drone.data?.lat && drone.data?.lat !== 0 ? (
                                        `${drone.data.lat.toFixed(6)}°N, ${drone.data.lon.toFixed(6)}°E`
                                    ) : (
                                        <span className="text-amber-500/80">Acquiring GPS...</span>
                                    )}
                                </span>
                            </div>
                        ))}
                    </div>
                </div>

            </main>
        </div>
    );
}
