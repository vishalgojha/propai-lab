package main

import "go.mau.fi/whatsmeow/types"

// remapBroadcastList rekeys an incoming broadcast-list message onto the list
// owner's direct chat. Broadcast-list routing is retained for protocol
// handling, but the downstream raw-ingest gate rejects all ordinary DMs.
func remapBroadcastList(info *types.MessageInfo) bool {
	if info.Chat.Server != types.BroadcastServer {
		return false
	}
	if info.Chat.User == "status" || info.IsFromMe || info.Sender.IsEmpty() {
		return false
	}
	info.Chat = info.Sender
	return true
}
