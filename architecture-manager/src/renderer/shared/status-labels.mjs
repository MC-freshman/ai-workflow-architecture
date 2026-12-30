// Shared UI display label dictionaries (D-202 / D202-13, single source across Inspector and panels).
export const AUDIT_STATUS = {
  started: '开始执行',
  completed: '执行返回',
  applied: '已应用',
  'already-applied': '重复确认，未重复执行',
  blocked: '被拒绝',
  failed: '执行失败',
  cancelled: '已取消'
};

export const PLATFORM_STAGE = {
  'missing-directory': '缺平台目录',
  'missing-bridge': '缺 bridge.json',
  'bridge-conflict': '配置冲突',
  'invalid-bridge': '配置有误',
  'adapter-required': '待适配',
  'invalid-runner-config': '客户端配置有误',
  'reference-mismatch': '客户端引用待迁移',
  configured: '已配置·待检查',
  callable: '已检查调用·待接入登记',
  complete: '接入完成',
  'check-failed': '检查未通过',
  'check-cancelled': '检查已取消'
};

export const LAYER_LABEL = {
  l1: 'L1 能用',
  l2: 'L2 已认证',
  l3: 'L3 能力完整'
};
