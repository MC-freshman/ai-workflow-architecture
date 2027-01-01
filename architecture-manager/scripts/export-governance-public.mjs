// Export a private maintenance source as public files, without private Git ancestry.
import {execFileSync} from 'node:child_process';
import {createHash,randomUUID} from 'node:crypto';
import {copyFileSync,existsSync,mkdirSync,readdirSync,readFileSync,unlinkSync,writeFileSync} from 'node:fs';
import {dirname,join,resolve} from 'node:path';

const cliArgs=process.argv.slice(2);
const strictSeals=cliArgs.includes('--strict-seals');
const positionals=cliArgs.filter(arg=>!arg.startsWith('--'));
const source=resolve(positionals[0] || process.cwd());
if(!positionals[1]) throw new Error('A fresh export destination is required');
const staging=resolve(positionals[1]);
const previous=positionals[2] ? resolve(positionals[2]) : null;
if(staging===source || source.startsWith(staging+'/') || staging.startsWith(source+'/.git')) throw new Error('UNSAFE_EXPORT_DESTINATION');
if(existsSync(staging) && readdirSync(staging).length) throw new Error('Export destination must be empty; existing content is never deleted');
mkdirSync(staging,{recursive:true});
const head=execFileSync('git',['-C',source,'rev-parse','HEAD'],{encoding:'utf8'}).trim();
const previousHead=previous ? execFileSync('git',['-C',previous,'rev-parse','HEAD'],{encoding:'utf8'}).trim() : null;
const list=root=>execFileSync('git',['-C',root,'ls-tree','-r','--name-only','-z','HEAD'],{encoding:'utf8',maxBuffer:64*1024*1024}).split('\0').filter(Boolean);
const frozen=rel=>rel.match(/^((?:tool|agent|software)\/.+?\/versions\/[^/]+)\//)?.[1];
const priorPaths=previous ? list(previous) : [];
const paths=list(source),removed=[];
const hasSourceVersions=paths.some(rel=>Boolean(frozen(rel)));
const priorReleases=hasSourceVersions ? new Set(priorPaths.map(frozen).filter(Boolean)) : new Set();
const legacyVersionDirs=new Set(priorPaths.map(frozen).filter(Boolean));
const temporary=join(dirname(staging),'private-export-'+randomUUID());
mkdirSync(temporary);
const tar=join(dirname(staging),'private-export-'+randomUUID()+'.tar');
execFileSync('git',['-C',source,'archive','--format=tar',head,'-o',tar]);
const extraction=`import sys,tarfile,re
from pathlib import Path
root=Path(sys.argv[2]).resolve()
with tarfile.open(sys.argv[1]) as archive:
    members=[]
    for member in archive.getmembers():
        if re.match(r'^(inbox|(?:codex|qoder|zcode|dsh|doubao|workbuddy)/runtime)(?:/|$)',member.name): continue
        if not (root/member.name).resolve().is_relative_to(root) or member.issym() or member.islnk(): raise RuntimeError('Unsafe archive member')
        members.append(member)
    archive.extractall(root,members=members)
`;
execFileSync(process.env.PUBLIC_EXPORT_PYTHON || 'python',['-B','-c',extraction,tar,temporary],{maxBuffer:64*1024*1024});
unlinkSync(tar);
const banned=rel=>/^(?:inbox|(?:codex|qoder|zcode|dsh|doubao|workbuddy)\/runtime)(?:\/|$)/.test(rel) || /(?:^|\/)(?:node_modules|\.git|release|dist|__pycache__)(?:\/|$)/.test(rel) || /\.(?:exe|dll|msi|pyd|so|zip|7z|rar|bundle|pyc)$/i.test(rel) || /(?:^|\/)\.env(?:\.|$)/.test(rel) && !/\.env\.(?:example|sample|template)$/.test(rel);
const copy=(root,rel)=>{const target=join(staging,rel);mkdirSync(dirname(target),{recursive:true});copyFileSync(join(root,rel),target);};
for(const rel of paths) {
  if(banned(rel)) {removed.push(rel);continue;}
  if(priorReleases.has(frozen(rel))) continue;
  copy(temporary,rel);
}
if(hasSourceVersions) {
  for(const rel of priorPaths) if(priorReleases.has(frozen(rel)) && !banned(rel)) copy(previous,rel);
}
if(previous && existsSync(join(previous,'LICENSE'))) copy(previous,'LICENSE');
const walk=(dir,prefix='')=>readdirSync(dir,{withFileTypes:true}).flatMap(entry=>{const rel=prefix ? prefix+'/'+entry.name : entry.name;return entry.isDirectory() ? walk(join(dir,entry.name),rel) : [rel];}).sort();
const digest=path=>createHash('sha256').update(readFileSync(path)).digest('hex');
const redactionPatterns=[
  {label:'ctf-competition',pattern:/D:[\\/]+ctf-competition[^\s"']*/gi,replacement:'<local-tool-body-path>'},
  {label:'various-programming-languages',pattern:/D:[\\/]+Various_programming_languages[^\s"']*/gi,replacement:'<local-tool-body-path>'},
  {label:'users-wk',pattern:/C:[\\/]+Users[\\/]+wk[^\s"']*/gi,replacement:'<local-user-path>'}
];
const workspacePatterns=[{label:'workspace-root',pattern:/E:[\\/]+ai(?![A-Za-z0-9_-])/gi,replacement:'<workspace-root>'}];
const matchPattern=(text,item)=>{item.pattern.lastIndex=0;const hit=item.pattern.test(text);item.pattern.lastIndex=0;return hit;};
const applyPatterns=(text,list)=>{let out=text;for(const item of list){item.pattern.lastIndex=0;out=out.replace(item.pattern,item.replacement);item.pattern.lastIndex=0;}return out;};
const hitLabels=(text,list)=>[...new Set(list.filter(item=>matchPattern(text,item)).map(item=>item.label))];
const isVersionsRel=rel=>rel.split('/').includes('versions');
const sealedPaths=new Map();
for(const rel of walk(staging)) {
  if(rel.split('/').pop()!=='SHA256SUMS' || isVersionsRel(rel)) continue;
  const dirRel=rel.includes('/') ? rel.slice(0,rel.lastIndexOf('/')) : '';
  for(const line of readFileSync(join(staging,rel),'utf8').split(/\r?\n/)) {
    if(!line.trim()) continue;
    const index=line.indexOf('  ');
    if(index<0) continue;
    const target=line.slice(index+2).replaceAll('\\','/');
    const targetRel=dirRel ? `${dirRel}/${target}` : target;
    if(!sealedPaths.has(targetRel)) sealedPaths.set(targetRel,rel);
  }
}
const redacted=[],retainedFrozenPathReferences=[],frozenRedacted=[],sealedPathCollisions=[];
const allRedactionPatterns=[...redactionPatterns,...workspacePatterns];
const TEXT_RE=/\.(json|md|mjs|js|ts|tsx|jsx|cjs|txt|yaml|yml|py|html|css|cmd|sh|ps1|bat|toml|xml|svg|example)$/i;
for(const rel of walk(staging)) {
  if(rel==='architecture-manager/scripts/export-governance-public.mjs') continue;
  const sealedBy=sealedPaths.get(rel);
  if(!TEXT_RE.test(rel)) continue;
  const original=readFileSync(join(staging,rel),'utf8');
  const frozenRelease=frozen(rel);
  if(frozenRelease) {
    const next=applyPatterns(original,redactionPatterns);
    if(next===original) continue;
    // Already-public immutable bytes are retained. New releases must be publishable intact.
    if(priorReleases.has(frozenRelease)) continue;
    if(redactionPatterns.slice(2).some(item=>matchPattern(original,item))) {
      // 2026-12-02 policy: personal-home paths in new frozen releases are redacted at
      // export time (same placeholders as non-frozen files) and recorded, instead of
      // aborting the whole export. Private canonical bytes stay untouched.
      writeFileSync(join(staging,rel),next);redacted.push(rel);frozenRedacted.push(rel);continue;
    }
    // Historical software installation references are provenance text, not live bindings.
    retainedFrozenPathReferences.push(rel);continue;
  }
  if(sealedBy) {
    // Never silently corrupt an active flat SHA256SUMS-sealed package. Keep its
    // canonical bytes intact and record any remaining personal/local paths for review.
    const labels=hitLabels(original,allRedactionPatterns);
    if(labels.length) sealedPathCollisions.push({path:rel,sealedBy,patterns:labels});
    continue;
  }
  const next=applyPatterns(original,allRedactionPatterns);
  if(next===original) continue;
  writeFileSync(join(staging,rel),next);redacted.push(rel);
}
const brokenActiveSeals=[];
for(const rel of walk(staging)) {
  if(rel.split('/').pop()!=='SHA256SUMS' || isVersionsRel(rel)) continue;
  const dirRel=rel.includes('/') ? rel.slice(0,rel.lastIndexOf('/')) : '';
  const dirAbs=dirRel ? join(staging,...dirRel.split('/')) : staging;
  for(const line of readFileSync(join(staging,...rel.split('/')),'utf8').split(/\r?\n/)) {
    if(!line.trim()) continue;
    const index=line.indexOf('  ');
    if(index<0) {brokenActiveSeals.push({sums:rel,file:null,reason:'malformed',line:line.slice(0,160)});continue;}
    const expected=line.slice(0,index).toLowerCase();
    const target=line.slice(index+2).replaceAll('\\','/');
    const abs=join(dirAbs,...target.split('/'));
    if(!existsSync(abs)) {brokenActiveSeals.push({sums:rel,file:target,reason:'missing',expected});continue;}
    const actual=digest(abs);
    if(actual!==expected) brokenActiveSeals.push({sums:rel,file:target,reason:'mismatch',expected,actual});
  }
}
const provenance=[];
for(const release of [...priorReleases].sort()) {
  const members=priorPaths.filter(rel=>frozen(rel)===release);
  const changed=members.filter(rel=>existsSync(join(temporary,rel)) && digest(join(temporary,rel))!==digest(join(staging,rel)));
  if(changed.length) provenance.push({release,source:'previous-public-export',sourceHead:previousHead,filesDifferentFromPrivate:changed,immutablePublicBytesRetained:true});
}
writeFileSync(join(staging,'PUBLIC-RELEASE-PROVENANCE.json'),JSON.stringify({schema:'public-release-provenance/v1',frozenRedactedNote:'New frozen releases that contained personal-home paths were redacted at export time; private canonical bytes differ from public export for these files.',note:'Earlier public exports redacted some frozen software recipes. This consolidation preserves their existing public bytes and records that they differ from canonical private releases; it does not silently rewrite their seals.',releases:provenance},null,2)+'\n');
writeFileSync(join(staging,'README.md'),readFileSync(new URL('./export-readme.md',import.meta.url)));
const ossTemplates=['CONTRIBUTING.md','SECURITY.md','CODE_OF_CONDUCT.md','CHANGELOG.md'];
for(const name of ossTemplates) writeFileSync(join(staging,name),readFileSync(new URL(`./public-templates/${name}`,import.meta.url)));
writeFileSync(join(staging,'PUBLICATION-BOUNDARY.md'),`# Publication boundary\n\nThis is a file export from private governance HEAD \`${head}\`. Private Git ancestors are not imported.\n\nIncluded: governance text, tool/agent/software registries and immutable resources, reviewed platform bridge text, docs-site sources, architecture-manager source and the historical Apache-2.0 reference snapshot.\n\nExcluded: inbox contents, all platform runtime directories, credentials, installed software directories and bytes, environments, caches and generated build output. Since the 2026-12-13/14 flattening, \`tool/\`, \`agent/\`, and \`software/\` use flat resource roots without nested \`versions/\` subdirectories; legacy pre-flatten public \`versions/\` subtrees remain preserved in earlier public Git history (\`293b9e20\` and earlier) rather than copied inside flat sealed roots (which would fail \`runtime_core.py\` \`SHA256SUMS\` checks). Installers are separate GitHub Release assets. Non-frozen governance text uses local-path placeholders.\n\nOriginal third-party LICENSE/NOTICE files and source licenses retain precedence. The reference snapshot keeps Apache-2.0. The former standalone architecture-manager repository carried no separate license; consolidation does not add a new grant for that subtree.\n\nRegenerate from the private source using \`architecture-manager/scripts/export-governance-public.mjs --strict-seals <private-root> <empty-staging> <previous-public-checkout>\`. Review and make an ordinary public commit; never push private history or force-push.\n`);
writeFileSync(join(staging,'GITHUB-REPOSITORIES.md'),readFileSync(join(temporary,'versions/GitHub仓库收敛说明-20261009.md')));
const gitignore=join(staging,'.gitignore');
writeFileSync(gitignore,readFileSync(gitignore,'utf8')+'\n# Public export metadata\n'+['LICENSE','README.md','CONTRIBUTING.md','SECURITY.md','CODE_OF_CONDUCT.md','CHANGELOG.md','PUBLICATION-BOUNDARY.md','REPOSITORY-SHA256SUMS','EXPORT-MANIFEST.json','PUBLIC-RELEASE-PROVENANCE.json','GITHUB-REPOSITORIES.md'].map(p=>'!/'+p).join('\n')+'\n');
const droppedLegacyVersionDirectories=hasSourceVersions ? 0 : legacyVersionDirs.size;
const manifest={schema:'ai-public-export-manifest/v2',generatedAt:new Date().toISOString(),sourceHead:head,previousPublicHead:previousHead,privateHistoryImported:false,removedPrefixes:['inbox/**','*/runtime/**',...(hasSourceVersions ? [] : ['tool/*/versions/**','agent/*/versions/**','software/*/versions/**'])],removedFiles:removed,redactedFiles:redacted,frozenRedactedFiles:frozenRedacted,retainedFrozenPathReferences,sealedPathCollisions,brokenActiveSeals,preservedPublicReleaseDirectories:priorReleases.size,droppedLegacyVersionDirectories,nonCanonicalHistoricalPublicReleases:provenance.length};
writeFileSync(join(staging,'EXPORT-MANIFEST.json'),JSON.stringify(manifest,null,2)+'\n');
const all=walk(staging).filter(rel=>rel!=='REPOSITORY-SHA256SUMS');
writeFileSync(join(staging,'REPOSITORY-SHA256SUMS'),all.map(rel=>digest(join(staging,rel))+'  '+rel).join('\n')+'\n');
const summary={staging,sourceHead:head,fileCount:all.length+1,preservedPublicReleaseDirectories:priorReleases.size,droppedLegacyVersionDirectories,historicalDerivatives:provenance.length,redacted:redacted.length,sealedPathCollisions:sealedPathCollisions.length,brokenActiveSeals:brokenActiveSeals.length};
if(strictSeals && brokenActiveSeals.length) {
  console.error(JSON.stringify({...summary,error:'BROKEN_ACTIVE_SEALS'}));
  process.exitCode=1;
} else {
  console.log(JSON.stringify(summary));
}
