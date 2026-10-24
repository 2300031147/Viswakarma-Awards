import React, { useState, useEffect, useRef } from 'react';
import axios from 'axios';

const VirtualControl = ({ drones, selectedTarget, setSelectedTarget, API_BASE, showToast, onlineDroneList }) => {
    // RC Override State [Roll, Pitch, Thr, Yaw, 0, 0, 0, 0]
    // Roll: 1 (Left/Right), Pitch: 2 (Up/Down), Throttle: 3 (W/S), Yaw: 4 (A/D)
    const [rcChannels, setRcChannels] = useState([1500, 1500, 1000, 1500, 0, 0, 0, 0]);
    const channelsRef = useRef(rcChannels);

    // Keyboard state
    const keys = useRef({ w: false, a: false, s: false, d: false, ArrowUp: false, ArrowDown: false, ArrowLeft: false, ArrowRight: false });

    // Send loop
    const sendLoop = useRef(null);

    useEffect(() => {
        channelsRef.current = rcChannels;
    }, [rcChannels]);

    const sendCommand = (cmd, payload = {}) => {
        const finalPayload = { ...payload, act: cmd.toUpperCase(), target: selectedTarget };
        axios.post(`${API_BASE}/api/swarm/command`, finalPayload)
            .then(() => showToast(`✅ Command ${cmd} Sent`, "success"))
            .catch(() => showToast(`❌ Error Sending ${cmd}`, "error"));
    };

    const startLoop = () => {
        if (!sendLoop.current) {
            sendLoop.current = setInterval(() => {
                axios.post(`${API_BASE}/api/swarm/command`, {
                    act: 'RC_OVERRIDE',
                    target: selectedTarget,
                    channels: channelsRef.current
                }).catch(() => {});
            }, 100);
        }
    };

    const stopLoop = () => {
        if (sendLoop.current) {
            clearInterval(sendLoop.current);
            sendLoop.current = null;
        }
    };

    useEffect(() => {
        const handleKeyDown = (e) => {
            if (keys.current.hasOwnProperty(e.key)) {
                keys.current[e.key] = true;
                updateChannels();
                startLoop();
            }
        };

        const handleKeyUp = (e) => {
            if (keys.current.hasOwnProperty(e.key)) {
                keys.current[e.key] = false;
                updateChannels();
                // Check if all keys are released
                if (!Object.values(keys.current).some(v => v)) {
                    stopLoop();
                    // Send one final update to snap to center
                    axios.post(`${API_BASE}/api/swarm/command`, {
                        act: 'RC_OVERRIDE',
                        target: selectedTarget,
                        channels: channelsRef.current
                    }).catch(() => {});
                }
            }
        };

        window.addEventListener('keydown', handleKeyDown);
        window.addEventListener('keyup', handleKeyUp);

        return () => {
            window.removeEventListener('keydown', handleKeyDown);
            window.removeEventListener('keyup', handleKeyUp);
            stopLoop();
        };
    }, [selectedTarget]);

    const updateChannels = () => {
        setRcChannels(prev => {
            const next = [...prev];
            const k = keys.current;

            // Roll (CH1) - Arrows Left/Right (spring to center)
            if (k.ArrowLeft && !k.ArrowRight) next[0] = 1000;
            else if (k.ArrowRight && !k.ArrowLeft) next[0] = 2000;
            else next[0] = 1500;

            // Pitch (CH2) - Arrows Up/Down (spring to center)
            if (k.ArrowUp && !k.ArrowDown) next[1] = 1000;
            else if (k.ArrowDown && !k.ArrowUp) next[1] = 2000;
            else next[1] = 1500;

            // Throttle (CH3) - W/S (hold)
            if (k.w) next[2] = Math.min(2000, next[2] + 20);
            if (k.s) next[2] = Math.max(1000, next[2] - 20);
            // If neither pressed, throttle stays where it is

            // Yaw (CH4) - A/D (spring to center)
            if (k.a && !k.d) next[3] = 1000;
            else if (k.d && !k.a) next[3] = 2000;
            else next[3] = 1500;

            return next;
        });
    };

    // Calculate stick positions for visuals (0 to 100%)
    const leftStickX = ((rcChannels[3] - 1000) / 1000) * 100; // Yaw
    const leftStickY = 100 - (((rcChannels[2] - 1000) / 1000) * 100); // Throttle
    const rightStickX = ((rcChannels[0] - 1000) / 1000) * 100; // Roll
    const rightStickY = 100 - (((rcChannels[1] - 1000) / 1000) * 100); // Pitch

    return (
        <div className="flex-1 flex flex-col bg-[#1a1c23] text-white p-8 items-center justify-center relative overflow-hidden">
            {/* T12 Transmitter Background Style */}
            <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,_var(--tw-gradient-stops))] from-slate-800 to-[#0f1115] opacity-50 pointer-events-none"></div>

            <div className="z-10 w-full max-w-5xl">
                
                {/* Header & Drone Selector */}
                <div className="flex justify-between items-center mb-10 bg-[#252830] p-4 rounded-2xl border border-slate-700 shadow-xl">
                    <div>
                        <h2 className="text-xl font-bold tracking-widest text-slate-200">T12 VIRTUAL TX</h2>
                        <div className="text-xs text-slate-400 font-mono flex items-center gap-2 mt-1">
                            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
                            LINK ACTIVE
                        </div>
                    </div>
                    
                    <div className="flex items-center gap-3">
                        <span className="text-xs text-slate-400 font-bold uppercase tracking-wider">Target:</span>
                        <select 
                            value={selectedTarget}
                            onChange={(e) => setSelectedTarget(e.target.value)}
                            className="bg-slate-900 border-2 border-slate-700 text-white font-bold px-4 py-2 rounded-lg outline-none cursor-pointer hover:border-blue-500 transition-colors"
                        >
                            <option value="ALL">🌐 ALL SWARM</option>
                            {Object.values(drones).map(d => (
                                <option key={d.drone_id} value={d.drone_id}>{d.name} {d.online ? '' : '(OFF)'}</option>
                            ))}
                        </select>
                    </div>
                </div>

                {/* Emergency Buttons Row */}
                <div className="flex justify-center gap-8 mb-16">
                    <button onClick={() => sendCommand('arm')} className="w-32 h-14 bg-emerald-600 hover:bg-emerald-500 rounded-xl font-black text-white text-lg tracking-widest shadow-[0_0_15px_rgba(5,150,105,0.5)] border-t border-emerald-400 active:scale-95 transition-transform">
                        ARM
                    </button>
                    <button onClick={() => sendCommand('disarm', { force: true })} className="w-32 h-14 bg-red-600 hover:bg-red-500 rounded-xl font-black text-white text-lg tracking-widest shadow-[0_0_15px_rgba(220,38,38,0.5)] border-t border-red-400 active:scale-95 transition-transform">
                        DISARM
                    </button>
                    <button onClick={() => sendCommand('land')} className="w-32 h-14 bg-amber-500 hover:bg-amber-400 rounded-xl font-black text-slate-900 text-lg tracking-widest shadow-[0_0_15px_rgba(245,158,11,0.5)] border-t border-amber-300 active:scale-95 transition-transform">
                        LAND
                    </button>
                </div>

                {/* Gimbals (Joysticks) */}
                <div className="flex justify-between items-center px-12">
                    
                    {/* Left Gimbal (Throttle / Yaw) */}
                    <div className="flex flex-col items-center gap-4">
                        <div className="text-slate-400 font-bold tracking-widest text-sm">THROTTLE / YAW</div>
                        <div className="relative w-64 h-64 bg-[#111217] rounded-full border-[8px] border-[#2a2d36] shadow-[inset_0_10px_30px_rgba(0,0,0,0.8)] flex items-center justify-center">
                            
                            {/* Crosshairs */}
                            <div className="absolute w-full h-[2px] bg-slate-700/50"></div>
                            <div className="absolute h-full w-[2px] bg-slate-700/50"></div>
                            
                            {/* Stick Head */}
                            <div 
                                className="absolute w-14 h-14 bg-[radial-gradient(ellipse_at_top,_var(--tw-gradient-stops))] from-slate-400 to-slate-700 rounded-full shadow-2xl border-2 border-slate-800 transition-all duration-75 ease-out z-10 flex items-center justify-center"
                                style={{
                                    left: `calc(${leftStickX}% - 28px)`,
                                    top: `calc(${leftStickY}% - 28px)`
                                }}
                            >
                                <div className="w-8 h-8 rounded-full border-4 border-slate-900/40 pattern-dots"></div>
                            </div>
                        </div>
                        <div className="flex gap-4 text-xs font-mono text-slate-500">
                            <span className={keys.current.a ? 'text-blue-400' : ''}>A</span>
                            <span className={keys.current.w ? 'text-blue-400' : ''}>W</span>
                            <span className={keys.current.s ? 'text-blue-400' : ''}>S</span>
                            <span className={keys.current.d ? 'text-blue-400' : ''}>D</span>
                        </div>
                    </div>

                    {/* Middle Info Display */}
                    <div className="w-48 h-48 bg-[#0b0c0f] rounded-lg border-2 border-slate-800 p-4 font-mono text-[10px] text-green-500 shadow-inner flex flex-col justify-center">
                        <div className="mb-2 text-center text-slate-400 border-b border-slate-800 pb-2">CHANNELS</div>
                        <div className="flex justify-between"><span>CH1 (Roll)</span> <span>{rcChannels[0]}</span></div>
                        <div className="flex justify-between"><span>CH2 (Pit)</span> <span>{rcChannels[1]}</span></div>
                        <div className="flex justify-between"><span>CH3 (Thr)</span> <span className="text-amber-400 font-bold">{rcChannels[2]}</span></div>
                        <div className="flex justify-between mb-4"><span>CH4 (Yaw)</span> <span>{rcChannels[3]}</span></div>
                        
                        <div className="text-center text-[9px] text-slate-600 mt-auto">
                            Hold W/S for Throttle<br/>
                            Use Arrows for Pitch/Roll
                        </div>
                    </div>

                    {/* Right Gimbal (Pitch / Roll) */}
                    <div className="flex flex-col items-center gap-4">
                        <div className="text-slate-400 font-bold tracking-widest text-sm">PITCH / ROLL</div>
                        <div className="relative w-64 h-64 bg-[#111217] rounded-full border-[8px] border-[#2a2d36] shadow-[inset_0_10px_30px_rgba(0,0,0,0.8)] flex items-center justify-center">
                            
                            {/* Crosshairs */}
                            <div className="absolute w-full h-[2px] bg-slate-700/50"></div>
                            <div className="absolute h-full w-[2px] bg-slate-700/50"></div>
                            
                            {/* Stick Head */}
                            <div 
                                className="absolute w-14 h-14 bg-[radial-gradient(ellipse_at_top,_var(--tw-gradient-stops))] from-slate-400 to-slate-700 rounded-full shadow-2xl border-2 border-slate-800 transition-all duration-75 ease-out z-10 flex items-center justify-center"
                                style={{
                                    left: `calc(${rightStickX}% - 28px)`,
                                    top: `calc(${rightStickY}% - 28px)`
                                }}
                            >
                                <div className="w-8 h-8 rounded-full border-4 border-slate-900/40 pattern-dots"></div>
                            </div>
                        </div>
                        <div className="flex gap-4 text-xs font-mono text-slate-500">
                            <span className={keys.current.ArrowLeft ? 'text-blue-400' : ''}>◀</span>
                            <span className={keys.current.ArrowUp ? 'text-blue-400' : ''}>▲</span>
                            <span className={keys.current.ArrowDown ? 'text-blue-400' : ''}>▼</span>
                            <span className={keys.current.ArrowRight ? 'text-blue-400' : ''}>▶</span>
                        </div>
                    </div>

                </div>
            </div>
        </div>
    );
};

export default VirtualControl;
