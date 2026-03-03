package alpr

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

type Candidate struct {
	Plate      string
	Confidence float64
	BBox       *BBox
	TimeSec    float64
	CropPath   string
}

type BBox struct {
	X float64
	Y float64
	W float64
	H float64
}

type cliOutput struct {
	ImgWidth  int `json:"img_width"`
	ImgHeight int `json:"img_height"`
	Results   []struct {
		Plate       string `json:"plate"`
		Confidence float64 `json:"confidence"`
		Coordinates []struct {
			X int `json:"x"`
			Y int `json:"y"`
		} `json:"coordinates"`
		Candidates []struct {
			Plate      string  `json:"plate"`
			Confidence float64 `json:"confidence"`
		} `json:"candidates"`
	} `json:"results"`
}

type CLIRecognizer struct {
	Binary      string
	Country     string
	Pattern     string
	ConfigFile  string
	TopN        int
	RuntimeDir  string
}

func (r *CLIRecognizer) RecognizeImage(ctx context.Context, imagePath string) ([]Candidate, error) {
	binary := r.Binary
	if binary == "" {
		binary = "alpr"
	}
	resolved, err := exec.LookPath(binary)
	if err != nil {
		return nil, errors.New("alpr not found in PATH")
	}

	args := []string{"-j"}
	if r.Country != "" {
		args = append(args, "-c", r.Country)
	}
	if r.Pattern != "" {
		args = append(args, "-p", r.Pattern)
	}
	if r.ConfigFile != "" {
		args = append(args, "--config", r.ConfigFile)
	}
	if r.TopN > 0 {
		args = append(args, "-n", fmt.Sprintf("%d", r.TopN))
	}
	args = append(args, imagePath)

	cmd := exec.CommandContext(ctx, resolved, args...)
	// On macOS, the locally built OpenALPR CLI may not have an rpath pointing at its sibling lib directory.
	// Set DYLD_LIBRARY_PATH so it can locate libopenalpr.*.dylib when invoked from videograbber.
	bdir := filepath.Dir(resolved)
	libdir := filepath.Clean(filepath.Join(bdir, "..", "lib"))
	dyld := libdir
	if existing := os.Getenv("DYLD_LIBRARY_PATH"); existing != "" {
		dyld = dyld + ":" + existing
	}
	cmd.Env = append(cmd.Environ(), "DYLD_LIBRARY_PATH="+dyld)
	if r.RuntimeDir != "" {
		cmd.Env = append(cmd.Env, "OPENALPR_RUNTIME_DATA="+r.RuntimeDir)
	}
	var stdout bytes.Buffer
	var stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		s := strings.TrimSpace(stderr.String())
		if s == "" {
			s = strings.TrimSpace(stdout.String())
		}
		if s == "" {
			return nil, err
		}
		return nil, fmt.Errorf("alpr failed: %s", s)
	}

	var out cliOutput
	if err := json.Unmarshal(stdout.Bytes(), &out); err != nil {
		return nil, err
	}

	cands := make([]Candidate, 0, len(out.Results))
	for _, r0 := range out.Results {
		plate := r0.Plate
		conf := r0.Confidence
		if len(r0.Candidates) > 0 {
			plate = r0.Candidates[0].Plate
			conf = r0.Candidates[0].Confidence
		}
		var bbox *BBox
		if out.ImgWidth > 0 && out.ImgHeight > 0 && len(r0.Coordinates) > 0 {
			minX, maxX := r0.Coordinates[0].X, r0.Coordinates[0].X
			minY, maxY := r0.Coordinates[0].Y, r0.Coordinates[0].Y
			for _, p := range r0.Coordinates[1:] {
				if p.X < minX {
					minX = p.X
				}
				if p.X > maxX {
					maxX = p.X
				}
				if p.Y < minY {
					minY = p.Y
				}
				if p.Y > maxY {
					maxY = p.Y
				}
			}
			bbox = &BBox{
				X: float64(minX) / float64(out.ImgWidth),
				Y: float64(minY) / float64(out.ImgHeight),
				W: float64(maxX-minX) / float64(out.ImgWidth),
				H: float64(maxY-minY) / float64(out.ImgHeight),
			}
		}

		cands = append(cands, Candidate{Plate: plate, Confidence: conf / 100.0, BBox: bbox})
	}

	return cands, nil
}
