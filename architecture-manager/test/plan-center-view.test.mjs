import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {filterPlanSteps,planDependencySummary,planEvidenceAnchor,planStepPlatforms,planTimeBucket,loadPlanCenterPreferences,savePlanCenterPreferences,PLAN_CENTER_PREFERENCE_KEY} from '../src/renderer/shared/plan-center-view.mjs';
const steps=[
  {id:'P1',name:'共享契约',duration:'2–3 小时',blocks:'前置：V2-P3',artifacts:'versions/架构.md',criteria:'通过',status:'DONE'},
  {id:'P2',name:'extra-client 只读复核',duration:'30 分钟',blocks:'读取审计',artifacts:'extra-client/runtime/evidence.json',criteria:'可回读',status:null},
  {id:'P3',name:'doubao 与 qoder 对照',duration:null,blocks:'无显式依赖',artifacts:null,criteria:null,status:'DOING'}
];
test('plan center filters status, explicit platform mentions and duration without inferring execution state',()=>{
  assert.deepEqual(planStepPlatforms(steps[0]),['shared']);
  assert.deepEqual(planStepPlatforms(steps[2]).sort(),['doubao','qoder']);
  assert.equal(planTimeBucket(steps[0]),'2-3h');
  assert.equal(planTimeBucket(steps[1]),'declared');
  assert.equal(planTimeBucket(steps[2]),'missing');
  assert.deepEqual(filterPlanSteps(steps,{status:'__missing__'}).map(s=>s.id),['P2']);
  assert.deepEqual(filterPlanSteps(steps,{platform:'qoder'}).map(s=>s.id),['P3']);
  assert.deepEqual(filterPlanSteps(steps,{time:'2-3h'}).map(s=>s.id),['P1']);
});
test('dependency summary and evidence anchor retain source boundaries',()=>{
  assert.match(planDependencySummary(steps[0]),/前置：V2-P3/);
  assert.match(planDependencySummary(steps[2]),/未显式声明/);
  assert.equal(planEvidenceAnchor('versions/架构.md','P1'),'versions/架构.md#P1');
});
test('plan preferences are versioned local values and tolerate corruption',()=>{
  const values=new Map(),storage={getItem:key=>values.get(key)??null,setItem:(key,value)=>values.set(key,value)};
  assert.equal(savePlanCenterPreferences(storage,{selected:'versions/a.md',status:'DONE',platform:'qoder',time:'declared'}),true);
  assert.deepEqual(loadPlanCenterPreferences(storage),{selected:'versions/a.md',status:'DONE',platform:'qoder',time:'declared'});
  values.set(PLAN_CENTER_PREFERENCE_KEY,'{bad');
  assert.deepEqual(loadPlanCenterPreferences(storage),{selected:'',status:'',platform:'',time:''});
});
test('audit anchor registration forwards the complete read-only filter input',()=>{
  const source=readFileSync(new URL('../src/electron/register-operations.mjs',import.meta.url),'utf8');
  assert.match(source,/handleOperation\('audit:events', \(_event, input\) => readAuditEvents\(input \|\| \{\}\)\)/);
});
