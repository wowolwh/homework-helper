# Homework Helper（作业小助手）

面向小学低年级家庭的微信群作业收集、大模型整理与平板语音查询工具。

## 目录结构与用途

```text
homework-helper/        # 统一 Git 仓库根目录（主分支 main，远端 Gitee）
├── .git/
├── .gitignore          # 排除 .env、密钥、真实数据、依赖缓存与构建临时产物
├── README.md           # 项目说明与文档导航入口
├── AGENTS.md           # 多 AI 协作工作指引与阅读入口
├── docs/               # 产品事实、任务规格与工程规则
│   ├── facts/          # 产品的唯一事实文档（仅记录经用户确认的结论）
│   ├── Spec/           # 里程碑计划、微任务 SPEC 与自检/验收报告
│   └── 工程规则.md      # 工程研发、多 AI 分工、验收与 Git 管理规则的唯一正文
└── src/                # 应用源码、测试与容器部署配置
```

## 文档入口

- **产品信息（唯一事实源）**：参见 [`docs/facts/`](./docs/facts/)
  - [产品概述](./docs/facts/产品概述.md)：项目背景、用户角色、核心业务链路与待确认事项
  - [用户故事与优先级](./docs/facts/user-stories.md)：已确认的双角色用户故事（`US-001`～`US-010`）及 P0—P2 优先级划分
  - [产品功能清单](./docs/facts/product-functions.md)：已确认的产品功能（`FN-001`～`FN-011`）及首版/后续阶段划分
  - [页面结构与关键使用路径](./docs/facts/page-structure.md)：已确认的双端页面结构（`PG-01`～`PG-06`）、权限异常规则与关键路径（`PATH-01`～`PATH-03`）
  - [UI 视觉与童趣卡通设计规范](./docs/facts/ui-design.md)：全端统一的“数感星球 × 希沃平板”暖萌卡通色板、3D 果冻质感与小星球吉祥物规范
  - [技术方案与整体架构](./docs/facts/technical-solution.md)：已确认的技术选型、部署鉴权架构、`src/` 目录职责与核心数据流
  - [数据库结构设计](./docs/facts/database-schema.md)：已确认的 SQLite 存储配置、表结构（4 张核心表）、约束索引与事务边界
- **开发任务规格（SPEC）**：参见 [`docs/Spec/`](./docs/Spec/)
  - [开发里程碑计划](./docs/Spec/milestones.md)：已确认的开发顺序（`M1`～`M4` 首版闭环及 `M5`～`M6` 后续候选）、前置依赖与验收条件（每次具体开发任务另行建立对应 SPEC）
- **工程与协作规则**：参见 [docs/工程规则.md](./docs/工程规则.md)
- **AI 协作入口**：参见 [AGENTS.md](./AGENTS.md)
