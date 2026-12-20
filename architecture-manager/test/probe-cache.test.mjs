import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {join,dirname} from 'node:path';
import {tmpdir} from 'node:os';
import {execFileSync} from 'node:child_process';
import {sha256} from '../src/core/hash.mjs';
import {runtimeFile} from '../src/core/runtime-path.mjs';
import {seedRuntimeReleases} from './support/resources.mjs';
import {buildOnboardingConfigPlan,applyOnboardingConfig} from '../src/domains/onboarding/onboarding-config.mjs';
import {probeOnboardingCapabilities} from '../src/domains/onboarding/onboarding-attestation.mjs';

const platformId='probe-cache-client';
const fields=['configSha256','versionsSha256','adapterSha256','environmentSha256','probeSha256','resourceSha256'];
const hex=(seed)=>sha256(seed);

function rootFixture(t){
  const root=fs.mkdtempSync(join(tmpdir(),'probe-cache-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  return root;
}
function evidence(root,name='proof.json'){
  const path=join(root,platformId,'runtime','maintenance','manager-onboarding','capabilities',name);
  fs.mkdirSync(dirname(path),{recursive:true});fs.writeFileSync(path,'{"status":"passed"}\n');
  return {path,sha256:sha256(fs.readFileSync(path))};
}
function binding(){return Object.fromEntries(fields.map((field)=>[field,hex(field)]));}

test('probe cache round-trips only a complete six-key binding',async t=>{
  const root=rootFixture(t),file=evidence(root);
  const {probeCachePath,readProbeCache,writeProbeCache,probeCacheReusable}=await import('../src/domains/onboarding/probe-cache.mjs');
  const entry={schema:'ai-manager-capability-probe-cache/v1',platformId,binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256,checkedAt:'2026-11-14T00:00:00.000Z'};
  writeProbeCache(root,platformId,entry);
  assert.equal(readProbeCache(root,platformId).binding.probeSha256,binding().probeSha256);
  assert.equal(probeCacheReusable({root,platformId,cache:readProbeCache(root,platformId),binding:binding()}).reusable,true);
  assert(file.probeCachePath===undefined);
  assert(probeCachePath(root,platformId).endsWith(join('capabilities','probe-cache.json')));
});

test('any one of the six keys changing invalidates the cached probe evidence',async t=>{
  const root=rootFixture(t),file=evidence(root);
  const {writeProbeCache,probeCacheReusable}=await import('../src/domains/onboarding/probe-cache.mjs');
  writeProbeCache(root,platformId,{schema:'ai-manager-capability-probe-cache/v1',platformId,binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256});
  for(const field of fields){
    const changed={...binding(),[field]:hex('changed-'+field)};
    const verdict=probeCacheReusable({root,platformId,cache:{platformId,binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256},binding:changed});
    assert.equal(verdict.reusable,false,field);assert.equal(verdict.reason,'EVIDENCE_BINDING_CHANGED',field);
  }
});

test('cross-platform, incomplete and tampered cache entries never reuse',async t=>{
  const root=rootFixture(t),file=evidence(root);
  const {writeProbeCache,probeCacheReusable}=await import('../src/domains/onboarding/probe-cache.mjs');
  assert.equal(probeCacheReusable({root,platformId,cache:{platformId:'other-client',binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256},binding:binding()}).reason,'EVIDENCE_PLATFORM_MISMATCH');
  const incomplete={platformId,binding:{...binding(),probeSha256:null},evidencePath:file.path,evidenceSha256:file.sha256};
  assert.equal(probeCacheReusable({root,platformId,cache:incomplete,binding:binding()}).reason,'EVIDENCE_BINDING_INCOMPLETE');
  fs.writeFileSync(file.path,'tampered\n');
  assert.equal(probeCacheReusable({root,platformId,cache:{platformId,binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256},binding:binding()}).reason,'EVIDENCE_HASH_MISMATCH');
  assert.throws(()=>writeProbeCache(root,platformId,{schema:'ai-manager-capability-probe-cache/v1',platformId,binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256}),/EVIDENCE_HASH_MISMATCH/);
  assert.equal(probeCacheReusable({root,platformId,cache:{platformId,binding:binding(),evidencePath:join(root,'outside.json'),evidenceSha256:file.sha256},binding:binding()}).reason,'EVIDENCE_PLATFORM_PATH_MISMATCH');
});

test('corrupt cache and missing evidence are reported as miss, not reuse',async t=>{
  const root=rootFixture(t),file=evidence(root);
  const {readProbeCache,probeCacheReusable}=await import('../src/domains/onboarding/probe-cache.mjs');
  const dir=join(root,platformId,'runtime','maintenance','manager-onboarding','capabilities');fs.mkdirSync(dir,{recursive:true});fs.writeFileSync(join(dir,'probe-cache.json'),'{not json');
  assert.equal(readProbeCache(root,platformId),null);
  fs.rmSync(file.path);
  assert.equal(probeCacheReusable({root,platformId,cache:{platformId,binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256},binding:binding()}).reason,'EVIDENCE_MISSING');
});

test('cache writer rejects a platform mismatch before writing bytes',async t=>{
  const root=rootFixture(t),file=evidence(root);
  const {writeProbeCache}=await import('../src/domains/onboarding/probe-cache.mjs');
  assert.throws(()=>writeProbeCache(root,platformId,{schema:'ai-manager-capability-probe-cache/v1',platformId:'other-client',binding:binding(),evidencePath:file.path,evidenceSha256:file.sha256}),/EVIDENCE_PLATFORM_MISMATCH/);
});

test('the real onboarding probe entry reuses the cache without a second probe run',async t=>{
  const root=rootFixture(t);const liveId='probe-cache-live';
  const put=(path,value)=>{const file=join(root,path);fs.mkdirSync(dirname(file),{recursive:true});fs.writeFileSync(file,JSON.stringify(value,null,2)+'\n');};
  seedRuntimeReleases(root,{flat:true});for(const [repo,key] of [['tool','workflows'],['agent','agents'],['software','software']])put(repo+'/registry.json',{[key]:[]});
  const python=execFileSync('python',['-B','-c','import sys;print(sys.executable)'],{encoding:'utf8',windowsHide:true}).trim();
  const input={workspaceRoot:root,platformId:liveId};
  applyOnboardingConfig(buildOnboardingConfigPlan({...input,confirmed:true,fields:{pythonExecutable:python}}),{auditRoot:join(root,'audit')});
  for(const name of ['platform_provider.py','peer_dispatcher.py']){const dst=join(root,liveId,'bridge','manager-providers',name);fs.mkdirSync(dirname(dst),{recursive:true});fs.copyFileSync(runtimeFile(name),dst);}
  const configPath=join(root,`${liveId}/bridge/${liveId}-config.json`);const config=JSON.parse(fs.readFileSync(configPath,'utf8'));config.peerDispatcherModule=`${liveId}/bridge/manager-providers/peer_dispatcher.py`;fs.writeFileSync(configPath,JSON.stringify(config,null,2)+'\n');
  let runs=0;
  const fakeRunner=async ({args})=>{runs++;fs.writeFileSync(args[3],JSON.stringify({platformId:liveId,configSha256:sha256(fs.readFileSync(configPath)),checks:{'prompt-stage-claim':true},software:[]},null,2)+'\n');return {exitCode:0,cancelled:false};};
  const first=await probeOnboardingCapabilities(input,{probeRunner:fakeRunner});
  assert.equal(first.reused,false);assert.equal(runs,1);
  const second=await probeOnboardingCapabilities(input,{probeRunner:fakeRunner});
  assert.equal(second.reused,true);assert.equal(runs,1);assert.equal(second.evidenceSha256,first.evidenceSha256);
});
