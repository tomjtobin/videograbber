# videograbber

Capture short video clips from a camera or file input, run ALPR/YOLO-based plate detection, and publish structured clip + detection events to MQTT.

## What it does

- Captures H.264/MP4 clips with `ffmpeg`
- Publishes clip metadata to MQTT (`radioui/video/clip`)
- Runs recognizers:
  - OpenALPR (optional)
  - YOLO (optional)
  - YOLO26 (optional, current primary path)
- Publishes detection metadata to MQTT (`radioui/video/detection`)
- Supports JSON trace output while publishing (`-trace`)

## Repository layout

- `cmd/videograbber/main.go` – app entrypoint + pipeline orchestration
- `internal/clipper` – ffmpeg clip/frame extraction helpers
- `internal/alpr` – OpenALPR + YOLO recognizer wrappers
- `internal/mqtt` – MQTT publisher
- `scripts/yolo_alpr.py` – YOLO + EasyOCR worker/inference script
- `config.yaml` / `config2.yaml` – runtime configs

## Requirements

- Go 1.22+
- ffmpeg in `PATH`
- Python 3.10+ (for YOLO paths)
- MQTT broker reachable from this host

## Install / setup

### 1) Go dependencies

```bash
go mod download
```

### 2) Python environment (YOLO path)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install ultralytics easyocr opencv-python-headless numpy
```

> If you already have `.venv`, just activate it.

### 3) Model files

Place model weights referenced by config in repo root, for example:

- `anpr_best.pt`
- `license_plate_detector.pt`

### 4) Configure runtime

Edit `config.yaml` (or `config2.yaml`) for:

- `input.url` (camera/file source)
- `mqtt.broker` (e.g. `mqtt://radiopi.local:1883`)
- recognizer enable flags (`alpr`, `yolo`, `yolo26`)

## Running

### Run with MQTT publish + stdout trace

```bash
go run ./cmd/videograbber -config ./config.yaml -trace -progress
```

### Run once (single clip)

```bash
go run ./cmd/videograbber -config ./config2.yaml -once -trace -progress
```

### Stdout-only JSON (no MQTT)

```bash
go run ./cmd/videograbber -config ./config.yaml -stdout -progress
```

## Current event contract

### Clip topic

- Topic: `radioui/video/clip`
- Payload fields include:
  - `camera_id`, `clip_id`, `clip_start`, `clip_end`, `uri`, `codec`, `container`

### Detection topic

- Topic: `radioui/video/detection`
- Payload fields include:
  - `detection_id`, `camera_id`, `clip_id`, `observed_at`, `type`, `value`, `confidence`, `bbox`
  - optional: `source`, `clip_seq`, `input_time`, `crop_uri`

## Troubleshooting

- Camera connect errors (`Connection refused`): verify camera host/port and network route.
- MQTT connect errors: verify `mqtt.broker` and broker availability.
- DNS errors for `.local` hostnames: use broker IP if mDNS is unavailable.
- YOLO no detections: validate model path, clip quality, and recognizer enable flags.
