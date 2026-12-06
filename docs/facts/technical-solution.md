# 技术方案与整体架构

> 状态说明：本文档为本项目技术选型、系统架构、`src/` 目录职责、核心数据流、访问鉴权及跨天规则的唯一责任文档，全部内容均已由用户确认。
> - 产品背景与角色定义引用 [产品概述](./产品概述.md)。
> - 用户故事与优先级引用 [用户故事与优先级](./user-stories.md)。
> - 产品功能定义引用 [产品功能清单](./product-functions.md)。
> - 页面划分与交互路径引用 [页面结构与关键使用路径](./page-structure.md)。
> - 数据库表结构、索引与事务边界引用 [数据库结构设计](./database-schema.md)。

## 1. 运行规模与关键约束前提

- **使用规模**：单家庭自用（家长电脑/手机 + 1 台孩子希沃学习机平板，并发极低，每日约十余条作业及若干微信配图）。
- **服务器环境**：百元级/年公网轻量云服务器（典型规格 2核 2G 内存、40G+ SSD），需严控常驻进程内存以避免 OOM。
- **跨网与 HTTPS 硬约束**：家长在公司与孩子在家跨公网同步数据；希沃平板浏览器调用麦克风录音（`FN-006`）强制要求 `https://` 安全上下文，不可使用裸 `http://公网IP`。

## 2. 已确认技术选型及理由

| 维度 | 已确认选型 | 选型理由与配合方式 | 官方参考来源 |
| --- | --- | --- | --- |
| **前端技术栈** | `Vue 3 (3.5.x)` + `TypeScript` + `Vite` + `Tailwind CSS` | 一套前端代码按路由拆分 `/parent`（适配桌面粘贴与手机竖屏）与 `/kid`（适配希沃平板大触控、原生 `MediaRecorder` 录音与 `<audio>` 播放）；`vite build` 编译为纯静态资源，生产环境零 Node.js 内存开销。 | [Vue Releases](https://vuejs.org/about/releases.html)、[Vite Docs](https://vite.dev/) |
| **后端技术栈** | `Python 3.12` + `FastAPI` + `SQLAlchemy 2.0` | 单进程常驻内存仅约 70MB～110MB，内置 `sqlite3`，自带 Pydantic 强类型 DTO 校验；与大模型结构化解析、音频流转写与合成生态天然契合，代码简明易维护（含 AI 辅助演进）。 | [Python Versions Lifecycle](https://devguide.python.org/versions/) |
| **数据与文件存储** | `SQLite 3（WAL 模式）` + `宿主机独立持久化目录 (/data)` | 零独立数据库进程内存、零额外费用，支持完整 ACID 事务、外键与复合索引；开启 `WAL` 后读写并发互不阻塞，配合 `busy_timeout` 避免锁冲突；作业原图与内容哈希 TTS 音频缓存在宿主机 `/data` 目录集中落盘，备份迁移极简。 | [SQLite Write-Ahead Logging](https://www.sqlite.org/wal.html) |
| **外部 AI 与语音服务** | **可插拔 Provider 适配层** + 默认接入 **阿里云百炼（DashScope）**：`Qwen-VL` + `Paraformer/SenseVoice` + `CosyVoice`（内置 `AI_PROVIDER=mock` 无 Key 本机开发模式 + 前端 `window.speechSynthesis` 离线降级） | 单一账号与 `API_KEY` 一站式覆盖中文板书/截图多模态解析（`FN-001`）、儿童语音识别 ASR（`FN-006`）与自然语音合成 TTS（`FN-005`/`FN-006`），纯按量付费（单家庭月均约数元人民币）；**所有接口地址、密钥、模型名、音色均通过环境变量配置注入，内置 `mock` 模式支持无 Key 本机开发与自动化验收，随时通过 `.env` 切换真实百炼或兼容 OpenAI 协议服务商，严禁硬编码写死**。 | [阿里云百炼文档中心](https://help.aliyun.com/zh/model-studio/) |
| **部署与自动 HTTPS** | `Docker Compose` + `Caddy 2` | 编排 `Caddy 2` 网关容器与 `App` 应用容器；域名解析至云服务器后，Caddy 自动向 Let's Encrypt 申请并续期免费受信任 TLS 证书，零人工运维解锁平板浏览器麦克风权限（香港轻量云免备案即用，内地轻量云配合备案域名使用，代码与部署完全一致）。 | [Caddy Automatic HTTPS](https://caddyserver.com/docs/automatic-https) |
| **双端访问鉴权** | `环境变量口令/Token` + `HttpOnly 长效签名 Cookie` | 免除厚重用户表：家长端密码验证签发 30 天签名 Cookie（含错误限流）；孩子平板通过一次性专属 Token 链接/二维码激活签发 365 天设备签名 Cookie，日常免密直达且严防外网爬虫盗刷 AI 额度或窥探隐私。 | — |

## 3. 系统整体架构与组件职责

```text
[家长电脑/手机浏览器]                         [女儿希沃学习机平板浏览器]
  (/parent: PG-03/04)                           (/kid: PG-01/02)
         │ HTTPS (JSON / Multipart 图文)               │ HTTPS (JSON / 录音上传 / 图片与音频流)
         └──────────────────────┬──────────────────────┘
                                ▼
               ┌─────────────────────────────────┐
               │   Caddy 2 容器 (80/443 公网入口)  │ ── 自动签发/续期 Let's Encrypt 证书
               └────────────────┬────────────────┘    静态资源分发 + API 反向代理 + 请求体大小限制
                                │ 容器内网 HTTP
                                ▼
               ┌─────────────────────────────────┐
               │   App 容器 (FastAPI + 静态前端)   │
               │  ├─ 1. 鉴权守卫层 (角色 Cookie)   │
               │  ├─ 2. 业务服务层 (作业/状态/语音)│
               │  └─ 3. 可配置 AI 适配层 (Provider)│─── HTTPS ──▶ [外部 AI/语音服务]
               └────────────────┬────────────────┘               (默认阿里云百炼，配置化可替换)
                                │ 本地文件与 SQL 读写
                                ▼
               ┌─────────────────────────────────┐
               │ 宿主机持久化目录 (/data 独立挂载) │
               │  ├─ db/app.db (SQLite WAL 模式)  │
               │  ├─ uploads/images/ (作业原图)   │
               │  └─ cache/tts/ (点读音频缓存)    │
               └─────────────────────────────────┘
```

## 4. `src/` 源码仓库目录职责划分

```text
src/
├── backend/                     # Python 3.12 + FastAPI 后端工程
│   ├── app/
│   │   ├── main.py              # 应用入口、启动初始化（SQLite PRAGMA 设置）与统一异常处理
│   │   ├── config.py            # 配置中心（读取 .env：AI 地址/Key/模型名/音色、口令、存储路径）
│   │   ├── auth/                # 家长密码校验与限流、平板 Token 激活、双角色 HMAC 签名 Cookie 守卫
│   │   ├── api/                 # 路由控制器（parent 管理接口、kid 互动接口、受控图片/音频流接口）
│   │   ├── services/            # 业务逻辑（图文投喂编排、作业 CRUD、两步确认状态机、语音问答与缓存）
│   │   ├── ai/                  # 可插拔 AI 适配层（抽象接口 + 百炼/OpenAI兼容实现，不写死厂商）
│   │   ├── models/              # SQLAlchemy 2.0 数据库实体模型（对应 database-schema.md）
│   │   ├── schemas/             # Pydantic 接口请求/响应 DTO 契约
│   │   └── db.py                # SQLite 引擎、连接池与事务会话封装
│   ├── tests/                   # 后端单元与接口集成测试
│   └── pyproject.toml           # Python 依赖声明与锁文件
├── frontend/                    # Vue 3 + TypeScript + Vite 前端工程
│   ├── src/
│   │   ├── router/              # /parent 与 /kid 独立路由守卫
│   │   ├── views/parent/        # PG-03 家长作业工作台（含生成平板配对码）、PG-04 编辑弹层、密码验证视图
│   │   ├── views/kid/           # PG-01 孩子作业互动主页、PG-02 原图全屏查看层、未配对提示视图
│   │   ├── components/          # 剪贴板混贴上传器、平板大麦克风录音器、带离线降级的 TTS 播放器
│   │   └── api/                 # 统一 HTTP 请求封装与异常提示
│   └── package.json             # 前端依赖声明与锁文件
├── deploy/                      # 容器化部署文件（Dockerfile、docker-compose.yml、Caddyfile）
└── .env.example                 # 环境变量配置模板（不含真实密钥，真实 .env 由根目录 .gitignore 排除）
```

## 5. 核心使用路径的数据流与外部调用过程

1. **`PATH-01` 家长投喂与人工修正（覆盖 [`US-001`](./user-stories.md#2-已确认用户故事清单)、[`US-002`](./user-stories.md#2-已确认用户故事清单)；功能 [`FN-001`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-002`](./product-functions.md#2-本轮实现功能首版-p0)）**
   - 家长在 `PG-03` 混贴图文提交 → `auth` 校验家长 Cookie → `services` 先将原图保存至 `/data/uploads/images/` 并写入 `raw_submissions` 与 `media_files` → 调用 `ai` 适配层视觉大模型接口提取结构化 JSON 作业数组 → 在同一 SQLite 事务内更新批次状态并写入 `homework_items` 与 `homework_item_media` → 返回结果刷新 `PG-03`。
   - **失败兜底**：若外部 AI 超时或未识别出作业，批次记为 `failed`/`empty`，保留已上传的 `media_files` ID 返回前端；家长可点击“重试解析”或带入原图打开 `PG-04` 手动保存。

2. **`PATH-02` 孩子平板语音问作业与看图点读（覆盖 [`US-006`](./user-stories.md#2-已确认用户故事清单)、[`US-007`](./user-stories.md#2-已确认用户故事清单)；功能 [`FN-004`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-005`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-006`](./product-functions.md#2-本轮实现功能首版-p0)）**
   - **卡片与原图**：平板携带设备 Cookie 打开 `PG-01` 拉取当前有效作业列表（及每 30 秒静默轮询增量比对 `updated_at`）；点击缩略图在 `PG-02` 通过受控媒体接口加载原图流。
   - **单条点读（`FN-005`）**：点击“小喇叭”请求点读音频 → 后端按 `sha256(服务商+模型+音色+作业文本)` 检索 `/data/cache/tts/`：命中直接返回 MP3 流；未命中调用 `ai` 适配层 TTS 接口合成落盘后返回；云端 TTS 异常时前端自动降级调用浏览器 `window.speechSynthesis` 本地朗读。
   - **语音提问（`FN-006`）**：点击/按住大麦克风录音上传 → 后端调用 `ai` 适配层 ASR 转文字 → 实时查询 SQLite 最新有效作业及完成状态 → 调用大模型生成儿童友好口语回答及命中的作业 ID 数组 → 调用 TTS 合成回答语音返回前端播放并高亮对应作业卡片。

3. **`PATH-03` 孩子打卡与家长二次确认闭环（覆盖 [`US-008`](./user-stories.md#2-已确认用户故事清单)、[`US-004`](./user-stories.md#2-已确认用户故事清单)；功能 [`FN-007`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-003`](./product-functions.md#2-本轮实现功能首版-p0)）**
   - 孩子在 `PG-01` 点击“我做完啦” → 校验设备/家长 Cookie，状态机仅允许孩子角色执行 `pending/rework ⇄ waiting_confirm` 转换，更新 `homework_items` 状态与 `kid_marked_at`。
   - 家长在 `PG-03` 查看置顶的 `waiting_confirm` 项，点击“确认完成”或“退回重做” → **强制校验家长 Cookie**（孩子设备 Cookie 访问返回 `403`） → 更新状态为 `completed` 或 `rework` 并记录 `parent_confirmed_at`，平板轮询或提问时自动同步。

## 6. 安全访问控制与跨天口径规则

1. **双角色鉴权与受控媒体保护**：
   - 家长端 `/parent` 未登录时展示口令验证视图；验证通过后在 `PG-03` 提供“生成平板配对链接/二维码”辅助功能（含 `KID_ACCESS_TOKEN`）。
   - 孩子端 `/kid` 首次通过配对链接访问时种入 365 天 `HttpOnly + Secure + SameSite=Lax` 设备 Cookie 并清理 URL 参数；未配对设备直接访问 `/kid` 时仅展示“请让爸爸妈妈扫码或打开专属链接配对”提示。
   - 所有业务 API、作业原图流（`/api/media/{id}`）及语音接口均强制校验有效角色 Cookie，未授权请求统一返回 `401`，杜绝外网扫描泄露隐私或盗刷 AI 费用。
2. **自然日切换与跨天展示口径**：
   - 服务端统一以东八区（`Asia/Shanghai`）`00:00` 作为自然日切换基准。
   - **孩子端（`PG-01` 及 `FN-006` 语音问答）**：默认查询范围为【`assigned_date = 今日` 的每日作业】+【`homework_type = 'weekly'` 且 `due_date >= 今日` 且未最终完成的周作业】（以及当日尚未完结项），保持儿童界面清爽不堆积历史旧账。
   - **家长端（`PG-03`）**：默认展示今日作业与有效周作业，同时支持按日期切换查看历史记录，并对近期仍处于 `waiting_confirm` 或未完结的历史作业提供轻提示入口以便补确认。

## 7. 待后续实机与上线阶段验证的事项

1. **希沃平板内置浏览器实机音频兼容性验证**：需在开发联调时实测希沃平板浏览器的 `MediaRecorder` 默认编码格式（如 `audio/webm`、`audio/mp4`）与后端 ASR 接口的格式衔接，以及平板浏览器音频播放手势策略。
2. **公网域名与云资源上线准备**：正式部署上线前需提供解析至轻量云公网 IP 的真实域名（香港节点免备案，内地节点需已完成 ICP 备案）及真实的 AI 服务 `API_KEY`。
