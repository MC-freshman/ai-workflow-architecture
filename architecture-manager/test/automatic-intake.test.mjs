import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {join,dirname} from 'node:path';
import {tmpdir} from 'node:os';
import {draftTextSource} from '../src/domains/intake/sources.mjs';
import {suggestBodyImport,nextImportVersion,buildAutomaticTextBodyPlan} from '../src/domains/intake/automatic.mjs';
import {seedRuntimeReleases} from './support/resources.mjs';
import {buildOnboardingConfigPlan,applyOnboardingConfig} from '../src/domains/onboarding/onboarding-config.mjs';
import {execFileSync} from 'node:child_process';

function fixture(t){const root=fs.mkdtempSync(join(tmpdir(),'auto-intake-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));const put=(path,value)=>{fs.mkdirSync(dirname(join(root,path)),{recursive:true});fs.writeFileSync(join(root,path),typeof value==='string'?value:JSON.stringify(value));};seedRuntimeReleases(root,{flat:true});return {root,put,id:'intake-owner'};}
test('metadata fills identity and exact next semver; Chinese names get a stable safe identifier',async t=>{
 const f=fixture(t),intake=draftTextSource({workspaceRoot:f.root,platformId:f.id,type:'skill',files:{'SKILL.md':'---\nname: 测试技能\n---\n# 正文\nKeep this exact body.'},entryPath:'SKILL.md'});
 const result=await suggestBodyImport({intake});assert.match(result.fields.resourceId,/^skill-[a-f0-9]{10}$/);assert.equal(result.fields.displayName,'测试技能');assert.equal(result.content,intake.draftFiles['SKILL.md']);assert.equal(result.writePerformed,false);
 for(const version of ['1.9.1','1.10.0'])fs.mkdirSync(join(f.root,'tool/skills',result.fields.resourceId,'versions',version),{recursive:true});assert.equal(nextImportVersion(f.root,'skill',result.fields.resourceId),'1.10.1');
});
test('one automatic prompt workflow plan keeps original body and creates real sealed publication inputs',async t=>{
 const f=fixture(t);for(const [repo,key] of [['tool','workflows'],['agent','agents'],['software','software']])f.put(repo+'/registry.json',{schema:'ai-'+repo+'-registry/v1',version:1,[key]:[]});
 const python=execFileSync(process.env.ARCHITECTURE_MANAGER_TEST_PYTHON || 'python',['-c','import sys;print(sys.executable)'],{encoding:'utf8',windowsHide:true}).trim();
 applyOnboardingConfig(buildOnboardingConfigPlan({workspaceRoot:f.root,platformId:f.id,confirmed:true,fields:{pythonExecutable:python}}),{auditRoot:join(f.root,'audit')});
 const body='# 自动规划\nDo the supplied request.';const intake=draftTextSource({workspaceRoot:f.root,platformId:f.id,type:'tool',files:{'my-workflow.md':body},entryPath:'my-workflow.md'});
 const plan=await buildAutomaticTextBodyPlan({intake,platformId:f.id});assert.equal(plan.kind,'body-import');assert.equal(plan.target.resourceId,'my-workflow');assert.equal(plan.target.version,'1.0.0');assert.equal(plan.automatic.bodyExecuted,false);assert(plan.payload.files.some(row=>row.path==='prompt.md' && row.content.includes(body)));assert(plan.payload.sums.includes('manifest.json'));assert(plan.payload.changes.some(row=>row.path==='tool/my-workflow/current.json'));
});
test('software and unresolved entries do not silently become workflow plans',async t=>{
 const f=fixture(t);await assert.rejects(buildAutomaticTextBodyPlan({intake:{type:'software',workspaceRoot:f.root},platformId:f.id}),/CONFIGURATION_REQUIRED/);
});
test('agent main workflow suggestion requires explicit choice when 0 or >=2 workflows exist and pins when exactly 1',async t=>{
 const f=fixture(t);
 f.put('agent/registry.json',{schema:'ai-agent-registry/v2',version:1,agents:[]});
 const makeIntake=()=>draftTextSource({workspaceRoot:f.root,platformId:f.id,type:'agent',files:{'prompt.md':'# 测试专家\n请分析。'},entryPath:'prompt.md'});
 // 0 workflows -> AGENT_MAIN_WORKFLOW_REQUIRED
 f.put('tool/registry.json',{schema:'ai-tool-registry/v2',version:1,workflows:[],skills:[],packs:[]});
 await assert.rejects(suggestBodyImport({intake:makeIntake()}),/AGENT_MAIN_WORKFLOW_REQUIRED/);
 // >=2 workflows -> AGENT_MAIN_WORKFLOW_REQUIRED
 f.put('tool/registry.json',{schema:'ai-tool-registry/v2',version:1,workflows:[{id:'wf-a',enabled:true,current:'wf-a/current.json'},{id:'wf-b',enabled:true,current:'wf-b/current.json'}],skills:[],packs:[]});
 for(const id of ['wf-a','wf-b']){f.put(`tool/${id}/current.json`,{id,version:'1.0.0'});f.put(`tool/${id}/versions/1.0.0/manifest.json`,{schema:'ai-workflow/v2.1',id,version:'1.0.0'});}
 await assert.rejects(suggestBodyImport({intake:makeIntake()}),/AGENT_MAIN_WORKFLOW_REQUIRED/);
 // exactly 1 workflow -> selected and version pinned
 f.put('tool/registry.json',{schema:'ai-tool-registry/v2',version:1,workflows:[{id:'wf-only',enabled:true,current:'wf-only/current.json'}],skills:[],packs:[]});
 f.put('tool/wf-only/current.json',{id:'wf-only',version:'2.3.4'});
 f.put('tool/wf-only/versions/2.3.4/manifest.json',{schema:'ai-workflow/v2.1',id:'wf-only',version:'2.3.4'});
 const one=await suggestBodyImport({intake:makeIntake()});
 assert.equal(one.fields.runnerWorkflow,'wf-only');
 assert.equal(one.fields.dependencies.workflows['wf-only'],'2.3.4');
});
