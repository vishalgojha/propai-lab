import assert from "node:assert/strict";
import test from "node:test";
import {
  __setCaptureStatusFetcherForTests,
  capturePausedNotice,
  resetCaptureStatusCache,
} from "./captureStatus.ts";

test("paused capture yields a plain notice naming the Allow + group-selection fix", async () => {
  resetCaptureStatusCache();
  __setCaptureStatusFetcherForTests(async () => ({
    status: "pending_confirmation",
    capture_paused: true,
    selected_group_count: 0,
    message: "WhatsApp group capture is paused.",
  }));
  try {
    const note = await capturePausedNotice("tenant-a");
    assert.match(note, /PAUSED/);
    assert.match(note, /Allow/);
    assert.match(note, /stale/);
  } finally {
    __setCaptureStatusFetcherForTests(null);
  }
});

test("healthy or unreadable capture status stays silent and fail-open", async () => {
  resetCaptureStatusCache();
  __setCaptureStatusFetcherForTests(async () => ({
    status: "active",
    capture_paused: false,
    selected_group_count: 2,
  }));
  try {
    assert.equal(await capturePausedNotice("tenant-b"), "");
  } finally {
    __setCaptureStatusFetcherForTests(null);
  }
  resetCaptureStatusCache();
  __setCaptureStatusFetcherForTests(async () => null);
  try {
    assert.equal(await capturePausedNotice("tenant-c"), "");
  } finally {
    __setCaptureStatusFetcherForTests(null);
  }
});

test("the notice is cached per tenant for a minute", async () => {
  resetCaptureStatusCache();
  let calls = 0;
  __setCaptureStatusFetcherForTests(async () => {
    calls += 1;
    return { status: "pending_confirmation", capture_paused: true, selected_group_count: 1 };
  });
  try {
    const first = await capturePausedNotice("tenant-d");
    const second = await capturePausedNotice("tenant-d");
    assert.equal(first, second);
    assert.equal(calls, 1);
  } finally {
    __setCaptureStatusFetcherForTests(null);
  }
});
