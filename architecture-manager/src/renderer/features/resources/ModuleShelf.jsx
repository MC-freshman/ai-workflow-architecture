import React,{useEffect,useMemo,useState} from 'react';

const KINDS = ['all','domain','panel','view','gate','mechanism','entry','external','runtime'];
const STATUSES = ['all','contract-tested','pilot','real-replacement','protected'];

function statusClass(row) {
  if (row.protected) return 'pill warn';
  if (row.status === 'real-replacement') return 'pill good';
  if (row.status === 'pilot') return 'pill good';
  return 'pill';
}

export function ModuleShelf({api,workspace}) {
  const [data,setData]=useState(null);
  const [error,setError]=useState(null);
  const [query,setQuery]=useState('');
  const [kind,setKind]=useState('all');
  const [status,setStatus]=useState('all');
  const [refreshKey,setRefreshKey]=useState(0);

  useEffect(()=>{
    let cancelled=false;
    setError(null);
    setData(null);
    if(!workspace) return;
    if(typeof api?.listModuleShelf!=='function'){
      setError('当前管理台入口未加载模块货架通道；请关闭后重新运行 npm start（不要打开旧 EXE）。');
      return;
    }
    Promise.resolve().then(()=>api.listModuleShelf({workspaceRoot:workspace})).then(result=>{
      if(!cancelled) setData(result);
    }).catch(err=>{
      if(!cancelled) setError(String(err?.message ?? err));
    });
    return ()=>{cancelled=true;};
  },[workspace,api,refreshKey]);

  const rows=useMemo(()=>{
    if(!data) return [];
    const needle=query.trim().toLowerCase();
    return data.modules.filter(row=>{
      if(kind!=='all' && row.kind!==kind) return false;
      if(status!=='all' && row.status!==status) return false;
      if(!needle) return true;
      return [row.id,row.kind,row.runtimeSeam,row.impactScope].join(' ').toLowerCase().includes(needle);
    });
  },[data,query,kind,status]);

  return <section className="panel" aria-label="模块货架">
    <div className="panel-title"><span>模块货架（只读）</span><div className="panel-tools"><span className="muted">registry / contracts / status 三源投影</span><button className="small-button" onClick={()=>setRefreshKey(value=>value+1)} disabled={!workspace}>刷新</button></div></div>
    <p className="plan-explain">查看 78 个模块的拆卸与替换边界。这里只展示事实与影响面；不会修改 <code>module-overrides.json</code>，也不会绕过 plan → apply → verify。</p>
    {error && <div className="empty" role="alert">读取失败：{error}</div>}
    {!data && !error && <div className="empty">选择工作区后显示模块货架。</div>}
    {data && <>
      <div className="wizard-grid" role="group" aria-label="模块筛选">
        <label>搜索<input value={query} onChange={event=>setQuery(event.target.value)} placeholder="模块 id / seam / 影响面" /></label>
        <label>类型<select value={kind} onChange={event=>setKind(event.target.value)}>{KINDS.map(value=><option key={value} value={value}>{value==='all'?'全部类型':value}</option>)}</select></label>
        <label>状态<select value={status} onChange={event=>setStatus(event.target.value)}>{STATUSES.map(value=><option key={value} value={value}>{value==='all'?'全部状态':value}</option>)}</select></label>
        <label><span className="muted" role="status">{rows.length} / {data.summary.moduleCount} 个模块</span></label>
      </div>
      <p className="path-line">可替换 {data.summary.replaceable} · adapter slot {data.summary.adapterSlots} · 受保护 {data.summary.protected} · pilot {data.summary.pilots} · 真实行为替换 {data.summary.realReplacement} · 通道 {data.summary.channelCount}</p>
      <div className="rows" tabIndex={0} role="region" aria-label="模块列表">
        {rows.map(row=><div className="row" key={row.id}>
          <div>
            <span className="row-name">{row.id}</span><span className={statusClass(row)}>{row.protected?'protected':row.status}</span>
            <div className="path-line">{row.kind} · {row.runtimeSeam} · 闭包 {row.closureSize} · 通道 {row.channelCount} · 写权限 {row.writeCount}</div>
            <div className="path-line">影响面：{row.impactScope || '未声明'} · 健康：{row.healthCheck || '无'}</div>
            {row.replacement && <div className="path-line">当前 replacement：{row.replacement}</div>}
            <details><summary>替换选项</summary><div className="path-line">自写：{row.selfWritten || '未声明'}</div><div className="path-line">第三方：{row.softwareIntegration || '未声明'}</div></details>
          </div>
          <div className="resource-actions"><span className={row.adapterSlot?'pill good':'pill warn'}>{row.adapterSlot?'adapter slot':'protected'}</span>{row.pilot && <span className="pill">pilot: {row.pilot}</span>}</div>
        </div>)}
        {rows.length===0 && <div className="empty">没有符合筛选条件的模块。</div>}
      </div>
    </>}
  </section>;
}
