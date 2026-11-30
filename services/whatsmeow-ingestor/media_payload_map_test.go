package main

import (
	"strings"
	"testing"
)

// Live captures carry the in-memory *inboundMedia in payloadData["media"];
// a bare .(map[string]interface{}) assertion silently dropped storage_path
// and the 72h TTL on every live capture (found in prod: real image rows with
// no media_expires_at and no attachments.storage_path).
func TestMediaPayloadMapPointer(t *testing.T) {
	m := mediaPayloadMap(&inboundMedia{Kind: "image", MIMEType: "image/jpeg", FileLength: 2998, StoragePath: "broker/chat/msg.jpg"})
	if m == nil || m["storage_path"] != "broker/chat/msg.jpg" {
		t.Fatalf("pointer media not normalized: %#v", m)
	}
	if m["file_length"] != uint64(2998) {
		t.Fatalf("file_length lost: %#v", m["file_length"])
	}
}

func TestMediaPayloadMapMapAndNil(t *testing.T) {
	if m := mediaPayloadMap(map[string]interface{}{"storage_path": "x/y.jpg"}); m == nil {
		t.Fatal("map media must pass through")
	}
	if mediaPayloadMap(nil) != nil || mediaPayloadMap((*inboundMedia)(nil)) != nil {
		t.Fatal("nil inputs must normalize to nil")
	}
}

func TestBuildAttachmentsLivePointerMedia(t *testing.T) {
	msg := map[string]interface{}{"imageMessage": map[string]interface{}{"mimetype": "image/jpeg"}}
	data := map[string]interface{}{"media": &inboundMedia{Kind: "image", MIMEType: "image/jpeg", StoragePath: "broker/chat/msg.jpg", FileLength: 2998}}
	out := string(buildAttachments(msg, data))
	if !strings.Contains(out, "broker/chat/msg.jpg") {
		t.Fatalf("storage_path missing from attachments: %s", out)
	}
}
