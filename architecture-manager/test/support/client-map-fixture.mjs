// Minimal test helper to write config/client-map.json in temp workspaces (#152 Q6).
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

export function writeClientMap(root, platforms) {
  const unique = [...new Set(platforms)];
  mkdirSync(join(root, 'config'), { recursive: true });
  writeFileSync(
    join(root, 'config', 'client-map.json'),
    JSON.stringify({
      schema: 'ai-client-map/v1',
      platforms: unique,
      clients: unique.map((id) => ({ client: id, platform: id, dispatch: 'cli', status: 'active' }))
    }, null, 2) + '\n'
  );
}
