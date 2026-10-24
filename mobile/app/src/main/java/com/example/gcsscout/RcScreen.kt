package com.example.gcsscout

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
fun RcScreen(viewModel: TelemetryViewModel) {
    var roll by remember { mutableStateOf(1500f) }
    var pitch by remember { mutableStateOf(1500f) }
    var throttle by remember { mutableStateOf(1000f) }
    var yaw by remember { mutableStateOf(1500f) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xFF0B0F19))
            .padding(16.dp)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        // Title
        Column {
            Text(
                text = "MANUAL OVERRIDE (RC)",
                color = Color.White,
                fontSize = 20.sp,
                fontWeight = FontWeight.Bold
            )
            Text(
                text = "Direct transmitter overrides via ApexSentinel Swarm Backend",
                color = Color(0xFF94A3B8),
                fontSize = 12.sp
            )
        }

        // Target drone selector chips
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Color(0xFF1E293B)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = "TARGET DRONE OVERRIDE",
                    color = Color(0xFF94A3B8),
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold
                )

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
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
                        )
                    )

                    viewModel.swarmDrones.values.forEach { drone ->
                        val isSelected = viewModel.selectedTargetDrone == drone.drone_id
                        FilterChip(
                            selected = isSelected,
                            onClick = { viewModel.selectedTargetDrone = drone.drone_id },
                            label = {
                                Text(
                                    text = drone.name,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 11.sp
                                )
                            },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = Color(0xFF2563EB),
                                selectedLabelColor = Color.White,
                                containerColor = Color(0xFF1E293B),
                                labelColor = Color(0xFF94A3B8)
                            )
                        )
                    }
                }
            }
        }

        // Sliders list
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF131C2E)),
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Color(0xFF1E293B)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp)
            ) {
                Text(
                    text = "TRANSMITTER CHANNELS (${viewModel.selectedTargetDrone})",
                    color = Color(0xFF94A3B8),
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold
                )

                // Roll Slider
                ChannelSlider(
                    label = "Roll (CH1)",
                    value = roll,
                    onValueChange = { roll = it },
                    accentColor = Color(0xFF3B82F6)
                )

                // Pitch Slider
                ChannelSlider(
                    label = "Pitch (CH2)",
                    value = pitch,
                    onValueChange = { pitch = it },
                    accentColor = Color(0xFF10B981)
                )

                // Throttle Slider
                ChannelSlider(
                    label = "Throttle (CH3)",
                    value = throttle,
                    onValueChange = { throttle = it },
                    accentColor = Color(0xFFF59E0B)
                )

                // Yaw Slider
                ChannelSlider(
                    label = "Yaw (CH4)",
                    value = yaw,
                    onValueChange = { yaw = it },
                    accentColor = Color(0xFF8B5CF6)
                )
            }
        }

        // Buttons row
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Button(
                onClick = {
                    val channels = listOf(
                        roll.toInt(),
                        pitch.toInt(),
                        throttle.toInt(),
                        yaw.toInt(),
                        0, 0, 0, 0
                    )
                    viewModel.sendSwarmCommand("rc_override", mapOf("channels" to channels))
                },
                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF2563EB)),
                shape = RoundedCornerShape(8.dp),
                modifier = Modifier
                    .weight(1f)
                    .height(50.dp)
            ) {
                Text("TEST SEND", fontWeight = FontWeight.Bold, fontSize = 13.sp)
            }

            Button(
                onClick = {
                    // Reset local values
                    roll = 1500f
                    pitch = 1500f
                    throttle = 1000f
                    yaw = 1500f
                    // Send zeroes to release control back to flight controller
                    val releaseChannels = listOf(0, 0, 0, 0, 0, 0, 0, 0)
                    viewModel.sendSwarmCommand("rc_override", mapOf("channels" to releaseChannels))
                },
                colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFEF4444)),
                shape = RoundedCornerShape(8.dp),
                modifier = Modifier
                    .weight(1f)
                    .height(50.dp)
            ) {
                Text("RELEASE CONTROL", fontWeight = FontWeight.Bold, fontSize = 13.sp)
            }
        }

        // Warnings / Info Card
        Card(
            colors = CardDefaults.cardColors(containerColor = Color(0xFF1A1F2C)),
            shape = RoundedCornerShape(12.dp),
            border = BorderStroke(1.dp, Color(0xFF334155)),
            modifier = Modifier.fillMaxWidth()
        ) {
            Column(
                modifier = Modifier.padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text(
                    text = "⚠️ Safety Notice",
                    color = Color(0xFFF59E0B),
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold
                )
                Text(
                    text = "RC Override maps custom PWM signals over telemetry. Verify the target drone is disarmed or tethered before executing manual joystick tests. Release control instantly in case of unexpected movements.",
                    color = Color(0xFF94A3B8),
                    fontSize = 11.sp
                )
            }
        }
    }
}

@Composable
fun ChannelSlider(
    label: String,
    value: Float,
    onValueChange: (Float) -> Unit,
    accentColor: Color
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(label, color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.Medium)
            Text(
                text = value.toInt().toString(),
                color = accentColor,
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
                fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace
            )
        }
        Slider(
            value = value,
            onValueChange = onValueChange,
            valueRange = 1000f..2000f,
            steps = 99,
            colors = SliderDefaults.colors(
                thumbColor = accentColor,
                activeTrackColor = accentColor,
                inactiveTrackColor = Color(0xFF334155)
            ),
            modifier = Modifier.fillMaxWidth()
        )
    }
}
