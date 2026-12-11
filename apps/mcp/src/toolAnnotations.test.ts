import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createMcpServer, MCP_TOOL_NAMES } from "./index.ts";
import { createPublicMcpServer } from "./publicTools.ts";
import { createClientMcpServer } from "./clientTools.ts";

type ToolLike = {
  name: string;
  annotations?: { readOnlyHint?: boolean; destructiveHint?: boolean; openWorldHint?: boolean };
};

const HINTS = ["readOnlyHint", "destructiveHint", "openWorldHint"] as const;

const BROKER_CONTEXT = { user: { id: "u1", broker_id: "u1", tenant_id: "t1" } } as never;

async function listTools(server: ReturnType<typeof createMcpServer>): Promise<ToolLike[]> {
  const [clientTransport, serverTransport] = InMemoryTransport.createLinkedPair();
  const client = new Client({ name: "test-client", version: "0.0.1" });
  await Promise.all([server.connect(serverTransport), client.connect(clientTransport)]);
  const { tools } = await client.listTools();
  await client.close();
  await server.close();
  return tools as ToolLike[];
}

function assertAllHints(tools: ToolLike[], label: string) {
  assert.ok(tools.length > 0, `${label} server should expose tools`);
  for (const tool of tools) {
    for (const hint of HINTS) {
      assert.equal(
        typeof tool.annotations?.[hint],
        "boolean",
        `${label} tool "${tool.name}" must set ${hint} explicitly`,
      );
    }
    assert.ok(
      !(tool.annotations?.readOnlyHint === true && tool.annotations?.destructiveHint === true),
      `"${tool.name}" cannot be both read-only and destructive`,
    );
  }
}

test("every broker tool carries all three annotations", async () => {
  const tools = await listTools(createMcpServer(BROKER_CONTEXT));
  assertAllHints(tools, "broker");
  const listed = new Set(tools.map((tool) => tool.name));
  for (const declared of MCP_TOOL_NAMES) {
    assert.ok(listed.has(declared), `MCP_TOOL_NAMES advertises "${declared}" but the server does not register it`);
  }
});

test("public and client tools carry annotations too", async () => {
  assertAllHints(await listTools(createPublicMcpServer()), "public");
  assertAllHints(await listTools(createClientMcpServer({ id: "client-1" } as never)), "client");
});

test("the written justification in TOOL_ANNOTATIONS.md matches the server", async () => {
  const doc = readFileSync(new URL("../TOOL_ANNOTATIONS.md", import.meta.url), "utf8");
  const documented = new Map<string, { readOnly: boolean; destructive: boolean; openWorld: boolean }>();
  for (const line of doc.split("\n")) {
    const cells = line.split("|").map((cell) => cell.trim());
    if (cells.length < 7 || !cells[1].startsWith("`")) continue;
    const name = cells[1].replace(/`/g, "");
    if (name.includes("(public server)") || name.includes("(client server)")) continue;
    documented.set(name, {
      readOnly: cells[3] === "yes",
      destructive: cells[4] === "yes",
      openWorld: cells[5] === "yes",
    });
  }

  const tools = await listTools(createMcpServer(BROKER_CONTEXT));
  for (const tool of tools) {
    const written = documented.get(tool.name);
    assert.ok(written, `"${tool.name}" is missing a justification row in TOOL_ANNOTATIONS.md`);
    assert.deepEqual(
      {
        readOnly: tool.annotations?.readOnlyHint,
        destructive: tool.annotations?.destructiveHint,
        openWorld: tool.annotations?.openWorldHint,
      },
      written,
      `"${tool.name}" annotations and its written justification disagree`,
    );
  }
});
