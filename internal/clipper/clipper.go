package clipper

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

type CaptureOptions struct {
	InputURL       string
	RTSPTransport  string
	SeekSeconds    float64
	Seconds        int
	RotateDegrees  int
	FlipHorizontal bool
	OutputFilePath string
}

func rotationFilter(degrees int) (string, error) {
	switch degrees {
	case 0:
		return "", nil
	case 90:
		return "transpose=1", nil
	case 180:
		return "transpose=1,transpose=1", nil
	case 270:
		return "transpose=2", nil
	default:
		return "", fmt.Errorf("unsupported rotate degrees: %d", degrees)
	}
}

func videoFilter(opt CaptureOptions) (string, error) {
	filters := make([]string, 0, 2)
	if opt.RotateDegrees != 0 {
		vf, err := rotationFilter(opt.RotateDegrees)
		if err != nil {
			return "", err
		}
		if vf != "" {
			filters = append(filters, vf)
		}
	}
	if opt.FlipHorizontal {
		filters = append(filters, "hflip")
	}
	return strings.Join(filters, ","), nil
}

func CaptureClip(ctx context.Context, opt CaptureOptions) error {
	if err := os.MkdirAll(filepath.Dir(opt.OutputFilePath), 0o755); err != nil {
		return err
	}

	args := []string{"-y", "-hide_banner", "-loglevel", "error"}
	inputURL := opt.InputURL
	if strings.HasPrefix(inputURL, "rtsp://") {
		args = append(args, "-rtsp_transport", opt.RTSPTransport)
	}
	if strings.HasPrefix(inputURL, "tcp/h264://") {
		inputURL = strings.Replace(inputURL, "tcp/h264://", "tcp://", 1)
		inputURL = strings.TrimSuffix(inputURL, "/")
		args = append(args, "-f", "h264")
	}
	// Seeking only makes sense for file inputs (not URLs/streams).
	if opt.SeekSeconds > 0 && !strings.Contains(inputURL, "://") {
		args = append(args, "-ss", fmt.Sprintf("%.3f", opt.SeekSeconds))
	}
	args = append(args,
		"-i", inputURL,
		"-t", fmt.Sprintf("%d", opt.Seconds),
		"-an",
	)

	vf, err := videoFilter(opt)
	if err != nil {
		return err
	}
	if vf != "" {
		args = append(args, "-vf", vf)
	}

	args = append(args,
		"-c:v", "libx264",
		"-preset", "veryfast",
		"-movflags", "+faststart",
		opt.OutputFilePath,
	)

	cmd := exec.CommandContext(ctx, "ffmpeg", args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func ExtractJpegFrameFiltered(ctx context.Context, inputFilePath string, secondsFromStart float64, outputFilePath string, videoFilter string) error {
	if err := os.MkdirAll(filepath.Dir(outputFilePath), 0o755); err != nil {
		return err
	}

	args := []string{
		"-y",
		"-hide_banner",
		"-loglevel",
		"error",
		"-ss",
		fmt.Sprintf("%.3f", secondsFromStart),
		"-i",
		inputFilePath,
	}
	if videoFilter != "" {
		args = append(args, "-vf", videoFilter)
	}
	args = append(args,
		"-frames:v",
		"1",
		"-q:v",
		"2",
		outputFilePath,
	)

	cmd := exec.CommandContext(ctx, "ffmpeg", args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func ExtractJpegFrame(ctx context.Context, inputFilePath string, secondsFromStart float64, outputFilePath string) error {
	if err := os.MkdirAll(filepath.Dir(outputFilePath), 0o755); err != nil {
		return err
	}

	args := []string{
		"-y",
		"-hide_banner",
		"-loglevel",
		"error",
		"-ss",
		fmt.Sprintf("%.3f", secondsFromStart),
		"-i",
		inputFilePath,
		"-frames:v",
		"1",
		"-q:v",
		"2",
		outputFilePath,
	}
	cmd := exec.CommandContext(ctx, "ffmpeg", args...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}
