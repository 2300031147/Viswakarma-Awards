# All-drone camera wall

Open **Cameras** (`/#cameras`) to see every recent drone's RGB and thermal inputs together. The existing monochrome shell remains unchanged. Both camera slots are shown per drone; a missing camera is labelled unavailable rather than displaying fabricated imagery. Search by drone name/ID or filter RGB/thermal without leaving the page.

`GET /api/cameras` returns lightweight camera metadata, without image bytes or source credentials. Camera registration accepts an authenticated, enrolled drone even before GPS telemetry arrives. Freshness checks use both capture and receipt times; older out-of-order frames cannot replace newer ones. The JPEG endpoint refuses frames older than five seconds. Camera-only aircraft disappear from the inventory after ten minutes without camera/fleet contact, preserving saved identities.

The page polls metadata every two seconds and loads previews for visible cards. Hidden pages suspend polling. Pause freezes previews and does not disable inference on the drone. This is a bandwidth-limited JPEG preview, not full-rate RTSP video.

The edge capture script now reports whether a local inference model is enabled and its filename alongside each frame. Older scripts show detection state as unreported. The page also shows the latest reported candidates per drone/sensor; these require human review. It does not claim that thermal sensing or an uncalibrated moving camera produces a validated survivor location. No new detection toggle is implied by the preview controls.

Physical operation requires configured camera sources, the edge capture service, network connectivity and optional local model weights. Pis that are offline must receive the staged script update when they reconnect.
