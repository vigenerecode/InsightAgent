const demoQuestions = [
  "上个月 GMV 和环比是多少？",
  "哪个品类退款率最高，可能哪里异常？",
  "最近 30 天转化率下降的可能原因是什么？",
  "最近 30 天 GMV 趋势如何？",
  "按品类看最近 90 天 GMV 排名。",
  "最近 30 天活跃用户趋势怎么样？",
]

const state = {
  datasourceId: "duckdb-local",
  datasourceLabel: "Demo DuckDB",
  messages: [],
  modelMode: "default",
  csvSemanticModelMode: "sql",
  profileCard: null,
  uploadCsvText: "",
  uploadReportName: "",
  semantic: null,
}

const SESSION_ID = "frontend-session"
const MESSAGE_WINDOW_CHARS = 12000

const $ = (selector) => document.querySelector(selector)
const $$ = (selector) => [...document.querySelectorAll(selector)]

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;")
}

function formatValue(value) {
  if (value === null || value === undefined || Number.isNaN(value)) return ""
  if (typeof value === "number") {
    return Number.isInteger(value) ? value.toLocaleString() : value.toLocaleString(undefined, { maximumFractionDigits: 4 })
  }
  return String(value)
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  })
  const text = await response.text()
  const data = text ? JSON.parse(text) : null
  if (!response.ok) {
    throw new Error(data?.detail || data?.message || `Request failed: ${response.status}`)
  }
  return data
}

function showToast(message) {
  const toast = document.createElement("div")
  toast.className = "toast"
  toast.textContent = message
  document.body.append(toast)
  setTimeout(() => toast.remove(), 3600)
}

function setPage(page) {
  document.body.dataset.page = page
  $$(".page").forEach((item) => item.classList.remove("is-active"))
  $(`#${page}Page`)?.classList.add("is-active")
  $$(".page-tab").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.pageTarget === page)
  })
}

function setWorkspaceTab(tab) {
  $$(".workspace-panel").forEach((item) => item.classList.remove("is-active"))
  $(`#${tab}Tab`)?.classList.add("is-active")
  $$("[data-workspace-tab]").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.workspaceTab === tab)
  })
}

function setDocTab(tab) {
  $$(".doc-panel").forEach((item) => item.classList.remove("is-active"))
  $(`#${tab}Doc`)?.classList.add("is-active")
  $$("[data-doc-tab]").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.docTab === tab)
  })
}

function normalizeBaseUrl(value) {
  return String(value || "")
    .trim()
    .replace(/\/$/, "")
    .replace(/^https?:\/\/api\.minimax\.com/i, "https://api.minimaxi.com")
}

function modelProviderPayload() {
  if (state.modelMode !== "custom") return null
  const apiKey = $("#apiKey").value.trim()
  if (!apiKey) return null
  return {
    provider_name: $("#providerName").value.trim() || "Custom",
    note: $("#providerNote").value.trim() || null,
    website_url: null,
    api_key: apiKey,
    base_url: normalizeBaseUrl($("#baseUrl").value) || "https://api.minimaxi.com/v1",
    model_name: $("#modelName").value.trim(),
    timeout_seconds: 60,
  }
}

function csvSemanticModelProviderPayload() {
  if (state.csvSemanticModelMode === "sql") return modelProviderPayload()
  const apiKey = $("#csvApiKey").value.trim()
  if (!apiKey) return null
  return {
    provider_name: $("#csvProviderName").value.trim() || "Custom",
    note: $("#csvProviderNote").value.trim() || null,
    website_url: null,
    api_key: apiKey,
    base_url: normalizeBaseUrl($("#csvBaseUrl").value) || "https://api.minimaxi.com/v1",
    model_name: $("#csvModelName").value.trim(),
    timeout_seconds: 60,
  }
}

function updateStatus() {
  const modelLabel =
    state.modelMode === "custom" && $("#apiKey").value.trim()
      ? `${$("#providerName").value.trim() || "Custom"} · ${$("#modelName").value.trim() || "未命名模型"}`
      : "默认 planner"
  $("#statusDatasource").textContent = state.datasourceLabel
  $("#sidebarDatasource").textContent = state.datasourceLabel
  $("#statusModel").textContent = modelLabel
  $("#modelStatus").textContent =
    state.modelMode === "custom"
      ? "自定义模型会随请求发送，API key 仅保存在当前页面。"
      : "离线模板 planner；若后端配置了环境变量，也可自动使用环境变量模型。"
  $("#statusRounds").textContent = String(Math.floor(state.messages.length / 2))
}

function sessionMetadata() {
  return {
    session_id: SESSION_ID,
    device_type: window.innerWidth < 820 ? "mobile" : "desktop",
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || null,
    locale: navigator.language || null,
    app_surface: "fastapi-frontend",
  }
}

function renderDemoQuestions() {
  $("#demoQuestions").innerHTML = demoQuestions
    .map((question) => `<button class="prompt-button" type="button" data-question="${escapeHtml(question)}">${escapeHtml(question)}</button>`)
    .join("")
  $$("#demoQuestions button").forEach((button) => {
    button.addEventListener("click", () => {
      $("#questionInput").value = button.dataset.question
      setPage("workbench")
      setWorkspaceTab("chat")
      $("#questionInput").focus()
    })
  })
}

function appendMessage(role, content, response = null) {
  state.messages.push({ role, content, response })
  trimMessages()
  renderMessages()
  updateStatus()
}

function trimMessages() {
  while (state.messages.length > 1 && messageWindowSize() > MESSAGE_WINDOW_CHARS) {
    state.messages.shift()
  }
}

function messageWindowSize() {
  return state.messages.reduce((total, message) => {
    const response = message.response || {}
    return (
      total +
      String(message.role || "").length +
      String(message.content || "").length +
      String(response.answer || "").length +
      String(response.sql || "").length +
      JSON.stringify(response.insights || []).length
    )
  }, 0)
}

function renderMessages() {
  const container = $("#messages")
  if (!state.messages.length) {
    container.innerHTML = `<div class="empty-state">还没有分析记录。选择示例问题或直接输入一个业务问题。</div>`
    return
  }

  container.innerHTML = state.messages
    .map((message, index) => {
      if (message.role === "user") {
        return `
          <article class="message message-user">
            <div class="message-meta">User</div>
            <div>${escapeHtml(message.content)}</div>
          </article>
        `
      }
      if (!message.response) {
        return `
          <article class="message message-assistant" id="message-${index}">
            <div class="message-meta">Assistant</div>
            <div>${escapeHtml(message.content)}</div>
          </article>
        `
      }
      return renderAssistantMessage(message.response)
    })
    .join("")
}

function renderAssistantMessage(response) {
  const warnings = response.warnings?.length
    ? `<div class="warning-list">${response.warnings.map((item) => `<div>${escapeHtml(item)}</div>`).join("")}</div>`
    : ""
  return `
    <article class="message message-assistant">
      <div class="message-meta">Assistant</div>
      <p>${escapeHtml(response.answer)}</p>
      ${renderList(response.insights)}
      ${warnings}
      <div class="response-layout">
        <section class="response-section">
          <h3>结果表格</h3>
          ${renderTable(response.rows)}
        </section>
        <section class="response-section">
          <h3>推荐图表</h3>
          ${renderChart(response.rows, response.chart_spec)}
        </section>
      </div>
      <div class="response-layout">
        <section class="response-section">
          <h3>SQL</h3>
          <pre><code>${escapeHtml(response.sql || "-- SQL not generated")}</code></pre>
        </section>
        <section class="response-section">
          <h3>Trace</h3>
          <pre><code>${escapeHtml(JSON.stringify(response.trace, null, 2))}</code></pre>
        </section>
      </div>
    </article>
  `
}

function renderList(items = []) {
  if (!items.length) return ""
  return `<ul>${items.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`
}

function renderTable(rows = [], maxRows = 60) {
  if (!rows.length) return `<div class="empty-state">没有返回表格数据。</div>`
  const columns = Object.keys(rows[0])
  const body = rows
    .slice(0, maxRows)
    .map((row) => `<tr>${columns.map((column) => `<td>${escapeHtml(formatValue(row[column]))}</td>`).join("")}</tr>`)
    .join("")
  return `
    <div class="table-wrap">
      <table>
        <thead><tr>${columns.map((column) => `<th>${escapeHtml(column)}</th>`).join("")}</tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>
  `
}

function renderChart(rows = [], spec = {}) {
  if (!rows.length || !spec || spec.chart_type === "table") {
    return `<div class="chart-card"><div class="empty-state">当前结果更适合表格查看。</div></div>`
  }
  if (spec.chart_type === "bar") return renderBarChart(rows, spec)
  if (spec.chart_type === "line") return renderLineChart(rows, spec)
  if (spec.chart_type === "scatter") return renderScatterChart(rows, spec)
  return `<div class="chart-card"><div class="empty-state">暂无可渲染图表。</div></div>`
}

function numberRows(rows, spec) {
  return rows
    .map((row) => ({ x: row[spec.x], y: Number(row[spec.y]) }))
    .filter((point) => point.x !== undefined && Number.isFinite(point.y))
}

function renderBarChart(rows, spec) {
  const points = numberRows(rows, spec).slice(0, 12)
  if (!points.length) return renderChart([], {})
  const width = 640
  const height = 260
  const chartHeight = 176
  const max = Math.max(...points.map((point) => point.y), 1)
  const barWidth = Math.max(18, Math.floor((width - 80) / points.length) - 10)
  const bars = points
    .map((point, index) => {
      const x = 44 + index * ((width - 84) / points.length)
      const barHeight = (point.y / max) * chartHeight
      const y = 210 - barHeight
      return `
        <rect x="${x}" y="${y}" width="${barWidth}" height="${barHeight}" rx="4" fill="#2563eb"></rect>
        <text x="${x + barWidth / 2}" y="236" text-anchor="middle" font-size="11" fill="#686868">${escapeHtml(String(point.x).slice(0, 8))}</text>
      `
    })
    .join("")
  return chartShell(spec.title, `<svg class="chart-svg" viewBox="0 0 ${width} ${height}" role="img">${axisSvg(width)}${bars}</svg>`)
}

function renderLineChart(rows, spec) {
  const points = numberRows(rows, spec).slice(0, 40)
  if (points.length < 2) return renderChart([], {})
  const width = 640
  const height = 260
  const max = Math.max(...points.map((point) => point.y), 1)
  const min = Math.min(...points.map((point) => point.y), 0)
  const span = max - min || 1
  const coords = points.map((point, index) => {
    const x = 42 + index * ((width - 82) / (points.length - 1))
    const y = 214 - ((point.y - min) / span) * 170
    return [x, y]
  })
  const path = coords.map(([x, y], index) => `${index ? "L" : "M"} ${x} ${y}`).join(" ")
  const dots = coords.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="3.5" fill="#16833a"></circle>`).join("")
  return chartShell(
    spec.title,
    `<svg class="chart-svg" viewBox="0 0 ${width} ${height}" role="img">${axisSvg(width)}<path d="${path}" fill="none" stroke="#16833a" stroke-width="3"></path>${dots}</svg>`,
  )
}

function renderScatterChart(rows, spec) {
  const points = rows
    .map((row) => ({ x: Number(row[spec.x]), y: Number(row[spec.y]) }))
    .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y))
    .slice(0, 80)
  if (!points.length) return renderChart([], {})
  const width = 640
  const maxX = Math.max(...points.map((point) => point.x), 1)
  const minX = Math.min(...points.map((point) => point.x), 0)
  const maxY = Math.max(...points.map((point) => point.y), 1)
  const minY = Math.min(...points.map((point) => point.y), 0)
  const dots = points
    .map((point) => {
      const x = 42 + ((point.x - minX) / (maxX - minX || 1)) * 540
      const y = 214 - ((point.y - minY) / (maxY - minY || 1)) * 170
      return `<circle cx="${x}" cy="${y}" r="4" fill="#b7791f" opacity="0.82"></circle>`
    })
    .join("")
  return chartShell(spec.title, `<svg class="chart-svg" viewBox="0 0 ${width} 260" role="img">${axisSvg(width)}${dots}</svg>`)
}

function axisSvg(width) {
  return `
    <line x1="38" y1="218" x2="${width - 28}" y2="218" stroke="#deded8"></line>
    <line x1="38" y1="34" x2="38" y2="218" stroke="#deded8"></line>
  `
}

function chartShell(title, svg) {
  return `
    <div class="chart-card">
      <div class="chart-title">${escapeHtml(title || "Chart")}</div>
      ${svg}
    </div>
  `
}

async function sendQuestion(question) {
  appendMessage("user", question)
  appendMessage("assistant", "正在检索语义层、生成 SQL 并执行安全校验...")
  try {
    const response = await fetchJson("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        question,
        session_id: SESSION_ID,
        datasource_id: state.datasourceId,
        session_metadata: sessionMetadata(),
        profile_card: state.profileCard?.confirmed ? state.profileCard : null,
        model_provider: modelProviderPayload(),
      }),
    })
    state.messages[state.messages.length - 1] = { role: "assistant", content: response.answer, response }
  } catch (error) {
    state.messages[state.messages.length - 1] = {
      role: "assistant",
      content: `请求失败：${error.message}`,
      response: null,
    }
    showToast(error.message)
  }
  renderMessages()
  updateStatus()
}

async function handleCsvUpload(file) {
  if (!file) return
  $("#uploadState").textContent = "正在读取并分析 CSV..."
  $("#uploadResults").hidden = true
  try {
    const csvText = await file.text()
    state.uploadCsvText = csvText
    state.uploadReportName = file.name
    const payload = {
      csv_text: csvText,
      report_name: file.name,
      session_id: SESSION_ID,
    }
    const datasource = await fetchJson("/api/datasources/csv", {
      method: "POST",
      body: JSON.stringify(payload),
    })
    const interpretation = await fetchJson("/api/report/interpret", {
      method: "POST",
      body: JSON.stringify(payload),
    })
    state.datasourceId = datasource.datasource_id
    state.datasourceLabel = datasource.report_name
    state.profileCard = normalizeProfileCard(datasource)
    updateStatus()
    renderCsvResult(datasource, interpretation)
    bindProfileCardButton()
    $("#uploadState").textContent = "CSV 已生成结构化档案卡草稿，请检阅并确认后再进行 SQL 问答。"
    $("#profileModelStatus").textContent = "当前为规则草稿；可点击按钮调用大模型为每个表头生成描述。"
    $("#uploadResults").hidden = false
  } catch (error) {
    $("#uploadState").textContent = `上传失败：${error.message}`
    showToast(error.message)
  }
}

async function generateProfileWithLlm() {
  if (!state.uploadCsvText || !state.datasourceId || state.datasourceId === "duckdb-local") {
    showToast("请先上传 CSV 文件。")
    return
  }
  if (state.csvSemanticModelMode === "custom" && !$("#csvApiKey").value.trim()) {
    showToast("请填写 CSV 理解模型的 API key。")
    return
  }
  const button = $("#generateProfileWithLlm")
  button.disabled = true
  $("#profileModelStatus").textContent = "正在调用大模型理解 CSV 表头..."
  try {
    const result = await requestProfileGeneration()
    state.profileCard = profileGenerationResultToCard(result)
    $("#profileCardPanel").innerHTML = renderProfileCardEditor(state.profileCard, result.profile_warnings)
    bindProfileCardButton()
    const source = state.profileCard.generated_by === "llm" ? "大模型" : "规则兜底"
    $("#profileModelStatus").textContent = `${source}已更新表头描述，请检阅后确认档案卡。`
    if (result.profile_warnings?.length) showToast(result.profile_warnings[0])
  } catch (error) {
    $("#profileModelStatus").textContent = `语义理解失败：${error.message}`
    showToast(error.message)
  } finally {
    button.disabled = false
  }
}

async function requestProfileGeneration() {
  const body = JSON.stringify({
    csv_text: state.uploadCsvText,
    report_name: state.uploadReportName,
    datasource_id: state.datasourceId,
    session_id: SESSION_ID,
    model_provider: csvSemanticModelProviderPayload(),
  })
  for (const endpoint of ["/api/datasources/profile-card/generate", "/api/datasources/profile_card/generate"]) {
    try {
      return await fetchJson(endpoint, {
        method: "POST",
        body,
      })
    } catch (error) {
      if (error.message !== "Not Found") throw error
    }
  }
  $("#profileModelStatus").textContent = "当前后端尚未加载表头语义接口，正在尝试浏览器端直连模型..."
  return generateProfileDirectlyInBrowser()
}

async function generateProfileDirectlyInBrowser() {
  const provider = csvSemanticModelProviderPayload()
  if (!provider?.api_key) {
    throw new Error("后端接口仍返回 Not Found，且当前页面没有可用于直连模型的 API key；请重启 uvicorn，或在模型配置中填写 API key。")
  }
  const baseUrl = normalizeBaseUrl(provider.base_url)
  let raw
  try {
    const response = await fetch(`${baseUrl}/chat/completions`, {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${provider.api_key}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: provider.model_name,
        messages: [
          {
            role: "system",
            content:
              "You write precise data dictionary JSON for uploaded CSV files. Return JSON only. Never use ambiguous wording such as maybe, probably, unknown, unclear, 可能, 大概, 不确定.",
          },
          {
            role: "user",
            content: JSON.stringify(buildClientProfilePrompt(), null, 2),
          },
        ],
        temperature: 0,
      }),
    })
    raw = await response.json()
    if (!response.ok) throw new Error(raw?.error?.message || raw?.message || `HTTP ${response.status}`)
  } catch (error) {
    throw new Error(`浏览器端模型调用失败：${error.message}`)
  }
  const content = raw?.choices?.[0]?.message?.content
  const parsed = parseJsonFromModelContent(content)
  const merged = mergeLlmProfilePayload(parsed)
  return { profile_card: merged, profile_warnings: [] }
}

function buildClientProfilePrompt() {
  const columns = state.profileCard?.columns || []
  return {
    task: "Explain every uploaded CSV header for reliable DuckDB SQL generation.",
    source_name: state.uploadReportName,
    row_count: state.profileCard?.row_count || 0,
    fields: columns.map((column) => ({
      original_header: column.original_header,
      sql_column: column.sql_column,
      type: column.type,
      sample_values: column.sample_values || [],
    })),
    required_json_schema: {
      dataset_description: "one precise sentence",
      columns: [
        {
          original_header: "must match input",
          meaning: "precise business meaning; no ambiguous wording",
          semantic_role: "identifier|dimension|measure|date|timestamp|boolean|text|unknown",
          synonyms: ["optional aliases users may type"],
          date_format: "null unless sample values reveal one exact date format",
        },
      ],
    },
  }
}

function parseJsonFromModelContent(content) {
  const cleaned = String(content || "")
    .replace(/<think\b[^>]*>[\s\S]*?<\/think>/gi, "")
    .trim()
  const fenced = cleaned.match(/```(?:json)?\s*([\s\S]*?)```/i)
  const jsonText = fenced ? fenced[1] : cleaned.slice(cleaned.indexOf("{"), cleaned.lastIndexOf("}") + 1)
  return JSON.parse(jsonText)
}

function mergeLlmProfilePayload(payload) {
  const card = structuredClone(state.profileCard || buildClientProfileCard({ columns: [], preview_rows: [] }))
  const byHeader = new Map((payload.columns || []).map((column) => [String(column.original_header || ""), column]))
  card.dataset_description = payload.dataset_description || card.dataset_description
  card.generated_by = "llm"
  card.confirmed = false
  card.updated_at = new Date().toISOString()
  card.columns = card.columns.map((column) => {
    const next = byHeader.get(column.original_header) || {}
    return {
      ...column,
      meaning: next.meaning || column.meaning,
      semantic_role: next.semantic_role || column.semantic_role,
      synonyms: [...new Set([...(column.synonyms || []), ...((next.synonyms || []).map(String))])],
      date_format: next.date_format || column.date_format || null,
    }
  })
  return card
}

function profileGenerationResultToCard(result) {
  return normalizeProfileCard({
    ...result,
    datasource_id: state.datasourceId,
    report_name: state.uploadReportName,
    row_count: state.profileCard?.row_count || result.profile_card?.row_count || 0,
    column_count: state.profileCard?.column_count || result.profile_card?.column_count || 0,
    columns:
      state.profileCard?.columns?.map((column) => column.original_header) ||
      result.profile_card?.columns?.map((column) => column.original_header) ||
      result.columns ||
      [],
    preview_rows: result.preview_rows || [],
  })
}

function renderCsvResult(datasource, interpretation) {
  $("#csvStats").innerHTML = [
    ["行数", datasource.row_count],
    ["列数", datasource.column_count],
    ["当前数据源", datasource.report_name],
    ["可问答列", datasource.columns.length],
  ]
    .map(
      ([label, value]) => `
      <div class="mini-stat">
        <div class="metric-label">${escapeHtml(label)}</div>
        <div class="metric-value">${escapeHtml(formatValue(value))}</div>
      </div>
    `,
    )
    .join("")
  $("#csvPreview").innerHTML = renderTable(datasource.preview_rows, 20)
  $("#profileCardPanel").innerHTML = renderProfileCardEditor(state.profileCard, datasource.profile_warnings)
  $("#reportSummary").textContent = interpretation.summary
  $("#reportInsights").innerHTML = interpretation.insights.map((item) => `<li>${escapeHtml(item)}</li>`).join("")
  $("#reportAnomalies").innerHTML = interpretation.anomalies.map((item) => `<li>${escapeHtml(item)}</li>`).join("")
  $("#reportNextSteps").innerHTML = interpretation.next_steps.map((item) => `<li>${escapeHtml(item)}</li>`).join("")
}

function normalizeProfileCard(datasource) {
  const card = datasource.profile_card || datasource.profileCard
  if (card && Array.isArray(card.columns) && card.columns.length) return card
  return buildClientProfileCard(datasource)
}

function buildClientProfileCard(datasource) {
  const columns = datasource.columns || []
  const mapping = Object.fromEntries(columns.map((column) => [column, safeSqlIdentifier(column)]))
  return {
    card_id: `profile-client-${hashString(`${SESSION_ID}:${datasource.datasource_id || datasource.report_name}`)}`,
    session_id: SESSION_ID,
    datasource_id: datasource.datasource_id,
    source_name: datasource.report_name,
    table_name: "uploaded_data",
    row_count: datasource.row_count || 0,
    column_count: datasource.column_count || columns.length,
    column_mapping: mapping,
    columns: columns.map((column) => {
      const sqlColumn = mapping[column]
      const samples = sampleColumnValues(datasource.preview_rows || [], column)
      return {
        original_header: column,
        sql_column: sqlColumn,
        type: inferProfileType(samples),
        semantic_role: inferProfileRole(column, samples),
        meaning: `CSV column '${column}' from ${datasource.report_name}; use SQL column ${sqlColumn} when the user refers to this header.`,
        synonyms: [column, String(column).toLowerCase(), sqlColumn, sqlColumn.replaceAll("_", " ")].filter(Boolean),
        date_format: null,
        sample_values: samples.slice(0, 5).map((value) => String(value).slice(0, 80)),
      }
    }),
    dataset_description: `Uploaded CSV file ${datasource.report_name}.`,
    confirmed: false,
    generated_by: "rules",
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  }
}

function safeSqlIdentifier(value) {
  const reserved = new Set(["all", "and", "by", "case", "desc", "from", "group", "limit", "order", "select", "table", "where"])
  let safe = String(value || "")
    .trim()
    .toLowerCase()
    .replace(/[^0-9a-zA-Z]+/g, "_")
    .replace(/^_+|_+$/g, "")
  if (!safe) safe = "column"
  if (/^[0-9]/.test(safe)) safe = `col_${safe}`
  if (reserved.has(safe)) safe = `${safe}_col`
  return safe
}

function sampleColumnValues(rows, column) {
  return rows
    .map((row) => row?.[column])
    .filter((value) => value !== null && value !== undefined && String(value).trim())
    .slice(0, 5)
}

function inferProfileType(samples) {
  if (!samples.length) return "VARCHAR"
  if (samples.every((value) => value === true || value === false || ["true", "false"].includes(String(value).toLowerCase()))) {
    return "BOOLEAN"
  }
  if (samples.every((value) => /^-?\d+$/.test(String(value).replaceAll(",", "")))) return "INTEGER"
  if (samples.every((value) => /^-?\d+(?:\.\d+)?$/.test(String(value).replaceAll(",", "")))) return "DOUBLE"
  if (samples.every((value) => /^\d{4}-\d{2}-\d{2}/.test(String(value)))) return "TIMESTAMP"
  return "VARCHAR"
}

function inferProfileRole(column, samples) {
  const name = String(column).toLowerCase()
  const type = inferProfileType(samples)
  if (type === "BOOLEAN") return "boolean"
  if (name.includes("date") || name.includes("time")) return "date"
  if (name.includes("id") || name.includes("code") || name.includes("编号") || name.includes("编码")) return "identifier"
  if (type === "INTEGER" || type === "DOUBLE") return "measure"
  return "dimension"
}

function hashString(value) {
  let hash = 0
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash << 5) - hash + value.charCodeAt(index)
    hash |= 0
  }
  return Math.abs(hash).toString(16).padStart(8, "0")
}

function renderProfileCardEditor(card, warnings = []) {
  if (!card) return `<div class="empty-state">尚未生成结构化档案卡。</div>`
  const warningHtml = warnings.length
    ? `<div class="warning-list">${warnings.map((item) => `<div>${escapeHtml(item)}</div>`).join("")}</div>`
    : ""
  const rows = card.columns
    .map(
      (column, index) => `
      <tr>
        <td>${escapeHtml(column.original_header)}</td>
        <td><code>${escapeHtml(column.sql_column)}</code></td>
        <td>${escapeHtml(column.type)}</td>
        <td>
          <select data-profile-field="semantic_role" data-profile-index="${index}">
            ${["identifier", "dimension", "measure", "date", "timestamp", "boolean", "text", "unknown"]
              .map((role) => `<option value="${role}" ${role === column.semantic_role ? "selected" : ""}>${role}</option>`)
              .join("")}
          </select>
        </td>
        <td>
          <textarea data-profile-field="meaning" data-profile-index="${index}" rows="2">${escapeHtml(column.meaning)}</textarea>
        </td>
        <td>
          <input data-profile-field="synonyms" data-profile-index="${index}" value="${escapeHtml((column.synonyms || []).join(", "))}" />
        </td>
      </tr>
    `,
    )
    .join("")
  return `
    ${warningHtml}
    <div class="profile-card-meta">
      <div><strong>档案卡：</strong>${escapeHtml(card.card_id)}</div>
      <div><strong>状态：</strong>${card.confirmed ? "已确认" : "草稿待确认"}</div>
      <div><strong>数据源：</strong>${escapeHtml(card.datasource_id)}</div>
    </div>
    <div class="table-wrap profile-table">
      <table>
        <thead>
          <tr>
            <th>原始表头</th>
            <th>SQL 列名</th>
            <th>类型</th>
            <th>角色</th>
            <th>精确含义</th>
            <th>同义词</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
    <button class="button button-primary" id="confirmProfileCard" type="button">确认档案卡并启用 SQL 问答</button>
  `
}

function readProfileCardFromDom() {
  const card = structuredClone(state.profileCard)
  if (!card) return null
  card.columns = card.columns.map((column, index) => {
    const next = { ...column }
    ;["semantic_role", "meaning", "synonyms"].forEach((field) => {
      const input = document.querySelector(`[data-profile-field="${field}"][data-profile-index="${index}"]`)
      if (!input) return
      next[field] =
        field === "synonyms"
          ? input.value.split(",").map((item) => item.trim()).filter(Boolean)
          : input.value.trim()
    })
    return next
  })
  return card
}

async function confirmProfileCard() {
  const profileCard = readProfileCardFromDom()
  if (!profileCard) return
  try {
    const { card: confirmed, persisted } = await requestProfileConfirmation(profileCard)
    state.profileCard = confirmed
    $("#profileCardPanel").innerHTML = renderProfileCardEditor(confirmed, [])
    bindProfileCardButton()
    $("#uploadState").textContent = persisted
      ? "结构化档案卡已确认，当前 CSV 数据源已可用于 SQL 问答。"
      : "结构化档案卡已在当前浏览器会话确认；后端重启后可持久化保存。"
    showToast(persisted ? "档案卡已确认。" : "档案卡已本地确认。")
  } catch (error) {
    showToast(error.message)
  }
}

async function requestProfileConfirmation(profileCard) {
  const body = JSON.stringify({ profile_card: profileCard })
  for (const endpoint of ["/api/datasources/profile-card/confirm", "/api/datasources/profile_card/confirm"]) {
    try {
      const card = await fetchJson(endpoint, {
        method: "POST",
        body,
      })
      return { card, persisted: true }
    } catch (error) {
      if (error.message !== "Not Found") throw error
    }
  }
  return {
    card: {
      ...profileCard,
      confirmed: true,
      generated_by: "user",
      updated_at: new Date().toISOString(),
    },
    persisted: false,
  }
}

function bindProfileCardButton() {
  $("#confirmProfileCard")?.addEventListener("click", confirmProfileCard)
}

async function loadSemanticSummary() {
  try {
    const summary = await fetchJson("/api/semantic/summary")
    state.semantic = summary
    $("#statusSemantic").textContent = `${summary.models.length} 表 / ${summary.metrics.length} 指标`
    renderSemanticSummary(summary)
  } catch (error) {
    $("#statusSemantic").textContent = "加载失败"
    $("#semanticSummary").innerHTML = `<div class="empty-state">语义层加载失败：${escapeHtml(error.message)}</div>`
  }
}

function renderSemanticSummary(summary) {
  $("#semanticSummary").innerHTML = `
    <article class="semantic-card">
      <div class="metric-label">Models</div>
      <h3>${summary.models.length} 个业务模型</h3>
      <ul>${summary.models.map((model) => `<li><strong>${escapeHtml(model.name)}</strong>：${escapeHtml(model.description)}</li>`).join("")}</ul>
    </article>
    <article class="semantic-card">
      <div class="metric-label">Metrics</div>
      <h3>${summary.metrics.length} 个指标</h3>
      <ul>${summary.metrics.map((metric) => `<li><strong>${escapeHtml(metric.name)}</strong>：${escapeHtml(metric.description)}</li>`).join("")}</ul>
    </article>
    <article class="semantic-card">
      <div class="metric-label">Relationships</div>
      <h3>${summary.relationships.length} 条关系</h3>
      <ul>${summary.relationships.map((item) => `<li>${escapeHtml(item.from_model)} → ${escapeHtml(item.to_model)}</li>`).join("")}</ul>
    </article>
    <article class="semantic-card">
      <div class="metric-label">Rules</div>
      <h3>业务规则</h3>
      <ul>${summary.business_rules.map((rule) => `<li>${escapeHtml(rule)}</li>`).join("")}</ul>
    </article>
  `
}

function bindEvents() {
  $$("[data-page-target]").forEach((button) => {
    button.addEventListener("click", () => setPage(button.dataset.pageTarget))
  })
  $$("[data-workspace-tab]").forEach((button) => {
    button.addEventListener("click", () => setWorkspaceTab(button.dataset.workspaceTab))
  })
  $$("[data-doc-tab]").forEach((button) => {
    button.addEventListener("click", () => setDocTab(button.dataset.docTab))
  })
  $$("[data-model-mode]").forEach((button) => {
    button.addEventListener("click", () => {
      state.modelMode = button.dataset.modelMode
      $$("[data-model-mode]").forEach((item) => item.classList.toggle("is-active", item === button))
      $("#modelForm").hidden = state.modelMode !== "custom"
      updateStatus()
    })
  })
  $$("[data-csv-model-mode]").forEach((button) => {
    button.addEventListener("click", () => {
      state.csvSemanticModelMode = button.dataset.csvModelMode
      $$("[data-csv-model-mode]").forEach((item) => item.classList.toggle("is-active", item === button))
      $("#csvModelForm").hidden = state.csvSemanticModelMode !== "custom"
      if (state.csvSemanticModelMode === "custom") syncCsvModelDefaults()
    })
  })
  $("#saveModel").addEventListener("click", () => {
    if (!$("#apiKey").value.trim()) {
      showToast("请填写 API key 后再保存自定义模型。")
      return
    }
    updateStatus()
    showToast("自定义模型已保存到当前页面。")
  })
  $("#questionForm").addEventListener("submit", (event) => {
    event.preventDefault()
    const input = $("#questionInput")
    const question = input.value.trim()
    if (!question) return
    input.value = ""
    sendQuestion(question)
  })
  $("#focusQuestion").addEventListener("click", () => {
    setWorkspaceTab("chat")
    $("#questionInput").focus()
  })
  $("#csvInput").addEventListener("change", (event) => {
    handleCsvUpload(event.target.files?.[0])
  })
  $("#reloadSemantic").addEventListener("click", loadSemanticSummary)
  $("#generateProfileWithLlm").addEventListener("click", generateProfileWithLlm)
}

function syncCsvModelDefaults() {
  if ($("#csvApiKey").value.trim()) return
  $("#csvProviderName").value = $("#providerName").value.trim() || "MiniMax"
  $("#csvProviderNote").value = $("#providerNote").value.trim() || "CSV Semantic"
  $("#csvBaseUrl").value = $("#baseUrl").value.trim() || "https://api.minimaxi.com/v1"
  $("#csvModelName").value = $("#modelName").value.trim() || "MiniMax-M2.7"
  $("#csvApiKey").value = $("#apiKey").value.trim()
}

function initOrientalHeroCanvas() {
  const canvas = $("#orientalHeroCanvas")
  if (!canvas) return
  const context = canvas.getContext("2d")
  let width = 0
  let height = 0
  let deviceScale = 1

  function resize() {
    const rect = canvas.getBoundingClientRect()
    deviceScale = Math.min(window.devicePixelRatio || 1, 2)
    width = Math.max(1, Math.floor(rect.width))
    height = Math.max(1, Math.floor(rect.height))
    canvas.width = Math.floor(width * deviceScale)
    canvas.height = Math.floor(height * deviceScale)
    context.setTransform(deviceScale, 0, 0, deviceScale, 0, 0)
  }

  function ridgeY(x, ridge, time) {
    const base = height * (0.5 + ridge * 0.11)
    const slow = Math.sin(x * 0.006 + time * 0.00025 + ridge * 1.7) * (36 + ridge * 8)
    const fine = Math.sin(x * 0.014 + time * 0.00042 + ridge * 2.3) * 16
    return base + slow + fine
  }

  function drawRidge(ridge, color, time) {
    context.beginPath()
    context.moveTo(0, height)
    for (let x = 0; x <= width + 8; x += 8) {
      context.lineTo(x, ridgeY(x, ridge, time))
    }
    context.lineTo(width, height)
    context.closePath()
    context.fillStyle = color
    context.fill()
  }

  function drawDataConstellation(time) {
    const nodes = 34
    context.save()
    context.translate(width * 0.58, height * 0.16)
    for (let i = 0; i < nodes; i += 1) {
      const angle = i * 0.78 + time * 0.00012
      const radius = 46 + (i % 7) * 24 + Math.sin(time * 0.0006 + i) * 8
      const x = Math.cos(angle) * radius + (i % 3) * 56
      const y = Math.sin(angle * 0.85) * radius * 0.56 + Math.floor(i / 8) * 58
      const alpha = 0.35 + (i % 5) * 0.09
      context.fillStyle = `rgba(201, 162, 74, ${alpha})`
      context.beginPath()
      context.arc(x, y, i % 6 === 0 ? 2.8 : 1.7, 0, Math.PI * 2)
      context.fill()
      if (i > 0 && i % 3 !== 0) {
        const prevAngle = (i - 1) * 0.78 + time * 0.00012
        const prevRadius = 46 + ((i - 1) % 7) * 24
        const px = Math.cos(prevAngle) * prevRadius + ((i - 1) % 3) * 56
        const py = Math.sin(prevAngle * 0.85) * prevRadius * 0.56 + Math.floor((i - 1) / 8) * 58
        context.strokeStyle = "rgba(245, 238, 219, 0.12)"
        context.lineWidth = 1
        context.beginPath()
        context.moveTo(px, py)
        context.lineTo(x, y)
        context.stroke()
      }
    }
    context.restore()
  }

  function drawSeal(time) {
    const size = Math.min(width, height) * 0.16
    const x = width - size - 46
    const y = 56
    context.save()
    context.translate(x, y)
    context.rotate(Math.sin(time * 0.00018) * 0.03)
    context.strokeStyle = "rgba(163, 58, 50, 0.82)"
    context.lineWidth = 2
    context.strokeRect(0, 0, size, size)
    context.strokeRect(size * 0.16, size * 0.16, size * 0.68, size * 0.68)
    context.fillStyle = "rgba(163, 58, 50, 0.74)"
    context.font = `${Math.max(16, size * 0.18)}px serif`
    context.textAlign = "center"
    context.fillText("语义", size / 2, size * 0.46)
    context.fillText("入境", size / 2, size * 0.72)
    context.restore()
  }

  function draw(time) {
    context.clearRect(0, 0, width, height)
    const wash = context.createLinearGradient(0, 0, width, height)
    wash.addColorStop(0, "rgba(21, 24, 20, 0.38)")
    wash.addColorStop(0.52, "rgba(33, 95, 103, 0.24)")
    wash.addColorStop(1, "rgba(163, 58, 50, 0.22)")
    context.fillStyle = wash
    context.fillRect(0, 0, width, height)

    drawDataConstellation(time)
    drawRidge(0, "rgba(157, 185, 165, 0.16)", time)
    drawRidge(1, "rgba(36, 90, 70, 0.28)", time)
    drawRidge(2, "rgba(21, 24, 20, 0.64)", time)
    drawSeal(time)

    context.strokeStyle = "rgba(245, 238, 219, 0.14)"
    context.lineWidth = 1
    for (let i = 0; i < 5; i += 1) {
      const y = height * (0.2 + i * 0.13) + Math.sin(time * 0.00035 + i) * 8
      context.beginPath()
      context.moveTo(width * 0.36, y)
      context.bezierCurveTo(width * 0.55, y - 40, width * 0.76, y + 42, width * 0.98, y - 12)
      context.stroke()
    }

    requestAnimationFrame(draw)
  }

  resize()
  window.addEventListener("resize", resize)
  requestAnimationFrame(draw)
}

function init() {
  bindEvents()
  renderDemoQuestions()
  renderMessages()
  updateStatus()
  loadSemanticSummary()
  initOrientalHeroCanvas()
}

init()
