package events

type ClipEvent struct {
	CameraID   string `json:"camera_id"`
	ClipID     string `json:"clip_id"`
	ClipStart  string `json:"clip_start"`
	ClipEnd    string `json:"clip_end"`
	URI        string `json:"uri"`
	Codec      string `json:"codec"`
	Container  string `json:"container"`
	ClipSeq    int    `json:"clip_seq,omitempty"`
	InputStart string `json:"input_start,omitempty"`
	InputEnd   string `json:"input_end,omitempty"`
	SHA256     string `json:"sha256,omitempty"`
	Notes      string `json:"notes,omitempty"`
	TriggerID  string `json:"trigger_id,omitempty"`
	TriggerTime string `json:"trigger_time,omitempty"`
}

type BBox struct {
	X float64 `json:"x"`
	Y float64 `json:"y"`
	W float64 `json:"w"`
	H float64 `json:"h"`
}

type DetectionEvent struct {
	DetectionID string  `json:"detection_id"`
	CameraID    string  `json:"camera_id"`
	ClipID      string  `json:"clip_id"`
	ObservedAt  string  `json:"observed_at"`
	Source      string  `json:"source,omitempty"`
	ClipSeq     int     `json:"clip_seq,omitempty"`
	InputTime   string  `json:"input_time,omitempty"`
	Type        string  `json:"type"`
	Value       string  `json:"value"`
	Confidence  float64 `json:"confidence,omitempty"`
	BBox        *BBox   `json:"bbox,omitempty"`
	CropURI     string  `json:"crop_uri,omitempty"`
	CropB64     string  `json:"crop_b64,omitempty"`
}
