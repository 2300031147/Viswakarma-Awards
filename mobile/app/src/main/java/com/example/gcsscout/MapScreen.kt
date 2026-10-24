package com.example.gcsscout

import android.annotation.SuppressLint
import android.webkit.JavascriptInterface
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.WebChromeClient
import android.widget.Toast
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.LocationOn
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken

@OptIn(ExperimentalMaterial3Api::class)
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun MapScreen(viewModel: TelemetryViewModel) {
    val context = LocalContext.current
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var drawMode by remember { mutableStateOf("mission") } // "mission" or "area"
    var speedLimitInput by remember { mutableStateOf(viewModel.speedLimit.toString()) }
    var heightLimitInput by remember { mutableStateOf(viewModel.heightLimit.toString()) }
    var manualLatInput by remember { mutableStateOf("") }
    var manualLonInput by remember { mutableStateOf("") }

    // Number of waypoints currently loaded
    val gson = Gson()
    val waypointsList = remember(viewModel.waypointsJson) {
        try {
            val type = object : TypeToken<List<Map<String, Double>>>() {}.type
            gson.fromJson<List<Map<String, Double>>>(viewModel.waypointsJson, type) ?: emptyList()
        } catch (e: Exception) {
            emptyList()
        }
    }

    // Periodically sync entire swarm positions to Leaflet WebView
    LaunchedEffect(viewModel.swarmDrones.size, viewModel.activeDrone.lat, viewModel.activeDrone.lon, viewModel.activeDrone.heading) {
        val swarmJson = viewModel.getSwarmJson()
        webViewRef?.evaluateJavascript(
            "updateSwarmPositions($swarmJson)",
            null
        )
    }

    Box(modifier = Modifier.fillMaxSize().background(Color(0xFF0B0F19))) {
        // WebView containing Leaflet Map
        AndroidView(
            factory = { ctx ->
                WebView(ctx).apply {
                    layoutParams = android.view.ViewGroup.LayoutParams(
                        android.view.ViewGroup.LayoutParams.MATCH_PARENT,
                        android.view.ViewGroup.LayoutParams.MATCH_PARENT
                    )
                    setLayerType(android.view.View.LAYER_TYPE_HARDWARE, null)
                    webViewClient = WebViewClient()
                    webChromeClient = WebChromeClient()
                    settings.javaScriptEnabled = true
                    settings.allowFileAccess = true
                    settings.domStorageEnabled = true
                    settings.loadWithOverviewMode = true
                    settings.useWideViewPort = true
                    
                    addJavascriptInterface(object {
                        @JavascriptInterface
                        fun onWaypointsUpdated(json: String) {
                            viewModel.waypointsJson = json
                        }

                        @JavascriptInterface
                        fun showToast(msg: String) {
                            post {
                                Toast.makeText(context, msg, Toast.LENGTH_SHORT).show()
                            }
                        }
                    }, "AndroidBridge")

                    val htmlContent = try {
                        ctx.assets.open("index.html").bufferedReader().use { it.readText() }
                    } catch (e: Exception) {
                        "<html><body>Error loading map assets: ${e.message}</body></html>"
                    }
                    loadDataWithBaseURL("https://appassets.androidplatform.net/", htmlContent, "text/html", "UTF-8", null)
                    webViewRef = this
                }
            },
            modifier = Modifier.fillMaxSize()
        )

        // Overlay controls for drawing modes
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .align(Alignment.TopCenter)
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            // Draw mode toggle (pill-shaped segmented control)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(50.dp))
                    .background(Color(0xFF131C2E))
                    .border(BorderStroke(1.dp, Color(0x3394A3B8)), RoundedCornerShape(50.dp))
                    .padding(3.dp),
                horizontalArrangement = Arrangement.spacedBy(4.dp)
            ) {
                Button(
                    onClick = {
                        drawMode = "mission"
                        webViewRef?.evaluateJavascript("setDrawMode('mission')", null)
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (drawMode == "mission") Color(0xFF2563EB) else Color.Transparent,
                        contentColor = if (drawMode == "mission") Color.White else Color(0xFF94A3B8)
                    ),
                    shape = RoundedCornerShape(50.dp),
                    modifier = Modifier.weight(1f),
                    contentPadding = PaddingValues(vertical = 8.dp)
                ) {
                    Icon(
                        Icons.Default.LocationOn,
                        contentDescription = "Mission Points",
                        modifier = Modifier.size(14.dp)
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text("Waypoints Grid", fontWeight = FontWeight.Bold, fontSize = 11.sp)
                }

                Button(
                    onClick = {
                        drawMode = "area"
                        webViewRef?.evaluateJavascript("setDrawMode('area')", null)
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = if (drawMode == "area") Color(0xFFF59E0B) else Color.Transparent,
                        contentColor = if (drawMode == "area") Color.White else Color(0xFF94A3B8)
                    ),
                    shape = RoundedCornerShape(50.dp),
                    modifier = Modifier.weight(1f),
                    contentPadding = PaddingValues(vertical = 8.dp)
                ) {
                    Icon(
                        Icons.Default.PlayArrow,
                        contentDescription = "Survey Boundary",
                        modifier = Modifier.size(14.dp)
                    )
                    Spacer(modifier = Modifier.width(6.dp))
                    Text("Survey Polygon", fontWeight = FontWeight.Bold, fontSize = 11.sp)
                }
            }

            // Command context panel based on selected mode
            Card(
                colors = CardDefaults.cardColors(containerColor = Color(0xF2131C2E)),
                shape = RoundedCornerShape(14.dp),
                border = BorderStroke(1.dp, Color(0xFF1E293B)),
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(
                    modifier = Modifier.padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    if (drawMode == "area") {
                        Text(
                            text = "Tap on the map to define the survey area boundary for the swarm.",
                            color = Color(0xFF94A3B8),
                            fontSize = 11.sp
                        )
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            OutlinedButton(
                                onClick = { webViewRef?.evaluateJavascript("clearArea()", null) },
                                border = BorderStroke(1.dp, Color(0xFFEF4444)),
                                colors = ButtonDefaults.outlinedButtonColors(contentColor = Color(0xFFEF4444)),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1f)
                            ) {
                                Icon(Icons.Default.Delete, contentDescription = "Clear Area", modifier = Modifier.size(14.dp))
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("Clear Area", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            }

                            Button(
                                onClick = { webViewRef?.evaluateJavascript("generateLawnmowerGrid()", null) },
                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB)),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1.3f)
                            ) {
                                Icon(Icons.Default.PlayArrow, contentDescription = "Generate Grid", modifier = Modifier.size(14.dp))
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("Generate Grid", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    } else {
                        // Parameters row
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            OutlinedTextField(
                                value = speedLimitInput,
                                onValueChange = { 
                                    speedLimitInput = it 
                                    viewModel.speedLimit = it.toFloatOrNull() ?: 5.0f
                                },
                                label = { Text("Speed", color = Color(0xFF94A3B8), fontSize = 9.sp) },
                                suffix = { Text("m/s", color = Color(0xFF64748B), fontSize = 9.sp) },
                                colors = OutlinedTextFieldDefaults.colors(
                                    focusedBorderColor = Color(0xFF3B82F6),
                                    unfocusedBorderColor = Color(0xFF334155),
                                    focusedTextColor = Color.White,
                                    unfocusedTextColor = Color.White,
                                    focusedContainerColor = Color(0xFF0B0F19),
                                    unfocusedContainerColor = Color(0xFF0B0F19)
                                ),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1f),
                                singleLine = true
                            )
                            
                            OutlinedTextField(
                                value = heightLimitInput,
                                onValueChange = { 
                                    heightLimitInput = it 
                                    viewModel.heightLimit = it.toFloatOrNull() ?: 30.0f
                                },
                                label = { Text("Height", color = Color(0xFF94A3B8), fontSize = 9.sp) },
                                suffix = { Text("ft", color = Color(0xFF64748B), fontSize = 9.sp) },
                                colors = OutlinedTextFieldDefaults.colors(
                                    focusedBorderColor = Color(0xFF3B82F6),
                                    unfocusedBorderColor = Color(0xFF334155),
                                    focusedTextColor = Color.White,
                                    unfocusedTextColor = Color.White,
                                    focusedContainerColor = Color(0xFF0B0F19),
                                    unfocusedContainerColor = Color(0xFF0B0F19)
                                ),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1f),
                                singleLine = true
                            )
                        }

                        // Manual Waypoint Input Row
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            OutlinedTextField(
                                value = manualLatInput,
                                onValueChange = { manualLatInput = it },
                                label = { Text("Latitude", color = Color(0xFF94A3B8), fontSize = 9.sp) },
                                placeholder = { Text("16.5...", color = Color(0xFF475569), fontSize = 9.sp) },
                                colors = OutlinedTextFieldDefaults.colors(
                                    focusedBorderColor = Color(0xFF3B82F6),
                                    unfocusedBorderColor = Color(0xFF334155),
                                    focusedTextColor = Color.White,
                                    unfocusedTextColor = Color.White,
                                    focusedContainerColor = Color(0xFF0B0F19),
                                    unfocusedContainerColor = Color(0xFF0B0F19)
                                ),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1.2f),
                                singleLine = true
                            )
                            
                            OutlinedTextField(
                                value = manualLonInput,
                                onValueChange = { manualLonInput = it },
                                label = { Text("Longitude", color = Color(0xFF94A3B8), fontSize = 9.sp) },
                                placeholder = { Text("80.6...", color = Color(0xFF475569), fontSize = 9.sp) },
                                colors = OutlinedTextFieldDefaults.colors(
                                    focusedBorderColor = Color(0xFF3B82F6),
                                    unfocusedBorderColor = Color(0xFF334155),
                                    focusedTextColor = Color.White,
                                    unfocusedTextColor = Color.White,
                                    focusedContainerColor = Color(0xFF0B0F19),
                                    unfocusedContainerColor = Color(0xFF0B0F19)
                                ),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1.2f),
                                singleLine = true
                            )

                            Button(
                                onClick = {
                                    val lat = manualLatInput.toDoubleOrNull()
                                    val lon = manualLonInput.toDoubleOrNull()
                                    if (lat != null && lon != null) {
                                        webViewRef?.evaluateJavascript("addWaypointManually($lat, $lon)", null)
                                        manualLatInput = ""
                                        manualLonInput = ""
                                    } else {
                                        Toast.makeText(context, "Enter valid coordinates!", Toast.LENGTH_SHORT).show()
                                    }
                                },
                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB)),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.height(50.dp)
                            ) {
                                Icon(Icons.Default.Add, contentDescription = "Add WP", modifier = Modifier.size(16.dp))
                                Spacer(modifier = Modifier.width(4.dp))
                                Text("Add", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            }
                        }

                        // Waypoints planned status badge
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                modifier = Modifier
                                    .clip(RoundedCornerShape(20.dp))
                                    .background(Color(0x1A3B82F6))
                                    .padding(horizontal = 10.dp, vertical = 4.dp)
                            ) {
                                Icon(
                                    Icons.Default.LocationOn,
                                    contentDescription = "Waypoint Pin",
                                    modifier = Modifier.size(12.dp),
                                    tint = Color(0xFF38BDF8)
                                )
                                Text(
                                    text = "${waypointsList.size} Points Planned",
                                    color = Color(0xFF38BDF8),
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 10.sp
                                )
                            }

                            Text(
                                text = if (viewModel.autoLaunchSwarm) "⚡ Auto Arm/Launch: ON" else "Manual Launch",
                                color = if (viewModel.autoLaunchSwarm) Color(0xFF10B981) else Color(0xFF94A3B8),
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }

                        // Action Buttons: Clear & Distribute Swarm Mission
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            OutlinedButton(
                                onClick = {
                                    viewModel.sendSwarmCommand("clear_mission")
                                    webViewRef?.evaluateJavascript("clearPoints()", null)
                                },
                                border = BorderStroke(1.dp, Color(0xFFEF4444)),
                                colors = ButtonDefaults.outlinedButtonColors(contentColor = Color(0xFFEF4444)),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1f),
                                contentPadding = PaddingValues(vertical = 12.dp)
                            ) {
                                Icon(Icons.Default.Delete, contentDescription = "Clear", modifier = Modifier.size(14.dp))
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("Clear", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            }

                            Button(
                                onClick = {
                                    if (waypointsList.isEmpty()) {
                                        Toast.makeText(context, "Mark waypoints on map first!", Toast.LENGTH_SHORT).show()
                                        return@Button
                                    }
                                    viewModel.distributeSwarmMission(waypointsList)
                                },
                                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981)),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1.8f),
                                contentPadding = PaddingValues(vertical = 12.dp)
                            ) {
                                Icon(Icons.AutoMirrored.Filled.Send, contentDescription = "Upload", modifier = Modifier.size(14.dp))
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("🚀 Partition & Fly Swarm", fontSize = 11.sp, fontWeight = FontWeight.Bold)
                            }
                        }
                    }
                }
            }
        }

        // Auto-center / Follow button on map bottom-right
        FloatingActionButton(
            onClick = {
                webViewRef?.evaluateJavascript("fitSwarmBounds()", null)
            },
            containerColor = Color(0xFF2563EB),
            contentColor = Color.White,
            shape = RoundedCornerShape(50),
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(16.dp)
                .size(56.dp)
                .border(BorderStroke(1.dp, Color(0x66FFFFFF)), RoundedCornerShape(50))
        ) {
            Icon(Icons.Default.LocationOn, contentDescription = "Fit Swarm", modifier = Modifier.size(24.dp))
        }
    }
}
