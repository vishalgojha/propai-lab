//go:build !whatsmeowpatch

package main

import (
	"context"

	"go.mau.fi/whatsmeow"
)

// Stock build: no custom code support, always the random WhatsMeow code.
func pairPhone(ctx context.Context, cl *whatsmeow.Client, phone, custom string) (string, error) {
	return cl.PairPhone(ctx, phone, true, whatsmeow.PairClientChrome, "Chrome (Windows)")
}

const patchedPairing = false
