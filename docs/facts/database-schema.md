# 数据库结构设计

> 状态说明：本文档为本项目数据库存储配置、表结构、约束、索引与事务边界的唯一责任文档，全部内容均已由用户确认。
> - 整体架构、文件缓存目录与外部服务边界参见 [技术方案与整体架构](./technical-solution.md)。
> - 各字段对应的业务含义与功能规则参见 [产品功能清单](./product-functions.md) 与 [用户故事与优先级](./user-stories.md)。

## 1. 数据库引擎配置与数据归属边界

- **数据库选型**：`SQLite 3`，数据库文件保存于宿主机独立挂载目录 `/data/db/app.db`。
- **连接初始化强制 PRAGMA**：每次建立数据库连接时必须执行：
  - `PRAGMA journal_mode = WAL;`（开启预写日志，保障读写并发不互锁）
  - `PRAGMA foreign_keys = ON;`（显式启用外键级联约束）
  - `PRAGMA busy_timeout = 5000;`（并发写等待最多 5000ms，防止直接抛出 `SQLITE_BUSY`）
- **约定格式**：日期统一采用东八区 `YYYY-MM-DD`（`TEXT`）；时间戳统一采用带东八区偏移的 ISO-8601 字符串（`TEXT`，如 `2026-12-06T17:30:00+08:00`）。
- **数据库外存储与外部归属说明**：
  - **上传原图物理文件**：保存于 `/data/uploads/images/`，数据库仅存元数据与相对路径（`media_files`）。
  - **单条点读 TTS 音频缓存**：按确定性内容哈希 `/data/cache/tts/{sha256(provider+model+voice+text)}.mp3` 存盘，不单独建表（作业文本修改后哈希自动变更，天然避免脏缓存）。
  - **外部服务数据归属**：外部多模态大模型与语音服务仅做无状态推理计算，本项目不依赖外部存储；二期（P2）星星积分与心愿兑换相关表留待二期启动时增量新增。

## 2. 实体关系图（ER 图）

```mermaid
erDiagram
    raw_submissions ||--o{ media_files : "包含上传原图 (ON DELETE SET NULL)"
    raw_submissions ||--o{ homework_items : "解析生成作业 (ON DELETE SET NULL)"
    homework_items ||--o{ homework_item_media : "级联清理关联 (ON DELETE CASCADE)"
    media_files ||--o{ homework_item_media : "级联清理关联 (ON DELETE CASCADE)"
```

## 3. 表结构与约束明细

### 3.1 `raw_submissions`（原始投喂批次表）

- **职责与关联功能**：保存家长每次提交的微信群原始文本及 AI 解析状态，支撑 [`FN-001`](./product-functions.md#2-本轮实现功能首版-p0) 解析异常重试与转手动新建。

| 字段名称 | 数据类型 | 是否必填 | 默认值 | 主键 / 唯一 / 检查约束说明 |
| --- | --- | --- | --- | --- |
| `id` | `INTEGER` | 是 | 自增 | `PRIMARY KEY AUTOINCREMENT` |
| `raw_text` | `TEXT` | 否 | `NULL` | 家长粘贴的微信群原始文本（纯图片投喂时可为 `NULL`，业务层校验文本与图片至少有一项非空） |
| `parse_status` | `TEXT` | 是 | `'pending'` | `CHECK (parse_status IN ('pending', 'parsed', 'empty', 'failed'))` |
| `error_message` | `TEXT` | 否 | `NULL` | 解析超时、异常或未提取出明确作业时的说明信息 |
| `created_at` | `TEXT` | 是 | 无 | 提交时间（ISO-8601） |

### 3.2 `media_files`（上传媒体文件表）

- **职责与关联功能**：管理落盘原图的元数据，对外通过数据库主键 `id` 提供受鉴权保护的文件流读取，支撑 [`FN-001`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-002`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-004`](./product-functions.md#2-本轮实现功能首版-p0)。

| 字段名称 | 数据类型 | 是否必填 | 默认值 | 主键 / 外键 / 约束说明 |
| --- | --- | --- | --- | --- |
| `id` | `INTEGER` | 是 | 自增 | `PRIMARY KEY AUTOINCREMENT` |
| `submission_id` | `INTEGER` | 否 | `NULL` | 外键引用 `raw_submissions(id) ON DELETE SET NULL ON UPDATE CASCADE`（手动编辑补传图片时为 `NULL`） |
| `original_name` | `TEXT` | 是 | 无 | 上传时的原始文件名 |
| `storage_path` | `TEXT` | 是 | 无 | `UNIQUE`，相对于 `/data/uploads/` 的存储路径 |
| `mime_type` | `TEXT` | 是 | 无 | 文件 MIME 类型（如 `image/jpeg`、`image/png`、`image/webp`） |
| `file_size` | `INTEGER` | 是 | 无 | 字节大小，`CHECK (file_size > 0)` |
| `sha256` | `TEXT` | 是 | 无 | 文件二进制内容 SHA-256 摘要 |
| `created_at` | `TEXT` | 是 | 无 | 上传时间（ISO-8601） |

### 3.3 `homework_items`（结构化作业条目主表）

- **职责与关联功能**：保存单条作业的内容、科目、布置与截止日期及“孩子打卡 → 家长二次确认”四态流转生命周期，支撑 [`FN-001`](./product-functions.md#2-本轮实现功能首版-p0)～[`FN-008`](./product-functions.md#3-后续保留功能p1-体验增强与-p2-二期保留)。

| 字段名称 | 数据类型 | 是否必填 | 默认值 | 主键 / 外键 / 约束说明 |
| --- | --- | --- | --- | --- |
| `id` | `INTEGER` | 是 | 自增 | `PRIMARY KEY AUTOINCREMENT` |
| `submission_id` | `INTEGER` | 否 | `NULL` | 外键引用 `raw_submissions(id) ON DELETE SET NULL ON UPDATE CASCADE`（手动新建作业时为 `NULL`） |
| `subject` | `TEXT` | 是 | 无 | 标准化科目名称（如 `语文`、`数学`、`英语`、`体育`、`美术`、`科学`、`其他`，`CHECK (length(trim(subject)) > 0)`） |
| `content` | `TEXT` | 是 | 无 | 具体作业要求描述文本（`CHECK (length(trim(content)) > 0)`） |
| `homework_type` | `TEXT` | 是 | `'daily'` | `CHECK (homework_type IN ('daily', 'weekly'))`（每日作业 / 周作业） |
| `assigned_date` | `TEXT` | 是 | 无 | 布置归属日期 `YYYY-MM-DD` |
| `due_date` | `TEXT` | 是 | 无 | 截止日期 `YYYY-MM-DD`，`CHECK (due_date >= assigned_date)`（每日作业默认等于 `assigned_date`） |
| `status` | `TEXT` | 是 | `'pending'` | `CHECK (status IN ('pending', 'waiting_confirm', 'completed', 'rework'))` |
| `sort_order` | `INTEGER` | 是 | `0` | 同日同科展示排序序号 |
| `kid_marked_at` | `TEXT` | 否 | `NULL` | 孩子点击“我做完啦”的时间戳（撤回时置空） |
| `parent_confirmed_at` | `TEXT` | 否 | `NULL` | 家长点击“确认完成”或“退回重做”的时间戳（二期积分发放事件锚点） |
| `created_at` | `TEXT` | 是 | 无 | 创建时间（ISO-8601） |
| `updated_at` | `TEXT` | 是 | 无 | 最后更新时间（ISO-8601，供前端轮询增量比对） |

### 3.4 `homework_item_media`（作业与配图多对多关联表）

- **职责与关联功能**：维护作业条目与上传图片之间的多对多绑定及多图查看顺序，支撑 [`FN-001`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-002`](./product-functions.md#2-本轮实现功能首版-p0)、[`FN-004`](./product-functions.md#2-本轮实现功能首版-p0)。

| 字段名称 | 数据类型 | 是否必填 | 默认值 | 主键 / 外键 / 级联规则说明 |
| --- | --- | --- | --- | --- |
| `homework_item_id` | `INTEGER` | 是 | 无 | 联合主键之一；外键引用 `homework_items(id) ON DELETE CASCADE ON UPDATE CASCADE` |
| `media_file_id` | `INTEGER` | 是 | 无 | 联合主键之一；外键引用 `media_files(id) ON DELETE CASCADE ON UPDATE CASCADE` |
| `display_order` | `INTEGER` | 是 | `0` | 同一作业下多张图片在预览层的左右排列顺序 |

- **主键约束**：`PRIMARY KEY (homework_item_id, media_file_id)`（天然保证同一条作业不会重复绑定同一张图片）。

## 4. 索引设计

| 索引名称 | 所属表与字段 | 支撑的查询场景 |
| --- | --- | --- |
| `idx_homework_assigned_status` | `homework_items (assigned_date, status)` | 按日期拉取当日作业列表及统计各状态进度（`FN-003`、`FN-004`、`FN-006`） |
| `idx_homework_weekly_due` | `homework_items (homework_type, due_date, status)` | 跨天检索未到期且未完结的周作业（`FN-004`、`FN-006`、`FN-008`） |
| `idx_homework_status_assigned` | `homework_items (status, assigned_date)` | 家长端置顶检索 `waiting_confirm` 待二次确认项及近期未结历史作业提醒（`FN-003`） |
| `idx_media_submission` | `media_files (submission_id)` | 解析失败重试或转手动新建时按投喂批次查询关联原图（`FN-001`） |
| `idx_item_media_file` | `homework_item_media (media_file_id)` | 反查某张媒体文件是否仍被其他作业条目引用（安全清理孤立文件判断） |

## 5. 事务原子性边界

以下多表写操作必须置于同一数据库事务中执行，任一步骤报错整体回滚：

1. **投喂解析结果入库事务（`FN-001`）**：更新 `raw_submissions.parse_status = 'parsed'` + 批量插入 `homework_items` + 批量插入 `homework_item_media` 必须同成功或同失败；若写库异常则整体回滚，单独将 `raw_submissions` 标记为 `failed` 并保留 `media_files` 原图记录供家长重试或转手动录入。
2. **人工编辑/新建作业及配图同步事务（`FN-002`）**：新增或修改 `homework_items` 主表记录 + 增删重排该作业名下的 `homework_item_media` 关联记录必须在同一事务内提交，禁止出现作业文本已更新但配图关联半途失败的不一致状态。
3. **删除单条作业事务（`FN-002`）**：删除 `homework_items` 记录时，依赖外键 `ON DELETE CASCADE` 在同一事务内原子清除对应的 `homework_item_media` 关联记录，不影响被其他作业共享引用的 `media_files` 记录。
