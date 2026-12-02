#!/usr/bin/env node
// Generate manifest.json / capabilities.snapshot.json / schemas/*.input.json / SHA256SUMS
// from a LIVE MCP tools/list handshake. Single source of truth = the running server.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StdioClientTransport } from '@modelcontextprotocol/sdk/client/stdio.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.dirname(HERE);
const VERSION = '1.0.0';
const sha = (buf) => crypto.createHash('sha256').update(buf).digest('hex');
const write = (rel, data) => {
  const p = path.join(ROOT, rel);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, typeof data === 'string' ? data : JSON.stringify(data, null, 2) + '\n');
};

const env = {};
for (const [k, v] of Object.entries(process.env)) if (!/^(CODEBUDDY_|SERVER__|CLAUDE_|WB_)/.test(k)) env[k] = v;
const transport = new StdioClientTransport({
  command: process.execPath, args: [path.join(ROOT, 'server.mjs')], env, stderr: 'pipe',
});
transport.stderr?.on('data', d => process.stderr.write(`[server] ${String(d).trim()}\n`));
const client = new Client({ name: 'xmind-mcp-gen-meta', version: VERSION });
await client.connect(transport);
const { tools } = await client.listTools();
const resourceTemplates = (await client.listResourceTemplates()).resourceTemplates;
const prompts = (await client.listPrompts()).prompts;
await client.close();
console.log(`tools/list -> ${tools.length} tools, ${resourceTemplates.length} resource templates, ${prompts.length} prompts`);

// ---------------------------------------------------------------- schemas
for (const t of tools) write(`schemas/${t.name}.input.json`, t.inputSchema);
write('schemas/result.output.json', {
  type: 'object',
  description: 'MCP tools/call result. content[0].text is a JSON string: {ok:true,result,...} or {ok:false,error:{code,message,details}}.',
  properties: {
    content: {
      type: 'array',
      items: {
        type: 'object', properties: { type: { const: 'text' }, text: { type: 'string' } }, required: ['type', 'text'],
      },
    },
    isError: { type: 'boolean' },
  },
  required: ['content'],
});

// ---------------------------------------------------------------- classification
const isNetwork = (n) => /^xmind_(gallery_|templates_|github_|web_|fetch_|search_all)/.test(n);
const isLaunch = (n) => n === 'xmind_launch';
const isWrite = (n) => /^xmind_(create|save|add_|rename_sheet|delete_sheet|update_topic|delete_topic|move_topic|copy_topic|remove_relation|merge|batch|convert_format|import|export)/.test(n);
const sideEffectsOf = (n) => isNetwork(n) ? 'network-read' : isLaunch(n) ? 'process-spawn' : isWrite(n) ? 'filesystem-write' : 'none';
const permissionsOf = (n) => ({
  filesystem: isWrite(n) || n === 'xmind_gallery_download' || n === 'xmind_fetch_url' ? 'read/write' : 'read',
  network: isNetwork(n) ? 'internet' : 'none',
  process: isLaunch(n) ? 'children' : 'none',
  credentials: n === 'xmind_github_search' ? 'optional:GITHUB_TOKEN' : 'none',
});

const capabilities = tools.map(t => ({
  name: t.name,
  nativeName: t.name,
  inputSchemaRef: `schemas/${t.name}.input.json`,
  outputSchemaRef: 'schemas/result.output.json',
  sideEffects: sideEffectsOf(t.name),
  permissionRequests: permissionsOf(t.name),
  consent: isLaunch(t.name) ? 'explicit' : 'auto',
  idempotent: !isWrite(t.name) && !isNetwork(t.name) && !isLaunch(t.name),
  safeForSelftest: !isNetwork(t.name) && !isLaunch(t.name),
  invocation: {
    transport: 'mcp-stdio', endpoint: 'server.mjs', mcpMethod: 'tools/call',
    toolNameParam: 'params.name', argumentsParam: 'params.arguments',
    frozenToolName: t.name, timeout: isNetwork(t.name) ? 120 : 60,
    notes: 'Explicit whitelist only; no shell and no arbitrary function passthrough.',
  },
}));

const groupOf = (n) => {
  if (isNetwork(n)) return 'online-discovery';
  if (/^xmind_(open|create|save|close|list_docs|info|validate|list_sheets|add_sheet|rename_sheet|delete_sheet)/.test(n)) return 'file-and-sheet';
  if (/^xmind_(get_topic|add_topic|update_topic|delete_topic|move_topic|copy_topic|add_relationship|add_boundary|add_summary|remove_relation)/.test(n)) return 'topic-editing';
  if (/^xmind_(find|outline|stats|diff|merge|batch)/.test(n)) return 'query-and-analysis';
  if (/^xmind_(import|export|convert_format)/.test(n)) return 'import-export';
  if (/^xmind_(locate|launch|scan_local)/.test(n)) return 'local-integration';
  return 'other';
};

write('manifest.json', {
  schema: 'ai-software/v1',
  id: 'xmind-mcp',
  version: VERSION,
  displayName: 'XMind MCP 1.0.0 (local files + online public mind maps)',
  kind: 'mcp-stdio',
  transport: {
    protocol: 'mcp-stdio', command: 'node', args: ['server.mjs'], cwd: '.',
    protocolVersion: '2025-06-18', capabilityAttestation: 'server-tools-list',
    runtime: 'node>=20',
    notes: 'stdout isolated for JSON-RPC; all diagnostics on stderr. Dual-format .xmind (content.json + content.xml).',
  },
  capabilities,
  resources: resourceTemplates.map(r => ({ uriTemplate: r.uriTemplate, name: r.name, mimeType: r.mimeType })),
  prompts: prompts.map(p => ({ name: p.name, description: p.description, arguments: p.arguments || [] })),
  generatedFrom: 'live MCP tools/list handshake (scripts/gen-meta.mjs)',
});

const groups = {};
for (const t of tools) (groups[groupOf(t.name)] ||= []).push(t.name);
write('capabilities.snapshot.json', {
  schema: 'ai-mcp-capabilities/v1',
  id: 'xmind-mcp', version: VERSION,
  capturedAt: new Date().toISOString(),
  attestation: 'server-tools-list',
  toolCount: tools.length,
  digest: sha(JSON.stringify(tools.map(t => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })))),
  groups,
  tools: tools.map(t => ({ name: t.name, description: t.description, group: groupOf(t.name), sideEffects: sideEffectsOf(t.name), inputSchemaRef: `schemas/${t.name}.input.json` })),
  resourceTemplates: resourceTemplates.map(r => r.uriTemplate),
  prompts: prompts.map(p => p.name),
});

// ---------------------------------------------------------------- SHA256SUMS (must be last)
function collect(dir, base = dir, out = []) {
  for (const name of fs.readdirSync(dir)) {
    if (name === 'node_modules' || name === 'SHA256SUMS' || name.endsWith('.tmp') || name.endsWith('.bak')) continue;
    const p = path.join(dir, name);
    const st = fs.statSync(p);
    if (st.isDirectory()) collect(p, base, out);
    else out.push({ rel: path.relative(base, p).split(path.sep).join('/'), buf: fs.readFileSync(p) });
  }
  return out;
}
const files = collect(ROOT).sort((a, b) => a.rel.localeCompare(b.rel));
write('SHA256SUMS', files.map(f => `${sha(f.buf)}  ${f.rel}`).join('\n') + '\n');
console.log(`generated: ${tools.length} schemas, manifest.json, capabilities.snapshot.json, SHA256SUMS (${files.length} files)`);
