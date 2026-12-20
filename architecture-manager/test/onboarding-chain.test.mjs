import {buildGatewayMigrationPlan,applyGatewayMigration} from '../src/domains/software/gateway-migration.mjs';
import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';import {join,dirname,resolve} from 'node:path';import {tmpdir} from 'node:os';import {fileURLToPath} from 'node:url';import {execFileSync} from 'node:child_process';
import {OnboardingDraft} from '../src/renderer/shared/onboarding-draft.mjs';
import {gatewayBinding} from '../src/domains/software/gateway-binding.mjs';
import {buildOnboardingConfigPlan,applyOnboardingConfig,readOnboardingConfig} from '../src/domains/onboarding/onboarding-config.mjs';
import {buildOnboardingProvidersPlan,applyOnboardingProviders} from '../src/domains/onboarding/onboarding-providers.mjs';
import {providerTemplateStatus} from '../src/domains/platforms/provider-templates.mjs';
import {seedRuntimeReleases} from './support/resources.mjs';
import {sha256} from '../src/core/hash.mjs';
import {onboardingReadback} from '../src/domains/platforms/onboarding-readback.mjs';
import {buildAutomaticOnboardingPlan,verifyAutomaticOnboarding} from '../src/domains/onboarding/onboarding-auto.mjs';
import {buildOnboardingClientPlan,applyOnboardingClient} from '../src/domains/onboarding/onboarding-client.mjs';
import {ONBOARDING_STEP_SEQUENCE} from '../src/domains/platforms/adoption-completion.mjs';
const python=process.env.ARCHITECTURE_MANAGER_TEST_PYTHON || 'python';
function fixture(t,shared){const root=fs.mkdtempSync(join(tmpdir(),'manager-chain-')),id='repair-client',auditRoot=join(root,'audit');t.after(()=>fs.rmSync(root,{recursive:true,force:true}));const put=(p,v)=>{fs.mkdirSync(dirname(join(root,p)),{recursive:true});fs.writeFileSync(join(root,p),typeof v==='string'?v:JSON.stringify(v,null,2)+'\n');};const relative=id+'/runtime/tools/python.exe',bundled=join(root,relative);
 const sourceRoot=resolve(dirname(fileURLToPath(import.meta.url)),'../..');
 fs.cpSync(join(sourceRoot,'config'),join(root,'config'),{recursive:true});
 put(relative,'fixture');
 put('software/registry.json',{software:[{id:'existing-app'}]});
 if (shared) {
  for (const part of ['tool/registry.json','agent/registry.json','tool/wf-runner','tool/repo-lint','tool/runtime-contracts','tool/architecture-ops','software/_connector','tool/mastermind-peer-task','agent/mastermind-triage']) {
   fs.cpSync(join(shared,part),join(root,part),{recursive:true,filter:source=>!source.endsWith('__pycache__')});
  }
 } else {
  seedRuntimeReleases(root,{flat:true});
  for(const repo of ['tool','agent'])put(repo+'/registry.json',{});
 }
 const executable=execFileSync(python,['-B','-c','import sys;print(sys.executable)'],{encoding:'utf8',windowsHide:true}).trim();applyOnboardingConfig(buildOnboardingConfigPlan({workspaceRoot:root,platformId:id,confirmed:true,fields:{pythonExecutable:bundled}}),{auditRoot});return {root,id,auditRoot,put,executable,bundled,relative};}
test('delayed hydration and repeated scan preserve edited keys, untouched keys refresh and stale selection is rejected',()=>{
 const d=new OnboardingDraft();d.select('first');const old=d.begin();d.edit('fields','python');d.edit('bodies','one');d.edit('backend','distro');
 assert.deepEqual(d.merge('fields',{python:'new'}, {python:'old',other:'disk'}),{python:'new',other:'disk'});
 assert.deepEqual(d.merge('bodies',{one:'chosen'}, {one:'old',two:'disk'}),{one:'chosen',two:'disk'});
 assert.equal(d.merge('backend',{distro:'chosen'},{distro:'old'}).distro,'chosen');const fresh=d.begin();assert(!d.accepts(old));assert(d.accepts(fresh));d.select('second');assert(!d.accepts(fresh));assert(d.untouched('fields'));
});
test('peer acceptance refuses failed truthy claims, business completion without callable evidence and failed stop',()=>{
 const module=fileURLToPath(new URL('../src/runtime/capability_probe.py',import.meta.url)),script=`import importlib.util,json\ns=importlib.util.spec_from_file_location('probe',${JSON.stringify(module)});m=importlib.util.module_from_spec(s);s.loader.exec_module(m)\nc={'status':'callable','prepareOk':True,'claimReached':True,'stopOk':True,'businessExecuted':False}\na={'proofScope':'prepare-claim-stop','children':[c]}\nassert m.peer_callable(a)\nassert not m.peer_callable({'children':[{'status':'failed','claimReached':True}]})\nfor key,value in [('status','failed'),('stopOk',False),('claimReached',False),('businessExecuted',True)]:\n assert not m.peer_callable({'proofScope':'prepare-claim-stop','children':[{**c,key:value}]})\nassert not m.peer_callable({'proofScope':'business-execution','children':[c]})\nprint('negative acceptance passed')`;
 assert.match(execFileSync(python,['-B','-c',script],{encoding:'utf8',windowsHide:true}),/passed/);
});
test('gateway resolution retains active name, migrates legacy bodies/MCP/aliases explicitly and reports historical differences',t=>{
 const f=fixture(t),legacy=f.id+'/bridge/software-gateway.json',current=f.id+'/bridge/software-gateway-config.json';f.put(legacy,{bodies:{'existing-app':f.bundled},interpreterAliases:{PPython:f.bundled},nativeMcpServers:{native:{url:'http://127.0.0.1:9876',credentialReferences:['reference:local']}},allowedEndpoints:['http://127.0.0.1:9876']});
 const input={workspaceRoot:f.root,platformId:f.id};const snap=readOnboardingConfig(input);assert.equal(snap.registeredBodies['existing-app'],undefined);assert(snap.gatewayBinding.alternatives.length);applyGatewayMigration(buildGatewayMigrationPlan({...input,sourcePath:legacy,conflictChoice:'active'}),{auditRoot:f.auditRoot});
 const plan=buildOnboardingProvidersPlan(input);applyOnboardingProviders(plan,{auditRoot:f.auditRoot});const binding=gatewayBinding(f.root,f.id,readOnboardingConfig(input).config);assert.equal(binding.value.nativeMcpServers.native.url,'http://127.0.0.1:9876');assert.equal(binding.value.interpreterAliases.PPython,f.relative);assert.deepEqual(binding.value.allowedEndpoints,['http://127.0.0.1:9876']);assert(providerTemplateStatus(f.root,f.id).current);
 fs.writeFileSync(join(f.root,f.id,'bridge/manager-providers/peer_dispatcher.py'),'old installed template');assert(!providerTemplateStatus(f.root,f.id).current);applyOnboardingProviders(buildOnboardingProvidersPlan(input),{auditRoot:f.auditRoot});assert(providerTemplateStatus(f.root,f.id).current);
 f.put(current,{bodies:{'existing-app':'other.exe'}});const chosen=gatewayBinding(f.root,f.id,{softwareGatewayConfig:join(f.root,legacy)});assert.equal(chosen.value.bodies['existing-app'],f.bundled);assert(chosen.alternatives[0].conflicts.includes('bodies:existing-app'));
});
test('stale host manifest is replaced by selected real interpreter snapshot, rollback is atomic and original remains',t=>{
 const f=fixture(t),input={workspaceRoot:f.root,platformId:f.id},configPath=readOnboardingConfig(input).configPath,config=JSON.parse(fs.readFileSync(join(f.root,configPath)));const original=join(f.root,f.id,'runtime/old-host.json');f.put(f.id+'/runtime/old-host.json',{executable:'obsolete.exe',pythonVersion:'old',files:[]});f.put(f.id+'/runtime/machine-local.json',{schema:'ai-machine-local/v1',platform:f.id,interpreters:{'.py':f.executable}});config.hostEnvironmentManifest=original;f.put(configPath,config);
 const plan=buildOnboardingConfigPlan({...input,fields:readOnboardingConfig(input).fields});assert(plan.hostManifest.previousPath===original);assert(plan.hostManifest.path!==original);assert(plan.payload.files.some(row=>row.path.includes('/runtime/manager-host/')));
 assert.throws(()=>applyOnboardingConfig(plan,{auditRoot:f.auditRoot,failAfterFiles:2}),/SIMULATED_INTERRUPT/);assert.equal(JSON.parse(fs.readFileSync(join(f.root,configPath))).hostEnvironmentManifest,original);assert(fs.existsSync(original));applyOnboardingConfig(plan,{auditRoot:f.auditRoot});const published=JSON.parse(fs.readFileSync(join(f.root,configPath))).hostEnvironmentManifest;assert.equal(join(f.root,published),plan.hostManifest.path);const snapshot=JSON.parse(fs.readFileSync(join(f.root,published)));assert.equal(fs.realpathSync(snapshot.executable),fs.realpathSync(f.executable));assert(snapshot.files.every(row=>sha256(fs.readFileSync(row.path))===row.sha256));
});
test('readback separates current commit privacy from legacy runtime drift and never claims business execution',t=>{
 const f=fixture(t),git=(...args)=>execFileSync('git',['-C',f.root,...args],{encoding:'utf8',windowsHide:true});git('init');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid');f.put(f.id+'/runtime/legacy.txt','old output');git('add','--',f.id+'/runtime/legacy.txt');git('commit','-m','legacy baseline');f.put(f.id+'/bridge/note.md','configuration');git('add',f.id+'/bridge/note.md');git('commit','-m','configuration only');const report=onboardingReadback(f.root,f.id,{status:'complete',git:{head:git('rev-parse','HEAD').trim()}});assert.equal(report.privacy.currentCommitPrivateBytesExcluded,true);assert.equal(report.privacy.legacyTrackedCount,1);assert.deepEqual(report.privacy.legacyTrackedPaths,[f.id+'/runtime/legacy.txt']);assert.equal(report.privacy.repositoryPrivacyCompliant,false);assert.equal(report.businessStagesExecuted,false);assert.equal(report.onboardingVerified,false);
});
test('peer callable probe uses real runner prepare/claim/stop; missing business content remains pending',t=>{
 const shared=process.env.ARCHITECTURE_MANAGER_TEST_SHARED_ROOT || resolve(dirname(fileURLToPath(import.meta.url)),'../..');
 const f=fixture(t,shared);
 const peer=JSON.parse(fs.readFileSync(join(f.root,'agent/mastermind-triage/manifest.json')));
 const {config,configPath}=readOnboardingConfig({workspaceRoot:f.root,platformId:f.id});
 f.put(configPath,{...config,peerContentRoot:f.id+'/runtime/empty-peer'});
 f.put(f.id+'/bridge/capabilities.json',{schema:'ai-platform-capabilities/v1',platform:f.id,checks:{'fixture-protocol':true},permissionAdapters:[{filesystem:'project-scoped',network:'deny',process:'allowlisted-only'}],descriptor:{schema:'ai-platform-descriptor/v2',platformId:f.id,actions:{prompt:{supported:true,enforcement:'mediated'}},profiles:{},operations:['prepare','next','submit','stop','status'],protocols:['ai-run-protocol/v1.1','ai-run-protocol/v1.2','ai-run-protocol/v1.3']}});
 const provider=join(f.root,f.id,'bridge/manager-providers/peer_dispatcher.py');fs.mkdirSync(dirname(provider),{recursive:true});fs.copyFileSync(fileURLToPath(new URL('../src/runtime/peer_dispatcher.py',import.meta.url)),provider);f.put(f.id+'/bridge/manager-providers/dispatcher-config.json',{runnerConfig:configPath});
 const script=join(f.root,'probe.py');fs.writeFileSync(script,`import importlib.util,json\ns=importlib.util.spec_from_file_location('peer',${JSON.stringify(provider)});m=importlib.util.module_from_spec(s);s.loader.exec_module(m)\np=m.create({'callsLog':${JSON.stringify(join(f.root,f.id,'runtime/peer.log'))}})\nr={'sequence':'probe','parentRunId':'parent','peers':[{'id':'mastermind-triage','version':${JSON.stringify(peer.version)}}],'brief':'protocol maintenance','requestSha256':'0'*64,'mode':'callable-probe'}\na=p.dispatch(r)\nr['sequence']='business';r.pop('mode');b=p.dispatch(r)\nprint(json.dumps({'probe':a,'business':b}))\n`);
 const result=JSON.parse(execFileSync(f.executable,['-B',script],{encoding:'utf8',windowsHide:true,timeout:120000,cwd:f.root,env:{...process.env,AI_ROOT:f.root}}));const logs=join(f.root,f.id,'runtime/logs/wf-runner');const diagnostics=fs.existsSync(logs)?fs.readdirSync(logs).filter(name=>fs.statSync(join(logs,name)).isFile()).map(name=>fs.readFileSync(join(logs,name),'utf8')).join('\n'):'';assert.equal(result.probe.status,'callable',JSON.stringify(result)+diagnostics);assert.equal(result.probe.children[0].stopOk,true);assert.equal(result.probe.businessExecuted,false);assert.equal(result.business.children[0].status,'awaiting-input');assert.equal(result.business.businessExecuted,false);
});

test('D-169 (fixed): the readback and the onboarding verifier give one answer for an auxiliary-native journal',t=>{
 const f=fixture(t);applyOnboardingClient(buildOnboardingClientPlan({workspaceRoot:f.root,platformId:f.id}),{auditRoot:f.auditRoot});
 const plan=buildAutomaticOnboardingPlan({workspaceRoot:f.root,platformId:f.id,confirmed:true,deferred:['environment','software','git'],fields:{displayName:'Chain'},nativeVerification:'auxiliary'});
 const steps=ONBOARDING_STEP_SEQUENCE.map(name=>name==='native'?{step:name,status:'auxiliary',reason:'D-152 vendor defect; auxiliary per owner ruling'}:{step:name,status:'passed',result:{}});
 f.put(f.id+'/runtime/maintenance/manager-onboarding/automatic.json',{schema:'architecture-manager-auto/v1',platformId:f.id,planId:plan.planId,lastAppliedPlanId:plan.planId,status:'complete',steps,inputs:plan.target.inputs,inputsSha256:plan.target.inputsSha256,pending:[],auxiliary:[{step:'native',reason:'D-152 vendor defect; auxiliary per owner ruling'}],native:{nativeVendorClientVerified:false,auxiliary:true,reason:'D-152'},pendingSoftware:[],finalTargets:{},startedAt:new Date().toISOString(),completedAt:new Date().toISOString()});
 const report=onboardingReadback(f.root,f.id,{status:'complete'});
 assert.equal(report.architectureComplete,true,'readback must honour the 2026-10-13 auxiliary ruling exactly as the verifier does');
 assert.equal(report.architectureComplete,verifyAutomaticOnboarding(plan).architectureComplete,'two machine sources, one answer');
 assert.equal(report.native.nativeVendorClientVerified,false,'the receipt itself stays honestly unverified');
});
