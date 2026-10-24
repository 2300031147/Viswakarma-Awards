package com.example.gcsscout

import androidx.compose.animation.core.*
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DashboardScreen(viewModel: TelemetryViewModel) {
    var showIpDialog by remember { mutableStateOf(false) }
    var takeoffAltInput by remember { mutableStateOf("10.0") }
    var showModeDropdown by remember { mutableStateOf(false) }
    
    val currentModes = listOf("STABILIZE", "LOITER", "GUIDED", "RTL", "AUTO", "LAND")

    val activeDrone = viewModel.activeDrone
    val isOnline = activeDrone.last_seen > 0 && (System.currentTimeMillis() - activeDrone.last_seen) < 3500
    val onlineDroneCount = viewModel.swarmDrones.values.count { it.online || (it.last_seen > 0 && System.currentTimeMillis() - it.last_seen < 3500) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xFF0B0F19)) // Deep tactical dark background
            .padding(16.dp)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // App bar / Header
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(
                        text = "ApexSentinel.SWARM",
                        color = Color.White,
                        fontSize = 20.sp,
                        fontWeight = FontWeight.Black
                    )
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(6.dp))
                            .background(Color(0xFF2563EB))
                            .padding(horizontal = 6.dp, vertical = 2.dp)
                    ) {
                        Text(
                            text = "MOBILE GCS",
                            color = Color.White,
                            fontSize = 9.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }
                Text(
                    text = "Autonomous Tactical Swarm Controller",
                    color = Color(0xFF94A3B8),
                    fontSize = 11.sp
                )
            }
            
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                // GCS Connection status
                val isGcsConnected = viewModel.socketConnected
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    modifier = Modifier
                        .clip(RoundedCornerShape(20.dp))
                        .background(if (isGcsConnected) Color(0xFF1E293B) else Color(0xFF451A1A))
                        .border(
                            BorderStroke(1.dp, if (isGcsConnected) Color(0xFF10B981) else Color(0xFFEF4444)),
                            RoundedCornerShape(20.dp)
                        )
                        .padding(horizontal = 8.dp, vertical = 6.dp)
                ) {
                    Box(
                        modifier = Modifier
                            .size(6.dp)
                            .clip(RoundedCornerShape(50))
                            .background(
                                color = if (isGcsConnected) Color(0xFF10B981) else Color(0xFFEF4444),
                                shape = RoundedCornerShape(50)
                            )
                    )
                    Text(
                        text = if (isGcsConnected) "GCS ONLINE" else "GCS OFFLINE",
                        color = if (isGcsConnected) Color(0xFF10B981) else Color(0xFFEF4444),
                        fontSize = 9.sp,
                        fontWeight = FontWeight.Bold
                    )
                }

                // Settings icon
                IconButton(
                    onClick = { showIpDialog = true },
                    colors = IconButtonDefaults.iconButtonColors(containerColor = Color(0xFF1E293B)),
                    modifier = Modifier.size(36.dp)
                ) {
                    Text("⚙️", fontSize = 16.sp)
                }
            }
        }

        // Swarm Fleet Selector Bar
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Color(0xFF1E293B)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "SWARM FLEET MATRIX",
                        color = Color(0xFF94A3B8),
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        text = "$onlineDroneCount Online / ${viewModel.swarmDrones.size} Total",
                        color = Color(0xFF38BDF8),
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold
                    )
                }

                // Horizontal scrollable drone chips
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    // ALL Swarm chip
                    val isAllSelected = viewModel.selectedTargetDrone == "ALL"
                    FilterChip(
                        selected = isAllSelected,
                        onClick = { viewModel.selectedTargetDrone = "ALL" },
                        label = {
                            Text(
                                text = "🌐 ALL SWARM",
                                fontWeight = FontWeight.Bold,
                                fontSize = 11.sp
                            )
                        },
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = Color(0xFF2563EB),
                            selectedLabelColor = Color.White,
                            containerColor = Color(0xFF1E293B),
                            labelColor = Color(0xFF94A3B8)
                        ),
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = isAllSelected,
                            borderColor = if (isAllSelected) Color(0xFF3B82F6) else Color(0xFF334155)
                        )
                    )

                    // Individual drone chips
                    viewModel.swarmDrones.values.forEach { drone ->
                        val isSelected = viewModel.selectedTargetDrone == drone.drone_id
                        val isDroneOnline = drone.online || (drone.last_seen > 0 && System.currentTimeMillis() - drone.last_seen < 3500)
                        FilterChip(
                            selected = isSelected,
                            onClick = { viewModel.selectedTargetDrone = drone.drone_id },
                            leadingIcon = {
                                Box(
                                    modifier = Modifier
                                        .size(8.dp)
                                        .clip(RoundedCornerShape(50))
                                        .background(if (isDroneOnline) Color(0xFF10B981) else Color(0xFFEF4444))
                                )
                            },
                            label = {
                                Text(
                                    text = "${drone.name} (${drone.bat}%)",
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 11.sp
                                )
                            },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = Color(0xFF2563EB),
                                selectedLabelColor = Color.White,
                                containerColor = Color(0xFF1E293B),
                                labelColor = Color(0xFF94A3B8)
                            ),
                            border = FilterChipDefaults.filterChipBorder(
                                enabled = true,
                                selected = isSelected,
                                borderColor = if (isSelected) Color(0xFF3B82F6) else Color(0xFF334155)
                            )
                        )
                    }
                }
            }
        }

        // Swarm Autonomous Execution Card
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
            shape = RoundedCornerShape(14.dp),
            border = BorderStroke(1.dp, Color(0xFF2563EB).copy(alpha = 0.5f)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("⚡", fontSize = 14.sp)
                        Text(
                            text = "SWARM AUTONOMOUS CONTROLLER",
                            color = Color(0xFF38BDF8),
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Bold
                        )
                    }
                    Switch(
                        checked = viewModel.autoLaunchSwarm,
                        onCheckedChange = { viewModel.autoLaunchSwarm = it },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = Color.White,
                            checkedTrackColor = Color(0xFF2563EB),
                            uncheckedThumbColor = Color(0xFF94A3B8),
                            uncheckedTrackColor = Color(0xFF1E293B)
                        ),
                        modifier = Modifier.height(24.dp)
                    )
                }

                Text(
                    text = if (viewModel.autoLaunchSwarm) 
                        "✅ Auto Execution: Arm -> Staggered Takeoff -> Fly Sectors -> Return & Land" 
                    else 
                        "⏸️ Manual Mode: Upload mission items, trigger launch manually",
                    color = Color(0xFF94A3B8),
                    fontSize = 10.sp
                )

                // End Action selector (RTL vs LAND)
                Text(
                    text = "ON MISSION COMPLETE",
                    color = Color(0xFF94A3B8),
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Button(
                        onClick = { viewModel.swarmEndAction = "RTL" },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (viewModel.swarmEndAction == "RTL") Color(0xFF2563EB) else Color(0xFF1E293B)
                        ),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.weight(1f).height(40.dp)
                    ) {
                        Text("🏠 Return & Land at Base", fontSize = 10.sp, fontWeight = FontWeight.Bold)
                    }

                    Button(
                        onClick = { viewModel.swarmEndAction = "LAND_AT_END" },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (viewModel.swarmEndAction == "LAND_AT_END") Color(0xFF2563EB) else Color(0xFF1E293B)
                        ),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.weight(1f).height(40.dp)
                    ) {
                        Text("🛬 Land at Last Point", fontSize = 10.sp, fontWeight = FontWeight.Bold)
                    }
                }

                // Collision Deconfliction Buffers Row
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    OutlinedTextField(
                        value = viewModel.altitudeStepFt.toString(),
                        onValueChange = { viewModel.altitudeStepFt = it.toFloatOrNull() ?: 8.0f },
                        label = { Text("Alt Separation", fontSize = 9.sp, color = Color(0xFF94A3B8)) },
                        suffix = { Text("ft/drone", fontSize = 9.sp, color = Color(0xFF64748B)) },
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = Color(0xFF3B82F6),
                            unfocusedBorderColor = Color(0xFF334155),
                            focusedTextColor = Color.White,
                            unfocusedTextColor = Color.White
                        ),
                        modifier = Modifier.weight(1f),
                        singleLine = true
                    )

                    OutlinedTextField(
                        value = viewModel.staggerDelaySec.toString(),
                        onValueChange = { viewModel.staggerDelaySec = it.toFloatOrNull() ?: 3.0f },
                        label = { Text("Launch Stagger", fontSize = 9.sp, color = Color(0xFF94A3B8)) },
                        suffix = { Text("sec/drone", fontSize = 9.sp, color = Color(0xFF64748B)) },
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = Color(0xFF3B82F6),
                            unfocusedBorderColor = Color(0xFF334155),
                            focusedTextColor = Color.White,
                            unfocusedTextColor = Color.White
                        ),
                        modifier = Modifier.weight(1f),
                        singleLine = true
                    )
                }
            }
        }

        // Fleet Telemetry Section
        TelemetrySection(activeDrone, isOnline, viewModel.selectedTargetDrone)

        // Takeoff Control Card
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Color(0xFF1E293B)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = "TAKEOFF CONFIGURATION (${viewModel.selectedTargetDrone})",
                    color = Color(0xFF94A3B8),
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold
                )
                
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    OutlinedTextField(
                        value = takeoffAltInput,
                        onValueChange = { takeoffAltInput = it },
                        label = { Text("Target Altitude (m)", color = Color(0xFF94A3B8), fontSize = 10.sp) },
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = Color(0xFF3B82F6),
                            unfocusedBorderColor = Color(0xFF334155),
                            focusedTextColor = Color.White,
                            unfocusedTextColor = Color.White
                        ),
                        modifier = Modifier.weight(1f),
                        singleLine = true
                    )
                    
                    Button(
                        onClick = {
                            val alt = takeoffAltInput.toFloatOrNull() ?: 10.0f
                            viewModel.sendSwarmCommand("takeoff", mapOf("alt" to alt))
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB)),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.height(56.dp)
                    ) {
                        Text("🚀 TAKEOFF", fontWeight = FontWeight.Bold, fontSize = 12.sp)
                    }
                }
            }
        }

        // Flight Commands Grid
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Color(0xFF1E293B)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text(
                        text = "FLIGHT CONTROLS",
                        color = Color(0xFF94A3B8),
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold
                    )
                    Text(
                        text = "Target: ${viewModel.selectedTargetDrone}",
                        color = Color(0xFF38BDF8),
                        fontSize = 10.sp,
                        fontWeight = FontWeight.Bold
                    )
                }

                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    val armLabel = if (viewModel.selectedTargetDrone == "ALL") "⚡ ARM ALL SWARM" else "⚡ ARM (${viewModel.selectedTargetDrone})"
                    val disarmLabel = if (viewModel.selectedTargetDrone == "ALL") "🛑 DISARM ALL" else "🛑 DISARM (${viewModel.selectedTargetDrone})"
                    CommandButton(armLabel, Color(0xFF10B981), Modifier.weight(1f)) { viewModel.sendSwarmCommand("arm") }
                    CommandButton(disarmLabel, Color(0xFFF59E0B), Modifier.weight(1f)) { viewModel.sendSwarmCommand("disarm") }
                }

                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    val landLabel = if (viewModel.selectedTargetDrone == "ALL") "🛬 LAND ALL" else "🛬 LAND"
                    val rtlLabel = if (viewModel.selectedTargetDrone == "ALL") "🏠 RTL ALL (BASE)" else "🏠 RTL (BASE)"
                    CommandButton(landLabel, Color(0xFFEF4444), Modifier.weight(1f)) { viewModel.sendSwarmCommand("land") }
                    CommandButton(rtlLabel, Color(0xFF6366F1), Modifier.weight(1f)) { viewModel.sendSwarmCommand("rtl") }
                }

                HorizontalDivider(color = Color(0xFF1E293B))

                Text(
                    text = "PAYLOAD & SUBSYSTEMS",
                    color = Color(0xFF94A3B8),
                    fontSize = 9.sp,
                    fontWeight = FontWeight.Bold
                )

                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    CommandButton("🔓 SERVO OPEN", Color(0xFF0EA5E9), Modifier.weight(1f)) { viewModel.sendSwarmCommand("servo_open") }
                    CommandButton("🔒 SERVO CLOSE", Color(0xFF0EA5E9), Modifier.weight(1f)) { viewModel.sendSwarmCommand("servo_close") }
                }

                Row(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    CommandButton("🛡️ SET INDOOR MODE", Color(0xFF64748B), Modifier.weight(1f)) { viewModel.sendSwarmCommand("indoor_mode") }
                }
            }
        }

        // Mode Selector Card
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Color(0xFF1E293B)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = "FLIGHT MODE CONTROL",
                    color = Color(0xFF94A3B8),
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold
                )

                Box(modifier = Modifier.fillMaxWidth()) {
                    OutlinedButton(
                        onClick = { showModeDropdown = true },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(8.dp),
                        colors = ButtonDefaults.outlinedButtonColors(contentColor = Color.White),
                        border = BorderStroke(1.dp, Color(0xFF334155))
                    ) {
                        Text(text = "CURRENT MODE: ${activeDrone.mode}", color = Color.White, fontWeight = FontWeight.Bold)
                    }

                    DropdownMenu(
                        expanded = showModeDropdown,
                        onDismissRequest = { showModeDropdown = false },
                        modifier = Modifier.background(Color(0xFF1E293B))
                    ) {
                        currentModes.forEach { mode ->
                            DropdownMenuItem(
                                text = { Text(mode, color = Color.White) },
                                onClick = {
                                    showModeDropdown = false
                                    viewModel.sendSwarmCommand("set_mode", mapOf("mode" to mode))
                                }
                            )
                        }
                    }
                }
            }
        }
    }

    // IP Config Dialog
    if (showIpDialog) {
        var ipInput by remember { mutableStateOf(viewModel.serverIp) }
        Dialog(onDismissRequest = { showIpDialog = false }) {
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = Color(0xFF1E293B),
                modifier = Modifier.padding(16.dp)
            ) {
                Column(
                    modifier = Modifier.padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(16.dp)
                ) {
                    Text(
                        text = "ApexSentinel Swarm Backend Connection",
                        color = Color.White,
                        fontSize = 16.sp,
                        fontWeight = FontWeight.Bold
                    )

                    OutlinedTextField(
                        value = ipInput,
                        onValueChange = { ipInput = it },
                        label = { Text("Server IP Address", color = Color(0xFF94A3B8)) },
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = Color(0xFF3B82F6),
                            unfocusedBorderColor = Color(0xFF475569),
                            focusedTextColor = Color.White,
                            unfocusedTextColor = Color.White
                        ),
                        singleLine = true
                    )

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.End,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        TextButton(onClick = { showIpDialog = false }) {
                            Text("Cancel", color = Color(0xFF94A3B8))
                        }
                        Spacer(modifier = Modifier.width(8.dp))
                        Button(
                            onClick = {
                                viewModel.updateServerIp(ipInput)
                                showIpDialog = false
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB))
                        ) {
                            Text("Connect")
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun TelemetrySection(drone: DroneTelemetry, isOnline: Boolean, target: String) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                text = "LIVE TELEMETRY (${if (target == "ALL") "FLEET SUMMARY" else drone.name})",
                color = Color(0xFF94A3B8),
                fontSize = 10.sp,
                fontWeight = FontWeight.Bold
            )
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                Box(
                    modifier = Modifier
                        .size(6.dp)
                        .clip(RoundedCornerShape(50))
                        .background(if (isOnline) Color(0xFF10B981) else Color(0xFFEF4444))
                )
                Text(
                    text = if (isOnline) "${drone.status} (${drone.mode})" else "OFFLINE",
                    color = if (isOnline) Color(0xFF10B981) else Color(0xFFEF4444),
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold
                )
            }
        }

        Row(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            TelemetryCard("ALTITUDE", String.format("%.1fm", drone.alt), Color(0xFF3B82F6), Modifier.weight(1f))
            TelemetryCard("SPEED", String.format("%.1fm/s", drone.speed), Color(0xFF10B981), Modifier.weight(1f))
        }
        Row(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            TelemetryCard("BATTERY", "${drone.bat}%", Color(0xFFF59E0B), Modifier.weight(1f))
            TelemetryCard("VOLTAGE", String.format("%.1fV", drone.bat_voltage), Color(0xFFEF4444), Modifier.weight(1f))
        }
        Row(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier.fillMaxWidth()
        ) {
            TelemetryCard("GPS SATELLITES", "${drone.gps_sats} sats", Color(0xFF0EA5E9), Modifier.weight(1f))
            TelemetryCard("HEADING", "${drone.heading}°", Color(0xFF8B5CF6), Modifier.weight(1f))
        }
    }
}

@Composable
fun TelemetryCard(label: String, valStr: String, accentColor: Color, modifier: Modifier = Modifier) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, Color(0xFF1E293B)),
        modifier = modifier
    ) {
        Column(
            modifier = Modifier.padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp)
        ) {
            Text(
                text = label,
                color = Color(0xFF94A3B8),
                fontSize = 9.sp,
                fontWeight = FontWeight.Bold
            )
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(3.dp, 14.dp)
                        .background(accentColor)
                )
                Spacer(modifier = Modifier.width(6.dp))
                Text(
                    text = valStr,
                    color = Color.White,
                    fontSize = 16.sp,
                    fontWeight = FontWeight.Bold,
                    fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace
                )
            }
        }
    }
}

@Composable
fun CommandButton(text: String, color: Color, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Button(
        onClick = onClick,
        colors = ButtonDefaults.buttonColors(containerColor = color),
        shape = RoundedCornerShape(8.dp),
        modifier = modifier.height(44.dp)
    ) {
        Text(text = text, fontWeight = FontWeight.Bold, fontSize = 11.sp)
    }
}
