# videograbber Functional Requirements

## Overview
`videograbber` is a service that runs on or near a camera endpoint and reports time-indexed vehicle observations (video clips + metadata) into the existing Radioui sensor pipeline so they can be correlated with radio emissions (WiFi/Bluetooth/TPMS/other RF) from passing vehicles.

The service is intended to produce data that can be joined by time window (and optionally by lane/direction) with radio-derived events so the system can build a unified picture of vehicles across multiple sensors ("across the electromagnetic spectrum").

## Goals
- Produce **time-aligned vehicle observations** that can be correlated with radio events and presence sessions.
- Capture a **short video clip** (or a reference to it) around each observation.
- Extract and report **license plate** (ALPR) when possible.
- Extract and report **make/model** estimation when possible.
- Support multiple cameras / viewpoints.

## Non-goals
- Long-term archival of raw video in the database.
- Real-time streaming video to the UI (clips are sufficient).
- Perfect identification; confidence scoring and partial observations are acceptable.

## Functional Requirements

### 1. Camera Input
- Support at least one camera source:
  - RTSP stream
  - local V4L2 device (e.g. `/dev/video0`)
  - file input for replay/testing
- Support multiple camera instances via config (e.g. `camera_id`).

### 2. Detection Triggers
The service must support one or more triggers for producing an observation:
- Motion detection (frame differencing / background subtraction).
- External trigger (HTTP webhook / GPIO / MQTT trigger topic).
- Periodic sampling mode (e.g. capture N-second clip every M seconds) for early development.

For "radio-driven" capture (capture video even when no plate is detected), the system should support an MQTT trigger topic published by the ingest/correlation pipeline (e.g. on `device_presence`/`car_presence` transitions) that instructs `videograbber` to cut a clip from a rolling buffer.

### 3. Clip Capture
- When triggered, create a clip with:
  - **pre-roll** (e.g. 1-3 seconds before trigger)
  - **post-roll** (e.g. 3-10 seconds after trigger)
- Clip duration must be configurable.
- Clip must include timestamps sufficient to align with the rest of the system:
  - clip start time and end time (UTC, RFC3339)
  - optionally per-frame timestamps if available

Clip capture must succeed and be emitted even if downstream detection fails or returns no results (detection is best-effort; clip is the primary artifact).

### 4. ALPR (License Plate)
- The system must support producing plate observations:
  - **plate text** (string)
  - confidence score
  - timestamp within the clip (best effort)
  - optional region/state inference
- Implementation may be:
  - on-device ALPR
  - delegated to the camera endpoint (camera provides plate metadata)
  - delegated to another service

### 5. Vehicle Attributes (Make/Model)
- The system must support producing make/model estimates:
  - make
  - model
  - confidence score
  - timestamp within the clip (best effort)
- Implementation may be optional / feature-flagged.

### 6. Observation Event Emission
- For each clip and associated detections, emit structured events to the upstream system.
- Events must include:
  - `camera_id`
  - timestamps (`observed_at`, `clip_start`, `clip_end`)
  - clip identifier and clip reference (path/URL)
  - detection results (plate, make/model) with confidence
  - optional direction / lane metadata

The system must emit a clip event for every captured clip, regardless of whether any detection events are produced.

Detection events must include a stable `detection_id` so the ingest pipeline can be idempotent when consuming MQTT (retries must not create duplicate detection rows).

### 7. Offline / Intermittent Connectivity
- If MQTT or upstream connectivity is unavailable, the service must:
  - buffer outgoing observation events
  - retry sending
  - have bounded disk usage / retention policy

### 8. Replayability / Determinism (for dbgen)
- The system should support producing a deterministic replay stream for testing and demos.
- At minimum, it must be possible to:
  - record a sequence of observations with timestamps
  - replay them in chronological order

### 9. UI Consumption
The emitted data must be sufficient for the UI to:
- show a list/timeline of observations for a time window
- open the associated clip
- display plate/make/model and confidence
- correlate observations with radio presence/events near the same timestamps

Additionally, the system must support "radio-driven" clip discovery:
- given a radio-derived presence window (device presence or car presence), the UI must be able to list video clips that overlap that window even if there were no plate detections.

### 10. Correlation / Overlap Metrics
The system must emit (or enable computing) simple overlap/similarity metrics to help correlate video observations with radio-derived entities (devices and cars) using the same style of scoring used for radio co-presence.

At minimum, the system must support computing for a given observation (or plate identity) within a time window:
- **overlap_seconds**: time overlap between a video-defined vehicle interval and a radio-defined interval (device presence or car presence).
- **mismatch_seconds**: time where one signal is present without the other.
- **jaccard**: a normalized similarity score for two time-interval sets:
  - `jaccard = overlap / (a_total + b_total - overlap)`.

The system should support computing these scores for:
- video observation intervals vs. `device_presence` intervals
- video observation intervals vs. `car_presence` intervals
- (optional) video observation intervals vs. other video observation intervals (multi-camera / multi-view correlation)

### 11. Plate Association to Car Entities
The system must support associating observed license plates to the existing `car` entity.

At minimum, the system must support:
- Creating a **confirmed association** between a plate string and a `car_id`.
- Preserving association history (e.g. plates can change; reuse across time is possible).
- Storing confidence/quality metadata for the association (source, score, who/what confirmed it).
- Surfacing suggested associations derived from correlation/overlap metrics (e.g. top plate candidates for a car session) so a user can confirm.

## Configuration Requirements
- `camera_id` (string)
- input source configuration (RTSP URL / device path / file)
- trigger configuration (motion thresholds, periodic sampling interval, etc.)
- clip settings (pre-roll, post-roll, encoding)
- storage settings (local path, retention limits)
- MQTT settings (broker, auth, topics)

## Observability
- Provide logs for:
  - camera status (connected/disconnected)
  - clip capture success/failure
  - detection results and latencies
  - MQTT publish success/failure
- Provide basic health/metrics endpoint (optional but recommended).
