/**
 * OpenAI app-directory domain verification.
 *
 * The directory fetches https://<mcp host>/.well-known/openai-apps-challenge and
 * expects the challenge token that the OpenAI dashboard shows for the submission.
 * The token is per submission, so it is configuration and never code: it comes
 * from OPENAI_APPS_CHALLENGE_TOKEN in the MCP service environment.
 *
 * With no token configured the route answers 404 with an empty body, so a scan
 * sees a clean "not configured" instead of a stale or invented value.
 */
import type { Express, Request, Response } from "express";

export const OPENAI_CHALLENGE_PATH = "/.well-known/openai-apps-challenge";
export const OPENAI_CHALLENGE_ENV = "OPENAI_APPS_CHALLENGE_TOKEN";

export function openAiChallengeToken(env: NodeJS.ProcessEnv = process.env): string {
  return String(env[OPENAI_CHALLENGE_ENV] || "").trim();
}

export function handleOpenAiChallenge(req: Request, res: Response, token: string = openAiChallengeToken()): void {
  res.setHeader("Cache-Control", "no-store");
  if (!token) {
    res.status(404).type("text/plain").send("");
    return;
  }
  res.status(200).type("text/plain").send(token);
}

export function registerOpenAiChallengeRoute(app: Express): void {
  app.get(OPENAI_CHALLENGE_PATH, (req, res) => handleOpenAiChallenge(req, res));
  app.head(OPENAI_CHALLENGE_PATH, (req, res) => handleOpenAiChallenge(req, res));
}
