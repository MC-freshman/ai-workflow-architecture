import {seedRuntimeReleases} from './support/resources.mjs';
import assert from 'node:assert/strict';
import test from 'node:test';
import { execFileSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync, rmSync, cpSync } from 'node:fs';
import { buildOnboardingConfigPlan, applyOnboardingConfig } from '../src/domains/onboarding/onboarding-config.mjs';
import { buildOnboardingClientPlan, applyOnboardingClient, probeOnboardingClient } from '../src/domains/onboarding/onboarding-client.mjs';

test('standalone portable CLI checks pins and rejects stale service, wrong platform, replay and runner impersonation', async () => {
  const root = mkdtempSync(join(tmpdir(), 'manager-client-')); const auditRoot = join(root, 'audit');
  const python = execFileSync('python', ['-c', 'import sys;print(sys.executable)'], { encoding: 'utf8', windowsHide: true }).trim();
  const put = (path, value) => { mkdirSync(dirname(join(root, path)), { recursive: true }); writeFileSync(join(root, path), value); };
  try {
    cpSync(join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'config'), join(root, 'config'), { recursive: true });
    seedRuntimeReleases(root, {flat:true});
    for (const repo of ['tool','agent','software']) put(`${repo}/registry.json`, JSON.stringify({entries:[]}));
    for (const id of ['first-client','second-client']) {
      applyOnboardingConfig(buildOnboardingConfigPlan({workspaceRoot:root,platformId:id,confirmed:true,fields:{pythonExecutable:python}}), {auditRoot});
      applyOnboardingClient(buildOnboardingClientPlan({workspaceRoot:root,platformId:id}), {auditRoot});
    }
    const input = {workspaceRoot:root,platformId:'first-client'};
    const first = await probeOnboardingClient(input); assert.equal(first.status, 'passed'); assert.equal(first.nativeVendorClientVerified, false);
    const path = join(root,'first-client/bridge/client-adapter.json'); const standard = JSON.parse(readFileSync(path));
    assert.equal(standard.server, undefined);
    assert.equal(first.receipt.transport, 'json-cli');
    assert.equal(first.receipt.service, 'platform-owned-json-cli');
    assert.equal(first.receipt.businessRunExecuted, false);
    assert.equal((await probeOnboardingClient(input, {serviceOnly:true})).status, 'passed');
    assert.equal(JSON.stringify(standard).includes(root), false);
    const descriptor = {schema:standard.schema,platformId:input.platformId,kind:'cli',executable:python,args:standard.args};
    writeFileSync(path,JSON.stringify({...standard,server:{executable:python,args:['-B','first-client/bridge/manager-client/mcp_service.py']}}));
    await assert.rejects(probeOnboardingClient(input),/CLIENT_ROUTE_NOT_VERIFIED/);
    writeFileSync(path,JSON.stringify({...standard,platformId:'second-client'}));
    await assert.rejects(probeOnboardingClient(input),/CLIENT_ROUTE_NOT_VERIFIED/);
    writeFileSync(path,JSON.stringify({...standard,args:['-B',standard.args[1],'second-client/bridge/client-adapter.json']}));
    await assert.rejects(probeOnboardingClient(input),/CLIENT_ROUTE_NOT_VERIFIED/);
    const replay = join(root,'first-client/bridge/replay.py'); writeFileSync(replay,`import json,sys\njson.load(sys.stdin)\nprint(${JSON.stringify(JSON.stringify(first.receipt))})\n`);
    writeFileSync(path,JSON.stringify({...descriptor,kind:'cli',args:['-B',replay]}));
    await assert.rejects(probeOnboardingClient(input),/CLIENT_RECEIPT_MISMATCH/);
    writeFileSync(path,JSON.stringify({...descriptor,kind:'cli',args:['-B',join(root,'tool/wf-runner/cli.py')]}));
    await assert.rejects(probeOnboardingClient(input),/CLIENT_ROUTE_NOT_VERIFIED/);
    writeFileSync(path,JSON.stringify(standard));
    const cli = join(root,standard.args[1]);
    writeFileSync(cli, readFileSync(cli,'utf8')+'\n# changed');
    await assert.rejects(probeOnboardingClient(input),/CLIENT_ENTRY_DRIFT/);
  } finally { rmSync(root,{recursive:true,force:true}); }
});
