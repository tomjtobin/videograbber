package config

import (
	"errors"
	"os"

	"gopkg.in/yaml.v3"
)

type Config struct {
	CameraID string `yaml:"camera_id"`

	Input InputConfig `yaml:"input"`
	MQTT  MQTTConfig  `yaml:"mqtt"`
	Clip  ClipConfig  `yaml:"clip"`
	ALPR  ALPRConfig  `yaml:"alpr"`
	YOLO  YOLOConfig  `yaml:"yolo"`
	YOLO26 YOLOConfig `yaml:"yolo26"`
}

type InputConfig struct {
	URL           string `yaml:"url"`
	RTSPTransport string `yaml:"rtsp_transport"`
	SeekSeconds   float64 `yaml:"seek_seconds"`
}

type MQTTConfig struct {
	Broker   string `yaml:"broker"`
	ClientID string `yaml:"client_id"`
	Username string `yaml:"username"`
	Password string `yaml:"password"`

	TopicClip      string `yaml:"topic_clip"`
	TopicDetection string `yaml:"topic_detection"`

	QoS             byte `yaml:"qos"`
	IncludeCropB64  bool `yaml:"include_crop_b64"`
	CropB64MaxBytes int  `yaml:"crop_b64_max_bytes"`
}

type ClipConfig struct {
	Mode    string `yaml:"mode"`
	Dir     string `yaml:"dir"`
	Seconds int    `yaml:"seconds"`
	RotateDegrees int  `yaml:"rotate_degrees"`
	FlipHorizontal bool `yaml:"flip_horizontal"`

	Sampling SamplingConfig `yaml:"sampling"`
}

type SamplingConfig struct {
	Enabled         bool `yaml:"enabled"`
	IntervalSeconds int  `yaml:"interval_seconds"`
}

type ALPRConfig struct {
	Enabled  bool   `yaml:"enabled"`
	Binary   string `yaml:"binary"`
	Country  string `yaml:"country"`
	Pattern  string `yaml:"pattern"`
	Config   string `yaml:"config"`
	Runtime  string `yaml:"runtime"`
	TopN     int    `yaml:"top_n"`
	ScanCount   int    `yaml:"scan_count"`
	FrameFilter string `yaml:"frame_filter"`
}

type YOLOConfig struct {
	Enabled bool   `yaml:"enabled"`
	Python  string `yaml:"python"`
	Script  string `yaml:"script"`
	Model   string `yaml:"model"`
	TopN    int    `yaml:"top_n"`
	VideoMode   bool `yaml:"video_mode"`
	FrameStride int  `yaml:"frame_stride"`
	SaveCrops   bool   `yaml:"save_crops"`
	CropDir     string `yaml:"crop_dir"`
}

func Load(path string) (*Config, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}

	var c Config
	if err := yaml.Unmarshal(b, &c); err != nil {
		return nil, err
	}

	if c.CameraID == "" {
		return nil, errors.New("camera_id is required")
	}
	if c.Input.URL == "" {
		return nil, errors.New("input.url is required")
	}
	if c.Input.SeekSeconds < 0 {
		return nil, errors.New("input.seek_seconds must be >= 0")
	}
	if c.Clip.Dir == "" {
		return nil, errors.New("clip.dir is required")
	}
	if c.Clip.Seconds <= 0 {
		c.Clip.Seconds = 10
	}
	if c.Clip.Mode == "" {
		c.Clip.Mode = "discrete"
	}
	if c.Clip.Mode != "discrete" && c.Clip.Mode != "continuous" {
		return nil, errors.New("clip.mode must be one of: discrete, continuous")
	}
	if c.Clip.RotateDegrees != 0 && c.Clip.RotateDegrees != 90 && c.Clip.RotateDegrees != 180 && c.Clip.RotateDegrees != 270 {
		return nil, errors.New("clip.rotate_degrees must be one of 0, 90, 180, 270")
	}
	if c.Clip.Sampling.IntervalSeconds <= 0 {
		c.Clip.Sampling.IntervalSeconds = 30
	}

	if c.MQTT.TopicClip == "" {
		c.MQTT.TopicClip = "radioui/video/clip"
	}
	if c.MQTT.TopicDetection == "" {
		c.MQTT.TopicDetection = "radioui/video/detection"
	}
	if c.MQTT.QoS == 0 {
		c.MQTT.QoS = 1
	}
	if c.MQTT.IncludeCropB64 && c.MQTT.CropB64MaxBytes <= 0 {
		c.MQTT.CropB64MaxBytes = 16 * 1024
	}

	if c.ALPR.Country == "" {
		c.ALPR.Country = "us"
	}
	if c.ALPR.Binary == "" {
		c.ALPR.Binary = "alpr"
	}
	if c.ALPR.TopN <= 0 {
		c.ALPR.TopN = 5
	}
	if c.ALPR.ScanCount <= 0 {
		c.ALPR.ScanCount = 7
	}
	if c.ALPR.FrameFilter == "" {
		c.ALPR.FrameFilter = "crop=iw:ih/3:0:ih*2/3,scale=1280:-1"
	}

	if c.YOLO.Python == "" {
		c.YOLO.Python = "python3"
	}
	if c.YOLO.Script == "" {
		c.YOLO.Script = "./scripts/yolo_alpr.py"
	}
	if c.YOLO.Model == "" {
		c.YOLO.Model = "yolov8n.pt"
	}
	if c.YOLO.TopN <= 0 {
		c.YOLO.TopN = 5
	}
	if c.YOLO.FrameStride <= 0 {
		c.YOLO.FrameStride = 5
	}
	if c.YOLO.CropDir == "" {
		c.YOLO.CropDir = "./clips/crops"
	}
	if c.YOLO26.Python == "" {
		c.YOLO26.Python = c.YOLO.Python
	}
	if c.YOLO26.Script == "" {
		c.YOLO26.Script = c.YOLO.Script
	}
	if c.YOLO26.TopN <= 0 {
		c.YOLO26.TopN = 5
	}
	if c.YOLO26.FrameStride <= 0 {
		c.YOLO26.FrameStride = c.YOLO.FrameStride
	}
	if c.YOLO26.CropDir == "" {
		c.YOLO26.CropDir = c.YOLO.CropDir
	}

	if c.Input.RTSPTransport == "" {
		c.Input.RTSPTransport = "tcp"
	}

	return &c, nil
}
