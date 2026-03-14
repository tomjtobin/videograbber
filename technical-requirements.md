# videograbber Technical Requirements

## Overview
This document proposes a technical design for `videograbber` that fits the existing Radioui data flow:

- sensor services publish structured messages to MQTT
- an ingest/bridge process stores time-indexed observations in Postgres
- the UI queries Postgres via HTTP API
- `dbgen` can serialize/replay the DB-backed event stream

`videograbber` should follow the same pattern: it publishes **clip metadata** and **detection metadata** (plate, make/model, etc.) with precise timestamps.

Clips are the primary artifact: a clip event should be emitted for every captured clip, even when no detections are available (or ALPR fails).

## High-level Architecture

### Components
- **videograbber service**
  - connects to a camera input (RTSP/V4L2/file)
  - triggers on motion/external trigger/sampling
  - captures clip
  - obtains detections (ALPR and/or make/model)
  - publishes structured events to MQTT
  - maintains a bounded local buffer for offline delivery

- **camera endpoint / NVR / edge device (optional)**
  - may do ALPR itself and provide plate text via API or metadata stream
  - may host the clip storage

- **radioui ingest/bridge (existing)**
  - subscribes to new MQTT topics
  - validates and stores in Postgres
  - ensures timestamps are normalized (UTC)

- **radioui UI (existing + additions)**
  - queries a new API to list observations / detections for a time window
  - optionally queries nearby radio presence/events to correlate
  - displays clip preview and metadata

### Event Types
Two canonical event types are recommended:

1. **Clip event**: describes a video clip and where it can be fetched.
2. **Detection event**: describes a plate/make/model detection with time and reference to a clip.

## MQTT Integration

### Topics
Suggested topics (final naming flexible):
- `radioui/video/clip`
- `radioui/video/detection`

Optional (for radio-driven capture):
- `radioui/video/trigger` (consumed by `videograbber`)

### Payload format
- JSON payloads
- All timestamps are RFC3339 UTC
- Required fields include `camera_id`, `clip_id`, and times

#### Trigger event example (optional)
This enables "capture video when radios are present" even if ALPR returns no plate. A process that already has radio presence state (typically `dbgen-mqtt-dbevents`, which derives `device_presence` and `car_presence`) can publish a trigger.

```json
{
  "trigger_id": "t_car_car7_20260204T075900Z",
  "trigger_time": "2026-02-04T07:59:00.000Z",
  "source_kind": "car",
  "source_id": "car7",
  "pre_roll_seconds": 3,
  "post_roll_seconds": 7,
  "camera_id": "driveway1",
  "reason": "car_presence_open"
}
```

Embedded crop example (from `clips/crops/c_20260314_000905Z_4fa849c6_f000175_8LN2521_0776.jpg`):

```json
{
  "detection_id": "d_driveway1_20260314T000922776Z_02",
  "camera_id": "driveway1",
  "clip_id": "c_20260314_000905Z_4fa849c6",
  "observed_at": "2026-03-14T00:09:22.776399Z",
  "source": "yolo26",
  "clip_seq": 1,
  "input_time": "04:45",
  "type": "plate",
  "value": "8LN2521",
  "confidence": 0.31,
  "bbox": {"x": 0.24, "y": 0.57, "w": 0.17, "h": 0.05},
  "crop_uri": "file://./clips/crops/c_20260314_000905Z_4fa849c6_f000175_8LN2521_0776.jpg",
  "crop_b64": "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAIBAQEBAQIBAQECAgICAgQDAgICAgUEBAMEBgUGBgYFBgYGBwkIBgcJBwYGCAsICQoKCgoKBggLDAsKDAkKCgr/.../ioorrotpCUUXbJoI4/llXPcZqYzxgcyD86KKuUnqNRQ03kCDiUciuZ1+/V7j923frRRXM3oPY//2Q=="
}
```

The sample `crop_b64` above is truncated for readability; real messages contain the full base64 payload.

#### Detection event examples (current `yolo26` output style)

Notes:
- `detection_id` timestamp token should be derived from `observed_at` (UTC, millisecond precision), not clip start.
- `_<nn>` is a disambiguation suffix when multiple detections share the same camera + millisecond timestamp.
- `crop_b64` is optional and present when `mqtt.include_crop_b64: true`.

```json
{
  "detection_id": "d_driveway1_20260302T223108239Z_00",
  "camera_id": "driveway1",
  "clip_id": "c_20260302_223106Z_299a8e23",
  "observed_at": "2026-03-02T22:31:08.239729Z",
  "source": "yolo26",
  "clip_seq": 22,
  "type": "plate",
  "value": "6JPR822",
  "confidence": 0.6344326152630965,
  "bbox": {"x": 0.9166666666666666, "y": 0.55, "w": 0.07916666666666666, "h": 0.05078125},
  "crop_uri": "file://./clips/crops/c_20260302_223106Z_299a8e23_f000030_6JP_0767.jpg",
  "crop_b64": "...optional base64 jpg bytes..."
}
{
  "detection_id": "d_driveway1_20260302T223107239Z_01",
  "camera_id": "driveway1",
  "clip_id": "c_20260302_223106Z_299a8e23",
  "observed_at": "2026-03-02T22:31:07.239729Z",
  "source": "yolo26",
  "clip_seq": 22,
  "type": "plate",
  "value": "6JPRBZZ",
  "confidence": 0.4986077056759164,
  "bbox": {"x": 0.6347222222222222, "y": 0.5578125, "w": 0.15138888888888888, "h": 0.04609375},
  "crop_uri": "file://./clips/crops/c_20260302_223106Z_299a8e23_f000015_6JPRBZZ_0708.jpg"
}
{
  "detection_id": "d_driveway1_20260302T223106906Z_02",
  "camera_id": "driveway1",
  "clip_id": "c_20260302_223106Z_299a8e23",
  "observed_at": "2026-03-02T22:31:06.906395666Z",
  "source": "yolo26",
  "clip_seq": 22,
  "type": "plate",
  "value": "6JPR877",
  "confidence": 0.36068645409849737,
  "bbox": {"x": 0.5305555555555556, "y": 0.559375, "w": 0.14722222222222223, "h": 0.04453125},
  "crop_uri": "file://./clips/crops/c_20260302_223106Z_299a8e23_f000010_6JPR877_0494.jpg"
}
```

Implementation note:
- To support triggers with pre-roll, `videograbber` should maintain a rolling buffer (ring buffer) of the most recent N seconds so it can cut clips that start before the trigger message arrival time.

#### Clip event example
```json
{
  "camera_id": "driveway1",
  "clip_id": "c_20260204_075912Z_abcd",
  "clip_start": "2026-02-04T07:59:12.000Z",
  "clip_end": "2026-02-04T07:59:22.000Z",
  "uri": "file:///var/lib/radioui/clips/c_20260204_075912Z_abcd.mp4",
  "codec": "h264",
  "container": "mp4",
  "sha256": "...optional...",
  "notes": "motion"
}
```

#### Detection event example
```json
{
  "detection_id": "d_driveway1_20260204T075915123Z_00",
  "camera_id": "driveway1",
  "clip_id": "c_20260204_075912Z_abcd",
  "observed_at": "2026-02-04T07:59:15.123Z",
  "type": "plate",
  "value": "7ABC123",
  "confidence": 0.92,
  "bbox": {"x": 0.3, "y": 0.4, "w": 0.2, "h": 0.08}
}
```

## Clip Handling

### Clip ID
- Clip IDs must be globally unique.
- Recommended scheme:
  - `c_<UTC yyyymmdd_HHMMSS>Z_<random>`

### Clip encoding
- H.264 + MP4 is preferred for broad browser compatibility.
- Key technical requirement: clip should be seekable without full download.

### Timestamp alignment
- Service must maintain accurate clock sync (NTP).
- Timestamps should be derived from a monotonic/steady clock + a synchronized wall clock.

## Detection Handling

### Where ALPR runs
- `videograbber` should be able to operate in two modes:
  - **edge inference**: run ALPR locally
  - **camera-provided**: camera endpoint provides plate results (e.g. via API)

### Make/model
- Optional module; can be deferred.

### Confidence + multiple hypotheses
- Include confidence on all detections.
- Allow multiple detections per clip.

### Detection ID (idempotency key)
`detection_id` should be a near-natural, deterministic identifier so the ingest pipeline can be idempotent when reading from MQTT.

Recommended format:
- `d_<camera_id>_<RFC3339-ish observed_at without punctuation>_<nn>`

Example:
- `d_driveway1_20260204T075915123Z_00`

Notes:
- The suffix `_<nn>` disambiguates multiple detections that share the same `camera_id` and millisecond timestamp (e.g. two plates, or plate + make/model emitted at the same instant).
- If the camera endpoint provides its own stable detection identifiers, prefer using those directly.

## Correlation and Similarity Scoring
The system should enable the same type of overlap scoring used for radio co-presence, but applied to video-derived intervals (clips / vehicle tracks) and video-derived identities (plates).

### Core idea: correlate time-interval sets
Define interval sets:
- **Video interval set A**: one or more intervals derived from video, for example:
  - a clip interval `[clip_start, clip_end)`
  - a tighter vehicle track interval `[first_seen, last_seen)` within the clip
  - a plate-observation interval set aggregated across multiple clips for a given plate
- **Radio interval set B**: one or more intervals derived from radio, for example:
  - `device_presence` for a specific device
  - `car_presence` for a specific car

Compute metrics:
- `overlap_seconds = sum(duration(intersection(A_i, B_j)))`
- `a_total_seconds = sum(duration(A_i))`
- `b_total_seconds = sum(duration(B_j))`
- `mismatch_seconds = b_total_seconds - overlap_seconds` (or track both directions)
- `jaccard = overlap_seconds / (a_total_seconds + b_total_seconds - overlap_seconds)`

These values can be computed offline (in Postgres queries) or precomputed into a table for performance.

### Intended uses
- Rank candidate radios/cars for a given plate or clip.
- Rank candidate plates for a given radio-derived car session.
- Multi-camera stitching: correlate the same vehicle across two cameras by interval overlap and direction/lane constraints.

### Practical notes
- Video observations should include lane/direction metadata when available; this can reduce false overlap (two cars in opposite lanes).
- The scoring should accept a configurable time tolerance (e.g. ±2s) to account for clock skew and clip boundaries.

## Suggested Software Stack
This section proposes a pragmatic stack for "CPU-only now" (no AI HAT / accelerator), with a migration path to hardware acceleration later.

### CPU-only (now)
Capture and clip management:
- **ffmpeg** (recommended) for:
  - RTSP ingest
  - clip cutting/encoding to H.264 MP4
  - thumbnail extraction
- Alternative: **GStreamer** (more complex, good for pipelines)

Motion/triggering:
- Simple motion detection:
  - OpenCV background subtraction / frame differencing
  - or camera/NVR motion events if available

ALPR:
- Prefer CPU-friendly ALPR options:
  - OpenALPR (older, may be heavy)
  - Plate Recognizer (cloud; likely not desired)
  - A lightweight pipeline: OpenCV plate candidate detection + Tesseract OCR (best-effort)

Given your note that the camera endpoint may do ALPR: in CPU-only mode, `videograbber` can treat ALPR as **optional** and accept camera-provided plate events as the primary path.

Make/model estimation:
- Optional and likely deferred on CPU-only Pi hardware.
- If attempted, prefer small models and run at low FPS / on thumbnails only.

Implementation language:
- **Go** for the service framework (consistency with other grabbers, MQTT, buffering, config, systemd).
- Execute ffmpeg as a subprocess for clip work.
- Use Python only if a specific CV/ALPR library requires it; if so, isolate it as a helper process with a narrow JSON API.

### Target architecture (future: AI camera + AI HAT offload)
When moving to a Raspberry Pi AI Camera and/or AI HAT:
- Keep `videograbber` as the orchestrator (capture, clip management, MQTT emission).
- Move heavy inference (plate detection/recognition, vehicle detection, make/model) onto:
  - the AI camera pipeline (if it provides metadata)
  - or an accelerator-backed inference worker

Recommended pattern:
- **Inference worker** publishes `radioui/video/detection` events, regardless of where inference ran.
- `videograbber` still publishes `radioui/video/clip` events and ensures stable `clip_id` and timestamps.

This preserves the DB/UI integration and correlation logic while allowing the compute backend to evolve.

## Data Storage (Postgres)

### Strong recommendation
Store **video files outside Postgres**. In Postgres store only metadata and references (URIs/paths).

### Suggested tables (proposal)
- `video_clips`
  - `clip_id text primary key`
  - `camera_id text not null`
  - `clip_start timestamptz not null`
  - `clip_end timestamptz not null`
  - `uri text not null`
  - `created_at timestamptz not null default now()`

- `video_detections`
  - `detection_id text primary key`
  - `clip_id text not null references video_clips(clip_id) on delete cascade`
  - `camera_id text not null`
  - `observed_at timestamptz not null`
  - `type text not null` (e.g. `plate`, `make_model`)
  - `value text not null`
  - `confidence double precision null`
  - `bbox jsonb null`

### Plate associations to cars (proposal)
To associate video-derived plate identities with the existing `cars` entity, add a link table that can store both machine-suggested and user-confirmed associations.

Suggested table: `car_plates`
- `car_id text not null references cars(car_id) on delete cascade`
- `plate text not null`
- `first_seen_at timestamptz null`
- `last_seen_at timestamptz null`
- `status text not null check (status in ('suggested','confirmed','rejected'))`
- `score double precision null` (e.g. best/aggregate jaccard score)
- `source text null` (e.g. `video_overlap`, `manual`, `import`)
- `created_at timestamptz not null default now()`
- `updated_at timestamptz not null default now()`

Indexes:
- unique/lookup: `(car_id, plate)`
- query by plate: `(plate)`

Notes:
- Use `first_seen_at/last_seen_at` to preserve history and allow plates to change.
- `rejected` prevents repeatedly suggesting known-bad matches.
- If you later need stronger history, split into `car_plate_observations` + `car_plate_links`.

Indexes:
- `(camera_id, observed_at desc)`
- `(clip_id)`

## API Integration (radioui)

### Suggested endpoints
- `GET /api/video/clips?start=&end=&camera_id=`
- `GET /api/video/detections?start=&end=&camera_id=&type=`
- Optionally a correlation endpoint:
  - `GET /api/correlation?start=&end=&camera_id=` returning both video detections + top radio devices in-window.

Additional endpoints for plate association:
- `GET /api/cars/{carId}/plates`
- `POST /api/cars/{carId}/plates` (confirm or suggest)
- `DELETE /api/cars/{carId}/plates?plate=` (remove/unconfirm)
- `GET /api/plates/{plate}/cars` (reverse lookup)

Additional endpoints for radio-driven clip discovery (no plate required):
- `GET /api/devices/{deviceId}/video?start=&end=&camera_id=` returning overlapping clips (and any detections for those clips).
- `GET /api/cars/{carId}/video?start=&end=&camera_id=` returning overlapping clips (and any detections for those clips).

Implementation note:
- These endpoints can be implemented as Postgres window-overlap queries joining `video_clips` to `device_presence` or `car_presence` on the requested window and returning clips that overlap the time interval.

### Suggested association workflow
1. Compute candidates:
   - For a car presence window (or for a car over a time range), compute overlap/Jaccard against plate-observation intervals.
   - Emit top N plates with scores.
2. UI presents suggestions:
   - "Suggested plates" list on the car detail page with score + last seen.
   - User clicks "Confirm" to write `car_plates(status='confirmed', score=...)`.
3. Use confirmed associations:
   - UI can show plate(s) on car pages.
   - Correlation views can pivot either direction (plate→car, car→plate).

### Clip serving
If clips are local files on the same host as radioui:
- radioui can serve `/clips/{clip_id}.mp4` from a configured directory
- requires proper HTTP range request support for streaming

## dbgen Compatibility
To make this replayable:
- treat `video_clips` and `video_detections` as first-class entities in `dbgen` serialization
- deterministic ordering by `clip_start` and `observed_at`
- keep clip files optional for replay; replay can show metadata even without bytes

## Security / Privacy
- License plates are sensitive.
- Add explicit retention controls:
  - clip retention duration
  - detection retention duration
- Add access control or network segmentation if needed.

## Open Questions (with suggestions)

### 1. Where should clip video bytes live?
Options:
- Local filesystem on the Pi (simple). Pros: easy; cons: storage mgmt, backups.
- NAS/NVR (RTSP recorder) with HTTP-accessible clip URLs. Pros: centralized; cons: URL lifecycle.
- Object storage (S3/MinIO). Pros: scalable; cons: complexity/credentials.

Suggestion: start with **local filesystem** + retention policy; later add a pluggable `uri` scheme.

### 2. How will the UI access clips?
Options:
- radioui serves them (easiest for browser access)
- UI accesses a separate clip server

Suggestion: have radioui serve clips from a directory like `/var/lib/radioui/clips` behind `/clips/...`.

### 3. How to handle retention and disk pressure?
Options:
- FIFO deletion by age
- cap by total bytes

Suggestion: implement both; prefer age-based with a hard max-bytes backstop.

### 4. Do we need still images in addition to clips?
Options:
- store a thumbnail JPEG for faster browsing
- derive thumbnails on the fly

Suggestion: store a single thumbnail per clip (small JPEG) for UI tables.

### 5. How accurate does time sync need to be?
Options:
- NTP only
- GPS/PPs for tighter sync

Suggestion: start with NTP and measure correlation quality; upgrade only if needed.

### 6. Should ALPR/make-model be performed at the camera endpoint?
Given your note: "In theory the camera endpoint can do the ALPR work":
- If the camera provides plate text + timestamp, `videograbber` can focus on clip capture + publishing.
- If camera accuracy is poor, fall back to local inference.

Suggestion: design the detection payload so it doesn’t care where inference ran.

---

## Implementation Task List (Tracking)

Use this section as the working checklist. Keep items checked only when merged + validated.

### A) MQTT / Event Contract

- [x] Publish clip events to `radioui/video/clip`.
- [x] Publish detection events to `radioui/video/detection`.
- [x] Emit clip event even when no detections are produced.
- [x] Use JSON payloads with RFC3339 UTC timestamps.
- [x] Include optional fields currently used by pipeline (`source`, `clip_seq`, `input_time`, `crop_uri`).
- [x] Align `detection_id` generation to use per-detection `observed_at` timestamp (not clip start) for stronger idempotency semantics.
- [x] Add contract test fixture(s) that validate required JSON fields and timestamp format.

### B) Continuous Camera Connection + Reconnect (High Priority)

- [ ] Add continuous ingest mode that keeps one long-lived camera connection open.
  - Suggested implementation: ffmpeg segment muxing (`-f segment`) with rolling clip files.
- [ ] Keep current clip-based mode as fallback (`mode: discrete` vs `mode: continuous`).
- [ ] Add reconnect loop with bounded exponential backoff + jitter on stream failure.
- [ ] Add health logging/metrics for stream state transitions:
  - connected
  - reconnecting
  - reconnect_failed
  - recovered
- [ ] Ensure clip boundaries remain deterministic in continuous mode.
- [ ] Ensure detection `observed_at` remains accurate after reconnect and does not drift.
- [ ] Add integration test/soak run checklist:
  - stream interruption simulation
  - automatic recovery
  - no process crash
  - event publishing resumes

### C) Reliability / Delivery

- [ ] Add bounded local event buffer for offline MQTT delivery.
- [ ] Add retry policy for publish failures (with max attempts + dead-letter/log strategy).
- [ ] Add startup validation for broker connectivity + topic publish permission.

### D) Detection Pipeline (Current + Next)

- [x] YOLO26 video-mode detection and OCR pipeline integrated.
- [x] Timestamp propagation from detection time to `observed_at` / `input_time`.
- [x] Crop saving and `crop_uri` publication.
- [x] Long-lived Python worker for YOLO recognizer.
- [x] Pipelined capture/process loop to reduce capture-processing gaps.
- [x] Plate rectification + preprocessing before OCR.
- [x] Sharpness ranking and top-K OCR sampling.
- [ ] Improve hard-case OCR accuracy against reference set in `test_cases.json`.
  - [ ] Add secondary OCR preprocessing branch and score fusion.
  - [ ] Add explicit confusion normalization pass at final ranking.
  - [ ] Define acceptance threshold per test case set (e.g., top-N hit-rate target).

### E) Optional/Deferred Functional Areas

- [ ] Trigger-driven capture via `radioui/video/trigger`.
- [ ] Pre-roll ring buffer support for trigger clips.
- [ ] Retention management:
  - [ ] age-based clip pruning
  - [ ] max-bytes backstop
  - [ ] detection retention policy
- [ ] Optional make/model detection path.

### F) Validation / Definition of Done (DoD)

- [ ] End-to-end smoke test:
  - camera input -> clip event -> detection event -> ingest subscriber receives both.
- [ ] Failure test:
  - camera disconnect -> automatic reconnect -> pipeline recovers without manual restart.
- [ ] Contract test:
  - emitted JSON examples match required schema.
- [ ] Performance test:
  - sustained run (e.g., 2+ hours) without memory growth/regression.

### Suggested Execution Order

1. **Continuous connection + reconnect** (Section B)
2. **Event ID + contract tests** (Section A)
3. **Delivery reliability buffer/retry** (Section C)
4. **OCR hard-case accuracy pass** (Section D)
5. **Optional/deferred features** (Section E)
