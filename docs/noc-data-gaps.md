# NOC portal — data gaps

Notes on data the NOC operator portal *would* want but the current heartbeat
payload (see [`heartbeat-payload.md`](../heartbeat-payload.md)) does not carry,
plus the "extra" data it does carry and how the portal surfaces it.

## Missing — not in the payload today

These drive UI elements that currently fall back to a placeholder or a derived
approximation. Each would be a candidate v2 additive field (no version bump —
the payload contract already says fields grow within v2 without notice).

| Wanted | Why the portal wants it | Current fallback |
|---|---|---|
| **Node physical location** (GPS lat/lon or a placed x/y on a site map) | A real NOC wants a map, not just a list. Zones are logical, not spatial. | Grouped by `zone_id` only; no map view. |
| **Firmware / software version** per node | "Which nodes are on the old build?" is the first question during a rollout. | Not shown. `system.platform` is the OS string, not the MeshLink build. |
| **Node role / hardware model** (Pi 4 vs Pi 5 vs Mac mini) | Capacity planning and triage. | Inferred loosely from `system.platform`. |
| **Backend receive timestamp in the payload** | Online/offline is computed from the backend's own receive clock (Pi clocks drift — the spec says so). `sent_at` is shown but not trusted for liveness. | Backend stamps `received_at` on ingest; `sent_at` shown as "node clock". |
| **Signal / link quality** for batman-adv peers (per-link throughput, TQ) | `batman_peer_count` is just a count; a NOC wants to see weak backhaul links. | Only the peer count is shown. |
| **Stable phone identity / session count** | `phones.peers` are ephemeral transport ids (reconnect ⇒ new id), so we can't show "unique phones over time" or churn. | Shown as an instantaneous count + BLE/WiFi split only. |
| **Alert / event stream** (node restarts, drop-rate spikes) | Restarts are only inferable by watching `uptime_s` reset across consecutive beats; nothing pushes an event. | Not implemented — would need per-beat history diffing. |
| **Message queue depth / backpressure** | Health signal beyond CPU/mem. | Not in payload. |

## Extra — in the payload, shown without crowding the main view

The payload carries far more than a node list needs at a glance. To keep the
zone grid legible, the rich per-node data is **progressively disclosed**: the
card shows only status, phones, and battery; everything else lives in a detail
drawer that opens on click.

| Extra data | Where it surfaces |
|---|---|
| `relay.*` counters (received / accepted / dropped / forwarded / broadcast / attestations_cached) | Detail drawer — computed drop-rate shown as a small bar; raw counters in a table. |
| `system.*` (cpu_temp_c, load_avg_1m, mem/disk used) | Detail drawer — compact meter row; null-safe (Mac dev nodes omit several). |
| `phones.ble_count` / `wifi_count` split | Card sub-line (BLE vs WiFi mini-bar); individual `peers` only in the drawer. |
| `battery.charging` / `battery.source` | Battery pill on the card; source string in the drawer. |
| `uptime_s`, `heartbeat_version`, `sent_at`, `platform` | Detail drawer metadata line. |

## Null-handling rules (per the payload field notes)

- `battery == null` ⇒ render "mains / no battery", **never 0 %**.
- Any `system.*` field can be null on a platform that can't provide it — meters
  hide rather than show 0.
- `relay == null` ⇒ node hasn't relayed since boot; the relay panel says so.
