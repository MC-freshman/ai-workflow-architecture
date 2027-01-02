import { PLATFORM_IDS } from '../../core/platform-ids.mjs';
export const PLAN_CENTER_PREFERENCE_KEY='am-plan-center-v1';
export const PLAN_PLATFORMS=[...PLATFORM_IDS];
const stepText=step=>[step.name,step.duration,step.blocks,step.artifacts,step.criteria,step.status].filter(Boolean).join('\n');
export function planStepPlatforms(step){
  const text=stepText(step).toLowerCase(),found=PLAN_PLATFORMS.filter(id=>new RegExp(`(?<![a-z0-9-])${id}(?![a-z0-9-])`,'i').test(text));
  return found.length?found:['shared'];
}
export function planTimeBucket(step){
  if(!step.duration)return 'missing';
  return /2\s*[–—-]\s*3\s*(?:h|小时)/i.test(step.duration)?'2-3h':'declared';
}
export function planDependencySummary(step){
  const matches=[];
  for(const line of stepText(step).split(/\n/)){
    const labeled=/(?:^|[；;。])\s*(?:依赖|前置|dependsOn)\s*[:：]\s*([^；。\n]+)/i.exec(line);
    const sequential=/(?:^|[；;。])\s*先完成\s+([^；。\n]+)/i.exec(line);
    if(labeled)matches.push(labeled[0].trim());else if(sequential)matches.push(sequential[0].trim());
  }
  return matches.length?matches.join('；'):'原文未显式声明；不因步骤顺序推断依赖';
}
export function filterPlanSteps(steps,{status='',platform='',time=''}={}){
  return steps.filter(step=>{
    const stepStatus=step.status || '__missing__';
    return (!status || stepStatus===status) && (!platform || planStepPlatforms(step).includes(platform)) && (!time || planTimeBucket(step)===time);
  });
}
export function planEvidenceAnchor(documentPath,stepId){return `${documentPath}#${stepId}`;}
export function loadPlanCenterPreferences(storage){
  const defaults={selected:'',status:'',platform:'',time:''};
  try{const value=JSON.parse(storage?.getItem(PLAN_CENTER_PREFERENCE_KEY) || 'null');if(!value || value.version!==1)return defaults;return {...defaults,selected:typeof value.selected==='string'?value.selected:'',status:typeof value.status==='string'?value.status:'',platform:typeof value.platform==='string'?value.platform:'',time:typeof value.time==='string'?value.time:''};}catch{return defaults;}
}
export function savePlanCenterPreferences(storage,value){
  try{storage?.setItem(PLAN_CENTER_PREFERENCE_KEY,JSON.stringify({version:1,selected:value.selected || '',status:value.status || '',platform:value.platform || '',time:value.time || ''}));return true;}catch{return false;}
}
