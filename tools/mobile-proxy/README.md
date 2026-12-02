# Mobile proxy (phone simulator and route player)

A browser page that acts as a worker's phone against the real mobile API (`/api/v1/mobile/*`, contract rev 1.3.0, `docs/mobile/sync-contract.md`). It is a test tool only; the real app is built by the mobile team.

An interactive, standalone Android Studio-inspired mobile phone simulator and route player for the **Field Worker Tracker (FWT) Mobile Contract**.

It provides:
1. **Realistic Smartphone Interface**:
   - Modern phone chassis with status bar clock, battery indicator, and dynamic island.
   - **Authentication Gate**: Device login screen requesting Tally ID and Password. Only authenticated devices can access shifts, GPS tracking, and synced data.
   - **Today's Shift View**: Local shift alarm preview with chime test (`04:30 AM`), planned departure (`05:00 AM`), site hours (`06:00 – 15:30`), break window (`30 min midday`), camp details, and supervisor contact.
   - **GPS & Zone View**: Real-time Point-in-Polygon containment detection (`CAMP`, `TRANSIT`, `PERIMETER`, `INSIDE_WORKSITE`), live coordinates, accuracy, speed, and manual event buttons (`ENTRY`, `PING`, `EXIT`, `LOCATION OFF/ON`).
   - **30-Day Forward Roster**: Dynamic forward view of synced day plans with shift times, alarm times, working days, and rest days.
   - **Dedicated Profile View**: Shows worker name, tally ID, grade, contact phone, weekly off day, living camp, and direct supervisor contact with a 1-click call button.
   - **Sync & Settings View**: Sync engine controls (Full Snapshot, Delta Sync, Ack), cursor tracking, dynamic company settings breakdown, and privacy consent management.
2. **Interactive Waypoint Route Player**:
   - Play/Pause/Reset timeline playback with speed multiplier (`1x`, `10x`, `60x`, `300x`).
   - Scrub through the simulated day using the timeline slider.
   - **Work Date Selector (1–7 Day Window)**:
     - Select any work date within the valid ingestion window (today or past 1–7 days).
     - **Backend Constraints**:
       - Events older than 7 days are rejected with `TIMESTAMP_TOO_OLD`.
       - Events in the future (>5 minutes ahead of server clock) are rejected with `TIMESTAMP_IN_FUTURE`.
       - Transmission batches preserve current `device_clock_utc` to accurately emulate real-world offline batch synchronization without triggering false clock skew errors.
     - Automatically updates today's shift preview and highlights the simulated date across the 30-day forward roster.
   - Realistic geographic placement: Warsan Staff Accommodation Camp and Dubai Silicon Oasis Landscape Maintenance worksite are ~4.1 km apart, providing an authentic 10-15 minute commute.
   - Preset route templates:
     - **Standard Workday**: 05:00 Camp -> 05:35 Leave Camp -> 05:48 Transit -> 05:58 Geofence Buffer -> 06:02 Site Entry -> 06:07 Confirmation Ping -> 09:00/12:00/14:00 Work -> 15:31 Site Exit -> 16:00 Back at Camp.
     - **Late Arrival**: Arrives at site at 08:30 instead of 06:00.
     - **Midday Gap**: Leaves site from 11:30 to 13:00, then returns.
3. **Route Import & Export (JSON)**:
   - Import custom route JSON files generated externally or by UI tools.
   - Export currently loaded route waypoints to a `.json` file.
4. **Ground-Truth Attendance Analytics (Phase 08 Preparation)**:
   - Live analytics card showing exact calculated worked minutes inside the worksite polygon (e.g. 569m / 9h 29m), time in transit, and time at accommodation.
   - Cross-check and verify these ground truth figures against attendance engine calculations in Phase 08.
5. **REST Network & Audit Inspector**:
   - Live log of every HTTP request sent to the backend.
   - Displays method, endpoint, status code (`200 OK`, `401`, `409`, `422`), and latency in milliseconds.
   - Click any entry to inspect the full JSON Request and Response payloads.
   - **Export Network Log (JSON)**: One-click export of the complete HTTP exchange history (`fwt_network_traffic.json`) for debugging, audits, and automated validation.

---

## Quick start
1. Start the database, backend and web (root `README.md`).
2. Load data, either:
   - **the demo** (recommended): reset, import `tools/demo_data/FieldWorkerTracker_Demo_Import.xlsx`, run `tools/seed_demo_activity.py` (`docs/runbooks/07-demo-data.md`). Workers 2001–2024 sign in with their Tally ID and the demo password the generator sets (`Demo-Worker-2026`, or `FW_DEMO_WORKER_PASSWORD`); or
   - **the small Phase 07 seed:** `uv run --directory backend python ../tools/seed_phase07_demo.py` (worker `2001`, password `Welcome123!`, one site and one camp, 30 days of shifts). Use it only on a scratch database.
3. Serve the proxy and open it:
   ```bash
   python -m http.server 8085 --directory tools/mobile-proxy
   ```
   Then open http://localhost:8085. The backend must allow that origin (next section).

## Using it with the demo data
1. **Free the worker's phone.** The demo generator binds each worker to a `DEMO-<tally>` device, so the proxy's login gives `DEVICE_MISMATCH`. As Admin, open **Devices** in the web app and **Reset** that worker's device.
2. **Sign in** with the Tally ID and password, then **Full Sync**. Today's shift, the 30-day roster, the profile, the settings and the site and camp boundaries come from the server.
3. **Load a route** from `tools/demo_data/routes/` (2001 Mon/Wed/Fri, 2001 late arrival, 2001 Tue/Thu/Sat, 2010 at Le Pont, 2024 driver), pick **today** as the work date and press Play (60x or 300x).
4. Or use the **manual buttons**: Site Entry, Ping, Location OFF (raises `TRACKING_INTERRUPTED` on the dashboard), Location ON (clears it), Site Exit.
5. **Transmit Batch** uploads the events (`POST /api/v1/mobile/events/batch`). The web Live Map and Attendance show the result.
6. Before the next generator run, reset the device binding again: a worker bound to the proxy stops the generator.

## Pasting a boundary
On a worksite page in the web app, copy the boundary as GeoJSON or WKT. In the proxy, click **Paste Polygon**, choose Worksite, Accommodation or Custom, paste and **Apply to Map**. A signed-in worker's own sites and camp are drawn from sync without pasting.

## CORS Configuration

By default, the backend allows local development origins on common localhost ports (`http://localhost:8085`, `http://127.0.0.1:8085`, `http://localhost:5173`, etc.) via an origin regex in `fw.main`.

If you host the simulator on a remote server, external domain, or different port, configure `CORS_ORIGINS` in your `.env` file:

```env
# backend/.env or root .env
CORS_ORIGINS=["http://localhost:8085", "http://127.0.0.1:8085", "https://your-mobile-proxy-host.domain"]
```

---

## Route JSON Format

You can import any custom route using the **📂 Import Route JSON** button. The file must follow this JSON schema:

```json
{
  "name": "Custom Dubai Route",
  "waypoints": [
    {
      "time": "05:00:00",
      "lat": 25.15825,
      "lng": 55.41225,
      "label": "Warsan Camp Departure"
    },
    {
      "time": "05:48:00",
      "lat": 25.14200,
      "lng": 55.39500,
      "label": "Manama St Transit"
    },
    {
      "time": "06:02:00",
      "lat": 25.13100,
      "lng": 55.38400,
      "label": "Worksite Entry"
    },
    {
      "time": "12:00:00",
      "lat": 25.13050,
      "lng": 55.38350,
      "label": "Midday Break"
    },
    {
      "time": "15:31:00",
      "lat": 25.12650,
      "lng": 55.37800,
      "label": "Worksite Exit"
    },
    {
      "time": "16:00:00",
      "lat": 25.15825,
      "lng": 55.41225,
      "label": "Back at Camp"
    }
  ]
}
```
