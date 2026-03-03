package alpr

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os/exec"
	"strings"
	"sync"
)

type YOLORecognizer struct {
	Python string
	Script string
	Model  string
	FrameStride int
	TopN int
	SaveCrops bool
	CropDir string
}

type yoloOutput struct {
	Candidates []struct {
		Plate      string  `json:"plate"`
		Confidence float64 `json:"confidence"`
		BBox       *BBox   `json:"bbox"`
		TimeSec    float64 `json:"time_sec"`
		CropPath   string  `json:"crop_path"`
	} `json:"candidates"`
	Error string `json:"error"`
}

type workerClient struct {
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	stdout *bufio.Reader
	mu     sync.Mutex
}

var (
	workersMu sync.Mutex
	workers   = map[string]*workerClient{}
)

func (r *YOLORecognizer) workerKey() string {
	return strings.Join([]string{r.Python, r.Script, r.Model}, "|")
}

func (r *YOLORecognizer) getWorker() (*workerClient, error) {
	key := r.workerKey()

	workersMu.Lock()
	if w, ok := workers[key]; ok {
		workersMu.Unlock()
		return w, nil
	}
	workersMu.Unlock()

	py := r.Python
	if py == "" {
		py = "python3"
	}
	resolvedPy, err := exec.LookPath(py)
	if err != nil {
		return nil, errors.New("python not found in PATH")
	}
	if r.Script == "" {
		return nil, errors.New("yolo script path is required")
	}

	args := []string{r.Script, "--worker"}
	if r.Model != "" {
		args = append(args, "--model", r.Model)
	}
	if r.TopN > 0 {
		args = append(args, "--top", fmt.Sprintf("%d", r.TopN))
	}
	if r.SaveCrops {
		args = append(args, "--save-crops")
		if r.CropDir != "" {
			args = append(args, "--crop-dir", r.CropDir)
		}
	}

	cmd := exec.Command(resolvedPy, args...)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		if stderr.Len() > 0 {
			return nil, fmt.Errorf("worker start failed: %s", strings.TrimSpace(stderr.String()))
		}
		return nil, err
	}

	w := &workerClient{cmd: cmd, stdin: stdin, stdout: bufio.NewReader(stdoutPipe)}

	workersMu.Lock()
	if existing, ok := workers[key]; ok {
		workersMu.Unlock()
		_ = cmd.Process.Kill()
		return existing, nil
	}
	workers[key] = w
	workersMu.Unlock()

	return w, nil
}

func (r *YOLORecognizer) dropWorker() {
	key := r.workerKey()
	workersMu.Lock()
	defer workersMu.Unlock()
	if w, ok := workers[key]; ok {
		_ = w.stdin.Close()
		if w.cmd != nil && w.cmd.Process != nil {
			_ = w.cmd.Process.Kill()
		}
		delete(workers, key)
	}
}

func (r *YOLORecognizer) RecognizeImage(ctx context.Context, imagePath string) ([]Candidate, error) {
	req := map[string]any{
		"image": imagePath,
		"top":   r.TopN,
	}
	if r.SaveCrops {
		req["save_crops"] = true
		req["crop_dir"] = r.CropDir
	}
	return r.run(ctx, req)
}

func (r *YOLORecognizer) RecognizeVideo(ctx context.Context, videoPath string) ([]Candidate, error) {
	stride := r.FrameStride
	if stride <= 0 {
		stride = 1
	}
	req := map[string]any{
		"video":        videoPath,
		"frame_stride": stride,
		"top":          r.TopN,
	}
	if r.SaveCrops {
		req["save_crops"] = true
		req["crop_dir"] = r.CropDir
	}
	return r.run(ctx, req)
}


func parseYOLOOutput(stdout []byte) ([]Candidate, error) {
	var out yoloOutput
	if err := json.Unmarshal(stdout, &out); err != nil {
		return nil, err
	}
	if out.Error != "" {
		return nil, errors.New(out.Error)
	}
	cands := make([]Candidate, 0, len(out.Candidates))
	for _, c := range out.Candidates {
		cands = append(cands, Candidate{Plate: c.Plate, Confidence: c.Confidence, BBox: c.BBox, TimeSec: c.TimeSec, CropPath: c.CropPath})
	}
	return cands, nil
}

func (r *YOLORecognizer) run(ctx context.Context, req map[string]any) ([]Candidate, error) {
	b, err := json.Marshal(req)
	if err != nil {
		return nil, err
	}

	for attempt := 0; attempt < 2; attempt++ {
		w, err := r.getWorker()
		if err != nil {
			return nil, err
		}

		w.mu.Lock()
		_, werr := w.stdin.Write(append(b, '\n'))
		if werr != nil {
			w.mu.Unlock()
			r.dropWorker()
			continue
		}
		line, rerr := w.stdout.ReadString('\n')
		w.mu.Unlock()
		if rerr != nil {
			r.dropWorker()
			continue
		}
		return parseYOLOOutput([]byte(line))
	}

	return nil, errors.New("yolo worker unavailable")
}
