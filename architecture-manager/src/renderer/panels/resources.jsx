import React,{useEffect,useState} from 'react';
import {ToolBodyForm} from '../features/intake/ToolBodyForm.jsx';
import {AgentSkillBodyForm} from '../features/intake/AgentSkillBodyForm.jsx';
import {friendlyError} from '../presenter.mjs';
import {PlatformResourceVersions} from './platform-resource-versions.jsx';
import {ModuleShelf} from '../features/resources/ModuleShelf.jsx';

// 空态的四表摘要：只读调用 resources:dep-graph；失败或未暴露时不猜测计数。
function FourTableSummary({api,workspace,setView,softwareCount,agentCount,skillCount}) {
  const [state,setState]=useState({status:'idle',counts:null,error:null});
  useEffect(()=>{
    let alive=true;
    if(!workspace || !api?.readResourceDependencyGraph){setState({status:'unavailable',counts:null,error:null});return undefined;}
    setState({status:'loading',counts:null,error:null});
    api.readResourceDependencyGraph({workspaceRoot:workspace})
      .then(graph=>{if(alive)setState({status:'ready',counts:graph?.counts || null,error:null});})
      .catch(error=>{if(alive)setState({status:'error',counts:null,error:String(error?.message || error)});});
    return ()=>{alive=false;};
  },[api,workspace]);
  const counts=state.counts;
  return <div className="registry-summary">
    <div className="muted">三仓里没有发现 current.json 指针；下面是四张管理表的登记摘要（只读，不是版本指针清单）。</div>
    {state.status==='loading' && <div className="muted" role="status">正在读取四表登记计数……</div>}
    {state.status==='error' && <div className="pill warn" role="alert">四表摘要读取失败：{state.error}</div>}
    {state.status==='ready' && counts && <div className="resource-actions">
      <span className="pill">tool 工作流 {counts.workflows ?? 0}</span>
      <span className="pill">team-group 团队 {counts.teams ?? 0}</span>
      <span className="pill">agent 独立专家 {counts.agents ?? 0}</span>
      <span className="pill">software 软件配方 {counts.software ?? 0}</span>
      <span className="pill">内嵌专家 {counts.embeddedAgents ?? 0}</span>
    </div>}
    {state.status==='unavailable' && <div className="resource-actions">
      <span className="pill">tool 技能 {skillCount ?? '—'}</span>
      <span className="pill">agent 独立专家 {agentCount ?? '—'}</span>
      <span className="pill">software 软件配方 {softwareCount ?? '—'}</span>
    </div>}
    {counts?.unregisteredWorkflowRefs ? <div className="muted">未登记工作流引用 {counts.unregisteredWorkflowRefs} 个（已跳过建边）。</div> : null}
    <div className="resource-actions">
      {typeof setView==='function' && <button type="button" className="small-button" onClick={()=>setView('composition')}>打开构成图（团队/工作流定义）</button>}
      {typeof setView==='function' && <button type="button" className="small-button" onClick={()=>setView('dashboard')}>打开仪表盘依赖图</button>}
    </div>
  </div>;
}

export function ResourcePanel({api,workspace, inventory, resources, software, agents, skills, setView, resourceFilter, setResourceFilter, targetVersions, setTargetVersions, previewResource,setPlanPreview,setPlanPayload,setMessage }) {
  const [editing,setEditing]=useState(null),[platformId,setPlatformId]=useState(inventory?.platforms?.[0]?.id || ''),[result,setResult]=useState(null),[working,setWorking]=useState(false);
  const check=async resource=>{setWorking(true);setResult(null);try{if(!await api.confirm('仅运行这个工作流的准备、领取、停止链路，不执行阶段业务。'))return;setResult(await api.checkSharedBody({workspaceRoot:workspace,platformId,type:'tool',resourceId:resource.resourceId,version:resource.version}));}catch(error){setResult({ok:false,error:friendlyError(error)});}finally{setWorking(false);}};
  const visible = resources.filter((resource) => !resourceFilter || (resource.repository + '/' + resource.resourceId).toLowerCase().includes(resourceFilter.toLowerCase()));
  return <><PlatformResourceVersions api={api} workspace={workspace} inventory={inventory} resources={resources} setPlanPreview={setPlanPreview} setPlanPayload={setPlanPayload} setMessage={setMessage} /><section className="panel"><div className="panel-title"><span>三仓资源</span><div className="panel-tools"><input className="filter-input" value={resourceFilter} onChange={(event) => setResourceFilter(event.target.value)} placeholder="筛选资源" /><span className="muted">切换默认版须预览并确认；进行中的任务不变</span></div></div><div className="wizard-field"><label>工作流更新／检查所属平台</label><select aria-label="工作流更新／检查所属平台" value={platformId} onChange={event=>{setPlatformId(event.target.value);setResult(null);}}><option value="">请选择</option>{inventory?.platforms?.map(row=><option key={row.id} value={row.id}>{row.id}</option>)}</select></div>{result && <div className={'scan-result '+(result.ok?'clean':'warning')}>{result.ok?'准备、领取、停止通过；业务任务未执行。':result.error || result.issues?.join('；')}{result.evidencePath && <div className="path-line">{result.evidencePath}</div>}</div>}{editing && (editing.type==='agent'?<AgentSkillBodyForm api={api} workspace={workspace} platformId={platformId} resource={editing} setPlanPreview={setPlanPreview} setPlanPayload={setPlanPayload} setMessage={setMessage} onClose={()=>setEditing(null)} />:<ToolBodyForm api={api} workspace={workspace} platformId={platformId} resource={editing} setPlanPreview={setPlanPreview} setPlanPayload={setPlanPayload} setMessage={setMessage} onClose={()=>setEditing(null)} />)}<div className="rows resource-rows">
    {visible.map(resource=>{
      const key=resource.repository+'/'+resource.resourceId,selected=targetVersions[key] ?? resource.version ?? '';
      return <div className="row resource-row" key={key}><div><span className="row-name">{resource.resourceId}</span><span className="resource-repo">{resource.repository}</span><div className="path-line">共享默认：{resource.version || '无'} · 最新稳定版：{resource.latestStableVersion || '无'}</div></div><div className="resource-actions"><span className={resource.valid?'pill good':'pill warn'}>{resource.version===resource.latestStableVersion?'已是最新':'可切换'}</span><select className="version-select" aria-label={resource.resourceId + ' 已发布版本'} value={selected || ''} onChange={event=>setTargetVersions(state=>({...state,[key]:event.target.value}))}><option value="">选择已发布版本</option>{resource.availableVersions?.map(version=><option key={version} value={version}>{version}{version===resource.version?' · 正在使用':''}</option>)}</select><button className="small-button" disabled={!selected || selected===resource.version} onClick={()=>previewResource(resource,selected)}>预览共享默认切换／回滚</button>{['tool','agent'].includes(resource.repository) && <><button className="small-button" onClick={()=>setEditing({type:resource.repository,resourceId:resource.resourceId})}>查看／编辑正文</button><button className="small-button" disabled={working || !platformId} onClick={()=>check(resource)}>最小调用检查</button></>}</div></div>;
    })}
    {!inventory && <div className="empty">选择工作区后显示资源。</div>}{inventory && resources.length === 0 && <div className="empty"><FourTableSummary api={api} workspace={workspace} setView={setView} softwareCount={software?.length ?? inventory?.software?.length ?? null} agentCount={agents?.length ?? inventory?.agents?.length ?? null} skillCount={skills?.length ?? inventory?.skills?.length ?? null} /></div>}
  </div></section><ModuleShelf api={api} workspace={workspace} /></>;
}
