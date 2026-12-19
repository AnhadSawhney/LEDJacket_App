# 7. USB Link and Packing

How the LED colour buffer becomes bytes on USB, in an order the FPGA can forward to the RS-485 buses with almost no logic, and what else travels on the link.

**The authoritative protocol specification now lives in the firmware repository (`LEDJacket_FW/docs/protocol/`). Where the two differ, the firmware repository wins.**

**Status of this document:** the app side is a firm plan. The exact header layouts and opcodes are a *proposal* to be agreed with whoever writes the gateware. The gateware does not exist yet, so the simplest thing for the FPGA should win any disagreement.

## 7.1 The physical link

| Item | Value |
| :--- | :--- |
| Connector | The data USB-C port on the central controller |
| Bridge | FT2232H, channel A in FT245 synchronous FIFO mode, 8 data lines plus handshake to the ECP5, clocked at 60 MHz by the FT2232H |
| USB | High-speed bulk. One OUT endpoint (host to FPGA), one IN endpoint (FPGA to host) |
| Host | The phone (Android USB host mode) or a laptop |
| Channel B | Left for FPGA programming and debug |
| Power | The data port does not power the jacket and the controller does not back-feed it. The phone runs on its battery while streaming. **Open:** confirm whether the phone can or should charge during use, which would need a different arrangement |

Host-side facts the transport layer must handle:

- Synchronous FIFO mode has to be selected by the host with a vendor control request after opening the device, and the FT2232H's configuration EEPROM must have channel A set to FIFO mode.
- Every USB packet the FT2232H sends to the host starts with 2 status bytes that are not FPGA data and must be stripped.
- The FT2232H holds back short reads for its latency timer unless the FPGA uses the send-immediate pin. Set the timer to its minimum and have the gateware flush telemetry.
- On Android, plain Java bulk transfers may not sustain the rate needed (see 7.6). The transport is written so its inner loop can be swapped for a native implementation using the same device handle.

## 7.2 What the FPGA has to do with a frame

From the schematic: 80 ports, each with its own FPGA transmit line, all transmitting at once. Per the firmware draft, each chain receives one continuous "train" per frame: a short header, then each node's pixel block in chain order, then a checksum. Each node counts bytes to find its own block. A pause on the line marks the end of the train, and all nodes latch together.

Two properties follow:

1. **A train must not stall.** A gap in the middle looks like end-of-frame to the nodes. So once the FPGA starts a frame it needs every chain's next byte on time, for all chains in parallel.
2. **All chains advance together**, one byte per byte-time each.

So the natural thing to hand the FPGA is the data in the order it will consume it: byte 0 for every chain, then byte 1 for every chain, and so on.

## 7.3 Frame payload order: ragged byte interleave

Definitions, fixed when the topology is set:

- `C` = number of active chains, in the FPGA's chain index order `c = 0 .. C-1`.
- `L[c]` = payload length of chain `c` in bytes = (nodes on that chain) x (bytes per node in the current pixel format).
- `P[c][k]` = byte `k` of chain `c`'s pixel payload: its nodes' blocks back to back, slot 0 first, each block in the node's wire order from the node model.

The frame payload is:

```
for k = 0 .. max(L) - 1:
    for c = 0 .. C - 1:
        if k < L[c]:
            emit P[c][k]
```

Total payload = sum of `L[c]`. No padding.

Example with three chains of payload length 2, 4 and 3 (letters are chains, digits are byte indexes):

```
a0 b0 c0   a1 b1 c1   b2 c2   b3
```

What the FPGA needs to unpack it:

- One byte counter `k` and one chain counter `c`.
- The table `L[c]`, which it has from the topology message.
- For each arriving byte: give it to chain `c`, step `c` to the next chain with `L[c] > k`, and when `c` wraps, increment `k`.

It adds each chain's train header and checksum itself. The phone sends pixel bytes only.

### Why this order

| Order | FPGA cost | Problem |
| :--- | :--- | :--- |
| Chain after chain (all of chain 0, then chain 1, ...) | Must store the whole frame before starting, then read 80 places at once | Needs external memory and random access. Adds a frame of latency |
| Node blocks interleaved (396 bytes for chain 0, 396 for chain 1, ...) | A 396-byte buffer per chain | Workable, more memory, more control logic |
| Byte interleave padded to the longest chain | One counter | Wastes USB bandwidth on padding when chains differ in length |
| **Ragged byte interleave** | Two counters and a compare | None found. Buffering in a single first-in-first-out memory is shared evenly by all chains |

The single shared buffer matters: USB delivers data in bursts with gaps of a millisecond or more, so the FPGA must buffer ahead before it starts a train. With this order, any amount buffered is automatically the same number of milliseconds for every chain.

### What the phone does

The packer holds one precomputed table, built when the configuration loads or the link reports its port table:

```
wire_table[i] = index into the LED colour buffer (LED number and channel) for payload byte i
```

Per frame it is a single gather loop over that table, about 340,000 bytes at full build. Padding bytes in the node model point at a constant zero. All of the reordering (chain interleave, slot order, node string order, colour channel order, triangle orientation) is baked into that one table, so none of it costs anything at run time and none of it is hard-coded.

## 7.4 Pixel formats

| Format | Bytes per LED | Bytes per node | Longest-chain time at 3 Mbit/s, 13 nodes | Notes |
| :--- | :---: | :---: | :---: | :--- |
| RGB888 | 3 | 396 | 17.2 ms (about 58 frames/s) | Baseline |
| RGB565 | 2 | 264 | 11.5 ms (about 86 frames/s) | In the firmware draft. Saves bandwidth, costs colour depth at low brightness |
| Palette, solid per triangle | 1, or 3 per triangle | 132, or 6 | under 6 ms | In the firmware draft. Later, if wanted |

The app treats the format as a parameter of the link: it changes `L[c]` and the wire table and nothing else. The first version implements RGB888 only.

The frame rate the app renders at is derived, not chosen: the longest chain, the format and the baud rate give a maximum, and the app picks the highest standard rate under it.

**Transfer curve.** The 8-bit values on the wire are perceptually encoded with one fixed curve that the node firmware expands to linear light for its own high-resolution dimming. The user's gamma setting is applied in the engine before that encoding. The exact curve is to be agreed with the node firmware. **Open.**

## 7.5 Framing on USB

Both directions use the same envelope so one parser handles everything and resynchronises after any glitch:

| Field | Size | Purpose |
| :--- | :---: | :--- |
| Sync word | 4 | Find message boundaries |
| Type | 1 | Message kind |
| Sequence | 1 | Per-direction counter. Video frame sequence numbers are echoed in telemetry to measure delay |
| Flags | 1 | Type-specific |
| Reserved | 1 | |
| Payload length | 4 | Bytes |
| Topology epoch | 2 | The frame was packed for this topology. The FPGA drops frames whose epoch is stale |
| Header check | 2 | Lets the FPGA trust the length before the payload arrives |
| Payload | n | |
| Payload CRC-32 | 4 | |

If the payload check fails on a video frame that is already being forwarded, the FPGA does not send the latch for it, so every node keeps showing the previous frame. (The firmware plan sends each node its own addressed packet and then one latch to all chains at once.)

### Host to FPGA messages

| Type | Payload | When |
| :--- | :--- | :--- |
| `HELLO` | Host protocol version | First message after opening |
| `SET_TOPOLOGY` | Pixel format, baud selection, node count per chain index, configuration hash | After hello, and whenever the configuration changes. The reply carries the new topology epoch |
| `SET_PARAMS` | Master brightness cap, power budget overrides, telemetry poll policy, watchdog timeout, idle behaviour | Any time |
| `FRAME` | Ragged-interleaved pixel bytes | Every frame |
| `NODE_CMD` | Chain index plus a raw node command | Commissioning, scan, test modes, node locate, explicit telemetry requests |
| `GET_STATUS` | Which block is wanted | On demand |

### FPGA to host messages

| Type | Payload | Rate |
| :--- | :--- | :--- |
| `HELLO_REPLY` | Gateware version, protocol version, **port table** (for each chain index: port label, present or not), supported formats and baud rates, buffer size, supervisor firmware version | Once |
| `TOPOLOGY_REPLY` | Accepted or rejected, topology epoch, derived maximum frame rate | Per topology |
| `SYS_STATUS` | Supply source and negotiated power, bus voltage, measured LED current, LED rail voltage, controller temperature, brightness scale applied by hardware limiting, fault flags, last displayed frame sequence, frames received, frames dropped, buffer underruns, checksum errors | 20 to 50 per second |
| `NODE_TELEMETRY` | Chain index, slot, temperature, local supply voltage, status flags, error counters | One per polled node, at most one per frame |
| `NODE_REPLY` | Raw reply to a `NODE_CMD` | On demand |
| `EVENT` | Fault raised or cleared, node stopped answering, supply changed, watchdog fired | When it happens |
| (later) `IMU` | Orientation samples | When IMU boards exist |

Supervisor data (power negotiation, currents, controller temperature) is assumed to reach the phone through the FPGA, using the MCU-to-FPGA link on the board, so the phone needs only the one USB connection. **Open:** confirm.

## 7.6 Pacing, buffering and bandwidth

| Quantity | Value at full build (about 70 to 80 chains) |
| :--- | :--- |
| Frame size, RGB888 | about 337 kB |
| USB data rate at 58 frames/s | about 20 MB/s |
| Rate at which the FPGA drains its buffer while transmitting | 0.3 MB/s per chain, so 21 to 24 MB/s |
| FT2232H synchronous FIFO practical ceiling | 30 to 40 MB/s |

The margin between how fast the FPGA drains and how fast USB can refill is small. The contract that keeps this workable:

- **The host sends each frame as one burst, as fast as USB allows,** from a dedicated high-priority thread. Frames are paced by a timer at the frame period. The host never trickles a frame.
- **The FPGA decides when to start transmitting** (after a buffer threshold or after the whole frame). That choice trades latency against underrun risk and is the gateware's. The host does not need to know which is in use.
- **Slow USB stretches a frame instead of breaking it.** The firmware plan forwards one slot of every chain at a time as data arrives, and gaps between slots are harmless. The FPGA reports how long each frame took.
- **The host watches the counters.** Rising underruns mean lower the frame rate or switch pixel format. The settings page shows them.
- **Newest frame wins.** If a write is still in progress when the next frame is ready, the new frame replaces any frame waiting behind it.
- **Watchdog.** If no valid frame arrives for the configured timeout, the FPGA fades the jacket to black (or to a built-in idle pattern). The app relies on this for clean behaviour when it is killed or the cable is pulled.

Measuring real Android bulk throughput to an FT2232H is one of the first experiments ([document 10](10_roadmap_and_risks.md)). If it falls short, the options in order are: native USB transfer code, RGB565, a lower frame rate.

No compression. The link is not the bottleneck by enough to justify a decompressor in the FPGA, and compression would make frame timing data-dependent.

## 7.7 Telemetry polling

Hardware constraint: all 80 ports share one receive line into the FPGA, so one node can answer at a time, in the gap after a frame.

- Default policy, run by the FPGA with no host involvement: one node per frame, cycling through every node. At 58 frames per second and 850 nodes a full sweep takes about 15 seconds.
- The host can change the policy with `SET_PARAMS`: weight the last node of each chain more heavily (lowest supply voltage), revisit hot nodes more often, or pause polling.
- The host can ask for one specific node with `NODE_CMD` (used when the user taps a node in the thermal view).
- The app keeps a table of the latest sample per node with its age. A node that misses several polls in a row is flagged.

## 7.8 Differences from the firmware repo drafts

The firmware repository has protocol drafts from November 2026. This plan keeps their central idea (the phone pre-orders everything; the FPGA is a byte router; chains are interleaved) and differs as follows. Each item needs a decision when the gateware is designed.

| Firmware draft | Current hardware or this plan | Why |
| :--- | :--- | :--- |
| 70 chains, fixed 70-way interleave | Up to 80 FPGA ports; `C` and the port table are reported by the gateware | The schematic has 80 display ports |
| Shorter chains padded with zeros | Ragged interleave, no padding | Saves bandwidth, costs the FPGA one comparison |
| Fixed 72-byte telemetry packet at 200 per second, including five IMU orientations | Typed messages; IMU deferred | IMU boards are stalled; typed messages can grow without breaking the parser |
| Controller MCU and buck described as other parts | STM32G474 and the LM5137F buck, per schematic | Only affects which status fields exist |
| Receive multiplexing by diodes | Shared receive line with per-port receive enables through shift registers, per schematic | Same consequence for the app: one reply at a time |
| No protection against a frame packed for an old topology | Topology epoch in every frame | Prevents garbage on the jacket if the configuration changes mid-stream |
| Dynamic supply voltage scaling controlled over the link | Not assumed | Supervisor behaviour is firmware's decision; the app only displays what status reports |

## 7.9 Simulator

The core includes a software model of the FPGA's side of this protocol as a transport: it accepts the same bytes, checks framing and checksums, de-interleaves with the same two-counter logic, applies the node model in reverse, and returns an LED buffer plus synthetic telemetry (including injected faults). It is the reference for the gateware author, the test bench for the packer, and the "virtual jacket" for development with no hardware.
