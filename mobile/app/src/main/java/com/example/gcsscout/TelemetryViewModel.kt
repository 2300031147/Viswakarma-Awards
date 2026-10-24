package com.example.gcsscout

import android.app.Application
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.widget.Toast
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import io.socket.client.IO
import io.socket.client.Socket
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.net.URISyntaxException

data class DroneTelemetry(
    val drone_id: String = "drone-1",
    val name: String = "Drone 1",
    val color: String = "#3b82f6",
    val online: Boolean = false,
    val last_seen: Long = 0L,
    val lat: Double = 16.506,
    val lon: Double = 80.648,
    val alt: Float = 0.0f,
    val bat: Int = 0,
    val bat_voltage: Float = 0.0f,
    val bat_current: Float = 0.0f,
    val bat_time_min: Float = 0.0f,
    val gps_sats: Int = 0,
    val status: String = "DISARMED",
    val speed: Float = 0.0f,
    val mode: String = "UNKNOWN",
    val heading: Int = 0
)

class TelemetryViewModel(application: Application) : AndroidViewModel(application) {

    private val sharedPrefs = application.getSharedPreferences("gcs_scout_prefs", Context.MODE_PRIVATE)
    
    // Server IP state
    var serverIp by mutableStateOf(sharedPrefs.getString("server_ip", "100.99.48.29") ?: "100.99.48.29")
        private set

    // Swarm target selection: "ALL" or specific drone ID (e.g. "drone-1")
    var selectedTargetDrone by mutableStateOf("ALL")

    // Dynamic Swarm Fleet State Map: drone_id -> DroneTelemetry
    val swarmDrones = mutableStateMapOf<String, DroneTelemetry>()

    // Swarm Autonomous & Collision Deconfliction Configuration
    var autoLaunchSwarm by mutableStateOf(true)
    var swarmEndAction by mutableStateOf("RTL") // "RTL" (Return & Land at Launch Point) or "LAND_AT_END"
    var altitudeStepFt by mutableStateOf(8.0f) // ~2.5m separation buffer
    var staggerDelaySec by mutableStateOf(3.0f) // 3s launch buffer
    var speedLimit by mutableStateOf(5.0f)
    var heightLimit by mutableStateOf(30.0f)

    // Primary/Selected drone convenience properties
    val activeDrone: DroneTelemetry
        get() {
            if (selectedTargetDrone != "ALL" && swarmDrones.containsKey(selectedTargetDrone)) {
                return swarmDrones[selectedTargetDrone]!!
            }
            return swarmDrones.values.firstOrNull { it.online }
                ?: swarmDrones.values.firstOrNull()
                ?: DroneTelemetry()
        }

    val droneLat: Double get() = activeDrone.lat
    val droneLon: Double get() = activeDrone.lon
    val droneAlt: Float get() = activeDrone.alt
    val droneBat: Int get() = activeDrone.bat
    val droneVoltage: Float get() = activeDrone.bat_voltage
    val droneCurrent: Float get() = activeDrone.bat_current
    val droneTimeMin: Float get() = activeDrone.bat_time_min
    val droneGpsSats: Int get() = activeDrone.gps_sats
    val droneStatus: String get() = activeDrone.status
    val droneSpeed: Float get() = activeDrone.speed
    val droneMode: String get() = activeDrone.mode
    val droneHeading: Int get() = activeDrone.heading
    val lastHeartbeat: Long get() = activeDrone.last_seen

    // Waypoints state (locally planned/imported)
    var waypointsJson by mutableStateOf("[]")

    private var socket: Socket? = null
    var socketConnected by mutableStateOf(false)
        private set

    private val httpClient = OkHttpClient()
    private val gson = Gson()
    private val mainHandler = Handler(Looper.getMainLooper())

    init {
        // Initialize with default fallback drone
        swarmDrones["drone-1"] = DroneTelemetry(drone_id = "drone-1", name = "Drone 1", color = "#3b82f6")
        connectSocket()
    }

    fun updateServerIp(ip: String) {
        serverIp = ip
        sharedPrefs.edit().putString("server_ip", ip).apply()
        disconnectSocket()
        connectSocket()
    }

    private fun connectSocket() {
        try {
            val options = IO.Options().apply {
                forceNew = true
                reconnection = true
                transports = arrayOf("websocket")
            }
            val socketUrl = "http://$serverIp:5000"
            Log.d("GCS_SWARM", "Connecting socket to $socketUrl")
            socket = IO.socket(socketUrl, options)
            
            socket?.on(Socket.EVENT_CONNECT) {
                Log.d("GCS_SWARM", "Socket.IO connected")
                mainHandler.post {
                    socketConnected = true
                    Toast.makeText(getApplication(), "🔌 Connected to ApexSentinel Swarm Backend!", Toast.LENGTH_SHORT).show()
                }
            }?.on(Socket.EVENT_DISCONNECT) {
                Log.d("GCS_SWARM", "Socket.IO disconnected")
                mainHandler.post {
                    socketConnected = false
                }
            }?.on(Socket.EVENT_CONNECT_ERROR) { args ->
                val error = args.firstOrNull()?.toString() ?: "Connection Error"
                Log.e("GCS_SWARM", "Socket Error: $error")
                mainHandler.post {
                    socketConnected = false
                }
            }?.on("swarm_update") { args ->
                if (args.isNotEmpty()) {
                    try {
                        val payload = args[0].toString()
                        val type = object : TypeToken<Map<String, Map<String, Any>>>() {}.type
                        val swarmMap: Map<String, Map<String, Any>> = gson.fromJson(payload, type)
                        
                        mainHandler.post {
                            swarmMap.forEach { (dId, info) ->
                                val data = (info["data"] as? Map<*, *>) ?: emptyMap<String, Any>()
                                val updated = DroneTelemetry(
                                    drone_id = dId,
                                    name = (info["name"] as? String) ?: dId,
                                    color = (info["color"] as? String) ?: "#3b82f6",
                                    online = (info["online"] as? Boolean) ?: false,
                                    last_seen = (info["last_seen"] as? Number)?.toLong() ?: System.currentTimeMillis(),
                                    lat = (data["lat"] as? Number)?.toDouble() ?: 16.506,
                                    lon = (data["lon"] as? Number)?.toDouble() ?: 80.648,
                                    alt = (data["alt"] as? Number)?.toFloat() ?: 0.0f,
                                    bat = (data["bat"] as? Number)?.toInt() ?: 0,
                                    bat_voltage = (data["bat_voltage"] as? Number)?.toFloat() ?: 0.0f,
                                    bat_current = (data["bat_current"] as? Number)?.toFloat() ?: 0.0f,
                                    bat_time_min = (data["bat_time_min"] as? Number)?.toFloat() ?: 0.0f,
                                    gps_sats = (data["gps_sats"] as? Number)?.toInt() ?: 0,
                                    status = (data["status"] as? String) ?: "DISARMED",
                                    speed = (data["speed"] as? Number)?.toFloat() ?: 0.0f,
                                    mode = (data["mode"] as? String) ?: "UNKNOWN",
                                    heading = (data["heading"] as? Number)?.toInt() ?: 0
                                )
                                swarmDrones[dId] = updated
                            }
                        }
                    } catch (e: Exception) {
                        Log.e("GCS_SWARM", "Error parsing swarm_update: ${e.message}")
                    }
                }
            }?.on("telemetry_update") { args ->
                if (args.isNotEmpty()) {
                    try {
                        val payload = args[0].toString()
                        val type = object : TypeToken<Map<String, Any>>() {}.type
                        val updateMap: Map<String, Any> = gson.fromJson(payload, type)
                        
                        val dId = (updateMap["drone_id"] as? String) 
                            ?: (if (updateMap["drone"] == "scout") "drone-1" else updateMap["drone"]?.toString())
                            ?: "drone-1"

                        val data = updateMap["data"] as? Map<*, *>
                        if (data != null) {
                            mainHandler.post {
                                val current = swarmDrones[dId] ?: DroneTelemetry(drone_id = dId)
                                swarmDrones[dId] = current.copy(
                                    online = true,
                                    last_seen = System.currentTimeMillis(),
                                    lat = (data["lat"] as? Number)?.toDouble() ?: current.lat,
                                    lon = (data["lon"] as? Number)?.toDouble() ?: current.lon,
                                    alt = (data["alt"] as? Number)?.toFloat() ?: current.alt,
                                    bat = (data["bat"] as? Number)?.toInt() ?: current.bat,
                                    bat_voltage = (data["bat_voltage"] as? Number)?.toFloat() ?: current.bat_voltage,
                                    bat_current = (data["bat_current"] as? Number)?.toFloat() ?: current.bat_current,
                                    bat_time_min = (data["bat_time_min"] as? Number)?.toFloat() ?: current.bat_time_min,
                                    gps_sats = (data["gps_sats"] as? Number)?.toInt() ?: current.gps_sats,
                                    status = (data["status"] as? String) ?: current.status,
                                    speed = (data["speed"] as? Number)?.toFloat() ?: current.speed,
                                    mode = (data["mode"] as? String) ?: current.mode,
                                    heading = (data["heading"] as? Number)?.toInt() ?: current.heading
                                )
                            }
                        }
                    } catch (e: Exception) {
                        Log.e("GCS_SWARM", "Error parsing telemetry: ${e.message}")
                    }
                }
            }
            socket?.connect()
        } catch (e: URISyntaxException) {
            Log.e("GCS_SWARM", "Socket URL syntax error: ${e.message}")
        }
    }

    private fun disconnectSocket() {
        socket?.disconnect()
        socket?.off()
        socket = null
    }

    // Sends command to targeted drone or ALL via /api/swarm/command
    fun sendSwarmCommand(action: String, params: Map<String, Any> = emptyMap(), target: String = selectedTargetDrone) {
        val url = "http://$serverIp:5000/api/swarm/command"
        val payload = mutableMapOf<String, Any>(
            "target" to target,
            "act" to action.uppercase(),
            "action" to action.uppercase()
        )
        payload.putAll(params)

        val jsonPayload = gson.toJson(payload)
        val body = jsonPayload.toRequestBody("application/json; charset=utf-8".toMediaType())
        val request = Request.Builder().url(url).post(body).build()

        httpClient.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                mainHandler.post {
                    Toast.makeText(getApplication(), "❌ Backend Connection Failed", Toast.LENGTH_SHORT).show()
                }
            }

            override fun onResponse(call: Call, response: Response) {
                mainHandler.post {
                    if (response.isSuccessful) {
                        Toast.makeText(getApplication(), "✅ Command [$action] Sent to [$target]", Toast.LENGTH_SHORT).show()
                    } else {
                        Toast.makeText(getApplication(), "❌ Server Error: ${response.code}", Toast.LENGTH_SHORT).show()
                    }
                }
            }
        })
    }

    // Legacy sendCommand helper
    fun sendCommand(endpoint: String, payload: Map<String, Any> = emptyMap()) {
        sendSwarmCommand(action = endpoint, params = payload)
    }

    // Distributes waypoints across active swarm drones with collision deconfliction and return to launch
    fun distributeSwarmMission(waypointsList: List<Map<String, Double>>) {
        val url = "http://$serverIp:5000/api/swarm/distribute_mission"
        val payload = mapOf(
            "waypoints" to waypointsList,
            "speed_limit" to speedLimit,
            "height_limit" to heightLimit,
            "auto_launch" to autoLaunchSwarm,
            "end_action" to swarmEndAction,
            "altitude_step_ft" to altitudeStepFt,
            "stagger_delay_sec" to staggerDelaySec
        )

        val jsonPayload = gson.toJson(payload)
        val body = jsonPayload.toRequestBody("application/json; charset=utf-8".toMediaType())
        val request = Request.Builder().url(url).post(body).build()

        httpClient.newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                mainHandler.post {
                    Toast.makeText(getApplication(), "❌ Swarm Mission Upload Failed", Toast.LENGTH_SHORT).show()
                }
            }

            override fun onResponse(call: Call, response: Response) {
                mainHandler.post {
                    if (response.isSuccessful) {
                        Toast.makeText(getApplication(), "🚀 Swarm Mission Partitioned & Uploaded!", Toast.LENGTH_LONG).show()
                    } else {
                        Toast.makeText(getApplication(), "❌ Mission Upload Error: ${response.code}", Toast.LENGTH_SHORT).show()
                    }
                }
            }
        })
    }

    fun uploadMission(waypointsList: List<Map<String, Double>>, speedLimitVal: Float, heightLimitVal: Float) {
        speedLimit = speedLimitVal
        heightLimit = heightLimitVal
        distributeSwarmMission(waypointsList)
    }

    // Helper for MapScreen to get multi-drone JSON for the WebView
    fun getSwarmJson(): String {
        return gson.toJson(swarmDrones)
    }

    override fun onCleared() {
        super.onCleared()
        disconnectSocket()
    }
}
