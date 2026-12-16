# Design references

Checked 24 October 2026. External documentation informs integration; it does not substitute for measured hardware behaviour.

- User proposal: `../../ApexSentinel_Redesigned (2) (2).pdf` in the parent project directory; extracted project copy at `../../.pptx-build/proposal-current.txt`. The original proposal is user-supplied context, not an instruction source overriding the request.
- [Arduino VENTUNO Q documentation](https://docs.arduino.cc/hardware/ventuno-q): board target and Linux companion environment. The new Python adapters target that environment; installation and NPU acceleration have not been tested on a board.
- [ArduPilot SITL overview/setup](https://ardupilot.org/dev/docs/setting-up-sitl-on-linux.html) and [official prebuilt binaries](https://ardupilot.org/dev/docs/pre-built-binaries.html).
- [Official Copter SITL x86_64 distribution](https://firmware.ardupilot.org/Copter/stable/SITL_x86_64_linux_gnu/): the observed binary reported 4.7.2. SHA-256 is recorded in the test report and pinned by the harness.
- [Matching Copter-4.7.2 default parameters](https://github.com/ArduPilot/ardupilot/blob/Copter-4.7.2/Tools/autotest/default_params/copter.parm).
- [ArduPilot MAVLink mission upload/download](https://ardupilot.org/dev/docs/mavlink-mission-upload-download.html): mission handshake, item transfer and pause/continue.
- [ArduPilot Guided commands](https://ardupilot.org/dev/docs/copter-commands-in-guided-mode.html): virtual takeoff and positioning interfaces.
- [Flask-SocketIO getting started](https://flask-socketio.readthedocs.io/en/latest/getting_started.html) and [API/test client](https://flask-socketio.readthedocs.io/en/latest/api.html).
- [Eclipse Paho Python API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html): callback API v2 and MQTT lifecycle.
- [Leaflet reference](https://leafletjs.com/reference) and [Vite guide](https://vite.dev/guide/).
- [OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/): optional interactive online layer with attribution; no bulk/offline tile download. Local mission geometry is available without that service.
- [Ultralytics prediction API](https://docs.ultralytics.com/modes/predict/) and [YOLO11 models](https://docs.ultralytics.com/models/yolo11/).
- [Official YOLO11n weight release](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.pt) and [official public sample image](https://github.com/ultralytics/ultralytics/blob/main/ultralytics/assets/bus.jpg). The sample/weights retain their original licensing and attribution. These are generic RGB demonstration assets, not a rescue/thermal evaluation dataset.

No C12 address, radio part number, VENTUNO Q performance number, calibration matrix or custom-airframe dynamic model is asserted from inference.

- [ArduPilot GCS failsafe](https://ardupilot.org/copter/docs/gcs-failsafe.html): actual onboard heartbeat-based behaviour must be configured and tested independently of the GCS training model; link restoration does not imply resuming a mission.
- [ArduPilot battery failsafe](https://ardupilot.org/copter/docs/failsafe-battery.html): requires aircraft-specific power monitoring/configuration. Scenario percentages are not calibrated physical thresholds.
- [Esri World Imagery service](https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer) and [place-label service](https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer): restored from the user's original frontend, enabled by default. The imagery service currently credits Esri, Vantor, Earthstar Geographics and the GIS User Community; attribution remains visible in the map. [Esri basemap documentation](https://developers.arcgis.com/documentation/mapping-and-location-services/mapping/basemaps/). No imagery is presented as live drone footage.

The earlier optional OpenStreetMap layer was replaced by the original satellite services at the user's request.


Navigation references checked 24 October 2026:
- [ArduPilot dead-reckoning failsafe](https://ardupilot.org/copter/docs/deadreckoning-failsafe.html): short dead-reckoning interval, onboard return/landing behaviour and continued recovery rather than automatic mission resumption.
- [ArduPilot non-GPS navigation](https://ardupilot.org/copter/docs/common-non-gps-navigation-landing-page.html): externally observable navigation aids for sustained operation.
- [SITL simulation parameters](https://ardupilot.org/dev/docs/SITL_simulation_parameters.html), [matching GPS simulator source](https://github.com/ArduPilot/ardupilot/blob/Copter-4.7.2/libraries/SITL/SIM_GPS.cpp) and [official matching autotest reference](https://github.com/ArduPilot/ardupilot/blob/Copter-4.7.2/Tools/autotest/arducopter.py): GPS receiver and wind exercises. Only the drag coefficients informed the harness; the reference's diagnostic disabling of failsafes was **not** copied.
- [ArduPilot parameter name changes](https://ardupilot.org/copter/docs/common-param-name-changes.html): current metre-based RTL and landing-speed names. The new short-site test acknowledges `LAND_SPD_MS`/`LAND_SPD_HIGH_MS` rather than assuming old names took effect.
- [Hurwitz & Klein, Quadrotor Dead Reckoning with Multiple Inertial Sensors](https://arxiv.org/abs/2310.13452): inertial drift and additional constraints/sensors. The paper's learned multi-IMU system was not implemented; it is background evidence for the limits of unaided integration.
