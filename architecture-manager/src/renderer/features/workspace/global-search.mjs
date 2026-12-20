// S1 P4：全局搜索的只读聚合（无 DOM、无数据获取、零新增 IPC）。
// 输入全部来自外壳层 model 已经拿到的三份数据：
//   · model.resources          —— 三仓 current.json 指针摘要（repository / resourceId / version / latestStableVersion）
//   · model.inventory.platforms —— 平台目录与 bridge 标记摘要
//   · model.documentSummaries   —— 架构文档摘要（path / kind / bytes / checklist / completionPercent）
// 本文件只做筛选与排版，不发起任何查询；点击结果后的动作（切视图 + 选中对象）由调用方决定。
// 注意：本文件不得出现裸颜色字面量（src/renderer 下除 styles/tokens.css 外禁止十六进制 / rgba / hsl）。

/** 每一类最多列出的条数：避免某一类把其它类挤掉。 */
export const GLOBAL_SEARCH_LIMIT = 6;

const text = (value) => String(value ?? '').trim();

function platformEntries(platforms) {
  const rows = [];
  for (const platform of platforms) {
    const id = text(platform?.id);
    if (!id) continue;
    const parts = [text(platform.directoryRelative), platform.enabled === false ? '已排除视图' : ''].filter(Boolean);
    rows.push({
      key: `platform:${id}`,
      kind: 'platform',
      group: '平台',
      label: id,
      description: parts.join(' · '),
      view: 'platform',
      selection: { kind: 'platform', platformId: id }
    });
  }
  return rows;
}

function resourceEntries(resources) {
  const rows = [];
  for (const resource of resources) {
    const repository = text(resource?.repository);
    const resourceId = text(resource?.resourceId);
    if (!repository || !resourceId) continue;
    const parts = [
      resource.version ? `当前 ${resource.version}` : '无 current',
      resource.latestStableVersion ? `最新稳定 ${resource.latestStableVersion}` : '',
      resource.valid === false ? '指针有误' : ''
    ].filter(Boolean);
    rows.push({
      key: `resource:${repository}/${resourceId}`,
      kind: 'resource',
      group: '资源',
      label: `${repository}/${resourceId}`,
      description: parts.join(' · '),
      view: 'resources',
      selection: { kind: 'resource', repository, resourceId }
    });
  }
  return rows;
}

function documentEntries(documents) {
  const rows = [];
  for (const document of documents) {
    const path = text(document?.path);
    if (!path) continue;
    const parts = [];
    if (Number.isFinite(document.completionPercent)) parts.push(`完成度 ${document.completionPercent}%`);
    else if (Number.isFinite(document.bytes)) parts.push(`${document.bytes} 字节`);
    if (Array.isArray(document.pItems) && document.pItems.length > 0) parts.push(`${document.pItems.length} 个 P 项`);
    rows.push({
      key: `document:${path}`,
      kind: 'document',
      group: '文档',
      label: path,
      description: parts.join(' · '),
      view: 'documents',
      path,
      selection: null
    });
  }
  return rows;
}

/**
 * 聚合三类只读条目（**全量**，不截断）。顺序固定为 平台 → 资源 → 文档（与导航分组顺序一致）。
 * 截断是输出阶段的事，见 filterGlobalSearchEntries —— 在构建阶段截断会让语料不可达（评审 d-0001）。
 * @param {{resources?: Array, platforms?: Array, documents?: Array}} input
 */
export function buildGlobalSearchEntries({ resources = [], platforms = [], documents = [] } = {}) {
  return [
    ...platformEntries(platforms),
    ...resourceEntries(resources),
    ...documentEntries(documents)
  ];
}

/**
 * 按查询词过滤后再按类截断（真正的输出上限）。
 * 之前的实现把 GLOBAL_SEARCH_LIMIT 当「扫描上限」用在 build 阶段，
 * 导致每类只有目录序前 6 条可被搜索到（281 条语料只暴露 18 条，覆盖率 6.4%）。
 * 现在改为：全量构建 → 过滤 → 每类取前 limit 条。
 * @param {Array} entries buildGlobalSearchEntries 的输出
 * @param {string} query 用户输入
 * @param {{limit?: number}} options 每类输出上限（默认 GLOBAL_SEARCH_LIMIT）
 */
export function filterGlobalSearchEntries(entries, query, { limit = GLOBAL_SEARCH_LIMIT } = {}) {
  const needle = text(query).toLowerCase();
  if (!needle) return [];
  const perGroup = new Map();
  const kept = [];
  for (const entry of entries) {
    const haystack = `${entry.label} ${entry.group} ${entry.description}`.toLowerCase();
    if (!haystack.includes(needle)) continue;
    const used = perGroup.get(entry.group) || 0;
    if (used >= limit) continue;
    perGroup.set(entry.group, used + 1);
    kept.push(entry);
  }
  return kept;
}
