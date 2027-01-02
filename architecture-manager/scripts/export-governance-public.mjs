// Export a private maintenance source as public files, without private Git ancestry.
//
// Profiles (choose with --profile <starter|full>; default is starter):
//   starter (default) — clean open-source starter export for 榫卯（Sunmao）:
//     product core (architecture-manager), only the minimal demo triad
//     (/wf game-scope-check, /wfa data-analyst, /wfat team-research), the
//     supporting engine packages, filtered registries, a local-only shell
//     (config/client-map.json + local/bridge/* + local/skills/*), and clean
//     starter docs. Author platform directories, versions/, 测试集/, docs-site/,
//     the market skill dump, personal software recipes and process docs are
//     excluded. Author host descriptors are moved to tool/harness-adapters/presets/
//     and tool/harness-adapters/SHA256SUMS is resealed over the final tree.
//   full — legacy full-workspace export (retains frozen public release dirs and
//     prior-public-checkout consolidation behavior). Requires a previous public
//     checkout positional argument for LICENSE/frozen history preservation.
//
// Flags: --profile <starter|full>, --strict-seals, --allow-working-tree-overlay
// Usage: node export-governance-public.mjs [--profile starter|full] [--strict-seals] [--allow-working-tree-overlay] <private-root> <empty-staging> [previous-public-checkout]
import {execFileSync,spawnSync} from 'node:child_process';
import {createHash,randomUUID} from 'node:crypto';
import {chmodSync,copyFileSync,existsSync,mkdirSync,readdirSync,readFileSync,renameSync,rmSync,unlinkSync,writeFileSync} from 'node:fs';
import {dirname,join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {detectSecretLabels,SECRET_SCAN_ALLOWLIST} from './check-public-tree.mjs';

export const STARTER_TEMPLATE_FILES={
  'README.md':'README.starter.md',
  'AGENTS.md':'AGENTS.starter.md',
  'LICENSE':'LICENSE',
  'LICENSE-DOCS':'LICENSE-DOCS',
  'CONTRIBUTING.md':'CONTRIBUTING.md',
  'SECURITY.md':'SECURITY.md',
  'CODE_OF_CONDUCT.md':'CODE_OF_CONDUCT.md',
  'CHANGELOG.md':'CHANGELOG.md',
  '.gitignore':'.gitignore'
};
export const STARTER_TEMPLATE_DIRS=['.github','.githooks'];
export const STARTER_DOCS=['docs/环境环-使用与更新手册.md','docs/接入工具更新规范.md','docs/专家团质量门与接力规范.md','docs/architecture-call-path.svg','docs/最高原则.md'];
export const STARTER_DOC_METADATA={
  'AGENTS.md':{id:'agents-launch-pack',title:'AGENTS.md 启动包',oneLine:'唯一启动入口：starter 工作区规则与汇报要求。',status:'current',role:'startup'},
  'README.md':{id:'readme-human-manual',title:'README 人读说明书',oneLine:'榫卯（Sunmao）1.0.6 精简 starter 导出的介绍与三步快速开始。',status:'current',role:'manual'},
  'CONTRIBUTING.md':{id:'contributing-guide',title:'贡献指南',oneLine:'本地环境、可移植性与提交要求。',status:'current',role:'manual'},
  'SECURITY.md':{id:'security-policy',title:'安全策略',oneLine:'漏洞报告渠道与关键安全边界。',status:'current',role:'manual'},
  'CODE_OF_CONDUCT.md':{id:'code-of-conduct',title:'行为准则',oneLine:'社区协作的期望行为与执行方式。',status:'current',role:'manual'},
  'CHANGELOG.md':{id:'changelog',title:'变更日志',oneLine:'公开快照与 starter 布局的变更记录。',status:'current',role:'history'},
  'docs/环境环-使用与更新手册.md':{id:'environment-loop-guide',title:'环境环使用与更新手册',oneLine:'入口、接续、同步、回滚与故障恢复。',status:'current',role:'manual'},
  'docs/接入工具更新规范.md':{id:'attached-item-update-spec',title:'接入工具更新规范（自包含与第三方零改动）',oneLine:'四表边界、自包含更新命令与第三方零改动规范。',status:'current',role:'spec'},
  'docs/专家团质量门与接力规范.md':{id:'team-quality-gates-handoff-spec',title:'专家团质量门与接力规范',oneLine:'硬门审计术语、G1-G10 门库与接力/升级卡规范。',status:'current',role:'spec'},
  'docs/最高原则.md':{id:'principles-sunmao',title:'最高原则：好架构七准则与开源项目六准则',oneLine:'好架构七准则与开源项目六准则正文。',status:'current',role:'spec'}
};

// OSS-11: keep EXPORT-MANIFEST.json free of private internal filenames; emit only
// a count plus per-top-level-directory totals (root-level entries collapse to "(root)").
export function summarizeFiles(files=[]) {
  const list=Array.isArray(files) ? files : [];
  const counts={};
  for(const raw of list) {
    const rel=String(raw).replaceAll('\\','/').replace(/^\.\//,'');
    const slash=rel.indexOf('/');
    const top=slash<0 ? '(root)' : rel.slice(0,slash);
    counts[top]=(counts[top]||0)+1;
  }
  const byTopLevelDir=Object.fromEntries(Object.keys(counts).sort().map(key=>[key,counts[key]]));
  return {count:list.length,byTopLevelDir};
}
export const summarizeRemovedFiles=summarizeFiles;

export const STARTER_TOOL_PACKAGES=['wf-kernel','wf-runner','runtime-contracts','repo-lint','harness-adapters','environment-bridge','environment-renderer','environment-probe','item-update-common','architecture-ops','platform-conformance','team-group','wf-hub-mcp','game-scope-check','team-research'];
export const STARTER_AGENT_PACKAGES=['data-analyst'];
export const STARTER_SOFTWARE_PACKAGES=['_connector','_gateway','architecture-manager-mcp'];
export function isStarterAllowedPath(rel) {
  const norm=String(rel).replaceAll('\\','/');
  if(norm==='.gitattributes') return true;
  if(norm==='pyproject.toml') return true;
  if(norm==='sunmao.engine.json' || norm==='sunmao.workspace.json') return true;
  if(norm.startsWith('architecture-manager/')) return true;
  if(norm==='tool/registry.json') return true;
  const tool=norm.match(/^tool\/([^/]+)\//); if(tool) return STARTER_TOOL_PACKAGES.includes(tool[1]);
  if(norm==='agent/registry.json') return true;
  const agent=norm.match(/^agent\/([^/]+)\//); if(agent) return STARTER_AGENT_PACKAGES.includes(agent[1]);
  if(norm==='software/registry.json') return true;
  const software=norm.match(/^software\/([^/]+)\//); if(software) return STARTER_SOFTWARE_PACKAGES.includes(software[1]);
  if(STARTER_DOCS.includes(norm)) return true;
  return false;
}

const INSTANCE_DOT_DIR_RE=/(?:^|\/)\.(?:codebuddy|sunmao|agents|trae|trae-html-share-packages|workbuddy|zcode)(?:\/|$)/;
const BANNED_NAME_RE=/(?:^|\/)(?:[^/]*\.(?:log|pyc|exe|dll|msi|pyd|so|zip|7z|rar|bundle)|[^/]*\.bak-[^/]*|[^/]*\.private\.[^/]*|login-[^/]*\.json|auth\.json|[^/]*\.state-authority\.json)$/i;
export function isBannedExportPath(rel) {
  const norm=String(rel).replaceAll('\\','/');
  if(/^(?:inbox|(?:codex|qoder|qoder-cn|zcode|dsh|doubao|workbuddy|trae|codebuddy)\/runtime)(?:\/|$)/.test(norm)) return true;
  if(INSTANCE_DOT_DIR_RE.test(norm)) return true;
  if(/(?:^|\/)(?:node_modules|\.git|release|dist|__pycache__|\.pytest_cache)(?:\/|$)/.test(norm)) return true;
  if(BANNED_NAME_RE.test(norm)) return true;
  if(/\.(?:exe|dll|msi|pyd|so|zip|7z|rar|bundle|pyc)$/i.test(norm)) return true;
  if(/(?:^|\/)\.env(?:\.|$)/.test(norm) && !/\.env\.(?:example|sample|template)$/.test(norm)) return true;
  return false;
}

export function listStarterWorkingTreeChanges(source) {
  const status=execFileSync('git',['-C',source,'status','--porcelain=v1','-z','--untracked-files=all'],{encoding:'utf8',maxBuffer:64*1024*1024});
  const records=status.split('\0').filter(Boolean);
  const changed=new Set();
  for(let i=0;i<records.length;i+=1) {
    const record=records[i];
    if(record.length<4) continue;
    const code=record.slice(0,2);
    const paths=[record.slice(3)];
    if(/[RC]/.test(code) && i+1<records.length) {
      paths.push(records[i+1]);
      i+=1;
    }
    for(const raw of paths) {
      const rel=String(raw).replaceAll('\\','/');
      if(isStarterAllowedPath(rel)) changed.add(rel);
    }
  }
  return [...changed].sort();
}

export function buildStarterExportManifest({
  sourceHead,
  generatedAt=new Date().toISOString(),
  removed=[],
  redacted=[],
  sealedRedacted=[],
  resealedPackages=[],
  presetsMoved=[],
  workingTreeOverlay=[],
  sealedPathCollisions=[],
  brokenActiveSeals=[],
  fileCount=0
}={}) {
  return {
    schema:'ai-public-export-manifest/v2',
    profile:'starter',
    generatedAt,
    sourceHead,
    privateHistoryImported:false,
    removedPrefixes:['codex/**','doubao/**','dsh/**','qoder/**','qoder-cn/**','workbuddy/**','zcode/**','trae/**','codebuddy/**','versions/**','测试集/**','docs-site/**','inbox/**','share/**','*/runtime/**'],
    removedFiles:summarizeFiles(removed),
    redactedFiles:summarizeFiles(redacted),
    sealedRedactedFiles:sealedRedacted,
    resealedPackages,
    presetsMoved,
    workingTreeOverlayFiles:summarizeFiles(workingTreeOverlay),
    sealedPathCollisions,
    brokenActiveSeals,
    fileCount
  };
}

export function assertNoSecretContent(root) {
  const findings=[];
  const walkDir=(dir,prefix)=>{
    for(const entry of readdirSync(dir,{withFileTypes:true})) {
      const rel=prefix ? `${prefix}/${entry.name}` : entry.name;
      const abs=join(dir,entry.name);
      if(entry.isDirectory()) { walkDir(abs,rel); continue; }
      if(!entry.isFile()) continue;
      if(SECRET_SCAN_ALLOWLIST.has(rel)) continue;
      const bytes=readFileSync(abs);
      if(bytes.subarray(0,2048).includes(0)) continue;
      const labels=detectSecretLabels(bytes.toString('utf8'));
      if(labels.length) findings.push(`${rel} (${labels.join(',')})`);
    }
  };
  walkDir(root,'');
  if(findings.length) throw new Error('SECRET_CONTENT_DETECTED: '+findings.slice(0,20).join('; ')+(findings.length>20 ? `; ... ${findings.length-20} more` : ''));
  return {ok:true};
}

export function assertStarterShellInSync(stagingRoot) {
  const script=join(stagingRoot,'architecture-manager','scripts','generate-starter-shell.mjs');
  const out=join(stagingRoot,'architecture-manager','src','runtime','starter-shell');
  const result=spawnSync(process.execPath,[script,'--root',stagingRoot,'--out',out,'--check'],{
    cwd:stagingRoot,
    encoding:'utf8',
    maxBuffer:16*1024*1024,
    windowsHide:true,
    shell:false,
    env:{...process.env,AI_ROOT:stagingRoot}
  });
  let doc=null;
  try { doc=JSON.parse(String(result.stdout||'').trim()); } catch { doc=null; }
  const problems=doc && Array.isArray(doc.problems) ? doc.problems : [];
  if(result.error || result.status!==0 || !doc || doc.ok!==true || problems.length) {
    const detail=problems.length
      ? problems.map(item=>`${item.file}:${item.problem}`).join(',')
      : String(result.stderr || result.stdout || result.error || 'check-failed').slice(0,300).trim();
    throw new Error('STARTER_SHELL_DRIFT: '+detail);
  }
  return doc;
}

function isMainModule() {
  if(!process.argv[1]) return false;
  try {
    const self=fileURLToPath(import.meta.url);
    const entry=resolve(process.argv[1]);
    return process.platform==='win32' ? self.toLowerCase()===entry.toLowerCase() : self===entry;
  } catch {
    return false;
  }
}

function runCli() {
const cliArgs=process.argv.slice(2);
let profile='starter';
let strictSeals=false;
let allowWorkingTreeOverlay=false;
const positionals=[];
for(let i=0;i<cliArgs.length;i+=1){
  const arg=cliArgs[i];
  if(arg==='--profile'){
    profile=cliArgs[i+1]||'';
    i+=1;
    if(!profile) throw new Error('MISSING_INPUT: --profile 需要 starter 或 full');
    continue;
  }
  if(arg==='--strict-seals'){strictSeals=true;continue;}
  if(arg==='--allow-working-tree-overlay'){allowWorkingTreeOverlay=true;continue;}
  if(arg.startsWith('--')) throw new Error('UNKNOWN_ARGUMENT: '+arg);
  positionals.push(arg);
}
if(!['starter','full'].includes(profile)) throw new Error('UNKNOWN_PROFILE: '+profile+' (expected starter or full)');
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
if(profile==='starter' && !allowWorkingTreeOverlay) {
  const dirty=listStarterWorkingTreeChanges(source);
  if(dirty.length) throw new Error('WORKING_TREE_OVERLAY_REQUIRES_FLAG: '+dirty.length+' uncommitted starter file(s) in source; commit them or pass --allow-working-tree-overlay');
}
const hasSourceVersions=paths.some(rel=>Boolean(frozen(rel)));
const priorReleases=hasSourceVersions ? new Set(priorPaths.map(frozen).filter(Boolean)) : new Set();
const legacyVersionDirs=new Set(priorPaths.map(frozen).filter(Boolean));
const temporary=join(dirname(staging),'private-export-'+randomUUID());
const tar=join(dirname(staging),'private-export-'+randomUUID()+'.tar');
mkdirSync(temporary);
try {
execFileSync('git',['-C',source,'archive','--format=tar',head,'-o',tar]);
const extraction=`import sys,tarfile,re
from pathlib import Path
root=Path(sys.argv[2]).resolve()
with tarfile.open(sys.argv[1]) as archive:
    members=[]
    for member in archive.getmembers():
        if re.match(r'^(inbox|(?:codex|qoder|qoder-cn|zcode|dsh|doubao|workbuddy|trae|codebuddy)/runtime)(?:/|$)',member.name): continue
        if not (root/member.name).resolve().is_relative_to(root) or member.issym() or member.islnk(): raise RuntimeError('Unsafe archive member')
        members.append(member)
    archive.extractall(root,members=members)
`;
execFileSync(process.env.PUBLIC_EXPORT_PYTHON || 'python',['-B','-c',extraction,tar,temporary],{maxBuffer:64*1024*1024});
unlinkSync(tar);
const banned=isBannedExportPath;
const copy=(root,rel)=>{const target=join(staging,rel);mkdirSync(dirname(target),{recursive:true});copyFileSync(join(root,rel),target);};
const walk=(dir,prefix='')=>readdirSync(dir,{withFileTypes:true}).flatMap(entry=>{const rel=prefix ? prefix+'/'+entry.name : entry.name;return entry.isDirectory() ? walk(join(dir,entry.name),rel) : [rel];}).sort();
const digest=path=>createHash('sha256').update(readFileSync(path)).digest('hex');
const digestBytes=data=>createHash('sha256').update(data).digest('hex');
const pathAbs=rel=>join(staging,...rel.split('/'));
const dirRelOf=rel=>{const i=rel.lastIndexOf('/');return i<0 ? '' : rel.slice(0,i);};
const joinRel=(a,b)=>a ? `${a}/${b}` : b;
const textAbs=rel=>readFileSync(pathAbs(rel),'utf8');
const writeRel=(rel,data)=>{const abs=pathAbs(rel);mkdirSync(dirname(abs),{recursive:true});writeFileSync(abs,data,typeof data==='string'?'utf8':undefined);};
const templateText=name=>readFileSync(new URL(`./public-templates/${name}`,import.meta.url),'utf8').replace(/\r\n/g,'\n');
const copyTemplateTree=(templateDir,targetRel)=>{
  const baseDir=fileURLToPath(new URL(`./public-templates/${templateDir}/`,import.meta.url));
  const walkTemplate=(dirAbs,prefix)=>{
    for(const entry of readdirSync(dirAbs,{withFileTypes:true}).sort((a,b)=>(a.name<b.name?-1:a.name>b.name?1:0))){
      const abs=join(dirAbs,entry.name);
      const rel=prefix ? `${prefix}/${entry.name}` : entry.name;
      if(entry.isDirectory()) walkTemplate(abs,rel);
      else if(entry.isFile()) writeRel(`${targetRel}/${rel}`,readFileSync(abs,'utf8').replace(/\r\n/g,'\n'));
    }
  };
  walkTemplate(baseDir,'');
};

const starterAllowed=isStarterAllowedPath;
const workingTreeOverlay=[];
const copiedStarterPaths=new Set();
for(const rel of paths) {
  if(banned(rel)) {removed.push(rel);continue;}
  if(profile==='starter' && !starterAllowed(rel)) continue;
  if(profile==='full') {
    if(priorReleases.has(frozen(rel))) continue;
    copy(temporary,rel);
    continue;
  }
  // starter: overlay the current working-tree bytes of tracked files so an
  // uncommitted local fix is exported deterministically; skip deleted tracked
  // files instead of resurrecting stale HEAD blobs.
  const live=join(source,...rel.split('/'));
  const archived=join(temporary,...rel.split('/'));
  if(existsSync(live)) {
    if(!existsSync(archived) || digest(live)!==digest(archived)) workingTreeOverlay.push(rel);
    copy(source,rel);
    copiedStarterPaths.add(rel);
  } else {
    workingTreeOverlay.push('deleted:'+rel);
  }
}
if(profile==='starter') {
  // Overlay uncommitted new files matching starterAllowed (e.g. refactored modules,
  // docs/最高原则.md, public-templates/) plus root pyproject.toml if hidden by /*.
  const untracked=execFileSync('git',['-C',source,'ls-files','--others','--exclude-standard','-z'],{encoding:'utf8',maxBuffer:64*1024*1024}).split('\0').filter(Boolean);
  const extraCandidates=[...new Set([...untracked,'pyproject.toml','sunmao.engine.json','sunmao.workspace.json',...STARTER_DOCS])].sort();
  for(const rel of extraCandidates) {
    if(copiedStarterPaths.has(rel)) continue;
    if(banned(rel) || !starterAllowed(rel)) continue;
    const live=join(source,...rel.split('/'));
    if(!existsSync(live)) continue;
    copy(source,rel);
    copiedStarterPaths.add(rel);
    workingTreeOverlay.push(rel);
  }
}
if(profile==='full') {
  if(hasSourceVersions) {
    for(const rel of priorPaths) if(priorReleases.has(frozen(rel)) && !banned(rel)) copy(previous,rel);
  }
  if(previous && existsSync(join(previous,'LICENSE'))) copy(previous,'LICENSE');
}

/* starter: prepare tool/harness-adapters layout before computing active seals */
let starterPresetsMoved=[];
if(profile==='starter') {
  const adapterDir=pathAbs('tool/harness-adapters');
  const hostsDir=join(adapterDir,'hosts');
  const presetsDir=join(adapterDir,'presets');
  if(!existsSync(hostsDir)) throw new Error('STARTER_SOURCE_MISSING: tool/harness-adapters/hosts');
  mkdirSync(presetsDir,{recursive:true});
  const localHostSource=pathAbs('architecture-manager/src/runtime/starter-shell/hosts/local.json');
  if(!existsSync(localHostSource)) throw new Error('STARTER_SOURCE_MISSING: starter-shell hosts/local.json');
  for(const name of readdirSync(hostsDir).sort()) {
    if(name==='local.json') continue;
    renameSync(join(hostsDir,name),join(presetsDir,name));
    starterPresetsMoved.push(`tool/harness-adapters/presets/${name}`);
  }
  copyFileSync(localHostSource,join(hostsDir,'local.json'));
}

const redactionPatterns=[
  {label:'local-tool-body-d',pattern:/D:[\\/]+ctf-competition[^\s"']*/gi,replacement:'<local-tool-body-path>'},
  {label:'local-tool-body-d-various',pattern:/D:[\\/]+Various_programming_languages[^\s"']*/gi,replacement:'<local-tool-body-path>'},
  {label:'local-user-home-c',pattern:/C:[\\/]+Users[\\/]+wk[^\s"']*/gi,replacement:'<local-user-path>'},
  {label:'local-user-home-relative',pattern:/Users[\\/]+wk(?![A-Za-z0-9_-])/gi,replacement:'<local-user-path>'},
  {label:'local-tool-body-loose',pattern:/ctf-competition/gi,replacement:'<local-tool-body-path>'},
  {label:'local-tool-body-various-loose',pattern:/Various_programming_languages/gi,replacement:'<local-tool-body-path>'}
];
const workspacePatterns=[{label:'workspace-root',pattern:/E:[\\/]+ai(?![A-Za-z0-9_-])/gi,replacement:'<workspace-root>'}];
const matchPattern=(text,item)=>{item.pattern.lastIndex=0;const hit=item.pattern.test(text);item.pattern.lastIndex=0;return hit;};
const applyPatterns=(text,list)=>{let out=text;for(const item of list){item.pattern.lastIndex=0;out=out.replace(item.pattern,item.replacement);item.pattern.lastIndex=0;}return out;};
const hitLabels=(text,list)=>[...new Set(list.filter(item=>matchPattern(text,item)).map(item=>item.label))];
const isVersionsRel=rel=>rel.split('/').includes('versions');
const TEXT_RE=/\.(?:json|md|mjs|js|ts|tsx|jsx|cjs|txt|yaml|yml|py|html|css|cmd|sh|ps1|bat|toml|xml|svg|example|stdout|stderr)$/i;

const allRedactionPatterns=[...redactionPatterns,...workspacePatterns];
const sealedPaths=new Map();
for(const rel of walk(staging)) {
  if(rel.split('/').pop()!=='SHA256SUMS' || isVersionsRel(rel)) continue;
  const dirRel=dirRelOf(rel);
  for(const line of readFileSync(pathAbs(rel),'utf8').split(/\r?\n/)) {
    if(!line.trim()) continue;
    const index=line.indexOf('  ');
    if(index<0) continue;
    const target=line.slice(index+2).replaceAll('\\','/');
    const targetRel=dirRel ? `${dirRel}/${target}` : target;
    if(!sealedPaths.has(targetRel)) sealedPaths.set(targetRel,rel);
  }
}
const starterReseal=(directoryAbs)=>{
  const entries=[];
  const walkDir=(dir,prefix)=>{
    for(const entry of readdirSync(dir,{withFileTypes:true}).sort((a,b)=>(a.name<b.name?-1:a.name>b.name?1:0))){
      if(entry.name==='__pycache__') continue;
      const abs=join(dir,entry.name);
      const rel=prefix ? `${prefix}/${entry.name}` : entry.name;
      if(entry.isDirectory()) walkDir(abs,rel);
      else if(entry.isFile() && rel!=='SHA256SUMS') entries.push({rel,abs});
    }
  };
  walkDir(directoryAbs,'');
  entries.sort((a,b)=>(a.rel<b.rel?-1:a.rel>b.rel?1:0));
  const body=entries.map(({rel,abs})=>`${digest(abs)}  ${rel}\n`).join('');
  writeFileSync(join(directoryAbs,'SHA256SUMS'),body,'utf8');
};
if(profile==='starter') starterReseal(pathAbs('tool/harness-adapters'));

let redacted=[],retainedFrozenPathReferences=[],frozenRedacted=[],sealedPathCollisions=[];
const starterSealedRedactions=[];
const starterResealedPackages=new Set();
if(profile==='starter') {
  for(const rel of walk(staging)) {
    if(rel==='architecture-manager/scripts/export-governance-public.mjs' || rel==='architecture-manager/scripts/check-portability.mjs' || rel==='architecture-manager/scripts/check-public-tree.mjs') continue;
    if(!TEXT_RE.test(rel)) continue;
    const original=readFileSync(pathAbs(rel),'utf8');
    const sealedBy=sealedPaths.get(rel);
    if(sealedBy) {
      const labels=hitLabels(original,allRedactionPatterns);
      if(!labels.length) continue;
      // Redact personal/local paths inside a kept sealed package and rebuild that
      // package's SHA256SUMS afterwards so active seals stay verifiable.
      writeFileSync(pathAbs(rel),applyPatterns(original,allRedactionPatterns),'utf8');
      starterSealedRedactions.push({path:rel,sealedBy,patterns:labels});
      continue;
    }
    const next=applyPatterns(original,allRedactionPatterns);
    if(next===original) continue;
    writeFileSync(pathAbs(rel),next,'utf8');
    redacted.push(rel);
  }
  if(starterSealedRedactions.length) {
    const sumsFiles=walk(staging).filter(rel=>rel.split('/').pop()==='SHA256SUMS' && !isVersionsRel(rel));
    const dirty=new Set(starterSealedRedactions.map(item=>item.path));
    for(let round=0;round<32;round+=1) {
      let changed=false;
      for(const sumsRel of [...sumsFiles].sort((a,b)=>b.split('/').length-a.split('/').length)) {
        const dirRel=dirRelOf(sumsRel);
        const raw=readFileSync(pathAbs(sumsRel),'utf8');
        const lines=raw.split(/\r?\n/);
        const entries=lines.filter(line=>line.trim()).map(line=>{
          const index=line.indexOf('  ');
          if(index<0) return null;
          const name=line.slice(index+2).replaceAll('\\','/');
          return {line,name,full:joinRel(dirRel,name)};
        }).filter(Boolean);
        if(!entries.some(item=>dirty.has(item.full))) continue;
        let rewritten=false;
        const outLines=lines.map(line=>{
          const index=line.indexOf('  ');
          if(index<0) return line;
          const nameRaw=line.slice(index+2);
          const name=nameRaw.replaceAll('\\','/');
          const abs=pathAbs(joinRel(dirRel,name));
          if(!existsSync(abs)) return line;
          const actual=digest(abs);
          if(line.slice(0,index)===actual) return line;
          rewritten=true;
          return `${actual}  ${nameRaw}`;
        });
        if(!rewritten) continue;
        writeFileSync(pathAbs(sumsRel),outLines.join('\n').replace(/\n*$/,'\n'),'utf8');
        dirty.add(sumsRel);
        starterResealedPackages.add(dirRel);
        changed=true;
      }
      if(!changed) break;
    }
  }
} else {
  for(const rel of walk(staging)) {
    if(rel==='architecture-manager/scripts/export-governance-public.mjs' || rel==='architecture-manager/scripts/check-portability.mjs' || rel==='architecture-manager/scripts/check-public-tree.mjs') continue;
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
}

let starterInfo=null;
let legacyProvenance=[];
if(profile==='starter') {
  const templateFiles=STARTER_TEMPLATE_FILES;
  for(const [target,template] of Object.entries(templateFiles)) writeRel(target,templateText(template));
  for(const dir of STARTER_TEMPLATE_DIRS) copyTemplateTree(dir,dir);
  const hookAbs=pathAbs('.githooks/pre-push');
  if(existsSync(hookAbs)) { try { chmodSync(hookAbs,0o755); } catch { /* mode bit is advisory on Windows */ } }
  writeRel('tool/README.md','# tool/\n\n共享工作流、引擎与治理工具包（扁平布局 `tool/<id>/`）。\n\n本 starter 导出只包含运行所需核心包与最小演示 `game-scope-check`（`/wf`）、`team-research`（`/wfat`）。每个资源自带 `manifest.json` 与 `SHA256SUMS`，登记于 `tool/registry.json`；团队另登记于 `tool/team-group/registry.json`。更多工作流见 https://github.com/MC-freshman/ai-workflow-tool 。\n');
  writeRel('agent/README.md','# agent/\n\n共享专家包（扁平布局 `agent/<id>/`），自包含 `prompt.md`、`workflow/`、`skills/`、`tool-lock.json` 与 `SHA256SUMS`，登记于 `agent/registry.json`。\n\n本 starter 导出只包含演示专家 `data-analyst`（`/wfa`）。更多专家见 https://github.com/MC-freshman/ai-workflow-agent 。\n');
  writeRel('software/README.md','# software/\n\n共享软件配方与通道参考件（扁平布局 `software/<id>/`）。\n\n本 starter 导出包含参考通道 `_connector`、`_gateway` 与可被管理台调用的 `architecture-manager-mcp`，登记于 `software/registry.json`。\n');

  const shellDir=join(staging,'architecture-manager','src','runtime','starter-shell');
  const adapterDir=pathAbs('tool/harness-adapters');
  const runnerGen=()=>execFileSync(process.execPath,[join(staging,'architecture-manager','scripts','generate-starter-shell.mjs'),'--root',staging,'--out',shellDir],{cwd:staging,encoding:'utf8',maxBuffer:16*1024*1024,env:{...process.env,AI_ROOT:staging}});
  for(let pass=0;pass<3;pass+=1) {
    runnerGen();
    const generated=readFileSync(join(shellDir,'hosts','local.json'));
    const active=readFileSync(join(adapterDir,'hosts','local.json'));
    if(generated.equals(active)) break;
    copyFileSync(join(shellDir,'hosts','local.json'),join(adapterDir,'hosts','local.json'));
    starterReseal(adapterDir);
  }
  for(const rel of ['config/client-map.json','local/bridge.json','local/bridge/runner-config.json','local/bridge/capabilities.json']) {
    const target=pathAbs(rel);
    mkdirSync(dirname(target),{recursive:true});
    copyFileSync(join(shellDir,...rel.split('/')),target);
  }
  const py=process.env.PUBLIC_EXPORT_PYTHON || 'python';
  const renderShell=(shell,targetRel)=>{
    const out=execFileSync(py,['-B',join(staging,'tool','harness-adapters','projector.py'),'render','--shell',shell],{cwd:staging,encoding:'utf8',maxBuffer:32*1024*1024,env:{...process.env,AI_ROOT:staging,PYTHONUTF8:'1',PYTHONDONTWRITEBYTECODE:'1'}});
    const doc=JSON.parse(out);
    if(!doc || doc.ok!==true || !Array.isArray(doc.artifacts)) throw new Error('PROJECTOR_RENDER_FAILED: '+shell+': '+String(out).slice(0,300));
    for(const artifact of doc.artifacts) writeRel(`${targetRel}/${artifact.path}`,artifact.content);
  };
  renderShell('local','local/skills');
  renderShell('architecture-manager','architecture-manager/src/runtime/entry-skills');

  const pkgDigest=(repoKind,id)=>{
    const sums=join(staging,repoKind,...String(id).split('/'),'SHA256SUMS');
    if(!existsSync(sums)) throw new Error('STARTER_PACKAGE_MISSING: '+repoKind+'/'+id+' SHA256SUMS');
    return digest(sums).slice(0,12);
  };
  const readStageJson=rel=>JSON.parse(textAbs(rel).replace(/^\uFEFF/,''));
  const filterRows=(rows,allowed,repoKind)=>rows.filter(row=>allowed.includes(row.id)).map(row=>({...row,sha256:pkgDigest(repoKind,row.path)}));
  const toolSource=readStageJson('tool/registry.json');
  const toolFiltered={
    schema:toolSource.schema,
    version:toolSource.version,
    skills:filterRows(toolSource.skills||[],STARTER_TOOL_PACKAGES,'tool'),
    packs:filterRows(toolSource.packs||[],STARTER_TOOL_PACKAGES,'tool'),
    workflows:filterRows(toolSource.workflows||[],STARTER_TOOL_PACKAGES,'tool'),
    contracts:filterRows(toolSource.contracts||[],STARTER_TOOL_PACKAGES,'tool'),
    typeNote:'Starter flat model: id / path (relative to this repository root) / sha256 (first 12 of the root SHA256SUMS digest) / state. Only exported packages are registered.',
    governance:filterRows(toolSource.governance||[],STARTER_TOOL_PACKAGES,'tool'),
    tools:filterRows(toolSource.tools||[],STARTER_TOOL_PACKAGES,'tool')
  };
  writeRel('tool/registry.json',JSON.stringify(toolFiltered,null,2)+'\n');
  const teamSource=readStageJson('tool/team-group/registry.json');
  const teamFiltered={
    schema:teamSource.schema,
    version:teamSource.version,
    typeNote:teamSource.typeNote,
    teams:(teamSource.teams||[]).filter(row=>row.id==='team-research').map(row=>({...row,sha256:pkgDigest('tool',row.path)}))
  };
  if(teamFiltered.teams.length!==1) throw new Error('STARTER_TEAM_FILTER_FAILED');
  writeRel('tool/team-group/registry.json',JSON.stringify(teamFiltered,null,2)+'\n');
  const agentSource=readStageJson('agent/registry.json');
  const agentFiltered={
    schema:agentSource.schema,
    version:agentSource.version,
    agents:filterRows(agentSource.agents||[],STARTER_AGENT_PACKAGES,'agent'),
    typeNote:'Starter flat model: id / path (relative to this repository root) / sha256 / state. Only exported agents are registered.'
  };
  if(agentFiltered.agents.length!==1) throw new Error('STARTER_AGENT_FILTER_FAILED');
  writeRel('agent/registry.json',JSON.stringify(agentFiltered,null,2)+'\n');
  const softwareSource=readStageJson('software/registry.json');
  const softwareFiltered={
    schema:softwareSource.schema,
    version:softwareSource.version,
    software:filterRows(softwareSource.software||[],STARTER_SOFTWARE_PACKAGES,'software'),
    typeNote:'Starter flat model: id / path (relative to this repository root) / sha256 / state. Only exported software recipes are registered.'
  };
  if(softwareFiltered.software.length!==1) throw new Error('STARTER_SOFTWARE_FILTER_FAILED');
  writeRel('software/registry.json',JSON.stringify(softwareFiltered,null,2)+'\n');

  const docMetadata=STARTER_DOC_METADATA;
  const docEntries=[];
  for(const [rel,meta] of Object.entries(docMetadata)) {
    if(!existsSync(pathAbs(rel))) throw new Error('STARTER_DOC_MISSING: '+rel);
    const bytes=readFileSync(pathAbs(rel));
    docEntries.push({...meta,path:rel,sha256:digestBytes(bytes),bytes:bytes.length});
  }
  docEntries.sort((a,b)=>(a.id<b.id?-1:a.id>b.id?1:0));
  writeRel('docs/doc-registry.json',JSON.stringify({schema:'ai-doc-registry/v1',entries:docEntries},null,2)+'\n');

  writeRel('PUBLICATION-BOUNDARY.md',[
    '# Publication boundary (starter profile)',
    '',
    `This is a clean open-source starter export from private governance HEAD \`${head}\` using \`--profile starter\`. Private Git ancestry is not imported.`,
    '',
    'Included: the `architecture-manager` product source (excluding node_modules/dist/release/seed), the active flat tool packages required by the local engine plus the `/wf game-scope-check` and `/wfat team-research` demos, the `/wfa data-analyst` demo agent, software reference recipes `_connector`/`_gateway`/`architecture-manager-mcp`, filtered management registries, a ready-to-run local-only shell (`config/client-map.json`, `local/bridge/*`, `local/skills/*`), the local host descriptor (`tool/harness-adapters/hosts/local.json`), generic starter docs (including `docs/最高原则.md`, registered as `principles-sunmao`), `.github/` collaboration templates and CI/CodeQL workflows, `.githooks/` pre-push gate, root `.gitignore`, root `pyproject.toml` metadata, and the listed licenses `LICENSE` and `LICENSE-DOCS`. Author host descriptors are kept as read-only references under `tool/harness-adapters/presets/`.',
    '',
    'Excluded: author private platform directories (`codex/`, `doubao/`, `dsh/`, `qoder/`, `qoder-cn/`, `workbuddy/`, `zcode/`), `versions/`, `测试集/`, `docs-site/`, `inbox/`, `share/`, all `*/runtime/` outputs, the full market skill library, non-exported team/workflow/pack/agent/software packages, author process docs, credentials and generated build output.',
    '',
    'Licensing: code including `architecture-manager/` is licensed under the pure `MIT` License (`LICENSE`); documentation, definitions and governance specifications are licensed under `CC-BY-4.0` (`LICENSE-DOCS`). Original third-party LICENSE/NOTICE files and source licenses retain precedence. Repository automation (`ISSUE_TEMPLATE/`, `PULL_REQUEST_TEMPLATE.md`, `CODEOWNERS`, Dependabot, CI and CodeQL workflows) lives under `.github/`.',
    '',
    'Non-sealed governance text uses local-path placeholders. A sealed package file that contained a personal local path was redacted and its package `SHA256SUMS` resealed for this public starter tree; see `EXPORT-MANIFEST.json`. Original third-party LICENSE/NOTICE files and source licenses retain precedence.',
    '',
    'Regenerate with: `node architecture-manager/scripts/export-governance-public.mjs --profile starter --strict-seals <private-root> <empty-staging>`. Review and make an ordinary public commit; never push private history or force-push.',
    ''
  ].join('\n'));

  starterInfo={
    presetsMoved:starterPresetsMoved,
    sealedRedacted:starterSealedRedactions,
    resealedPackages:[...starterResealedPackages].sort(),
    workingTreeOverlay,
    excludedPackages:{
      tool:['all other tool/* directories (market skills, extra workflows/teams/packs, registry helpers)'],
      agent:['all other agent/* directories'],
      software:['all other software/* directories']
    }
  };
  assertStarterShellInSync(staging);
} else {
  for(const release of [...priorReleases].sort()) {
    const members=priorPaths.filter(rel=>frozen(rel)===release);
    const changed=members.filter(rel=>existsSync(join(temporary,rel)) && digest(join(temporary,rel))!==digest(join(staging,rel)));
    if(changed.length) legacyProvenance.push({release,source:'previous-public-export',sourceHead:previousHead,filesDifferentFromPrivate:changed,immutablePublicBytesRetained:true});
  }
  writeFileSync(join(staging,'PUBLIC-RELEASE-PROVENANCE.json'),JSON.stringify({schema:'public-release-provenance/v1',frozenRedactedNote:'New frozen releases that contained personal-home paths were redacted at export time; private canonical bytes differ from public export for these files.',note:'Earlier public exports redacted some frozen software recipes. This consolidation preserves their existing public bytes and records that they differ from canonical private releases; it does not silently rewrite their seals.',releases:legacyProvenance},null,2)+'\n');
  writeFileSync(join(staging,'README.md'),readFileSync(new URL('./export-readme.md',import.meta.url)));
  const ossTemplates=['LICENSE-DOCS','CONTRIBUTING.md','SECURITY.md','CODE_OF_CONDUCT.md','CHANGELOG.md'];
  for(const name of ossTemplates) writeFileSync(join(staging,name),templateText(name));
  for(const dir of STARTER_TEMPLATE_DIRS) copyTemplateTree(dir,dir);
  writeFileSync(join(staging,'PUBLICATION-BOUNDARY.md'),`# Publication boundary\n\nThis is a file export from private governance HEAD \`${head}\`. Private Git ancestors are not imported.\n\nIncluded: governance text, tool/agent/software registries and immutable resources, reviewed platform bridge text, docs-site sources, architecture-manager source, \`.github/\` collaboration/CI templates, \`LICENSE\` and \`LICENSE-DOCS\`. Excluded: inbox contents, all platform runtime directories, credentials, installed software directories and bytes, environments, caches and generated build output. Since the 2026-12-13/14 flattening, \`tool/\`, \`agent/\`, and \`software/\` use flat resource roots without nested \`versions/\` subdirectories; legacy pre-flatten public \`versions/\` subtrees remain preserved in earlier public Git history (\`293b9e20\` and earlier) rather than copied inside flat sealed roots (which would fail \`runtime_core.py\` \`SHA256SUMS\` checks). Installers are separate GitHub Release assets. Non-frozen governance text uses local-path placeholders.\n\nLicensing: code including \`architecture-manager/\` is licensed under the pure \`MIT\` License (\`LICENSE\`); documentation, definitions and governance specifications are licensed under \`CC-BY-4.0\` (\`LICENSE-DOCS\`). Original third-party LICENSE/NOTICE files and source licenses retain precedence. Repository automation (\`ISSUE_TEMPLATE/\`, \`PULL_REQUEST_TEMPLATE.md\`, \`CODEOWNERS\`, Dependabot, CI and CodeQL workflows) lives under \`.github/\`.\n\nRegenerate from the private source using \`architecture-manager/scripts/export-governance-public.mjs --strict-seals <private-root> <empty-staging> <previous-public-checkout>\`. Review and make an ordinary public commit; never push private history or force-push.\n`);
  writeFileSync(join(staging,'GITHUB-REPOSITORIES.md'),readFileSync(join(temporary,'versions/GitHub仓库收敛说明-20261009.md')));
  const gitignore=join(staging,'.gitignore');
  writeFileSync(gitignore,readFileSync(gitignore,'utf8')+'\n# Public export metadata\n'+['LICENSE','LICENSE-DOCS','README.md','CONTRIBUTING.md','SECURITY.md','CODE_OF_CONDUCT.md','CHANGELOG.md','PUBLICATION-BOUNDARY.md','REPOSITORY-SHA256SUMS','EXPORT-MANIFEST.json','PUBLIC-RELEASE-PROVENANCE.json','GITHUB-REPOSITORIES.md'].map(p=>'!/'+p).join('\n')+'\n');
}
assertNoSecretContent(staging);
const brokenActiveSeals=[];
for(const rel of walk(staging)) {
  if(rel.split('/').pop()!=='SHA256SUMS' || isVersionsRel(rel)) continue;
  const dirRel=dirRelOf(rel);
  const dirAbs=dirRel ? pathAbs(dirRel) : staging;
  for(const line of readFileSync(pathAbs(rel),'utf8').split(/\r?\n/)) {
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
const all=walk(staging).filter(rel=>rel!=='REPOSITORY-SHA256SUMS');
let manifest,summary;
if(profile==='starter') {
  manifest=buildStarterExportManifest({
    sourceHead:head,
    removed,
    redacted,
    sealedRedacted:starterInfo.sealedRedacted,
    resealedPackages:starterInfo.resealedPackages,
    presetsMoved:starterInfo.presetsMoved,
    workingTreeOverlay:starterInfo.workingTreeOverlay,
    sealedPathCollisions,
    brokenActiveSeals,
    fileCount:all.length+1
  });
  writeFileSync(join(staging,'EXPORT-MANIFEST.json'),JSON.stringify(manifest,null,2)+'\n');
  const allFinal=walk(staging).filter(rel=>rel!=='REPOSITORY-SHA256SUMS');
  writeFileSync(join(staging,'REPOSITORY-SHA256SUMS'),allFinal.map(rel=>digest(pathAbs(rel))+'  '+rel).join('\n')+'\n');
  summary={profile,staging,sourceHead:head,fileCount:allFinal.length+1,redacted:redacted.length,sealedRedacted:starterInfo.sealedRedacted.length,resealedPackages:starterInfo.resealedPackages.length,presetsMoved:starterInfo.presetsMoved.length,workingTreeOverlayFiles:starterInfo.workingTreeOverlay.length,sealedPathCollisions:sealedPathCollisions.length,brokenActiveSeals:brokenActiveSeals.length};
} else {
  const droppedLegacyVersionDirectories=hasSourceVersions ? 0 : legacyVersionDirs.size;
  manifest={schema:'ai-public-export-manifest/v2',profile:'full',generatedAt:new Date().toISOString(),sourceHead:head,previousPublicHead:previousHead,privateHistoryImported:false,removedPrefixes:['inbox/**','*/runtime/**',...(hasSourceVersions ? [] : ['tool/*/versions/**','agent/*/versions/**','software/*/versions/**'])],removedFiles:summarizeFiles(removed),redactedFiles:summarizeFiles(redacted),frozenRedactedFiles:frozenRedacted,retainedFrozenPathReferences,sealedPathCollisions,brokenActiveSeals,preservedPublicReleaseDirectories:priorReleases.size,droppedLegacyVersionDirectories,nonCanonicalHistoricalPublicReleases:legacyProvenance.length};
  writeFileSync(join(staging,'EXPORT-MANIFEST.json'),JSON.stringify(manifest,null,2)+'\n');
  const allFinal=walk(staging).filter(rel=>rel!=='REPOSITORY-SHA256SUMS');
  writeFileSync(join(staging,'REPOSITORY-SHA256SUMS'),allFinal.map(rel=>digest(pathAbs(rel))+'  '+rel).join('\n')+'\n');
  summary={profile,staging,sourceHead:head,fileCount:allFinal.length+1,preservedPublicReleaseDirectories:priorReleases.size,droppedLegacyVersionDirectories,historicalDerivatives:legacyProvenance.length,redacted:redacted.length,sealedPathCollisions:sealedPathCollisions.length,brokenActiveSeals:brokenActiveSeals.length};
}
if(strictSeals && brokenActiveSeals.length) {
  console.error(JSON.stringify({...summary,error:'BROKEN_ACTIVE_SEALS'}));
  process.exitCode=1;
} else {
  console.log(JSON.stringify(summary));
}
} finally {
  if(existsSync(tar)) unlinkSync(tar);
  rmSync(temporary,{recursive:true,force:true});
}
}

if(isMainModule()) runCli();
