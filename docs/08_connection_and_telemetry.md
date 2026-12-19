# 8. Connection Lifecycle and Telemetry

What the app does from the moment the cable is plugged in, how it keeps watch while streaming, and how it behaves when something is wrong.

## 8.1 Link states

```mermaid
stateDiagram-v2
    [*] --> Disconnected
    Disconnected --> Opening: controller attached and permission granted
    Opening --> Handshake: bridge configured
    Handshake --> Incompatible: version mismatch
    Handshake --> Topology: hello reply ok
    Topology --> Verify: topology accepted
    Verify --> Mismatch: nodes differ from configuration
    Mismatch --> RampUp: user continues, or auto-heal succeeds
    Verify --> RampUp: all nodes match
    RampUp --> Streaming
    Streaming --> Degraded: fault or missing nodes
    Degraded --> Streaming: cleared
    Streaming --> Disconnected: cable removed
    Degraded --> Disconnected: cable removed
    Mismatch --> Disconnected
    Incompatible --> Disconnected
```

The engine keeps running in every state. With no link it renders to the preview only, so the app is fully usable without the jacket.

## 8.2 Initialisation on connect

Not a rescan. A check that the jacket still matches the stored configuration, then go. Target: light within two seconds of plugging in.

| Step | Action | On failure |
| :-: | :--- | :--- |
| 1 | Detect the controller on USB, get permission (remembered after the first time), open it, select FIFO mode, flush both directions | Show "controller not responding" |
| 2 | Send `HELLO`. Read gateware version, protocol version, port table, capabilities | Incompatible versions: explain which side needs updating. No streaming |
| 3 | Rebuild the wire table if the port table differs from the cached one | |
| 4 | Send `SET_TOPOLOGY` (format, baud, nodes per chain, configuration hash). Receive the topology epoch and the maximum frame rate | Rejected: show reason |
| 5 | **Quick verify.** Ask the controller to confirm each expected node: every chain reports the short id of the node at each slot. Compare with the configuration | See 8.3 |
| 6 | Read `SYS_STATUS`: supply type and negotiated power. Set the engine's power budgets and the brightness cap | No LED supply: stay connected, show "no LED power", preview only |
| 7 | Send `SET_PARAMS` (brightness, poll policy, watchdog) | |
| 8 | Start streaming black frames, then fade the master up over about a second so the supply sees a ramp and not a step | |
| 9 | Streaming | |

Step 5 costs one short poll per node. At a few hundred microseconds each, 850 nodes is well under a second. Whether the FPGA runs this sweep itself on request or the app drives it with individual node commands is a gateware decision; the app only needs the result list.

## 8.3 When the jacket does not match the configuration

| Finding | Meaning | App response |
| :--- | :--- | :--- |
| A node does not answer | Unplugged, dead, or a broken cable (everything after it on the chain will also be missing) | Mark missing, keep streaming to the rest, show which chain and slot on the debug page |
| One slot answers with an unknown id, everything else matches | A node was replaced | Offer to accept the replacement into the configuration at the same position (one tap). No rescan |
| Several ids are in the wrong places, or on other chains | Cables were re-plugged | Show the differences. Offer "continue anyway" (content will be scrambled on those chains) or "go to rescan" |
| Extra nodes beyond the configuration | The jacket grew | Ignore them and suggest a rescan |
| Node reports a different model or firmware revision | Mixed hardware | Warn |

The user's rule holds: a full rescan only happens when the user starts it from settings.

## 8.4 Steady state

Running concurrently while streaming:

| Activity | Rate | Detail |
| :--- | :--- | :--- |
| Frames out | Frame rate | [Document 7](07_usb_link_and_packing.md) |
| System status in | 20 to 50 per second | Updates power budgets, current graph, latency measurement |
| Node telemetry in | One node per frame | Updates the per-node table |
| Latency measurement | Continuous | Time from sending frame N to status reporting N as displayed. Feeds predictive rendering |
| Health evaluation | Once per second | Rules in 8.5 |
| Session log | Continuous, low rate | Peak temperatures, current, faults, underruns, with timestamps, kept for the debug page and export |

### The telemetry store

One place in the core holds the latest known state of the jacket, readable by the UI and the engine:

- Per node: temperature, local voltage, status flags, error counters, age of the sample, estimated power from the engine's model, short history.
- Per chain: nodes present, lowest voltage, estimated current against the port limit, communication errors.
- System: supply, measured current and its history, rail voltage, controller temperature, hardware brightness scale, fault flags, link counters, measured end-to-end latency.

### Per-node power is an estimate

There is no current sensor per node or per port. The thermal view's "power draw" axis is the engine's own estimate from the pixels it sent and the LED current model. The total of those estimates is continuously compared with the measured LED-rail current, and the ratio is shown, so drift in the model is visible and can be corrected with one calibration factor.

## 8.5 Health rules and responses

| Condition | Response |
| :--- | :--- |
| Node temperature above a warning level | Highlight on the thermal view. The node derates itself; the engine also lowers that node's brightness trim so the picture stays even |
| Many nodes warm | Lower the global brightness cap gradually; tell the user |
| Chain voltage low at the far end | Lower that chain's current budget |
| Measured current near the supply limit while the engine's estimate says it should not be | The model is off: recalibrate the factor, warn |
| Hardware brightness limiting is active | The engine's shaping was not enough: tighten the engine budget so the hardware limiter goes idle again |
| Buffer underruns or dropped frames rising | Step down frame rate or pixel format, show on the debug page |
| Node stops answering mid-session | Mark missing, event in log, keep streaming |
| Supply changes (for example PD renegotiated lower) | Recompute budgets immediately |
| Controller fault flag | Fade to black, show the fault, resume when cleared |

## 8.6 Disconnects and app lifetime

- **Cable pulled:** the controller's watchdog blanks the jacket. The app returns to `Disconnected`, keeps the engine and analysis running, and reconnects automatically when the controller reappears.
- **App in the background or screen off:** streaming continues from a foreground service ([document 9](09_app_ui.md)). This is the normal way the jacket is used, with the phone in a pocket.
- **App killed:** the watchdog blanks the jacket or starts the controller's built-in idle pattern.
- **Phone getting hot or battery low:** the analysis steps down tiers first, then the frame rate, with a notification.

## 8.7 Service functions

Available from the settings and debug page through the same link:

- Test patterns: all red, green, blue, white ramp at a safe level, per-chain colours, slot numbers.
- Locate: tap a node in a viewport to flash it on the jacket; or trigger a node and see which one lights in the viewport.
- Node test mode (the firmware's built-in test sequence) for one node or one chain.
- Commissioning and scan: discovery, ordering and placement, which rewrite the wiring section of the configuration ([document 6](06_jacket_config.md)).
- Export of the session log and the current configuration.
