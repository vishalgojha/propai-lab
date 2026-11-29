//go:build live

package main

import (
	"context"
	"fmt"
	"os"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/store/sqlstore"
	"go.mau.fi/whatsmeow/types/events"
	waLog "go.mau.fi/whatsmeow/util/log"
	_ "modernc.org/sqlite"
)

type liveClient struct {
	cl    *whatsmeow.Client
	phone string
	code  string
	ev    chan string
}

// newLive builds a client against a throwaway sqlite store. Message processing,
// history and app-state sync are switched off (patch in whatsmeow-test.patch).
func newLive(ctx context.Context, store, phone, code string) (*liveClient, error) {
	c, err := sqlstore.New(ctx, "sqlite", "file:"+store+"?_pragma=foreign_keys(1)", waLog.Noop)
	if err != nil {
		return nil, err
	}
	dev, err := c.GetFirstDevice(ctx)
	if err != nil {
		return nil, err
	}
	cl := whatsmeow.NewClient(dev, waLog.Noop)
	cl.DisableLoginAutoReconnect = true
	cl.ManualHistorySyncDownload = true
	cl.DisableManualHistorySyncReceipt = true
	cl.DisableAppStateSync = true
	cl.DisableMessageProcessing = true
	l := &liveClient{cl: cl, phone: phone, code: code, ev: make(chan string, 16)}
	cl.AddEventHandler(func(e interface{}) {
		send := func(s string) {
			select {
			case l.ev <- s:
			default:
			}
		}
		switch e.(type) {
		case *events.QR:
			send(EvReady)
		case *events.PairSuccess:
			send(EvPaired)
		case *events.ManualLoginReconnect:
			send(EvReconnect)
		case *events.Connected:
			send(EvConnected)
		case *events.PairError:
			send(EvPairError)
		}
	})
	return l, nil
}

func (l *liveClient) Connect() error        { return l.cl.Connect() }
func (l *liveClient) Disconnect()           { l.cl.Disconnect() }
func (l *liveClient) IsConnected() bool     { return l.cl.IsConnected() }
func (l *liveClient) Events() <-chan string { return l.ev }
func (l *liveClient) Logout(ctx context.Context) error {
	return l.cl.Logout(ctx)
}
func (l *liveClient) RequestCode(ctx context.Context) (string, error) {
	return l.cl.PairPhoneWithCode(ctx, l.phone, true, whatsmeow.PairClientChrome, "Chrome (Linux)", l.code)
}

var _ = fmt.Sprint
var _ = os.Exit
var _ = time.Second
