import test from 'node:test';
import assert from 'node:assert/strict';
import {buildModuleImpact,MODULE_IMPACT_MODES} from '../src/renderer/shared/module-impact.mjs';
const registry={modules:[
  {id:'core',kind:'domain',replaceable:false,replacementContract:'core stable',replacementOptions:{},impactScope:'all',enabled:true},
  {id:'a',kind:'domain',replaceable:true,replacementContract:'A contract',replacementOptions:{selfWritten:'write A',softwareIntegration:'adapter A'},impactScope:'A/B',enabled:true},
  {id:'b',kind:'panel',replaceable:true,replacementContract:'B contract',replacementOptions:{selfWritten:'write B',softwareIntegration:'adapter B'},impactScope:'B',enabled:true},
  {id:'c',kind:'view',replaceable:true,replacementContract:'C contract',replacementOptions:{selfWritten:'write C',softwareIntegration:'adapter C'},impactScope:'C',enabled:true}
]};
const contracts={modules:[
  {id:'core',dependsOn:[],closure:['core'],channels:[],runtimeCoupling:[],composeMode:'startup',remoteLoad:false,healthCheck:'core.test'},
  {id:'a',dependsOn:['core'],closure:['a','core'],channels:['a:read'],runtimeCoupling:[],composeMode:'startup',remoteLoad:false,healthCheck:'a.test',permissions:{read:['a:read'],write:['workspace:write']}},
  {id:'b',dependsOn:['a'],closure:['b','a','core'],channels:['b:read'],runtimeCoupling:['c'],composeMode:'ui-lazy',remoteLoad:false,healthCheck:'b.test'},
  {id:'c',dependsOn:[],closure:['c'],channels:['c:read'],runtimeCoupling:[],composeMode:'ui-lazy',remoteLoad:false,healthCheck:'c.test'}
]};
test('impact preview computes reverse closure and implementation options without mutation',()=>{
  const value=buildModuleImpact(registry,contracts,{moduleId:'a',mode:'software-adapter'});
  assert.equal(value.allowed,true);
  assert.equal(value.optionText,'adapter A');
  assert.deepEqual(value.directDependencies,['core']);
  assert.deepEqual(value.reverseDependencies,['b']);
  assert.deepEqual(value.affectedChannels.sort(),['a:read','b:read']);
  assert.equal(value.replacementContract,'A contract');
  assert.deepEqual(value.permissions.write,['workspace:write']);
  assert.match(value.traceRequirements.join('；'),/plan\/run\/MCP/);
  assert.deepEqual(MODULE_IMPACT_MODES,['self-written','software-adapter','detach','recompose']);
});
test('protected core and dependent detach fail closed while leaf detach is previewable',()=>{
  assert.equal(buildModuleImpact(registry,contracts,{moduleId:'core',mode:'detach'}).allowed,false);
  assert.match(buildModuleImpact(registry,contracts,{moduleId:'a',mode:'detach'}).blockingReasons.join(','),/DETACH_DEPENDENTS:b/);
  assert.equal(buildModuleImpact(registry,contracts,{moduleId:'b',mode:'detach'}).allowed,true);
  assert.throws(()=>buildModuleImpact(registry,contracts,{moduleId:'missing',mode:'detach'}),/MODULE_UNKNOWN/);
});
test('runtime coupling and remote loading remain explicit risks',()=>{
  const value=buildModuleImpact(registry,contracts,{moduleId:'b',mode:'self-written'});
  assert.match(value.warnings.join(','),/RUNTIME_COUPLING:c/);
  assert.equal(value.remoteLoad,false);
});
