import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtempSync,mkdirSync,writeFileSync,readFileSync,existsSync,symlinkSync,readdirSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {inspectFileGovernance,buildRetentionDryRun,createContentAddressedSnapshot,restoreContentAddressedSnapshot} from '../src/domains/certification/file-governance.mjs';

const temp=()=>mkdtempSync(join(tmpdir(),'manager-file-governance-'));
const write=(root,name,value)=>{const path=join(root,name);mkdirSync(join(path,'..'),{recursive:true});writeFileSync(path,value);return path;};

test('inventory is read-only, deduplicates by content and never follows a link outside the workspace',()=>{
  const root=temp(),outside=temp();
  write(root,'inbox/backup/demo/a.bin','same');write(root,'inbox/backup/demo/b.bin','same');write(root,'inbox/backup/demo/cache/c.pyc','bytecode');
  write(outside,'must-not-be-read.txt','outside');symlinkSync(outside,join(root,'inbox/backup/demo/lx-python'),'junction');
  const report=inspectFileGovernance({workspaceRoot:root,scanRoots:['inbox/backup']});
  assert.equal(report.summary.regularFiles,3);assert.equal(report.summary.links,1);assert.equal(report.summary.boundaryViolations,1);assert.equal(report.summary.duplicateGroups,1);assert.equal(report.summary.pycFiles,1);
  assert.equal(report.entries.some(row=>row.path.endsWith('must-not-be-read.txt')),false);
  assert.equal(readFileSync(join(outside,'must-not-be-read.txt'),'utf8'),'outside');
  const dry=buildRetentionDryRun(report,{keepDuplicateCopies:1});
  assert.equal(dry.dryRun,true);assert.equal(dry.deletePerformed,false);assert.equal(dry.duplicateCandidates.length,1);assert.ok(dry.reviewCandidates.some(row=>row.reason==='rebuildable-bytecode'));assert.equal(dry.reviewCandidates.some(row=>row.path.endsWith('/a.bin')),false);
});

test('content-addressed snapshot is atomic, deduplicated and restores every source hash in isolation',()=>{
  const root=temp(),source=join(root,'source'),snapshot=join(root,'snapshot'),restored=join(root,'restored');
  write(source,'a.txt','duplicate');write(source,'b.txt','duplicate');write(source,'sub/c.txt','unique');
  const result=createContentAddressedSnapshot({sourceRoot:source,destinationRoot:snapshot});
  assert.equal(result.fileCount,3);assert.equal(result.objectCount,2);assert.equal(result.atomic,true);assert.equal(readdirSync(snapshot).includes('MANIFEST.json'),true);
  const recovered=restoreContentAddressedSnapshot({snapshotRoot:snapshot,destinationRoot:restored});
  assert.equal(recovered.fileCount,3);assert.equal(recovered.mismatches,0);
  for(const name of ['a.txt','b.txt','sub/c.txt'])assert.equal(readFileSync(join(restored,name),'utf8'),readFileSync(join(source,name),'utf8'));
});

test('snapshot records links as excluded metadata and never reads their targets',()=>{
  const root=temp(),outside=temp(),source=join(root,'source'),snapshot=join(root,'snapshot'),restored=join(root,'restored');
  write(source,'regular.txt','regular');
  write(outside,'outside.txt','must-not-be-read');
  symlinkSync(outside,join(source,'lx-outside'),'junction');
  symlinkSync(join(root,'missing-target'),join(source,'lx-broken'),'junction');
  const result=createContentAddressedSnapshot({sourceRoot:source,destinationRoot:snapshot});
  assert.equal(result.fileCount,1);
  assert.equal(result.excludedLinks.length,2);
  assert.ok(result.excludedLinks.some((row)=>row.path==='lx-outside' && row.boundaryViolation===true));
  assert.ok(result.excludedLinks.some((row)=>row.path==='lx-broken' && row.broken===true));
  const manifest=JSON.parse(readFileSync(join(snapshot,'MANIFEST.json'),'utf8'));
  assert.deepEqual(manifest.files.map((row)=>row.path),['regular.txt']);
  assert.equal(manifest.excludedLinks.length,2);
  const recovered=restoreContentAddressedSnapshot({snapshotRoot:snapshot,destinationRoot:restored});
  assert.equal(recovered.fileCount,1);
  assert.equal(readFileSync(join(restored,'regular.txt'),'utf8'),'regular');
  assert.equal(existsSync(join(restored,'lx-outside')),false);
  assert.equal(readFileSync(join(outside,'outside.txt'),'utf8'),'must-not-be-read');
});

test('snapshot refuses sensitive content and existing destinations without partial output',()=>{
  const root=temp(),source=join(root,'source');write(source,'.env','TOKEN="secret"');
  assert.throws(()=>createContentAddressedSnapshot({sourceRoot:source,destinationRoot:join(root,'snapshot')}),/FILE_GOVERNANCE_SENSITIVE_CONTENT/);assert.equal(existsSync(join(root,'snapshot')),false);
  const existing=join(root,'existing');mkdirSync(existing);writeFileSync(join(existing,'keep.txt'),'keep');
  assert.throws(()=>createContentAddressedSnapshot({sourceRoot:source,destinationRoot:existing}),/FILE_GOVERNANCE_DESTINATION_EXISTS/);assert.equal(readFileSync(join(existing,'keep.txt'),'utf8'),'keep');
});

test('snapshot can explicitly exclude possible-secret files while preserving ordinary files',()=>{
  const root=temp(),source=join(root,'source'),snapshot=join(root,'snapshot'),restored=join(root,'restored');
  write(source,'regular.txt','regular');write(source,'.env','TOKEN="secret"');
  const result=createContentAddressedSnapshot({sourceRoot:source,destinationRoot:snapshot,sensitivePolicy:'exclude'});
  assert.equal(result.fileCount,1);assert.equal(result.excludedSensitive.length,1);
  assert.equal(result.excludedSensitive[0].path,'.env');assert.equal(result.excludedSensitive[0].kind,'possible-secret');
  const manifest=JSON.parse(readFileSync(join(snapshot,'MANIFEST.json'),'utf8'));
  assert.deepEqual(manifest.files.map((row)=>row.path),['regular.txt']);
  assert.deepEqual(manifest.excludedSensitive.map((row)=>row.path),['.env']);
  const recovered=restoreContentAddressedSnapshot({snapshotRoot:snapshot,destinationRoot:restored});
  assert.equal(recovered.fileCount,1);assert.equal(readFileSync(join(restored,'regular.txt'),'utf8'),'regular');assert.equal(existsSync(join(restored,'.env')),false);
  assert.equal(readFileSync(join(source,'.env'),'utf8'),'TOKEN="secret"');
});

test('restore fails closed on object tampering and never creates a partial destination',()=>{
  const root=temp(),source=join(root,'source'),snapshot=join(root,'snapshot');write(source,'a.txt','original');
  const result=createContentAddressedSnapshot({sourceRoot:source,destinationRoot:snapshot});
  writeFileSync(join(snapshot,'objects',result.files[0].sha256),'tampered');
  assert.throws(()=>restoreContentAddressedSnapshot({snapshotRoot:snapshot,destinationRoot:join(root,'restored')}),/FILE_GOVERNANCE_HASH_MISMATCH/);assert.equal(existsSync(join(root,'restored')),false);
});
