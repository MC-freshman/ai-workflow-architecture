import React,{useEffect,useRef,useState} from 'react';
import {useSelectionApi} from '../shared/useSelectionApi.mjs';
import {friendlyError} from '../presenter.mjs';
import {filterPlanSteps,loadPlanCenterPreferences,planDependencySummary,planEvidenceAnchor,planStepPlatforms,savePlanCenterPreferences} from '../shared/plan-center-view.mjs';

export function PlanCenterPanel({api,workspace,onOpenDocument=null,onOpenAudit=null,onOpenTrace=null}) {
  api=useSelectionApi(api,workspace);
  const initial=useRef(loadPlanCenterPreferences(globalThis.localStorage)).current;
  const [parsed,setParsed]=useState(null),[error,setError]=useState(''),[selected,setSelected]=useState(initial.selected),[page,setPage]=useState(0);
  const [status,setStatus]=useState(initial.status),[platform,setPlatform]=useState(initial.platform),[time,setTime]=useState(initial.time);
  const load=async()=>{if(!workspace)return;setError('');try{const value=await api.parseImplementationTables(workspace);setParsed(value);setSelected(previous=>value.documents.some(row=>row.path===previous)?previous:value.documents[0]?.path || '');setPage(0);}catch(error){setError(friendlyError(error));}};
  useEffect(()=>{setParsed(null);load();},[workspace]);
  useEffect(()=>{savePlanCenterPreferences(globalThis.localStorage,{selected,status,platform,time});},[selected,status,platform,time]);
  useEffect(()=>{setPage(0);},[selected,status,platform,time]);
  const document=parsed?.documents.find(row=>row.path===selected),allSteps=document?.steps || [];
  const steps=filterPlanSteps(allSteps,{status,platform,time}),pageCount=Math.max(1,Math.ceil(steps.length/20));
  const statuses=[...new Set(allSteps.map(step=>step.status || '__missing__'))];
  const platforms=[...new Set(allSteps.flatMap(step=>planStepPlatforms(step)))];
  const declaredDependencies=steps.filter(step=>!planDependencySummary(step).startsWith('原文未显式声明')).length;
  return <section className="panel">
    <div className="panel-title"><span>计划中心（按文档表头读取）</span><button className="small-button" disabled={!workspace} onClick={load}>重新解析</button></div>
    <p>状态以原文为准，不根据文件存在推测完成。平台筛选只匹配文本提及；依赖只读显式声明，不按步骤顺序推断。</p>
    {error && <div className="scan-result warning" role="alert">{error}</div>}
    {parsed && <>
      <label className="wizard-field">实施表（{parsed.documents.length} 份）<select value={selected} onChange={event=>setSelected(event.target.value)}>{parsed.documents.map(row=><option key={row.path} value={row.path}>{row.path} · {row.steps.length} 步</option>)}</select></label>
      {document && <>
        <div className="wizard-grid">
          <label>状态<select value={status} onChange={event=>setStatus(event.target.value)}><option value="">全部状态</option>{statuses.map(value=><option key={value} value={value}>{value==='__missing__'?'原文未写状态':value}</option>)}</select></label>
          <label>平台提及<select value={platform} onChange={event=>setPlatform(event.target.value)}><option value="">全部平台提及</option>{platforms.map(value=><option key={value} value={value}>{value==='shared'?'未点名平台／共享':value}</option>)}</select></label>
          <label>时间<select value={time} onChange={event=>setTime(event.target.value)}><option value="">全部时间</option><option value="2-3h">2–3 小时</option><option value="declared">其他已声明时长</option><option value="missing">未声明时长</option></select></label>
        </div>
        <p className="muted">当前 {steps.length} / {allSteps.length} 步 · 显式依赖 {declaredDependencies} 条 · 未显式声明 {steps.length-declaredDependencies} 条。筛选与文档选择仅保存于本机，不写工作区。</p>
        <div className="git-actions">
          {onOpenDocument && <button className="small-button" onClick={()=>onOpenDocument(document.path)}>打开全文／更新计划进度</button>}
          <button className="small-button" onClick={()=>{setStatus('');setPlatform('');setTime('');}} disabled={!status&&!platform&&!time}>清除筛选</button>
        </div>
        <div className="rows" tabIndex={0} role="region" aria-label="计划步骤筛选结果">{steps.slice(page*20,(page+1)*20).map((step,index)=><div className="row" key={step.id+':'+index}><div>
          <strong>{step.id} {step.name}</strong><span className="pill">{step.status || '原文未写状态'}</span>
          <div className="path-line">{step.duration || '原文未写时长'} · 平台提及：{planStepPlatforms(step).join(' / ')}</div>
          <details><summary>子块、产物、判据与依赖摘要</summary>
            <p>子块：{step.blocks || '未声明'}</p><p>产物：{step.artifacts || '未声明'}</p><p>判据：{step.criteria || '此表未声明判据，请读正式方案'}</p>
            <p>依赖摘要：{planDependencySummary(step)}</p><p className="path-line">原文锚：{planEvidenceAnchor(document.path,step.id)}</p>
            <div className="git-actions">
              {onOpenDocument && <button className="small-button" aria-label={`打开原文 ${document.path}#${step.id}`} onClick={()=>onOpenDocument(document.path)}>打开原文</button>}
              {onOpenAudit && <button className="small-button" onClick={()=>onOpenAudit(step.id)} title="按计划 ID 筛选现有审计；0 条不代表成功或失败">审计锚</button>}
              {onOpenTrace && <button className="small-button" onClick={onOpenTrace} title="只打开 trace 查询，不表示本步骤已接入生产 trace">trace 查询</button>}
            </div>
          </details>
        </div></div>)}</div>
        {!steps.length && <div className="empty">无符合筛选的步骤；不会改写原文状态。</div>}
        <div className="git-actions"><button className="small-button" disabled={!page} onClick={()=>setPage(value=>value-1)}>上一页</button><span>{Math.min(page+1,pageCount)} / {pageCount}</span><button className="small-button" disabled={(page+1)*20>=steps.length} onClick={()=>setPage(value=>value+1)}>下一页</button></div>
      </>}
    </>}
    {parsed?.documents.length===0 && <p>当前 versions/ 没有可识别的 P 表。</p>}
  </section>;
}
