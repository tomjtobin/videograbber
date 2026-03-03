package ids

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"time"
)

func NewClipID(now time.Time) (string, error) {
	r := make([]byte, 4)
	if _, err := rand.Read(r); err != nil {
		return "", err
	}
	return fmt.Sprintf("c_%s_%s", now.UTC().Format("20060102_150405Z"), hex.EncodeToString(r)), nil
}

func DetectionID(cameraID string, observedAt time.Time, n int) string {
	ts := observedAt.UTC()
	key := fmt.Sprintf(
		"%04d%02d%02dT%02d%02d%02d%03dZ",
		ts.Year(),
		int(ts.Month()),
		ts.Day(),
		ts.Hour(),
		ts.Minute(),
		ts.Second(),
		ts.Nanosecond()/1e6,
	)
	return fmt.Sprintf("d_%s_%s_%02d", cameraID, key, n)
}
