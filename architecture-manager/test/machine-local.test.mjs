import {buildOnboardingBackendPlan} from '../src/domains/onboarding/onboarding-runtime.mjs';
import assert from 'node:assert/strict';
import {test} from 'node:test';
import {join,dirname,relative} from 'node:path';
import {mkdtempSync,readFileSync,writeFileSync,mkdirSync,existsSync,rmSync,copyFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {seedRuntimeReleases} from './support/resources.mjs';
import {applyPlan,verifyPlanTarget} from '../src/transactions/router.mjs';
import {buildMachineLocalPlan,readMachineLocal,resolveMachineTool,applyMachineLocal} from '../src/domains/platforms/machine-local.mjs';
import {platformPython} from '../src/domains/platforms/runtime-binding.mjs';
import {readOnboardingConfig,buildOnboardingConfigPlan,applyOnboardingConfig} from '../src/domains/onboarding/onboarding-config.mjs';
import {buildOnboardingProvidersPlan} from '../src/domains/onboarding/onboarding-providers.mjs';
import {discoverOnboardingRuntime} from '../src/domains/platforms/runtime-discovery.mjs';
import {availableWorkspace,workspacePreferences} from '../src/electron/workspace-preferences.mjs';
import {localViewPath} from '../src/core/paths.mjs';
import {createCommands} from '../src/renderer/features/plans/commands.mjs';
import {writeClientMap} from './support/client-map-fixture.mjs';

function fixture(t) {
  const base=mkdtempSync(join(tmpdir(),'AM move '));
  t.after(()=>rmSync(base,{recursive:true,force:true}));
  const root=join(base,'new workspace'),auditRoot=join(base,'audit');
  writeClientMap(root,['codex']);
  const info={workspaceRoot:root,platformId:'codex'};
  const put=(name,value)=>{
    const file=join(root,name); mkdirSync(dirname(file),{recursive:true});
    writeFileSync(file,typeof value==='string'?value:JSON.stringify(value));
    return file;
  };
  seedRuntimeReleases(root,{flat:true});
  for(const repo of ['agent','tool','software'])put(repo+'/registry.json',{software:[{id:'demo'}]});
  const bundled=put('codex/runtime/tools/python.exe','test executable');
  applyOnboardingConfig(buildOnboardingConfigPlan({...info,fields:{pythonExecutable:bundled}}),{auditRoot});
  const file=join(root,'codex/runtime/machine-local.json');
  const plan=(options={})=>buildMachineLocalPlan({...info,section:'interpreters',leaf:'.py',value:process.execPath,...options});
  return {root,info,base,put,plan,auditRoot,file,bundled};
}

test('preview, cancel and unconfirmed apply never write the override, confirmed transaction reads back one leaf',async t=>{
  const {root,info,put,plan,auditRoot,file}=fixture(t);
  const config=join(root,'codex/bridge/runner-config.json');
  const tracked=existsSync(config)?config:join(root,'codex/bridge/codex-config.json');
  const original=readFileSync(tracked);
  const other=put('second/runtime/machine-local.json','untouched');
  const first=plan();
  assert.equal(first.applyMode,'confirmation-required');
  assert.deepEqual(first.payload.files.map(row=>row.path),['codex/runtime/machine-local.json']);
  assert.equal(existsSync(file),false);
  let invoked=false;
  await createCommands().executePlan({planPreview:first,PLAN_WRITE_KINDS:['platform-machine-local'],api:{confirm:async()=>false,applyPlan:()=>{invoked=true;}}});
  assert.equal(invoked,false);
  assert.throws(()=>applyPlan({plan:first,auditRoot}),/CONFIRMATION_REQUIRED/);
  assert.equal(existsSync(file),false);
  const result=applyPlan({plan:first,auditRoot,confirmed:true});
  assert.equal(result.status,'applied');
  assert.equal(verifyPlanTarget({plan:first}).ok,true);
  assert.deepEqual(platformPython(root,'codex').resolvedFrom,first.payload.resolvedFrom);
  assert.equal(readOnboardingConfig(info).fields.pythonExecutable,process.execPath);
  const second=plan({section:'bodies',leaf:'demo'});
  applyPlan({plan:second,confirmed:true,auditRoot});
  assert.deepEqual(readMachineLocal(root,'codex'),{schema:'ai-machine-local/v1',platform:'codex',interpreters:{'.py':process.execPath},bodies:{demo:process.execPath}});
  assert.equal(readFileSync(other,'utf8'),'untouched');
  assert.deepEqual(readFileSync(tracked),original);
  const audit=readFileSync(join(auditRoot,'events.jsonl'),'utf8');
  assert.match(audit,/platform-machine-local/);
  assert.ok(!audit.includes(JSON.stringify(process.execPath).slice(1,-1)));
  assert.throws(()=>applyPlan({plan:first,auditRoot,confirmed:true}),/BASELINE_MISMATCH/);
});

test('invalid identity, malformed override, relative paths, peer and in-workspace targets fail closed',async t=>{
  const {root,put,plan,file,info,bundled}=fixture(t);
  for(const value of [null,{},'odd.exe','%TEMP%/unexpected','<root>','',bundled])assert.throws(()=>plan({value}),/INVALID_REQUEST/);
  for(const change of [{leaf:'__proto__'},{leaf:'a/b'},{section:'unknown'},{platformId:'qoder-cn'}])assert.throws(()=>plan(change));
  const good={schema:'ai-machine-local/v1',platform:'codex'};
  for(const bad of ['{invalid',null,{...good,platform:'other'},{...good,extra:true},{...good,bodies:{demo:null}},{...good,interpreters:{'.py':'local.exe'}}]) {
    put(relative(root,file),bad);
    assert.throws(()=>platformPython(root,'codex'),/INVALID_REQUEST/);
    await assert.rejects(discoverOnboardingRuntime(info),/INVALID_REQUEST/);
  }
  put(relative(root,file),{...good,interpreters:{'.py':join(dirname(root),'missing.exe')}});
  assert.throws(()=>platformPython(root,'codex'),/CAPABILITY_UNAVAILABLE.*explicit/);
  await assert.rejects(discoverOnboardingRuntime(info),/CAPABILITY_UNAVAILABLE.*explicit/);
});

test('unusable bundled selection blocks PATH, absent selection allows it and provenance includes the actual digest',t=>{
  const {root,base}=fixture(t);
  const bin=join(base,'bin');
  mkdirSync(bin);
  const name=process.platform==='win32'?'python.exe':'python3';
  copyFileSync(process.execPath,join(bin,name));
  const input={root,id:'codex',key:'interpreters[.py]',env:{PATH:bin}};
  mkdirSync(join(root,'codex','broken.exe'));
  assert.throws(()=>resolveMachineTool({...input,bundled:'codex/broken.exe'}),/bundled/);
  assert.equal(resolveMachineTool({...input,bundled:'codex/missing.exe'}).kind,'auto-detected');
  const auto=resolveMachineTool(input);
  assert.equal(auto.kind,'auto-detected');
  assert.match(auto.sha256,/^[0-9a-f]{64}$/);
  assert.equal(auto.path,join(bin,name));
});

test('preview binds selected executable and file contents, unexpected interruption restores original bytes',t=>{
  const {plan,base,auditRoot,file}=fixture(t);
  const body=join(base,'selected.exe');writeFileSync(body,'original');
  const candidate=plan({section:'bodies',leaf:'demo',value:body});
  writeFileSync(body,'changed');
  assert.throws(()=>applyMachineLocal(candidate,{confirmed:true,auditRoot}),/BASELINE_MISMATCH/);
  assert.equal(existsSync(file),false);
  const first=plan();
  applyMachineLocal(first,{confirmed:true,auditRoot});
  const before=readFileSync(file);
  const next=plan({section:'clientExecutable',leaf:null});
  const tampered=structuredClone(next);tampered.payload.files[0].path='codex/bridge.json';
  assert.throws(()=>applyMachineLocal(tampered,{confirmed:true,auditRoot}),/PLAN_PAYLOAD_MISMATCH/);
  assert.throws(()=>applyMachineLocal(next,{confirmed:true,auditRoot,failAfterFiles:1}),/SIMULATED_INTERRUPT/);
  assert.deepEqual(readFileSync(file),before);
});

test('onboarding and provider plans stay portable when an external leaf is selected',t=>{
  const {root,plan,info,auditRoot}=fixture(t);
  for(const change of [{},{section:'bodies',leaf:'demo'}])applyMachineLocal(plan(change),{confirmed:true,auditRoot});
  const snapshot=readOnboardingConfig(info);
  const onboarding=buildOnboardingConfigPlan({...info,fields:snapshot.fields});
  const providers=buildOnboardingProvidersPlan({...info,bodies:snapshot.registeredBodies});
  for(const candidate of [onboarding,providers]) for(const file of candidate.payload.files.filter(row=>row.path.endsWith('.json'))) {
    const raw=JSON.stringify(JSON.parse(file.content));
    assert.ok(!raw.includes(JSON.stringify(root).slice(1,-1)),file.path);
    assert.ok(!raw.includes(JSON.stringify(process.execPath).slice(1,-1)),file.path);
    assert.doesNotMatch(raw,/[\\/]versions[\\/]/);
  }
  const config=JSON.parse(onboarding.payload.files.find(f=>f.path===snapshot.configPath).content);
  assert.equal(config.softwareGatewayConfig,'codex/bridge/software-gateway-config.json');
  assert.equal(config.interpreters['.py'],'codex/runtime/tools/python.exe');
});

test('relocation discards missing last workspace and keeps old view and trace trees unchanged',t=>{
  const {root,base}=fixture(t),prefs=workspacePreferences(base);
  const old=join(base,'old workspace');
  mkdirSync(old);prefs.remember(old);
  assert.notEqual(localViewPath(old),localViewPath(root));
  const trace=join(base,'old-trace.jsonl');writeFileSync(trace,'past');
  rmSync(old,{recursive:true});
  assert.equal(availableWorkspace(null,prefs.read().lastWorkspace),null);
  assert.equal(availableWorkspace(old,root),null);
  assert.equal(availableWorkspace(null,root),root);
  assert.deepEqual(prefs.read().recent,[old]);
  assert.equal(readFileSync(trace,'utf8'),'past');
});

test('WSL mapping and read-only mounts require the selected roots, no inherited drive is frozen', t => {
  const { info, root } = fixture(t);
  const fields={ wslExecutable: process.execPath, distro:'Example', guestInterpreter:'/usr/bin/python3' };
  const preview=options=>JSON.parse(buildOnboardingBackendPlan({ ...info, fields:{...fields,...options} }).payload.files[0].content);
  assert.deepEqual(preview({}).sharedReadOnlyBinds,[]);
  const selected=preview({sharedReadOnlyBinds:[{name:'tool'}]});
  assert.deepEqual(selected.sharedReadOnlyBinds,[{name:'tool'}]);
  assert.equal(selected.pathMap, undefined);
  assert.equal(selected.wslExecutable, undefined);
  assert.throws(()=>preview({sharedReadOnlyBinds:[{name:'codex'}]}),/RUNTIME_BACKEND_REQUIRED/);
  if (process.platform==='win32') {
    const drive=root[0].toLowerCase()==='x'?'y':'x';
    const extra={windows:drive+':/Documents/',linux:'/mnt/'+drive+'/Documents/'};
    assert.deepEqual(preview({pathMap:[extra]}).pathMap,[extra]);
    assert.equal(preview({pathMap:[{windows:root.slice(0,2)+'/',linux:'/mnt/incorrect/'}]}).pathMap,undefined);
  }
});

test('discovery skips an unusable PATH interpreter, while a missing declared choice blocks fallback',async t=>{
  const {info,base,bundled,put}=fixture(t);
  const one=join(base,'old'),two=join(base,'next');
  const {delimiter}=await import('node:path');
  const {chmodSync,renameSync}=await import('node:fs');
  for(const folder of [one,two]){
    mkdirSync(folder);
    const name=join(folder,process.platform==='win32'?'python.exe':'python3');
    writeFileSync(name,'fixture');chmodSync(name,0o755);
  }
  renameSync(bundled,bundled+'.closed');
  const previous=process.env.PATH;
  try {
    process.env.PATH=[one,two].join(delimiter);
    const probe=async({pythonExecutable})=>{
      if(pythonExecutable?.startsWith(one))throw Error('old interpreter');
      return {python:{version:[3,12,4]}};
    };
    const discovered=await discoverOnboardingRuntime(info,{probe});
    assert.equal(discovered.attempts.length,2);
    assert.equal(discovered.attempts[0].compatible,false);
    assert.ok(discovered.pythonExecutable.startsWith(two));
    put('codex/runtime/machine-local.json',{schema:'ai-machine-local/v1',platform:'codex',interpreters:{'.py':join(base,'missing.exe')}});
    await assert.rejects(discoverOnboardingRuntime(info,{probe}),/CAPABILITY_UNAVAILABLE.*explicit/);
  } finally {process.env.PATH=previous;}
});
