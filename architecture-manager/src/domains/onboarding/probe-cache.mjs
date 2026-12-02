// V6-P3: persisted capability-probe evidence cache for onboarding.
// Reuse is only legal when all six bindings are complete and unchanged, the
// evidence bytes still hash to the recorded digest, and the evidence lives
// inside the same platform directory. Any miss falls back to a fresh probe.
import fs from 'node:fs';
import path from 'node:path';
import {EVIDENCE_BINDING_FIELDS} from '../certification/evidence-index.mjs';
import {stableJson} from '../../core/json.mjs';
import {sha256} from '../../core/hash.mjs';

export const PROBE_CACHE_SCHEMA='ai-manager-capability-probe-cache/v1';
const SAFE_PLATFORM=/^[a-z0-9][a-z0-9-]{0,63}$/;
const validHex=(value)=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
const complete=(binding)=>!!binding&&EVIDENCE_BINDING_FIELDS.every((field)=>validHex(binding[field]));

export function probeCachePath(root,platformId) {
  if(!SAFE_PLATFORM.test(platformId||''))throw new Error('EVIDENCE_PLATFORM_INVALID');
  return path.join(path.resolve(root),platformId,'runtime','maintenance','manager-onboarding','capabilities','probe-cache.json');
}

function insidePlatform(root,platformId,file) {
  try {
    const base=path.resolve(root,platformId), target=path.resolve(file), rel=path.relative(base,target);
    return !!rel&&!rel.startsWith('..')&&!path.isAbsolute(rel);
  } catch {return false;}
}

export function readProbeCache(root,platformId) {
  try {
    const value=JSON.parse(fs.readFileSync(probeCachePath(root,platformId),'utf8'));
    if(value?.schema!==PROBE_CACHE_SCHEMA||value.platformId!==platformId||!complete(value.binding))return null;
    if(typeof value.evidencePath!=='string'||!validHex(value.evidenceSha256))return null;
    return {schema:PROBE_CACHE_SCHEMA,platformId,binding:Object.fromEntries(EVIDENCE_BINDING_FIELDS.map((field)=>[field,value.binding[field]])),evidencePath:value.evidencePath,evidenceSha256:value.evidenceSha256,checkedAt:value.checkedAt||null};
  } catch {return null;}
}

export function probeCacheReusable({root,platformId,cache,binding}) {
  if(!cache||cache.platformId!==platformId)return {reusable:false,reason:'EVIDENCE_PLATFORM_MISMATCH'};
  if(!complete(cache.binding)||!complete(binding))return {reusable:false,reason:'EVIDENCE_BINDING_INCOMPLETE'};
  const changed=EVIDENCE_BINDING_FIELDS.filter((field)=>cache.binding[field]!==binding[field]);
  if(changed.length)return {reusable:false,reason:'EVIDENCE_BINDING_CHANGED',changed};
  if(!insidePlatform(root,platformId,cache.evidencePath||''))return {reusable:false,reason:'EVIDENCE_PLATFORM_PATH_MISMATCH'};
  try {
    if(!fs.statSync(cache.evidencePath).isFile()||sha256(fs.readFileSync(cache.evidencePath))!==cache.evidenceSha256)return {reusable:false,reason:'EVIDENCE_HASH_MISMATCH'};
  } catch {return {reusable:false,reason:'EVIDENCE_MISSING'};}
  return {reusable:true,evidencePath:cache.evidencePath,evidenceSha256:cache.evidenceSha256};
}

export function writeProbeCache(root,platformId,value) {
  if(value?.platformId!==platformId)throw new Error('EVIDENCE_PLATFORM_MISMATCH');
  if(!complete(value.binding))throw new Error('EVIDENCE_BINDING_INCOMPLETE');
  if(!insidePlatform(root,platformId,value.evidencePath||''))throw new Error('EVIDENCE_PLATFORM_PATH_MISMATCH');
  if(!validHex(value.evidenceSha256)||sha256(fs.readFileSync(value.evidencePath))!==value.evidenceSha256)throw new Error('EVIDENCE_HASH_MISMATCH');
  const target=probeCachePath(root,platformId), temp=`${target}.tmp-${process.pid}-${Date.now()}`;
  const payload={schema:PROBE_CACHE_SCHEMA,platformId,binding:Object.fromEntries(EVIDENCE_BINDING_FIELDS.map((field)=>[field,value.binding[field]])),evidencePath:value.evidencePath,evidenceSha256:value.evidenceSha256,checkedAt:value.checkedAt||new Date().toISOString()};
  fs.mkdirSync(path.dirname(target),{recursive:true});fs.writeFileSync(temp,stableJson(payload));fs.renameSync(temp,target);return payload;
}
