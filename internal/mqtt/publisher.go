package mqtt

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	paho "github.com/eclipse/paho.mqtt.golang"

	"videograbber/internal/config"
)

type Publisher struct {
	client         paho.Client
	topicClip      string
	topicDetection string
	qos            byte
}

func NewPublisher(cfg config.MQTTConfig) (*Publisher, error) {
	opts := paho.NewClientOptions().AddBroker(cfg.Broker)
	if cfg.ClientID != "" {
		opts.SetClientID(cfg.ClientID)
	} else {
		opts.SetClientID(fmt.Sprintf("videograbber-%d", time.Now().UnixNano()))
	}
	if cfg.Username != "" {
		opts.SetUsername(cfg.Username)
		opts.SetPassword(cfg.Password)
	}
	c := paho.NewClient(opts)
	tok := c.Connect()
	if !tok.WaitTimeout(10 * time.Second) {
		return nil, fmt.Errorf("mqtt connect timeout")
	}
	if err := tok.Error(); err != nil {
		return nil, err
	}

	return &Publisher{
		client:         c,
		topicClip:      cfg.TopicClip,
		topicDetection: cfg.TopicDetection,
		qos:            cfg.QoS,
	}, nil
}

func (p *Publisher) Close() {
	p.client.Disconnect(250)
}

func (p *Publisher) PublishClip(ctx context.Context, payload any) error {
	return p.publishJSON(ctx, p.topicClip, payload)
}

func (p *Publisher) PublishDetection(ctx context.Context, payload any) error {
	return p.publishJSON(ctx, p.topicDetection, payload)
}

func (p *Publisher) publishJSON(ctx context.Context, topic string, payload any) error {
	b, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	ok := p.client.Publish(topic, p.qos, false, b)
	for {
		if ok.WaitTimeout(250 * time.Millisecond) {
			return ok.Error()
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		default:
		}
	}
}
