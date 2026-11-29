//go:build whatsmeowpatch

package main

import (
	"context"

	"go.mau.fi/whatsmeow"
)

// pairPhone requests a code. A non-empty custom code needs the patched WhatsMeow built by the Dockerfile.
func pairPhone(ctx context.Context, cl *whatsmeow.Client, phone, custom string) (string, error) {
	return cl.PairPhoneWithCode(ctx, phone, true, whatsmeow.PairClientChrome, "Chrome (Windows)", custom)
}

const patchedPairing = true
