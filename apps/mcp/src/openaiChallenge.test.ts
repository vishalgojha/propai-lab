import assert from "node:assert/strict";
import test from "node:test";
import express from "express";
import type { AddressInfo } from "node:net";
import {
  OPENAI_CHALLENGE_ENV,
  OPENAI_CHALLENGE_PATH,
  openAiChallengeToken,
  registerOpenAiChallengeRoute,
} from "./openaiChallenge.ts";

async function withServer(run: (baseUrl: string) => Promise<void>): Promise<void> {
  const app = express();
  registerOpenAiChallengeRoute(app);
  const server = app.listen(0);
  await new Promise<void>((resolve) => server.once("listening", () => resolve()));
  const { port } = server.address() as AddressInfo;
  try {
    await run(`http://127.0.0.1:${port}`);
  } finally {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
}

test("serves the configured challenge token verbatim as plain text", async () => {
  process.env[OPENAI_CHALLENGE_ENV] = "  test-challenge-token-abc123  ";
  try {
    await withServer(async (baseUrl) => {
      const res = await fetch(baseUrl + OPENAI_CHALLENGE_PATH);
      assert.equal(res.status, 200);
      assert.match(res.headers.get("content-type") || "", /text\/plain/);
      assert.equal(await res.text(), "test-challenge-token-abc123");
    });
  } finally {
    delete process.env[OPENAI_CHALLENGE_ENV];
  }
});

test("answers 404 with an empty body when no token is configured", async () => {
  delete process.env[OPENAI_CHALLENGE_ENV];
  await withServer(async (baseUrl) => {
    const res = await fetch(baseUrl + OPENAI_CHALLENGE_PATH);
    assert.equal(res.status, 404);
    assert.equal(await res.text(), "");
  });
});

test("answers 404 when the configured value is only whitespace", async () => {
  process.env[OPENAI_CHALLENGE_ENV] = "   \n\t ";
  try {
    await withServer(async (baseUrl) => {
      const res = await fetch(baseUrl + OPENAI_CHALLENGE_PATH);
      assert.equal(res.status, 404);
    });
  } finally {
    delete process.env[OPENAI_CHALLENGE_ENV];
  }
});

test("the token comes from configuration, never from code", () => {
  assert.equal(openAiChallengeToken({} as NodeJS.ProcessEnv), "");
  assert.equal(openAiChallengeToken({ [OPENAI_CHALLENGE_ENV]: "  abc  " } as NodeJS.ProcessEnv), "abc");
});
