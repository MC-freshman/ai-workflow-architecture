# xmind-mcp 1.0.0

面向 XMind 思维导图的功能完整型 MCP Server（stdio / JSON-RPC 2.0）。
既能**读写本机 `.xmind`**，也能**联网搜索、查看别人公开的导图成果**。

针对本机实际安装做了向下兼容：机器上装的是 **XMind 8（2018，Eclipse/Java，只读 `content.xml`）**，
因此默认导出的 `.xmind` 是 **双兼容包**——同时含真实 `content.json` 与真实 `content.xml`，
新版 XMind 与本机 XMind 8 都能直接打开。

> XMind 官方目前也提供 MCP / CLI，但面向其云端 workspace 与新版客户端，本机 XMind 8 用不上，故自建此套。

---

## 1. 能力总览（41 个工具）

| 分组 | 工具 | 说明 |
|---|---|---|
| **文件与会话** | `xmind_open` `xmind_create` `xmind_save` `xmind_close` `xmind_list_docs` `xmind_info` `xmind_validate` | 打开/新建/保存/校验；`open` 返回 `docId`，后续编辑都基于它 |
| **画布** | `xmind_list_sheets` `xmind_add_sheet` `xmind_rename_sheet` `xmind_delete_sheet` | 多画布管理 |
| **主题编辑** | `xmind_get_topic` `xmind_add_topic` `xmind_update_topic` `xmind_delete_topic` `xmind_move_topic` `xmind_copy_topic` | 增删改查移动复制，支持嵌套子树、防环 |
| **导图元素** | `xmind_add_relationship` `xmind_add_boundary` `xmind_add_summary` `xmind_remove_relation` | 关联线 / 外框 / 摘要 |
| **查询统计** | `xmind_find` `xmind_outline` `xmind_stats` `xmind_diff` `xmind_merge` `xmind_batch` | 全文/正则搜索、大纲、统计、结构比对、合并、批量操作 |
| **导入导出** | `xmind_import` `xmind_export` `xmind_convert_format` | 9 种格式 + 3 种包格式 |
| **本机联动** | `xmind_locate` `xmind_launch` `xmind_scan_local` | 探测 XMind 安装、一键打开、扫描本机导图 |
| **联网检索** | `xmind_gallery_search` `xmind_gallery_detail` `xmind_gallery_download` `xmind_templates_search` `xmind_github_search` `xmind_web_search` `xmind_fetch_url` `xmind_search_all` | 官方图库 / 模板市集 / GitHub / 网页 / 任意 URL / 聚合 |
| **MCP 附加** | resources（文档大纲、Markdown、JSON、工具清单、格式清单）、prompts（头脑风暴 / 总结导图 / 联网调研） | 通过 `resources/*`、`prompts/*` 使用 |

**导入格式**：Markdown、缩进大纲、OPML、FreeMind `.mm`、CSV、JSON
**导出格式**：Markdown、缩进大纲、OPML、FreeMind `.mm`、CSV、Mermaid、HTML（可折叠）、SVG（可视化）、JSON
**包格式**：`both`（默认，双兼容）、`modern`（仅 `content.json`）、`xmind8`（仅 `content.xml` + `META-INF/manifest.xml`）

---

## 2. 接入 WorkBuddy / 任意 MCP 客户端

`~/.workbuddy/mcp.json`（Windows 实际路径 `<local-user-path>

```json
{
  "mcpServers": {
    "xmind-mcp": {
      "command": "node",
      "args": ["E:/ai/software/xmind-mcp/versions/1.0.0/server.mjs"],
      "env": {
        "XMIND_EXE": "E:/电子取证软件/软件包/02 常用软件工具/07 流程图工具/Xmind/XMind/XMind.exe"
      }
    }
  }
}
```

写入后需在客户端的自定义连接器页面点「信任 / Trust」才会生效。
默认导出/下载目录是 `<local-user-path> `software/` 共享仓）；
联网默认从环境继承 `HTTPS_PROXY` / `HTTP_PROXY`（代理端口每次会变，**不要写死在配置里**）；
若需单独指定可用 `XMIND_PROXY` 或 `XMIND_WORKDIR`。

依赖已随目录安装（`npm install`，Node ≥ 20）。若换了机器：

```bash
cd E:/ai/software/xmind-mcp/versions/1.0.0
npm install --no-audit --no-fund
node selftest/selftest.mjs            # 离线 29 项
node selftest/selftest.mjs --online   # 再加 10 项真实联网
```

---

## 3. 快速上手

### 3.1 读一份本机导图
```
xmind_open(path="D:/地图/项目.xmind", view="outline")
```
`view` 可选 `summary | tree | outline | flat | stats | json`。返回 `docId` 供后续编辑。

### 3.2 从大纲新建并落盘
```
xmind_create(
  path="D:/地图/学习计划.xmind",
  content="# 2026 学习计划\n## 前端\n- TypeScript\n- 构建工具\n## 后端\n- Node\n> 每周复盘",
  contentFormat="markdown",
  format="both"
)
```
`> ` 行会变成该主题的**备注**。

### 3.3 编辑并保存（主题引用语法）
```
xmind_add_topic(docId="<id>", parent="", topic={title:"风险", children:["进度","资源"]})
xmind_update_topic(docId="<id>", ref="/风险/进度", patch={notes:"需两周", labels:["高"], markers:["priority-1"]})
xmind_add_relationship(docId="<id>", from="前端", to="后端", title="共用类型定义")
xmind_save(docId="<id>")
```

`ref` 四种写法：

| 写法 | 含义 |
|---|---|
| `#<id>` / `id:<id>` | 按 id 精确定位 |
| `@0.2.1` | 从根算起的索引路径（`@` 或 `@0` 指根） |
| `/中心主题/分支/子项` | 按标题路径 |
| `进度` | 按标题（先精确、后模糊，忽略大小写） |
| `""` | 根主题（`parent` 默认值） |

编辑类工具支持 `autoSave: true` 一步写回；否则显式 `xmind_save`（原子替换 + 可选 `.bak`）。

### 3.4 导出 / 可视化
```
xmind_export(docId="<id>", to="html", output="D:/地图/项目.html")
xmind_export(docId="<id>", to="svg",  output="D:/地图/项目.svg")
xmind_export(docId="<id>", to="mermaid")     # 不写盘，直接返回文本
```

### 3.5 联网查看别人的成果（重点）
```
xmind_gallery_search(query="python", lang="zh", limit=10)     # XMind 官方图库
xmind_gallery_detail(id="KgzGXC")                            # 作者/浏览量/预览图/描述
xmind_templates_search(query="roadmap", limit=10)            # 模板市集（3.3 万+ 公开模板）
xmind_github_search(query="xmind", deep=true)                # GitHub 上的公开 .xmind
xmind_fetch_url(url="<上一步返回的 rawUrl>")                  # 下载并直接解析成中文大纲
xmind_search_all(query="机器学习", limit=8)                   # 四源聚合一次搜全
```

**已验证的真实闭环**：`xmind_github_search(deep=true)` 找到 `bit4woo/code2sec.com` 里的公开 `.xmind`
→ 把 `rawUrl` 交给 `xmind_fetch_url` → 自动改走 GitHub contents API（raw 域名常被代理挡）
→ 得到 1,008,579 字节的 **XMind 8 XML 真实文件** → 解析出大纲：
`CSP | 基础 | CSP其实是白名单机制 | 也就是说：指令的值是允许的内容…`

---

## 4. 联网数据源：实测结论与诚实局限

2026-11-08 在本机代理环境下逐条实测：

| 来源 | 端点 | 实测 | 能拿到什么 |
|---|---|---|---|
| XMind 官方图库 | `xmind.app/_api/share/maps` | ✅ 200 JSON | 标题、作者、描述、浏览量、下载量、语言、预览图、fileUrl |
| 图库单条 | `xmind.app/_api/share/maps/<id>` | ✅ 200 JSON | 单作品完整记录（无需翻全库） |
| 模板市集 | `templates.xmind.com/sitemap_index.xml` → `__sitemap__/templates-0.xml` | ✅ 200，33,981 条 | 全量公开模板 URL、分类清单 |
| 模板详情 | `templates.xmind.com/templates/<slug>` | ✅ 200 SSR | 标题、描述、预览图（详情页不含导图节点数据） |
| GitHub | `api.github.com/search/repositories` + `/git/trees` + `/contents` | ✅ 200 | 仓库、`.xmind` 文件列表、原始字节 |
| 网页搜索 | Bing → DuckDuckGo → Google → 百度 | ✅ Bing 首选可用 | 案例、教程、下载页链接 |
| **图库原文件下载** | `share.xmind.app/files/*`、`xmindshare.xmind.com/files/*` | ❌ **403 / 404** | XMind 已把图库迁移到模板市集，原 `.xmind` 不再公开直链 |

**局限说明（不粉饰）**：`xmind_gallery_download` 会真实尝试所有候选地址；在当前站点策略下会返回
`GALLERY_ORIGINAL_FILE_UNAVAILABLE`，并附该作品的预览图/详情链接与 4 条可替代路径，
而不是伪造一个成功结果。要看**内容**请用 GitHub / 直链通道（`xmind_fetch_url`），
要看**作品信息**请用 `xmind_gallery_detail` / `xmind_templates_search`。

另外：GitHub 匿名 `search/code` 返回 401，需设置 `GITHUB_TOKEN` 才启用代码级检索；
`search/repositories` 与 `deep=true` 的文件树展开匿名即可用（注意 60 次/小时限速）。

---

## 5. 环境变量

| 变量 | 默认 | 用途 |
|---|---|---|
| `XMIND_WORKDIR` | `~/Documents/xmind-mcp` | 默认导出 / 下载目录 |
| `XMIND_EXE` | 自动探测 | 显式指定 XMind.exe 路径 |
| `XMIND_PROXY` / `HTTPS_PROXY` | 自动继承 | 联网代理（`undici ProxyAgent`） |
| `GITHUB_TOKEN` | 无 | 启用 GitHub 代码搜索、提高限速 |
| `XMIND_MAX_DOWNLOAD_BYTES` | 32 MiB | 单次下载大小上限 |
| `XMIND_ALLOW_PRIVATE_NETWORK` | 0 | 置 1 才允许抓取内网/回环地址（SSRF 防护） |
| `XMIND_ALLOW_PROTECTED_WRITE` | 0 | 置 1 才允许写入系统目录 |
| `XMIND_AUTO_SAVE_EXPORT` | 0 | 置 1 时 `xmind_export` 未给 output 也自动落盘 |

**安全**：stdout 严格只走 JSON-RPC（所有日志写 stderr）；写路径拒绝 `C:\Windows`、`Program Files` 等；
抓取 URL 默认拒绝 `127.* / 10.* / 192.168.* / 169.254.* / ::1 / *.local`；下载有硬字节上限。

---

## 6. 配方文件

| 文件 | 作用 |
|---|---|
| `../current.json` | `ai-software-pointer/v1` 版本指针 |
| `manifest.json` | `ai-software/v1`，`kind: mcp-stdio`，逐工具 capability 与调用契约 |
| `capabilities.snapshot.json` | 运行时 `tools/list` 自证的能力面快照 + digest |
| `schemas/*.input.json` | 每个工具的 JSON Schema（由 `tools/list` 生成） |
| `SOURCE.json` | 来源与依赖登记 |
| `SHA256SUMS` | 逐文件哈希（不含 `node_modules/`） |
| `recipes/windows.json` | Windows 启动配方 |
| `selftest/selftest.mjs` | 离线 + 在线自检 |

`node_modules/` 是本机 `npm install` 产物，属运行依赖不入库、不计入 `SHA256SUMS`；
换机按第 2 节重装即可。

---

## 7. 目录结构

```
xmind-mcp/
├── current.json
└── versions/1.0.0/
    ├── server.mjs              # MCP 入口（stdio）
    ├── package.json / package-lock.json
    ├── README.md  manifest.json  capabilities.snapshot.json  SOURCE.json  SHA256SUMS
    ├── lib/
    │   ├── util.mjs            # 日志/错误/路径/原子写/代理 HTTP/SSRF 防护
    │   ├── model.mjs           # 统一模型、引用解析、增删改查、搜索、diff/merge
    │   ├── xmind.mjs           # ZIP 包读写、content.json ↔ content.xml、校验
    │   ├── convert.mjs         # 6 种导入 / 9 种导出、HTML→大纲、SVG 渲染
    │   ├── online.mjs          # 图库/模板/GitHub/网页/URL/聚合
    │   └── local.mjs           # 本机 XMind 探测、启动、扫描
    ├── schemas/  selftest/  recipes/
    └── node_modules/           # 本机安装产物（不入库）
```
