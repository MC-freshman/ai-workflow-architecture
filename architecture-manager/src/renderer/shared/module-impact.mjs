export const MODULE_IMPACT_MODES=['self-written','software-adapter','detach','recompose'];
const optionKeys={'self-written':'selfWritten','software-adapter':'softwareIntegration'};
export function buildModuleImpact(registry,contracts,{moduleId,mode}={}){
  if(!MODULE_IMPACT_MODES.includes(mode))throw new Error('MODULE_IMPACT_MODE_INVALID');
  const module=registry.modules.find(row=>row.id===moduleId);
  if(!module)throw new Error('MODULE_UNKNOWN');
  const contract=contracts.modules.find(row=>row.id===moduleId);
  if(!contract)throw new Error('MODULE_CONTRACT_MISSING');
  const byId=new Map(contracts.modules.map(row=>[row.id,row]));
  const reverseDependencies=[],seen=new Set([moduleId]),queue=[moduleId];
  while(queue.length){
    const current=queue.shift();
    for(const candidate of contracts.modules){
      if(seen.has(candidate.id) || !(candidate.dependsOn || []).includes(current))continue;
      seen.add(candidate.id);reverseDependencies.push(candidate.id);queue.push(candidate.id);
    }
  }
  const blockingReasons=[],warnings=[];
  if(!module.replaceable)blockingReasons.push('PROTECTED_CORE');
  if(mode==='detach' && reverseDependencies.length)blockingReasons.push(`DETACH_DEPENDENTS:${reverseDependencies.join(',')}`);
  if((contract.runtimeCoupling || []).length)warnings.push(`RUNTIME_COUPLING:${contract.runtimeCoupling.join(',')}`);
  if(contract.remoteLoad)warnings.push('REMOTE_LOAD_REQUIRES_SEPARATE_REVIEW');
  if(module.enabled===false)warnings.push('MODULE_CURRENTLY_DISABLED');
  const affectedModules=[moduleId,...reverseDependencies];
  const affectedChannels=[...new Set(affectedModules.flatMap(id=>byId.get(id)?.channels || []))].sort();
  const optionKey=optionKeys[mode];
  return {
    schema:'ai-manager-module-impact/v1',moduleId,mode,allowed:blockingReasons.length===0,blockingReasons,warnings,
    kind:module.kind,composeMode:contract.composeMode,replaceable:module.replaceable,remoteLoad:Boolean(contract.remoteLoad),
    optionText:optionKey?module.replacementOptions?.[optionKey] || '原文未提供该替换选项':mode==='detach'?'仅预览拆卸影响，不执行卸载':'仅预览重组影响，不执行装配',
    replacementContract:module.replacementContract,healthCheck:contract.healthCheck,impactScope:module.impactScope,
    directDependencies:[...(contract.dependsOn || [])],dependencyClosure:[...(contract.closure || [moduleId])],reverseDependencies,
    affectedModules,channels:[...(contract.channels || [])],affectedChannels,
    permissions:{read:[...(contract.permissions?.read || [])],write:[...(contract.permissions?.write || [])]},
    traceRequirements:['实施时由 plan/run/MCP 执行路径接入统一 traceId/spanId；本预览不生成生产 trace'],
    rollbackRequirements:['override 或拆卸变更必须经既有计划确认并保留可回滚点'],
    requiredActions:mode==='detach'?['生成拆卸计划','处理反向依赖','运行健康检查与全量回归','保留可回滚点']:['编写或接入适配器','登记 replacement override','通过契约与边界测试','运行健康检查与全量回归','保留可回滚点'],
    mutationPerformed:false
  };
}
