# InsightAgent 中文说明文档

> 维护约定：之后每次更新项目功能、运行方式、依赖、接口或演示流程时，都要同步更新本文档。

InsightAgent 是一个面向数据分析岗位面试展示的 AI 数据分析助手。它参考 WrenAI 的核心思想：不要直接把原始表结构丢给模型猜 SQL，而是先建立语义层，再让 Agent 在受控上下文中生成、校验、执行和解释 SQL。

## 主要能力

- 自然语言转 SQL：支持 GMV、订单数、活跃用户、客单价、退款率、转化率等常见业务问题。
- 语义层约束：`semantic_layer/semantic.yml` 定义模型、字段、关系、指标、同义词和业务规则。
- SQL 安全校验：只允许单条 `SELECT`，禁止 DDL/DML，限制表白名单，并自动补 `LIMIT`。
- Agent Memory 四层架构：会话元数据用完即弃，结构化档案卡持久化，近期摘要只存话题清单，前端对话使用滑动窗口。
- 可复现样例数仓：使用 DuckDB 生成电商分析数据，包括用户、订单、商品、访问、退款等表。
- 模型切换：网站侧边栏支持离线模板 planner、环境变量模型，以及用户自定义 OpenAI-compatible 模型。
- 视觉主页面：默认入口采用参考 Open Design 的主视觉页面，并使用东方美学配色与动态 canvas 山水数据场景；向下滚动可查看项目特色、核心链路和扩展方向。
- 对话历史管理：支持新建、切换、清空不同对话，用于管理不同报告或项目分析。
- 上传数据可视化：上传 CSV 后先展示基础画像、分布图、分类对比图、相关散点图，再做自动文字解读。
- FastAPI 托管前后端：同一个 `uvicorn` 服务提供 API 和 Open Design 风格前端，不再依赖 Streamlit。
- 内置帮助文档：网站侧边栏提供“帮助文档”页面，把快速开始、网站使用、API 调用、语义层和故障排查放进网页内。

## 快速开始

在项目目录中运行：

```powershell
cd InsightAgent
.\.venv\Scripts\Activate.ps1
uv pip install -e ".[dev]"
python scripts/build_demo_data.py
pytest
uvicorn app.main:app --reload --port 8000
```

打开网站：

[http://127.0.0.1:8000](http://127.0.0.1:8000)

示例请求：

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/chat `
  -ContentType "application/json" `
  -Body '{"question":"上个月 GMV 和环比是多少？"}'
```

核心接口：

- `POST /api/chat`：自然语言数据问答。
- `POST /api/datasources/csv`：注册浏览器上传的 CSV，返回可用于问答的 `datasource_id`。
- `POST /api/datasources/profile-card/generate`：使用大模型为上传 CSV 的每个表头重新生成语义描述。
- `POST /api/datasources/profile-card/confirm`：确认用户检阅后的结构化档案卡，写入本地 JSON memory。
- `POST /api/report/interpret`：生成 CSV 报表摘要、关键发现、异常提示和下一步建议。
- `GET /api/semantic/summary`：查看语义层摘要。

## 网站使用说明

### 0. 帮助文档页面

网站页眉提供 `Home / Workbench / Docs` 页面导航。“帮助文档”页面会直接展示项目总览、快速开始、核心功能、CSV 工作流、架构与安全、API 调用和故障排查信息，方便第一次打开项目时立即知道如何安装依赖、生成样例数据、运行测试和启动服务，不需要再打开项目源文件。

“分析工作台”页面保留模型配置、示例问题、数据库问答和 CSV 报表解读能力，并用顶部状态区展示当前数据源、分析模型、当前会话轮次和语义层摘要。

### 1. 模型配置

侧边栏的“模型配置”支持三类模式：

- 离线模板 planner：默认模式，不需要 API key，适合稳定面试演示。
- 环境变量模型：读取 `.env` 或环境变量中的 MiniMax/OpenAI-compatible 配置。
- 自定义模型：用户在网站中填写供应商名称、备注、官网链接、API key、请求地址、模型名称。

侧边栏还提供“MiniMax 快速配置”：供应商、备注、官网链接、请求地址和模型名称都已默认填好，用户只需要填写 MiniMax API key 并点击保存即可使用。

自定义模型配置只保存在当前浏览器页面中，不写入项目文件。模型只负责生成候选 SQL，所有 SQL 仍会经过 `SQLGuard` 校验后才会执行。

### 2. 对话历史

侧边栏的“对话历史”支持：

- 新建对话：用于区分不同报告、项目或分析主题。
- 切换对话：查看并继续之前的分析上下文。
- 清空当前对话：删除当前对话中的问答记录。

当前实现的对话历史保存在浏览器页面内存中，刷新或重启服务后不会持久化。后续可以扩展到 SQLite、文件存储或浏览器本地存储。

### 3. 数据库问答

可以直接输入问题，例如：

- 上个月 GMV 和环比是多少？
- 哪个品类退款率最高？
- 最近 30 天转化率下降的可能原因是什么？
- 按品类看最近 90 天 GMV 排名。

每次回答都会展示：

- 自然语言结论
- SQL
- 查询表格
- 推荐图表
- Trace，包括语义检索上下文、SQL 校验结果和当前模型标签

### 4. 上传数据可视化与报表解读

上传 CSV 后，前端会调用 `/api/datasources/csv` 将 CSV 注册为本地数据源，并先为每个表头生成规则草稿。草稿会包含原始表头、SQL 安全列名、类型、字段角色、精确含义和同义词；用户可以在页面中修改并确认。确认前，Agent 不会为该上传数据源生成 SQL。

结构化档案卡区域提供“使用大模型进行语义理解”按钮。默认情况下，该按钮沿用生成 SQL 的模型配置；如果需要，也可以在上传区切换为“自定义理解模型”，单独填写供应商、请求地址、模型名称和 API key，用另一套模型为 CSV 表头生成描述。

确认后的档案卡会保存到 `data/memory/profile_cards`，后续每次生成 SQL 前都会把这些字段含义和列名映射注入 planner，确保模型使用可执行的 SQL 列名。

页面还会调用 `/api/report/interpret` 生成解读，并展示：

- 行数、列数、缺失值、重复行
- 前 200 行预览
- 数值列分布图
- 分类维度对比图
- 数值列相关散点图

随后再生成：

- 报表摘要
- 关键发现
- 异常提示
- 下一步分析建议

## Agent Memory 架构

当前 Agent Memory 分为四层：

- 会话元数据：例如设备类型、时区、浏览器语言和前端入口，只注入当前请求，不写入长期记忆。
- 结构化档案卡：JSON 格式，按 `session_id + datasource_id` 精确读写；确认后整卡覆盖保存，字段含义不允许出现“可能、大概、不确定、maybe、probably”等模糊表述。
- 近期对话摘要：只保存表、列和话题标签，不保存用户原文或助手原文。
- 滑动窗口：前端只保留当前浏览器页面的近期消息，超过窗口预算时从最老消息开始丢弃。

## MiniMax 或自定义模型配置

`.env` 示例：

```env
INSIGHTAGENT_MINIMAX_API_KEY=your-key
INSIGHTAGENT_MINIMAX_BASE_URL=https://api.minimaxi.com/v1
INSIGHTAGENT_LLM_MODEL=MiniMax-M2.7
INSIGHTAGENT_MINIMAX_TIMEOUT_SECONDS=60
INSIGHTAGENT_USE_LLM_PLANNER=true
```

也可以在网站侧边栏中添加自定义模型。请求地址需要兼容 OpenAI chat completions 格式，即：

```text
POST {base_url}/chat/completions
```

如果页面提示“MiniMax 请求超过 60 秒未返回，已自动回退到离线 planner”，表示模型接口本次没有在超时时间内返回。常见原因包括网络波动、模型排队、API key 错误、请求地址错误或账号额度/权限问题。系统会自动使用离线 planner 继续生成 SQL，保证演示不中断。

如果页面提示“SQLGuard 已自动追加 LIMIT 200”，这不是错误，而是安全限制。它表示模型或离线 planner 生成的 SQL 没有写 `LIMIT`，系统自动补上行数限制，避免一次性返回过多数据。

## 项目结构

```text
InsightAgent/
  app/
    agents/              # NL2SQL Agent 与模型 planner
    api/                 # FastAPI 接口与请求/响应类型
    eval/                # 示例问题与 30 条评测集
    memory/              # 档案卡、话题摘要、JSON 存储与滑动窗口工具
    semantic_layer/      # 语义层加载、校验、检索
    tools/               # DuckDB、SQLGuard、图表、解读工具
  data/                  # 生成的 DuckDB 数据库
  docs/                  # 中文说明文档
  scripts/               # 样例数据生成脚本
  semantic_layer/        # 业务语义层 YAML
  tests/                 # 单元与集成测试
  frontend/              # FastAPI 托管的 Open Design 风格前端
```

## 安全边界

- 不允许 Agent 执行任意 Python 代码。
- SQL 执行使用只读 DuckDB 连接。
- SQL 必须通过 `sqlglot` 解析和表白名单校验。
- 自定义模型 API key 不写入仓库文件。
- 上传 CSV 会保存到 `data/uploads` 以便注册为本地可问答数据源，不会写入主 demo DuckDB。
- 上传 CSV 的 SQL 问答必须先确认结构化档案卡；档案卡和近期摘要保存在 `data/memory`，不保存原始对话文本。

## 测试与评测

运行测试：

```powershell
pytest
```

运行 30 条问题评测：

```powershell
python -m app.eval.run_eval
```

当前验证结果：

- 单元与集成测试：22 passed
- 30 条评测问题：30/30 OK
- 模糊问题会主动追问，不直接生成误导性 SQL
