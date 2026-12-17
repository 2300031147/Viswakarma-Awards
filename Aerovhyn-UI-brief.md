# Aerovhyn UI reference for new projects

## Copy into a development brief

Build a compact, dark desktop control station around one full-size work surface. Keep the main task visible while users inspect devices, edit settings or monitor live values. Use a horizontal navigation bar, a narrow left tool rail, one contextual drawer, a right column of live status cards and an optional lower-left preview. Keep controls in consistent locations as the number of devices changes. Use plain language, short labels and outlined icons. Give selected items a clear outline and show unavailable actions with a reason. Reserve colour for meaningful distinctions such as device identity. Keep secondary pages inside the same shell.

## Desktop layout

| Region | Aerovhyn implementation | Adaptation |
|---|---|---|
| Top bar | 58 px minimum height. Brand and mode on the left, scrollable tabs in the middle, status on the right. | Keep the current workspace and operating mode visible. |
| Main canvas | Satellite map fills the area below the header. | Substitute a floor plan, video, editor or other primary work surface. |
| Left rail | 72 px wide, inset 14 px. Icons above short action labels. | Group frequent tools and actions here. |
| Drawer | Starts 96 px from the left, up to 388 px wide. Fixed title, close button and scrolling body. | Show one list, configuration form or planning tool at a time. |
| Right column | 216 px wide. Instruments above scrollable telemetry cards with two-column metrics. | Show a summary and selectable items with values and units. |
| Lower left | Optional 248 px wide, 16∶9 camera preview. | Use for secondary context or omit it. |
| Top centre | Temporary confirmation slider with a cancel action. | Show the action and affected targets before consequential operations. |

## Visual tokens

~~~css
:root {
  --bg: #181818;
  --surface: #212121;
  --surface2: #292929;
  --line: #383838;
  --text: #e4e4e4;
  --muted: #9b9b9b;
  --radius: 8px;
  font-family: Inter, "Segoe UI", Arial, sans-serif;
}
~~~

- Use 10–11 px for metadata, 12–14 px for controls and 17 px bold for the brand. Use Consolas or monospace for readings and IDs.
- Use 1 px borders, 6–8 px gaps between related controls and 12–16 px panel padding. Use 6 px corners on buttons and 10 px on floating panels.
- Active tabs use #f2f2f2 with #111 text. Buttons are at least 36 px high by default. Use a visible keyboard focus outline and 150 ms colour transitions.
- Floating panels use slightly translucent dark backgrounds with subtle blur. Keep the underlying workspace legible.

## Behaviour to preserve

- Synchronize selection across the canvas, list and detail controls. Make individual and group scope explicit.
- Keep status cards scrollable as the fleet grows. Aerovhyn adds search above four devices.
- Show distinct waiting, empty, disconnected, stale and recovery states. Use text and icons alongside colour.
- Keep navigation available on secondary pages. At 980 px and below, wrap navigation onto a second row. At 860 px and below, stack tools and panels around a 460 px high canvas.
- Test with zero, one and many devices, long labels, a lost connection, keyboard navigation and narrow screens.

## Current project references

The React workspace is in frontend/src/App.jsx and its visual rules are in frontend/src/App.css. Reusable examples under frontend/src/components include ConfirmationSlider.jsx, AttitudeCompass.jsx, VideoSwitcher.jsx and Devices.jsx. Desktop uses Electron. Edge USB includes Device Management on desktop. Local development exposes Docker logs instead. Mission log and Flight replay are separate existing pages.
