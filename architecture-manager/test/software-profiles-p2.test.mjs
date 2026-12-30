import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import {join,resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import os from 'node:os';
import Ajv2020 from 'ajv/dist/2020.js';
import {runnerConfig} from '../src/domains/software/software-publish.mjs';
import {buildOnboardingProvidersPlan} from '../src/domains/onboarding/onboarding-providers.mjs';

const here=dirname(fileURLToPath(import.meta.url));
const repoRoot=resolve(here,'../..');
const schemaPath=join(repoRoot,'tool/repo-lint/schemas/software-profiles-v1.schema.json');
const profilesSchema=JSON.parse(fs.readFileSync(schemaPath,'utf8'));
const validateProfiles=new Ajv2020({strict:false,validateFormats:false}).compile(profilesSchema);

test('runnerConfig resolves flat relative software/_connector/connector.py from repo root and rejects escape/legacy versions',()=>{
  const tmp=fs.mkdtempSync(join(os.tmpdir(),'am-p2-'));
  try{
    const plat='codex';
    const bridge=join(tmp,plat,'bridge');
    fs.mkdirSync(bridge,{recursive:true});
    fs.mkdirSync(join(tmp,'software/_connector'),{recursive:true});
    fs.writeFileSync(join(tmp,'software/_connector/connector.py'),'# stub\n');
    const gwPath=join(bridge,'software-gateway-config.json');
    fs.writeFileSync(gwPath,JSON.stringify({bodies:{}}));
    const rcPath=join(bridge,'runner-config.json');

    // Valid flat relative path resolved against workspace root (NOT process.cwd())
    fs.writeFileSync(rcPath,JSON.stringify({softwareGateway:'software/_connector/connector.py',softwareGatewayConfig:`${plat}/bridge/software-gateway-config.json`}));
    const res=runnerConfig(tmp,plat);
    assert.equal(res.gatewayPath,resolve(tmp,'software/_connector/connector.py'));

    // Reject legacy /versions/ path
    fs.writeFileSync(rcPath,JSON.stringify({softwareGateway:'software/_connector/versions/1.0.8/connector.py',softwareGatewayConfig:`${plat}/bridge/software-gateway-config.json`}));
    assert.throws(()=>runnerConfig(tmp,plat),/SOFTWARE_CONNECTOR_NOT_CONFIGURED/);

    // Reject traversal escape outside software/_connector
    fs.writeFileSync(rcPath,JSON.stringify({softwareGateway:'other/../software/_connector/connector.py',softwareGatewayConfig:`${plat}/bridge/software-gateway-config.json`}));
    const ok2=runnerConfig(tmp,plat);
    assert.equal(ok2.gatewayPath,resolve(tmp,'software/_connector/connector.py'));
    fs.writeFileSync(rcPath,JSON.stringify({softwareGateway:join(tmp,'other/software/_connector/connector.py'),softwareGatewayConfig:`${plat}/bridge/software-gateway-config.json`}));
    assert.throws(()=>runnerConfig(tmp,plat),/SOFTWARE_CONNECTOR_NOT_CONFIGURED/);
  }finally{
    fs.rmSync(tmp,{recursive:true,force:true});
  }
});

test('onboarding-providers emits compliant 6-key softwareProfiles with schema and auto/confirm-call',()=>{
  const tmp=fs.mkdtempSync(join(os.tmpdir(),'am-p2-onb-'));
  try{
    const plat='codex';
    fs.mkdirSync(join(tmp,plat,'bridge'),{recursive:true});
    fs.mkdirSync(join(tmp,plat,'runtime'),{recursive:true});
    fs.mkdirSync(join(tmp,'software'),{recursive:true});
    fs.writeFileSync(join(tmp,'software/registry.json'),JSON.stringify({schema:'ai-software-registry/v1',version:1,software:[]}));
    for(const [id,ver] of [['wf-runner','0.16.6'],['runtime-contracts','1.8.2'],['repo-lint','0.11.3']]){
      const dir=join(tmp,'tool',id);fs.mkdirSync(dir,{recursive:true});
      fs.writeFileSync(join(dir,'manifest.json'),JSON.stringify({id,version:ver}));
      fs.writeFileSync(join(dir,'SHA256SUMS'),'');
    }
    fs.writeFileSync(join(tmp,plat,'bridge/client-adapter.json'),JSON.stringify({}));
    fs.writeFileSync(join(tmp,plat,'runtime/fake-py.exe'),'');
    fs.writeFileSync(join(tmp,plat,'bridge/runner-config.json'),JSON.stringify({
      platform:plat,platformRoot:plat,runner:'tool/wf-runner',contracts:'tool/runtime-contracts',scannerRelease:'tool/repo-lint',
      softwareRoot:'software',softwareGateway:'software/_connector/connector.py',
      softwareGatewayConfig:`${plat}/bridge/software-gateway-config.json`,interpreters:{'.py':`${plat}/runtime/fake-py.exe`},
      projectWriteRoots:[`${plat}/workspaces`],
    }));
    fs.writeFileSync(join(tmp,plat,'bridge/software-gateway-config.json'),JSON.stringify({bodies:{},softwareProfiles:{}}));
    const plan=buildOnboardingProvidersPlan({workspaceRoot:tmp,platformId:plat});
    const gwFile=plan.payload.files.find(f=>f.path===`${plat}/bridge/software-gateway-config.json`);
    assert(gwFile,'expected gateway config in plan');
    const gw=JSON.parse(gwFile.content);
    assert.equal(gw.schema,'ai-software-gateway-config/v1');
    assert.equal(gw.platformId,plat);
    assert.equal(validateProfiles(gw),true,JSON.stringify(validateProfiles.errors));
    assert.equal(gw.softwareProfiles['readonly-version'].consent,'auto');
    assert.equal(gw.softwareProfiles.administrator.consent,'confirm-call');
    assert.equal('consentPolicy' in gw.softwareProfiles.administrator,false);
  }finally{
    fs.rmSync(tmp,{recursive:true,force:true});
  }
});

test('mcp-body and software-body sources no longer emit consentPolicy or versions override',()=>{
  const mcpSrc=fs.readFileSync(join(repoRoot,'architecture-manager/src/domains/intake/mcp-body.mjs'),'utf8');
  const swSrc=fs.readFileSync(join(repoRoot,'architecture-manager/src/domains/intake/software-body.mjs'),'utf8');
  const onbSrc=fs.readFileSync(join(repoRoot,'architecture-manager/src/domains/onboarding/onboarding-providers.mjs'),'utf8');
  for(const [name,src] of [['mcp-body',mcpSrc],['software-body',swSrc],['onboarding-providers',onbSrc]]){
    assert.equal(src.includes('consentPolicy'),false,`${name} must not emit consentPolicy`);
    assert.equal(src.includes("consent:'confirm-call'") || src.includes("consent: 'confirm-call'"),true,`${name} must emit confirm-call`);
  }
  assert.equal(mcpSrc.includes('software/_connector/versions/'),false,'mcp-body must not overwrite runner-config with versions/ connector path');
});
