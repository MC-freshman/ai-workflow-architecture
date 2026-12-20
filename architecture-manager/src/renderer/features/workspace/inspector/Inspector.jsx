// S1 P3：右栏检查器（Details / Gates / Artifacts / Audit）。
// 约束：只消费外壳层已经拿到的数据 + 既有面板上报的选择；
// 不新增任何 IPC 通道、不新增任何 view / panel / module 注册项（本文件不被 panel-loaders.mjs 注册）。
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  INSPECTOR_TABS,
  buildArtifactRows,
  buildGateSplit,
  buildRunSummary,
  matchesQuery,
  shortHash
} from './inspector-view.mjs';
import { Icon } from '../../../shared/Icon.jsx';
import { EmptyState } from '../../../shared/EmptyState.jsx';
import { STATUS_GLYPH_TEXT } from '../../../shared/icons.mjs';

// 审计事件状态词（与 panels/audit.jsx:4 同文案；那边未导出，这里只复制展示用词）。
const AUDIT_STATUS = {
  started: '开始执行', completed: '执行返回', applied: '已应用', 'already-applied': '重复确认，未重复执行',
  blocked: '被拒绝', failed: '执行失败', cancelled: '已取消'
};
// 平台接入状态词与三层读数词（与 panels/platform.jsx:3-10 同文案；那边未导出，这里只复制展示用词）。
const PLATFORM_STAGE = {
  'missing-directory': '缺平台目录', 'missing-bridge': '缺 bridge.json', 'bridge-conflict': '配置冲突',
  'invalid-bridge': '配置有误', 'adapter-required': '待适配', 'invalid-runner-config': '客户端配置有误',
  'reference-mismatch': '客户端引用待迁移', configured: '已配置·待检查', callable: '已检查调用·待接入登记',
  complete: '接入完成', 'check-failed': '检查未通过', 'check-cancelled': '检查已取消'
};
const LAYER_LABEL = { l1: 'L1 能用', l2: 'L2 已认证', l3: 'L3 能力完整' };

function layerText(layer) {
  if (!layer) return '无日志';
  if (layer.status === 'achieved') return '按当前判据已达成';
  if (layer.status === 'stale-era') return layer.note || '旧口径读数在档，待按新判据重判';
  if (layer.status === 'incomplete') return `差 ${layer.pendingSoftware ?? '若干'} 项软件未绑定本体`;
  return '按当前判据尚未取得读数';
}

function Badge({ tone = 'neutral', children }) {
  return <span className={tone === 'neutral' ? 'inspector-badge' : `inspector-badge ${tone}`}>{children}</span>;
}

function Fact({ label, value }) {
  return (
    <div className="inspector-fact">
      <span className="inspector-fact-label">{label}</span>
      <span className="inspector-fact-value">{value}</span>
    </div>
  );
}

function Section({ title, children }) {
  return (
    <div className="inspector-section">
      {title ? <div className="inspector-subtitle">{title}</div> : null}
      {children}
    </div>
  );
}

function EmptyStateSlot() {
  // S1 P4：改用共享 EmptyState（terminal glyph + 30px headline + 15px muted 副标题），
  // 与命令面板空结果、全局搜索空结果同一套类名。
  return (
    <EmptyState
      title="未选择对象"
      text="在左侧点选一个 run、阶段节点或定义，或在上方选择平台 / 资源以查看详情。"
    />
  );
}

/** 语义状态字形：aria-hidden 图标 + 视觉隐藏文本（保住「已满足 / 未满足」的读屏语义）。 */
function StatusGlyph({ name }) {
  return (
    <>
      <Icon name={name} size={12} className="status-glyph" />
      <span className="visually-hidden">{STATUS_GLYPH_TEXT[name]}</span>
    </>
  );
}

/* ── Details ─────────────────────────────────────────────────────── */

function RunDetails({ selection, query }) {
  const { graph, view, ledgerEntry } = selection;
  const summary = useMemo(() => buildRunSummary({ graph, ledgerEntry }), [graph, ledgerEntry]);
  const stage = selection.kind === 'stage' ? (view?.nodes || []).find((node) => node.id === selection.stageId) || null : null;
  const pinned = useMemo(
    () => summary.resources.filter((row) => matchesQuery(query, row.key, row.version, row.resolvedFrom)),
    [summary.resources, query]
  );
  const events = useMemo(
    () => summary.events.filter((event) => matchesQuery(query, event.type, event.status, event.at, event.transactionId)),
    [summary.events, query]
  );
  return (
    <>
      <Section>
        <div className="inspector-heading">{summary.title}</div>
        <div className="inspector-badges">
          {summary.badges.map((badge) => <Badge key={badge.text} tone={badge.tone}>{badge.text}</Badge>)}
        </div>
        <div className="inspector-facts">
          {summary.rows.map((row) => <Fact key={row.label} label={row.label} value={row.value} />)}
        </div>
      </Section>
      {stage ? (
        <Section title="当前阶段">
          <div className="inspector-facts">
            <Fact label="阶段" value={stage.id} />
            <Fact label="状态" value={`${stage.statusLabel}${stage.inferred ? '（推断）' : ''}`} />
            <Fact label="尝试" value={`${stage.attempts} 次`} />
          </div>
        </Section>
      ) : null}
      <Section title="事件摘要">
        {events.length === 0 ? <div className="inspector-hint">没有匹配的事件。</div> : (
          <div className="inspector-list">
            {events.map((event, index) => (
              <div className="inspector-item" key={`${event.sequence ?? 'x'}:${event.at ?? ''}:${index}`}>
                <span className="inspector-item-name">{event.type || '未记录类型'} · {event.status || '未记录状态'}</span>
                <span className="inspector-item-meta">
                  #{event.sequence ?? '—'} · {event.at || '时间未记录'} · {event.sealed ? '已封条' : '未封条'}
                </span>
              </div>
            ))}
          </div>
        )}
      </Section>
      <Section title="钉版资源">
        {pinned.length === 0 ? <div className="inspector-hint">锁内没有匹配的资源行。</div> : (
          <div className="inspector-list">
            {pinned.map((row) => (
              <div className="inspector-item" key={row.key}>
                <span className="inspector-item-name">{row.key}</span>
                <span className="inspector-item-meta">{row.version || '无版本'} · 解析来源 {row.resolvedFrom}</span>
              </div>
            ))}
          </div>
        )}
      </Section>
    </>
  );
}

function DefinitionDetails({ selection, query }) {
  const view = selection.view;
  if (!view) return <div className="inspector-hint">定义图尚未载入。</div>;
  const roles = (view.roles || []).filter((role) => matchesQuery(query, role.name, role.agent, role.agentVersion, role.description));
  const gates = (view.gates || []).filter((gate) => matchesQuery(query, gate.stage, gate.gateId, gate.type, gate.schema));
  return (
    <>
      <Section>
        <div className="inspector-heading">{view.title}</div>
        <div className="inspector-badges">
          <Badge>{view.subtitle}</Badge>
          {view.agentVersionScope ? <Badge>agent 版本 = {view.agentVersionScope}</Badge> : null}
        </div>
        <div className="inspector-facts">
          <Fact label="来源" value={view.source || '未记录'} />
          <Fact label="规模" value={`阶段 ${view.counts.stages}（顶层 ${view.counts.topLevel}）· 并行组 ${view.counts.groups} · 门禁 ${view.counts.gates} · 角色 ${view.counts.roles}`} />
          {view.budget ? (
            <Fact
              label="编排预算"
              value={`单阶段 ${view.budget.perStage ?? '—'} · 整轮 ${view.budget.total ?? '—'} · 修复 ≤${view.budget.maxRepair ?? '—'} 轮 · 预警 ${view.budget.warnAtPercent ?? '—'}%`}
            />
          ) : null}
        </div>
      </Section>
      <Section title="角色 → agent 绑定">
        {roles.length === 0 ? <div className="inspector-hint">没有匹配的角色。</div> : (
          <div className="inspector-list">
            {roles.map((role) => (
              <div className="inspector-item" key={role.name}>
                <span className="inspector-item-name">
                  {role.name} → {role.agent || '（编排适配器）'}{role.agentVersion ? ` @${role.agentVersion}` : ''}
                </span>
                <span className="inspector-item-meta">
                  {role.canWrite ? '可写 workspace' : '只读'}{role.derived ? ' · 推导' : ''}{role.tools?.length ? ` · ${role.tools.join(' · ')}` : ''}
                </span>
                {role.description ? <span className="inspector-item-meta">{role.description}</span> : null}
              </div>
            ))}
          </div>
        )}
      </Section>
      <Section title="定义态门禁">
        {gates.length === 0 ? <div className="inspector-hint">没有匹配的门禁。</div> : (
          <div className="inspector-list">
            {gates.map((gate, index) => (
              <div className="inspector-item" key={`${gate.stage || gate.gateId || 'gate'}:${index}`}>
                <span className="inspector-item-name">{gate.stage || gate.gateId || '未命名门禁'}</span>
                <span className="inspector-item-meta">{gate.type || '类型未记录'}{gate.schema ? ` · ${gate.schema}` : ''}</span>
              </div>
            ))}
          </div>
        )}
      </Section>
    </>
  );
}

function PlatformDetails({ selection, api, workspace, inventory, query }) {
  const platform = useMemo(
    () => (inventory?.platforms || []).find((row) => row.id === selection.platformId) || null,
    [inventory, selection.platformId]
  );
  const [pins, setPins] = useState({ status: 'idle', data: null, error: null });
  const request = useRef(0);
  useEffect(() => {
    const version = ++request.current;
    if (!workspace || !selection.platformId) { setPins({ status: 'idle', data: null, error: null }); return undefined; }
    setPins({ status: 'loading', data: null, error: null });
    // 复用 platform:resource-versions（panels/platform-resource-versions.jsx 已在用的同一条只读通道）。
    api.readPlatformResourceVersions({ workspaceRoot: workspace, platformId: selection.platformId })
      .then((value) => { if (version === request.current) setPins({ status: 'loaded', data: value, error: null }); })
      .catch((error) => {
        if (version !== request.current) return;
        // 与 panels/platform-resource-versions.jsx:9 同口径：快速切换平台时 useSelectionApi 会以
        // STALE_TASK_RESULT 拒掉过期结果，那是「结果已作废」而不是读取失败，不该闪一条 role="alert"。
        if (error?.message === 'STALE_TASK_RESULT') return;
        setPins({ status: 'error', data: null, error: String(error?.message || error) });
      });
    return () => { request.current++; };
  }, [api, workspace, selection.platformId]);

  if (!platform) return <div className="inspector-hint">工作区清单里没有这个平台。</div>;
  const connection = platform.connection || {};
  const gaps = (connection.gaps || []).filter((gap) => matchesQuery(query, gap.id, gap.verdict, gap.reason, gap.remediation));
  const issues = (connection.issues || []).filter((issue) => matchesQuery(query, issue));
  const markers = (platform.markers || []).filter((marker) => matchesQuery(query, marker.label, marker.path));
  const rows = (pins.data?.rows || []).filter((row) => matchesQuery(query, row.repository, row.resourceId, row.effectiveVersion, row.resolvedFrom));
  const layers = ['l1', 'l2', 'l3'].map((key) => ({ key, layer: platform.threeLayer?.[key] || null }));
  return (
    <>
      <Section>
        <div className="inspector-heading">{platform.id}</div>
        <div className="inspector-badges">
          <Badge tone={connection.stage === 'complete' && platform.enabled !== false ? 'good' : 'warn'}>
            {PLATFORM_STAGE[connection.stage] || '发现配置·待自证'}{connection.evidenceFresh === false ? ' · 上次检查缓存' : ''}
          </Badge>
          {platform.enabled === false ? <Badge>已排除视图</Badge> : null}
        </div>
        <div className="inspector-facts">
          <Fact label="目录" value={platform.directoryRelative || '—'} />
          <Fact label="bridge" value={platform.bridgeLocation === 'legacy' ? '旧位置可读（标准位置为 <id>/bridge.json）' : '标准位置'} />
          <Fact label="上次检查" value={connection.checkedAt || '未检查'} />
          {platform.bridgeConflict ? <Fact label="冲突" value="两份 bridge.json 内容不同，管理台不会自动覆盖" /> : null}
        </div>
      </Section>
      <Section title="能力（三层接入读数）">
        <div className="inspector-list">
          {layers.map(({ key, layer }) => (
            <div className="inspector-item" key={key}>
              <span className="inspector-item-name">{LAYER_LABEL[key]}</span>
              <span className="inspector-item-meta">{layerText(layer)}</span>
            </div>
          ))}
        </div>
      </Section>
      <Section title="标记文件">
        {markers.length === 0 ? <div className="inspector-hint">没有匹配的标记文件。</div> : (
          <div className="inspector-badges">
            {markers.map((marker) => (
              <Badge key={marker.path} tone={marker.exists ? 'good' : 'warn'}><StatusGlyph name={marker.exists ? 'check' : 'cross'} /> {marker.label}</Badge>
            ))}
          </div>
        )}
      </Section>
      <Section title="检查问题与能力缺口">
        {issues.length === 0 && gaps.length === 0 ? <div className="inspector-hint">没有登记的问题或能力缺口。</div> : null}
        {issues.length > 0 ? (
          <div className="inspector-list">
            {issues.map((issue, index) => (
              <div className="inspector-item" key={`issue:${index}`}>
                <span className="inspector-item-meta">{issue}</span>
              </div>
            ))}
          </div>
        ) : null}
        {gaps.length > 0 ? (
          <div className="inspector-list">
            {gaps.map((gap) => (
              <div className="inspector-item" key={gap.id}>
                <span className="inspector-item-name">{gap.id} · {gap.verdict}</span>
                <span className="inspector-item-meta">{gap.reason || '原因未声明'}</span>
                <span className="inspector-item-meta">处置：{gap.remediation || '未声明，需要补充方案'}；成本 {gap.costMinutes ?? '未声明'} 分钟</span>
              </div>
            ))}
          </div>
        ) : null}
      </Section>
      <Section title="钉版（平台独立版本）">
        {pins.status === 'loading' ? <div className="inspector-hint" role="status">正在读取平台钉版……</div> : null}
        {pins.status === 'error' ? <div className="inspector-hint" role="alert">读取失败：{pins.error}</div> : null}
        {pins.status === 'loaded' ? (
          <div className="inspector-facts">
            <Fact label="bridge 哈希" value={shortHash(pins.data?.bridgeSha256, 16)} />
            <Fact label="范围" value={pins.data?.scope || '—'} />
          </div>
        ) : null}
        {pins.status === 'loaded' && rows.length === 0 ? <div className="inspector-hint">没有匹配的钉版行。</div> : null}
        {pins.status === 'loaded' && rows.length > 0 ? (
          <div className="inspector-list">
            {rows.map((row) => (
              <div className="inspector-item" key={`${row.repository}/${row.resourceId}`}>
                <span className="inspector-item-name">{row.repository}/{row.resourceId}</span>
                <span className="inspector-item-meta">
                  生效 {row.effectiveVersion}（{row.resolvedFrom === 'platform-local' ? '平台独立选择' : '共享默认'}）· 共享 {row.sharedVersion}
                  {row.pairedVersion ? ` · 配对锁定 ${row.pairedVersion}` : ''}
                </span>
              </div>
            ))}
          </div>
        ) : null}
      </Section>
    </>
  );
}

function ResourceDetails({ selection, resources, query }) {
  const resource = useMemo(
    () => (resources || []).find((row) => row.repository === selection.repository && row.resourceId === selection.resourceId) || null,
    [resources, selection.repository, selection.resourceId]
  );
  if (!resource) return <div className="inspector-hint">清单里没有这个资源指针。</div>;
  const versions = (resource.availableVersions || []).filter((version) => matchesQuery(query, version));
  return (
    <>
      <Section>
        <div className="inspector-heading">{resource.repository}/{resource.resourceId}</div>
        <div className="inspector-badges">
          <Badge tone={resource.valid ? 'good' : 'warn'}>{resource.valid ? '指针可读' : '指针有误'}</Badge>
          <Badge tone={resource.version === resource.latestStableVersion ? 'good' : 'neutral'}>
            {resource.version === resource.latestStableVersion ? '已是最新' : '可切换'}
          </Badge>
        </div>
        <div className="inspector-facts">
          <Fact label="共享默认" value={resource.version || '无'} />
          <Fact label="最新稳定版" value={resource.latestStableVersion || '无'} />
          <Fact label="指针路径" value={resource.path || '—'} />
          <Fact label="指针哈希" value={shortHash(resource.sha256, 16)} />
          {resource.error ? <Fact label="错误" value={resource.error} /> : null}
        </div>
      </Section>
      <Section title="已发布版本">
        {versions.length === 0 ? <div className="inspector-hint">没有匹配的版本。</div> : (
          <div className="inspector-badges">
            {versions.map((version) => <Badge key={version} tone={version === resource.version ? 'good' : 'neutral'}>{version}</Badge>)}
          </div>
        )}
      </Section>
    </>
  );
}

function DetailsTab({ selection, api, workspace, inventory, resources, query }) {
  if (selection.kind === 'run' || selection.kind === 'stage') return <RunDetails selection={selection} query={query} />;
  if (selection.kind === 'definition') return <DefinitionDetails selection={selection} query={query} />;
  if (selection.kind === 'platform') return <PlatformDetails selection={selection} api={api} workspace={workspace} inventory={inventory} query={query} />;
  if (selection.kind === 'resource') return <ResourceDetails selection={selection} resources={resources} query={query} />;
  // 未知 kind 以前返回 null，外层只在 !selection 时显示空态，于是这里留一块空白。
  // 统一走共享 EmptyState（与未选中同一套类名），不留空块。
  return (
    <EmptyState
      compact
      title="无法显示该对象"
      text={`检查器不认识「${selection.kind || '未声明类型'}」这一类选择；请在左侧重新选择 run、阶段、定义、平台或资源。`}
    />
  );
}

/* ── Gates ───────────────────────────────────────────────────────── */

function selectedNodes(selection) {
  if (!selection || !selection.view) return [];
  const nodes = selection.view.nodes || [];
  if (selection.kind === 'stage') return nodes.filter((node) => node.id === selection.stageId);
  if (selection.kind === 'run') return nodes;
  return [];
}

function GatesTab({ selection, query }) {
  const nodes = useMemo(() => selectedNodes(selection), [selection]);
  const split = useMemo(() => buildGateSplit(nodes), [nodes]);
  const declared = split.declared.filter((row) => matchesQuery(query, row.stageId, row.gateId, row.status));
  const actual = split.actual.filter((row) => matchesQuery(query, row.stageId, row.gateId, row.status, row.evidencePath));
  if (selection.kind === 'definition') {
    const gates = (selection.view?.gates || []).filter((gate) => matchesQuery(query, gate.stage, gate.gateId, gate.type, gate.schema));
    return (
      <Section title="定义态门禁（未执行）">
        {gates.length === 0 ? <div className="inspector-hint">没有匹配的门禁。</div> : (
          <div className="inspector-list">
            {gates.map((gate, index) => (
              <div className="inspector-item" key={`${gate.stage || gate.gateId || 'gate'}:${index}`}>
                <span className="inspector-item-name">{gate.stage || gate.gateId || '未命名门禁'}</span>
                <span className="inspector-item-meta">{gate.type || '类型未记录'}{gate.schema ? ` · ${gate.schema}` : ''}</span>
              </div>
            ))}
          </div>
        )}
      </Section>
    );
  }
  if (nodes.length === 0) return <div className="inspector-hint">该对象没有门禁数据。</div>;
  return (
    <Section>
      <div className="inspector-split">
        <div className="inspector-column">
          <div className="inspector-subtitle">声明门禁（{declared.length}）</div>
          {declared.length === 0 ? <div className="inspector-hint">锁内未声明门禁。</div> : (
            <div className="inspector-list">
              {declared.map((row, index) => (
                <div className="inspector-item" key={`${row.stageId}:${row.gateId}:${index}`}>
                  <span className="inspector-item-name">{row.gateId}</span>
                  <span className="inspector-item-meta">
                    阶段 {row.stageId} · {row.declaredOnly ? '声明但无记录' : `实际 ${row.status ?? '未记录'}`}
                  </span>
                  {row.declaredOnly ? <Badge tone="warn">declaredOnly</Badge> : null}
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="inspector-column">
          <div className="inspector-subtitle">实际门禁（{actual.length}）</div>
          {actual.length === 0 ? <div className="inspector-hint">state.json 里没有门禁记录。</div> : (
            <div className="inspector-list">
              {actual.map((row, index) => (
                <div className="inspector-item" key={`${row.stageId}:${row.gateId}:${row.attempt ?? 'x'}:${index}`}>
                  <span className="inspector-item-name">{row.gateId}</span>
                  <span className="inspector-item-meta">
                    阶段 {row.stageId} · 第 {row.attempt ?? '—'} 次 · {row.status ?? '未记录状态'}
                  </span>
                  <span className="inspector-item-meta">证据：{row.evidencePath || '无证据路径'}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </Section>
  );
}

/* ── Artifacts ───────────────────────────────────────────────────── */

function ArtifactsTab({ selection, api, workspace, query }) {
  const nodes = useMemo(() => selectedNodes(selection), [selection]);
  const rows = useMemo(
    () => buildArtifactRows(nodes).filter((row) => matchesQuery(query, row.stageId, row.path, row.sha256)),
    [nodes, query]
  );
  const [state, setState] = useState({ status: 'idle', key: null, data: null, error: null });
  const request = useRef(0);
  useEffect(() => {
    request.current += 1;
    setState({ status: 'idle', key: null, data: null, error: null });
  }, [selection]);
  const open = (row) => {
    const version = ++request.current;
    const key = `${row.stageId}:${row.attempt}:${row.path}`;
    setState({ status: 'loading', key, data: null, error: null });
    // 复用 runs:artifact（src/domains/runs/run-artifact.mjs：realpath 越界防护 + 2MB 上限都在服务端）。
    api.readRunArtifact({ workspaceRoot: workspace, platformId: selection.platformId, runId: selection.runId, stageId: row.stageId, attempt: row.attempt })
      .then((value) => { if (version === request.current) setState({ status: 'loaded', key, data: value, error: null }); })
      .catch((error) => { if (version === request.current) setState({ status: 'error', key, data: null, error: String(error?.message || error) }); });
  };
  if (selection.kind !== 'run' && selection.kind !== 'stage') {
    return <div className="inspector-hint">该对象没有运行产物；产物只在 run 的阶段上产生。</div>;
  }
  return (
    <>
      <Section title={`阶段产物（${rows.length}）`}>
        {rows.length === 0 ? <div className="inspector-hint">没有匹配的产物。</div> : (
          <div className="inspector-list">
            {rows.map((row) => {
              const key = `${row.stageId}:${row.attempt}:${row.path}`;
              return (
                <div className="inspector-item" key={key}>
                  <span className="inspector-item-name">{row.path}</span>
                  <span className="inspector-item-meta">
                    阶段 {row.stageId} · 第 {row.attempt} 次 · {row.size ?? '—'} 字节 · sha256 {shortHash(row.sha256, 16)}
                  </span>
                  <button type="button" className="inspector-link" onClick={() => open(row)}>读取内容</button>
                </div>
              );
            })}
          </div>
        )}
      </Section>
      {state.status === 'loading' ? <div className="inspector-hint" role="status">正在读取产物……</div> : null}
      {state.status === 'error' ? <div className="inspector-hint" role="alert">读取失败：{state.error}</div> : null}
      {state.status === 'loaded' && state.data ? (
        <Section title="产物内容">
          <div className="inspector-item-meta">
            {state.data.path} · {state.data.size} 字节 · sha256 {shortHash(state.data.sha256, 16)}
            {state.data.truncated ? ' · 超过 2MB，仅元数据' : ''}
          </div>
          {state.data.text ? <pre className="inspector-pre">{state.data.text}</pre> : null}
        </Section>
      ) : null}
    </>
  );
}

/* ── Audit ───────────────────────────────────────────────────────── */

function AuditTab({ api, workspace, query }) {
  const [state, setState] = useState({ status: 'idle', audit: null, book: null, error: null });
  const request = useRef(0);
  const load = useCallback(() => {
    const version = ++request.current;
    if (!workspace) { setState({ status: 'idle', audit: null, book: null, error: null }); return; }
    setState((current) => ({ ...current, status: 'loading', error: null }));
    // 复用 audit:events 与 defects:read（panels/audit.jsx 与 panels/governance.jsx 已在用的两条只读通道）。
    Promise.all([
      api.readAuditEvents({ limit: 50, workspaceRoot: workspace, verifyCheckpoints: true }),
      api.readDefectBook(workspace)
    ])
      .then(([audit, book]) => { if (version === request.current) setState({ status: 'loaded', audit, book, error: null }); })
      .catch((error) => { if (version === request.current) setState({ status: 'error', audit: null, book: null, error: String(error?.message || error) }); });
  }, [api, workspace]);
  useEffect(() => { load(); return () => { request.current++; }; }, [load]);

  if (state.status === 'loading' && !state.audit) return <div className="inspector-hint" role="status">正在读取审计与缺陷簿……</div>;
  if (state.status === 'error') return <div className="inspector-hint" role="alert">读取失败：{state.error}</div>;
  const audit = state.audit;
  const book = state.book;
  const events = (audit?.events || []).slice().reverse().filter((event) => matchesQuery(query, event.action, event.status, event.target, event.planId, event.operationId));
  const unverified = (book?.rows || []).filter((row) => row.status === 'unverified-registration' && matchesQuery(query, row.id, row.title, row.location));
  // 三态徽标：只有 audit.ok === false 才算「发现待核对问题」。
  // src/domains/audit/audit.mjs 在 !report.present 时提前 return，report.ok 是 undefined；
  // 旧写法 `audit?.ok ? good : warn` 会把「本机无审计记录」误报成待核对问题（panels/audit.jsx:20-21 用
  // `audit && !audit.present` 挡住了，检查器这边没有）。undefined 一律落到 neutral。
  const auditBadge = !audit
    ? { tone: 'neutral', text: '未读取' }
    : audit.ok === true
      ? { tone: 'good', text: '结构与封条未发现不一致' }
      : audit.ok === false
        ? { tone: 'warn', text: '发现待核对问题' }
        : { tone: 'neutral', text: audit.present ? '尚未取得核对结论' : '尚无本机审计记录' };
  return (
    <>
      <Section title="事件流">
        <div className="inspector-badges">
          <Badge tone={auditBadge.tone}>{auditBadge.text}</Badge>
          <button type="button" className="inspector-link" onClick={load} disabled={!workspace}>刷新</button>
        </div>
        {audit ? (
          <div className="inspector-facts">
            <Fact label="事件" value={`全部 ${audit.totalEvents} 条 · 本工作区 ${audit.matchedEvents} 条 · 显示最近 ${audit.events.length} 条`} />
            <Fact label="完整性" value={`坏 JSON ${audit.corruptLines} · 非事件 ${audit.invalidEvents} · 封条不符 ${audit.integrity.mismatches} · checkpoint 问题 ${audit.integrity.checkpointProblems}`} />
            <Fact label="历史" value={`未封条 ${audit.integrity.legacyUnsealed} · 未记时间 ${audit.integrity.missingTimestamps}`} />
          </div>
        ) : null}
        {audit && !audit.present ? <div className="inspector-hint">尚无本机审计记录。</div> : null}
        {events.length > 0 ? (
          <div className="inspector-list">
            {events.map((event, index) => (
              <div className="inspector-item" key={`${event.transactionId || 'legacy'}:${event.occurredAt || ''}:${index}`}>
                <span className="inspector-item-name">{event.action}</span>
                <span className="inspector-item-meta">
                  {AUDIT_STATUS[event.status] || event.status} · {event.occurredAt || '时间未记录'} · {event.target || '未记录目标'}
                </span>
                <span className="inspector-item-meta">计划 {event.planId || '未记录'} · 操作 {event.operationId || '历史未关联'}</span>
              </div>
            ))}
          </div>
        ) : null}
      </Section>
      <Section title="缺口登记（unverified-registration）">
        {!book || !book.present ? <div className="inspector-hint">缺陷状态簿不可读。</div> : null}
        {book && book.corrupt ? <div className="inspector-hint">缺陷簿不是合法 JSON。</div> : null}
        {book && book.present && !book.corrupt ? (
          <>
            <div className="inspector-facts">
              <Fact label="登记" value={`共 ${book.total} 条 · unverified-registration ${book.counts['unverified-registration'] || 0} 条`} />
              <Fact label="簿哈希" value={`${shortHash(book.sha256, 16)} · 生成于 ${book.generatedAt || '未记录'}`} />
            </div>
            {unverified.length === 0 ? <div className="inspector-hint">没有未验证登记项。</div> : (
              <div className="inspector-list">
                {unverified.map((row) => (
                  <div className="inspector-item" key={row.id || row.title}>
                    <span className="inspector-item-name">{row.id}</span>
                    <span className="inspector-item-meta">{row.title || '无标题'}{row.location ? ` · ${row.location}` : ''}</span>
                  </div>
                ))}
              </div>
            )}
          </>
        ) : null}
      </Section>
    </>
  );
}

/* ── 外壳 ────────────────────────────────────────────────────────── */

export function InspectorPanel({ api, workspace, selection, setSelection, inventory, resources }) {
  const [tab, setTab] = useState('details');
  const [query, setQuery] = useState('');
  const platforms = useMemo(() => inventory?.platforms || [], [inventory]);
  const resourceRows = useMemo(() => resources || [], [resources]);
  const objectValue = selection?.kind === 'platform'
    ? `platform:${selection.platformId}`
    : selection?.kind === 'resource' ? `resource:${selection.repository}/${selection.resourceId}` : '';
  const onObjectChange = (event) => {
    const value = event.target.value;
    if (!value) { setSelection(null); return; }
    if (value.startsWith('platform:')) { setSelection({ kind: 'platform', platformId: value.slice('platform:'.length) }); return; }
    const rest = value.slice('resource:'.length);
    const cut = rest.indexOf('/');
    setSelection({ kind: 'resource', repository: rest.slice(0, cut), resourceId: rest.slice(cut + 1) });
  };
  const needsSelection = tab !== 'audit';
  return (
    <div className="inspector-frame">
      <div className="inspector-head">
        <div className="inspector-title">检查器</div>
        <input
          className="inspector-search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索运行 / 资源 / 平台"
          aria-label="过滤当前页签已加载的内容"
        />
      </div>
      <div className="inspector-cards" role="group" aria-label="检查器页签">
        {INSPECTOR_TABS.map((entry) => (
          <button
            key={entry.id}
            type="button"
            className={tab === entry.id ? 'inspector-card active' : 'inspector-card'}
            aria-pressed={tab === entry.id}
            onClick={() => setTab(entry.id)}
          >
            <Icon name={entry.icon} className="inspector-card-glyph" />
            <span className="inspector-card-title">{entry.title}</span>
            <span className="inspector-card-text">{entry.description}</span>
          </button>
        ))}
      </div>
      <div className="inspector-body" role="region" aria-label="检查器内容" tabIndex={0}>
        <label className="inspector-object">
          <span className="inspector-object-label">检查对象</span>
          <select value={objectValue} onChange={onObjectChange} aria-label="选择检查对象">
            <option value="">由左侧面板选择（run / 阶段 / 定义）</option>
            {platforms.length > 0 ? (
              <optgroup label="平台">
                {platforms.map((row) => <option key={row.id} value={`platform:${row.id}`}>{row.id}</option>)}
              </optgroup>
            ) : null}
            {resourceRows.length > 0 ? (
              <optgroup label="资源">
                {resourceRows.map((row) => (
                  <option key={`${row.repository}/${row.resourceId}`} value={`resource:${row.repository}/${row.resourceId}`}>
                    {row.repository}/{row.resourceId} · {row.version || '无 current'}
                  </option>
                ))}
              </optgroup>
            ) : null}
          </select>
        </label>
        {needsSelection && !selection ? <EmptyStateSlot /> : null}
        {tab === 'details' && selection ? (
          <DetailsTab selection={selection} api={api} workspace={workspace} inventory={inventory} resources={resourceRows} query={query} />
        ) : null}
        {tab === 'gates' && selection ? <GatesTab selection={selection} query={query} /> : null}
        {tab === 'artifacts' && selection ? <ArtifactsTab selection={selection} api={api} workspace={workspace} query={query} /> : null}
        {tab === 'audit' ? <AuditTab api={api} workspace={workspace} query={query} /> : null}
      </div>
    </div>
  );
}
