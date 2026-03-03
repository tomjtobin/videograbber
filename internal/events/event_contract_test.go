package events

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"testing"
	"time"
)

func mustLoadFixture(t *testing.T, name string) map[string]any {
	t.Helper()
	_, thisFile, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("failed to resolve test file path")
	}
	fixturePath := filepath.Join(filepath.Dir(thisFile), "..", "..", "testdata", "event_contract", name)
	b, err := os.ReadFile(fixturePath)
	if err != nil {
		t.Fatalf("read fixture %s: %v", name, err)
	}
	var m map[string]any
	if err := json.Unmarshal(b, &m); err != nil {
		t.Fatalf("unmarshal fixture %s: %v", name, err)
	}
	return m
}

func TestClipEventFixtureContract(t *testing.T) {
	m := mustLoadFixture(t, "clip_event.json")
	required := []string{"camera_id", "clip_id", "clip_start", "clip_end", "uri", "codec", "container"}
	for _, k := range required {
		if _, ok := m[k]; !ok {
			t.Fatalf("missing required field %q", k)
		}
	}
	if _, err := time.Parse(time.RFC3339Nano, m["clip_start"].(string)); err != nil {
		t.Fatalf("clip_start must be RFC3339: %v", err)
	}
	if _, err := time.Parse(time.RFC3339Nano, m["clip_end"].(string)); err != nil {
		t.Fatalf("clip_end must be RFC3339: %v", err)
	}
}

func TestDetectionEventFixtureContract(t *testing.T) {
	m := mustLoadFixture(t, "detection_event.json")
	required := []string{"detection_id", "camera_id", "clip_id", "observed_at", "type", "value"}
	for _, k := range required {
		if _, ok := m[k]; !ok {
			t.Fatalf("missing required field %q", k)
		}
	}
	if _, err := time.Parse(time.RFC3339Nano, m["observed_at"].(string)); err != nil {
		t.Fatalf("observed_at must be RFC3339: %v", err)
	}
	idRe := regexp.MustCompile(`^d_[A-Za-z0-9_-]+_[0-9]{8}T[0-9]{6}[0-9]{3}Z_[0-9]{2}$`)
	if !idRe.MatchString(m["detection_id"].(string)) {
		t.Fatalf("detection_id does not match expected format: %v", m["detection_id"])
	}
}
