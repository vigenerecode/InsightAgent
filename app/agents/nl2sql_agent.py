from __future__ import annotations

import re
import uuid
from os import getenv
from pathlib import Path
from typing import Any, TypedDict

from app.agents.minimax_planner import MiniMaxSQLPlanner
from app.api.schemas import ChatRequest, ChatResponse, ChartSpec, QueryTrace
from app.config import get_settings
from app.memory.schemas import AgentMemorySnapshot, ConversationTopicSummary, DatasourceProfileCard
from app.memory.store import JsonMemoryStore
from app.model_providers import ModelProviderConfig
from app.semantic_layer.loader import SemanticLayer, load_semantic_layer
from app.semantic_layer.retriever import SemanticRetriever, normalize_text
from app.tools.charting import recommend_chart
from app.tools.csv_datasource import prepare_csv_datasource
from app.tools.database import DuckDBClient
from app.tools.insight_writer import InsightWriter
from app.tools.sql_guard import SQLGuard, SQLValidationResult

try:  # LangGraph is part of the intended stack, but tests can still run without it installed.
    from langgraph.graph import END, StateGraph
except Exception:  # pragma: no cover - dependency fallback
    END = None
    StateGraph = None


class AgentState(TypedDict, total=False):
    request: ChatRequest
    question: str
    retrieved_context: list[str]
    sql: str
    validation: SQLValidationResult
    rows: list[dict[str, Any]]
    chart_spec: ChartSpec
    answer: str
    insights: list[str]
    warnings: list[str]
    confidence: float
    repair_attempts: int
    clarification: str
    used_llm_planner: bool
    memory_snapshot: AgentMemorySnapshot
    memory_context: list[str]


class OfflineSQLPlanner:
    """Deterministic planner that covers the portfolio demo without an LLM key."""

    def __init__(self, semantic: SemanticLayer) -> None:
        self.semantic = semantic

    def plan(self, question: str) -> str | None:
        q = normalize_text(question)
        if self._is_vague(q):
            return None

        csv_sql = self._single_table_csv_plan(question)
        if csv_sql:
            return csv_sql

        if self._has_any(q, ["退款率", "退款金额", "退款原因", "退款", "refund", "售后"]):
            if self._has_any(q, ["原因", "reason"]):
                return self._refund_by_reason()
            return self._refund_rate_by_category()

        if self._has_any(q, ["转化率", "conversion", "cvr", "转化"]):
            if self._has_any(q, ["下降", "原因", "source", "渠道", "来源"]):
                return self._conversion_by_source_last_30_days()
            return self._conversion_trend_last_30_days()

        if self._has_any(q, ["活跃用户", "active user", "dau", "活跃人数"]):
            if self._has_any(q, ["渠道", "来源", "source"]):
                return self._active_users_by_source()
            return self._active_user_trend()

        if self._has_any(q, ["客单价", "aov", "平均订单金额"]):
            if self._has_any(q, ["品类", "类目", "category"]):
                return self._aov_by_category()
            return self._aov_last_30_days()

        if self._has_any(q, ["订单", "order_count", "下单量", "订单数"]) and not self._has_any(
            q, ["gmv", "销售额", "营收"]
        ):
            if self._has_any(q, ["渠道", "来源", "source"]):
                return self._orders_by_channel()
            return self._order_trend()

        if self._has_any(q, ["gmv", "销售额", "营收", "成交额", "交易额", "revenue", "sales"]):
            if self._has_any(q, ["环比", "上个月", "上月", "mom", "month over month"]):
                return self._gmv_last_month_mom()
            if self._has_any(q, ["品类", "类目", "category"]):
                return self._gmv_by_category()
            if self._has_any(q, ["品牌", "brand"]):
                return self._gmv_by_brand()
            if self._has_any(q, ["渠道", "来源", "source"]):
                return self._gmv_by_channel()
            return self._gmv_trend_last_30_days()

        if self._has_any(q, ["top", "最高", "最多"]):
            return self._gmv_by_category()

        return self._overview_last_30_days()

    def _single_table_csv_plan(self, question: str) -> str | None:
        if self.semantic.project.get("source") != "csv" or len(self.semantic.models) != 1:
            return None

        model = next(iter(self.semantic.models.values()))
        filters = self._extract_exact_filters(question, model)
        if not filters:
            q = normalize_text(question)
            if self._has_any(q, ["查找", "查看", "显示", "列出", "select", "find", "show", "list"]):
                return f"SELECT * FROM {model.table}"
            return None

        where_clause = " AND ".join(
            f"{column.name} = {self._sql_literal(value, column.type)}" for column, value in filters
        )
        if self._asks_for_count(question):
            return f"SELECT COUNT(*) AS row_count FROM {model.table} WHERE {where_clause}"
        return f"SELECT * FROM {model.table} WHERE {where_clause}"

    @staticmethod
    def _extract_exact_filters(question: str, model) -> list[tuple[Any, str]]:
        column_lookup: dict[str, Any] = {}
        for column in model.columns:
            aliases = [column.name, column.name.replace("_", " "), *column.synonyms]
            for alias in aliases:
                column_lookup[OfflineSQLPlanner._normalize_field_name(alias)] = column

        filters: list[tuple[Any, str]] = []
        patterns = [
            r"[\"'“”‘’]([^\"'“”‘’]+)[\"'“”‘’]\s*(?:为|是|等于|=|equals?)\s*[\"'“”‘’]([^\"'“”‘’]+)[\"'“”‘’]",
            r"\b([A-Za-z_][\w ]+?)\s*(?:=|equals?)\s*[\"']([^\"']+)[\"']",
        ]
        for pattern in patterns:
            for match in re.finditer(pattern, question, flags=re.IGNORECASE):
                field, value = match.group(1).strip(), match.group(2).strip()
                column = column_lookup.get(OfflineSQLPlanner._normalize_field_name(field))
                if column is not None:
                    filters.append((column, value))

        deduped: list[tuple[Any, str]] = []
        seen: set[str] = set()
        for column, value in filters:
            if column.name not in seen:
                deduped.append((column, value))
                seen.add(column.name)
        return deduped

    @staticmethod
    def _normalize_field_name(value: str) -> str:
        return re.sub(r"[^0-9a-zA-Z]+", "_", value.casefold()).strip("_")

    @staticmethod
    def _asks_for_count(question: str) -> bool:
        q = normalize_text(question)
        return any(term in q for term in ["多少", "几条", "数量", "行数"]) or bool(
            re.search(r"\b(count|how many)\b", q)
        )

    @staticmethod
    def _sql_literal(value: str, column_type: str) -> str:
        cleaned = value.strip()
        if column_type in {"INTEGER", "DOUBLE"} and re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned):
            return cleaned
        return "'" + cleaned.replace("'", "''") + "'"

    @staticmethod
    def _has_any(question: str, terms: list[str]) -> bool:
        return any(term.casefold() in question for term in terms)

    def _is_vague(self, question: str) -> bool:
        vague = self._has_any(question, ["表现怎么样", "情况怎么样", "看一下最近", "最近表现"])
        metrics = [
            "gmv",
            "销售额",
            "营收",
            "订单",
            "转化",
            "退款",
            "活跃",
            "客单价",
            "aov",
        ]
        return vague and not self._has_any(question, metrics)

    @staticmethod
    def _gmv_expr() -> str:
        return "SUM(oi.quantity * oi.unit_price * (1 - oi.discount_rate))"

    def _gmv_last_month_mom(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (
          SELECT MAX(order_date) AS max_date FROM orders
        ),
        monthly AS (
          SELECT
            CASE
              WHEN o.order_date >= DATE_TRUNC('month', max_date) - INTERVAL '1 month'
                THEN 'last_month'
              ELSE 'previous_month'
            END AS period,
            {gmv} AS gmv
          FROM orders o
          JOIN order_items oi ON o.order_id = oi.order_id
          CROSS JOIN max_dates
          WHERE o.status <> 'cancelled'
            AND o.order_date >= DATE_TRUNC('month', max_date) - INTERVAL '2 month'
            AND o.order_date < DATE_TRUNC('month', max_date)
          GROUP BY 1
        )
        SELECT
          MAX(CASE WHEN period = 'last_month' THEN ROUND(gmv, 2) END) AS last_month_gmv,
          MAX(CASE WHEN period = 'previous_month' THEN ROUND(gmv, 2) END) AS previous_month_gmv,
          ROUND(
            (MAX(CASE WHEN period = 'last_month' THEN gmv END)
             - MAX(CASE WHEN period = 'previous_month' THEN gmv END))
            / NULLIF(MAX(CASE WHEN period = 'previous_month' THEN gmv END), 0),
            4
          ) AS mom_growth_rate
        FROM monthly
        """

    def _gmv_trend_last_30_days(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          o.order_date,
          ROUND({gmv}, 2) AS gmv,
          COUNT(DISTINCT o.order_id) AS order_count
        FROM orders o
        JOIN order_items oi ON o.order_id = oi.order_id
        CROSS JOIN max_dates
        WHERE o.status <> 'cancelled'
          AND o.order_date >= max_date - INTERVAL '29 days'
        GROUP BY 1
        ORDER BY 1
        """

    def _gmv_by_category(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          p.category,
          ROUND({gmv}, 2) AS gmv,
          COUNT(DISTINCT o.order_id) AS order_count
        FROM orders o
        JOIN order_items oi ON o.order_id = oi.order_id
        JOIN products p ON oi.product_id = p.product_id
        CROSS JOIN max_dates
        WHERE o.status <> 'cancelled'
          AND o.order_date >= max_date - INTERVAL '89 days'
        GROUP BY 1
        ORDER BY gmv DESC
        """

    def _gmv_by_brand(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          p.brand,
          ROUND({gmv}, 2) AS gmv,
          COUNT(DISTINCT o.order_id) AS order_count
        FROM orders o
        JOIN order_items oi ON o.order_id = oi.order_id
        JOIN products p ON oi.product_id = p.product_id
        CROSS JOIN max_dates
        WHERE o.status <> 'cancelled'
          AND o.order_date >= max_date - INTERVAL '89 days'
        GROUP BY 1
        ORDER BY gmv DESC
        LIMIT 10
        """

    def _gmv_by_channel(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          u.acquisition_channel,
          ROUND({gmv}, 2) AS gmv,
          COUNT(DISTINCT o.order_id) AS order_count
        FROM orders o
        JOIN users u ON o.user_id = u.user_id
        JOIN order_items oi ON o.order_id = oi.order_id
        CROSS JOIN max_dates
        WHERE o.status <> 'cancelled'
          AND o.order_date >= max_date - INTERVAL '89 days'
        GROUP BY 1
        ORDER BY gmv DESC
        """

    def _refund_rate_by_category(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders),
        category_sales AS (
          SELECT
            p.category,
            {gmv} AS gmv
          FROM orders o
          JOIN order_items oi ON o.order_id = oi.order_id
          JOIN products p ON oi.product_id = p.product_id
          CROSS JOIN max_dates
          WHERE o.status <> 'cancelled'
            AND o.order_date >= max_date - INTERVAL '89 days'
          GROUP BY 1
        ),
        category_refunds AS (
          SELECT
            p.category,
            SUM(r.refund_amount) AS refund_amount,
            COUNT(*) AS refund_count
          FROM refunds r
          JOIN order_items oi ON r.item_id = oi.item_id
          JOIN orders o ON oi.order_id = o.order_id
          JOIN products p ON oi.product_id = p.product_id
          CROSS JOIN max_dates
          WHERE o.order_date >= max_date - INTERVAL '89 days'
          GROUP BY 1
        )
        SELECT
          s.category,
          ROUND(COALESCE(refund_amount, 0), 2) AS refund_amount,
          ROUND(s.gmv, 2) AS gmv,
          ROUND(COALESCE(refund_amount, 0) / NULLIF(s.gmv, 0), 4) AS refund_rate,
          COALESCE(refund_count, 0) AS refund_count
        FROM category_sales s
        LEFT JOIN category_refunds r ON s.category = r.category
        ORDER BY refund_rate DESC
        """

    def _refund_by_reason(self) -> str:
        return """
        WITH max_dates AS (SELECT MAX(refund_date) AS max_date FROM refunds)
        SELECT
          reason,
          COUNT(*) AS refund_count,
          ROUND(SUM(refund_amount), 2) AS refund_amount
        FROM refunds
        CROSS JOIN max_dates
        WHERE refund_date >= max_date - INTERVAL '89 days'
        GROUP BY 1
        ORDER BY refund_amount DESC
        """

    def _conversion_by_source_last_30_days(self) -> str:
        return """
        WITH max_dates AS (SELECT MAX(session_date) AS max_date FROM sessions)
        SELECT
          traffic_source,
          COUNT(*) AS sessions,
          SUM(CASE WHEN converted THEN 1 ELSE 0 END) AS converted_sessions,
          ROUND(SUM(CASE WHEN converted THEN 1 ELSE 0 END) * 1.0 / NULLIF(COUNT(*), 0), 4) AS conversion_rate
        FROM sessions
        CROSS JOIN max_dates
        WHERE session_date >= max_date - INTERVAL '29 days'
        GROUP BY 1
        ORDER BY conversion_rate ASC
        """

    def _conversion_trend_last_30_days(self) -> str:
        return """
        WITH max_dates AS (SELECT MAX(session_date) AS max_date FROM sessions)
        SELECT
          session_date,
          COUNT(*) AS sessions,
          ROUND(SUM(CASE WHEN converted THEN 1 ELSE 0 END) * 1.0 / NULLIF(COUNT(*), 0), 4) AS conversion_rate
        FROM sessions
        CROSS JOIN max_dates
        WHERE session_date >= max_date - INTERVAL '29 days'
        GROUP BY 1
        ORDER BY 1
        """

    def _active_users_by_source(self) -> str:
        return """
        WITH max_dates AS (SELECT MAX(session_date) AS max_date FROM sessions)
        SELECT
          traffic_source,
          COUNT(DISTINCT user_id) AS active_user_count,
          COUNT(*) AS sessions
        FROM sessions
        CROSS JOIN max_dates
        WHERE session_date >= max_date - INTERVAL '29 days'
        GROUP BY 1
        ORDER BY active_user_count DESC
        """

    def _active_user_trend(self) -> str:
        return """
        WITH max_dates AS (SELECT MAX(session_date) AS max_date FROM sessions)
        SELECT
          session_date,
          COUNT(DISTINCT user_id) AS active_user_count,
          COUNT(*) AS sessions
        FROM sessions
        CROSS JOIN max_dates
        WHERE session_date >= max_date - INTERVAL '29 days'
        GROUP BY 1
        ORDER BY 1
        """

    def _aov_by_category(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          p.category,
          ROUND({gmv} / NULLIF(COUNT(DISTINCT o.order_id), 0), 2) AS aov,
          ROUND({gmv}, 2) AS gmv,
          COUNT(DISTINCT o.order_id) AS order_count
        FROM orders o
        JOIN order_items oi ON o.order_id = oi.order_id
        JOIN products p ON oi.product_id = p.product_id
        CROSS JOIN max_dates
        WHERE o.status <> 'cancelled'
          AND o.order_date >= max_date - INTERVAL '89 days'
        GROUP BY 1
        ORDER BY aov DESC
        """

    def _aov_last_30_days(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          ROUND({gmv} / NULLIF(COUNT(DISTINCT o.order_id), 0), 2) AS aov,
          ROUND({gmv}, 2) AS gmv,
          COUNT(DISTINCT o.order_id) AS order_count
        FROM orders o
        JOIN order_items oi ON o.order_id = oi.order_id
        CROSS JOIN max_dates
        WHERE o.status <> 'cancelled'
          AND o.order_date >= max_date - INTERVAL '29 days'
        """

    def _orders_by_channel(self) -> str:
        return """
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          u.acquisition_channel,
          COUNT(DISTINCT o.order_id) AS order_count
        FROM orders o
        JOIN users u ON o.user_id = u.user_id
        CROSS JOIN max_dates
        WHERE o.status <> 'cancelled'
          AND o.order_date >= max_date - INTERVAL '89 days'
        GROUP BY 1
        ORDER BY order_count DESC
        """

    def _order_trend(self) -> str:
        return """
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders)
        SELECT
          order_date,
          COUNT(DISTINCT order_id) AS order_count
        FROM orders
        CROSS JOIN max_dates
        WHERE status <> 'cancelled'
          AND order_date >= max_date - INTERVAL '29 days'
        GROUP BY 1
        ORDER BY 1
        """

    def _overview_last_30_days(self) -> str:
        gmv = self._gmv_expr()
        return f"""
        WITH max_dates AS (SELECT MAX(order_date) AS max_date FROM orders),
        sales AS (
          SELECT
            ROUND({gmv}, 2) AS gmv,
            COUNT(DISTINCT o.order_id) AS order_count,
            ROUND({gmv} / NULLIF(COUNT(DISTINCT o.order_id), 0), 2) AS aov
          FROM orders o
          JOIN order_items oi ON o.order_id = oi.order_id
          CROSS JOIN max_dates
          WHERE o.status <> 'cancelled'
            AND o.order_date >= max_date - INTERVAL '29 days'
        ),
        traffic AS (
          SELECT
            COUNT(DISTINCT user_id) AS active_user_count,
            ROUND(SUM(CASE WHEN converted THEN 1 ELSE 0 END) * 1.0 / NULLIF(COUNT(*), 0), 4) AS conversion_rate
          FROM sessions
          WHERE session_date >= (SELECT MAX(session_date) FROM sessions) - INTERVAL '29 days'
        )
        SELECT * FROM sales CROSS JOIN traffic
        """


class NL2SQLAgent:
    def __init__(
        self,
        semantic: SemanticLayer,
        db: DuckDBClient,
        model_provider: ModelProviderConfig | None = None,
        use_default_env: bool = True,
        memory_store: JsonMemoryStore | None = None,
        profile_card: DatasourceProfileCard | None = None,
        require_confirmed_profile: bool = False,
    ) -> None:
        self.semantic = semantic
        self.retriever = SemanticRetriever(semantic)
        self.db = db
        self.guard = SQLGuard(semantic.allowed_tables, semantic.default_row_limit)
        self.planner = OfflineSQLPlanner(semantic)
        self.memory_store = memory_store
        self.profile_card = profile_card
        self.require_confirmed_profile = require_confirmed_profile
        settings = get_settings()
        self.model_label = "离线模板 planner"
        self.llm_planner = None
        if model_provider is not None:
            self.model_label = self._format_model_label(model_provider)
            self.llm_planner = MiniMaxSQLPlanner(
                semantic,
                model_provider.api_key,
                model_provider.base_url,
                model_provider.model_name,
                model_provider.timeout_seconds,
            )
        elif use_default_env:
            api_key = settings.minimax_api_key or getenv("MINIMAX_API_KEY")
            self.model_label = f"环境变量模型 · {settings.llm_model}" if api_key else self.model_label
            self.llm_planner = (
                MiniMaxSQLPlanner(
                    semantic,
                    api_key,
                    settings.minimax_base_url,
                    settings.llm_model,
                    settings.minimax_timeout_seconds,
                )
                if settings.use_llm_planner and api_key
                else None
            )
        self.writer = InsightWriter()
        self.graph = self._build_graph()

    @classmethod
    def from_paths(
        cls,
        semantic_path: str | Path,
        db_path: str | Path,
        model_provider: ModelProviderConfig | None = None,
        use_default_env: bool = True,
        memory_store: JsonMemoryStore | None = None,
    ) -> "NL2SQLAgent":
        return cls(
            load_semantic_layer(Path(semantic_path)),
            DuckDBClient(db_path),
            model_provider=model_provider,
            use_default_env=use_default_env,
            memory_store=memory_store,
        )

    @classmethod
    def from_csv(
        cls,
        csv_path: str | Path,
        model_provider: ModelProviderConfig | None = None,
        use_default_env: bool = True,
        db_dir: str | Path = "data/csv_sources",
        memory_store: JsonMemoryStore | None = None,
        profile_card: DatasourceProfileCard | None = None,
        require_confirmed_profile: bool = False,
    ) -> "NL2SQLAgent":
        datasource = prepare_csv_datasource(csv_path, db_dir=db_dir, profile_card=profile_card)
        return cls(
            datasource.semantic,
            DuckDBClient(datasource.db_path),
            model_provider=model_provider,
            use_default_env=use_default_env,
            memory_store=memory_store,
            profile_card=profile_card,
            require_confirmed_profile=require_confirmed_profile,
        )

    def answer(self, request: ChatRequest) -> ChatResponse:
        memory_snapshot = self._build_memory_snapshot(request)
        state: AgentState = {
            "request": request,
            "question": request.question,
            "warnings": [],
            "memory_snapshot": memory_snapshot,
            "memory_context": memory_snapshot.prompt_context_parts(),
        }
        if self.graph is not None:
            state = self.graph.invoke(state)
        else:
            state = self._run_sequential(state)
        self._persist_topic_summary(request, state)
        return self._to_response(state)

    def _build_graph(self) -> Any | None:
        if StateGraph is None:
            return None
        graph = StateGraph(AgentState)
        graph.add_node("retrieve", self._retrieve_context)
        graph.add_node("generate_sql", self._generate_sql)
        graph.add_node("validate_sql", self._validate_sql)
        graph.add_node("execute_sql", self._execute_sql)
        graph.add_node("write_insights", self._write_insights)
        graph.set_entry_point("retrieve")
        graph.add_edge("retrieve", "generate_sql")
        graph.add_conditional_edges(
            "generate_sql",
            lambda state: "clarify" if state.get("clarification") else "validate",
            {"clarify": "write_insights", "validate": "validate_sql"},
        )
        graph.add_conditional_edges(
            "validate_sql",
            lambda state: "execute" if state["validation"].valid else "clarify",
            {"execute": "execute_sql", "clarify": "write_insights"},
        )
        graph.add_edge("execute_sql", "write_insights")
        graph.add_edge("write_insights", END)
        return graph.compile()

    def _run_sequential(self, state: AgentState) -> AgentState:
        state = self._retrieve_context(state)
        state = self._generate_sql(state)
        if state.get("clarification"):
            return self._write_insights(state)
        state = self._validate_sql(state)
        if not state["validation"].valid:
            return self._write_insights(state)
        state = self._execute_sql(state)
        return self._write_insights(state)

    def _retrieve_context(self, state: AgentState) -> AgentState:
        memory_context = state.get("memory_context", [])
        state["retrieved_context"] = [
            *memory_context,
            *self.retriever.context_for_question(state["question"]),
        ]
        return state

    def _generate_sql(self, state: AgentState) -> AgentState:
        sql = None
        used_llm_planner = False
        if self._profile_confirmation_required(state):
            state["clarification"] = "请先确认上传表格的结构化档案卡，再继续生成 SQL。"
            state["sql"] = ""
            state["repair_attempts"] = 0
            state["used_llm_planner"] = False
            return state
        if self.llm_planner is not None:
            result = self.llm_planner.plan(state["question"], state.get("retrieved_context", []))
            sql = result.sql
            used_llm_planner = sql is not None
            if result.warning:
                state.setdefault("warnings", []).append(result.warning)

        if not sql:
            sql = self.planner.plan(state["question"])
        state["repair_attempts"] = 0
        state["used_llm_planner"] = used_llm_planner
        if sql is None:
            state["clarification"] = "请补充要分析的指标或维度，例如 GMV、订单数、转化率、退款率、品类或渠道。"
            state["sql"] = ""
        else:
            state["sql"] = self._clean_sql(sql)
        return state

    def _validate_sql(self, state: AgentState) -> AgentState:
        validation = self.guard.validate(state["sql"])
        state["validation"] = validation
        if validation.valid:
            state["sql"] = validation.normalized_sql
        else:
            if state.get("used_llm_planner") and self._fallback_to_offline_sql(
                state,
                "LLM-generated SQL did not pass validation; fell back to the deterministic planner.",
            ):
                return state
            state.setdefault("warnings", []).extend(validation.errors)
        state.setdefault("warnings", []).extend(validation.warnings)
        return state

    def _execute_sql(self, state: AgentState) -> AgentState:
        try:
            state["rows"] = self.db.query(state["sql"])
            return state
        except Exception as exc:
            state.setdefault("warnings", []).append(f"SQL execution failed: {exc}")
            repaired = self._repair_sql(state["sql"], str(exc))
            if repaired and repaired != state["sql"]:
                validation = self.guard.validate(repaired)
                state["repair_attempts"] = 1
                state["validation"] = validation
                if validation.valid:
                    state["sql"] = validation.normalized_sql
                    state["rows"] = self.db.query(state["sql"])
                    state.setdefault("warnings", []).append("SQL was repaired once after a database error.")
                    return state
            if state.get("used_llm_planner") and self._fallback_to_offline_sql(
                state,
                "LLM-generated SQL failed during execution; fell back to the deterministic planner.",
            ):
                state["rows"] = self.db.query(state["sql"])
                return state
            state["rows"] = []
            return state

    def _fallback_to_offline_sql(self, state: AgentState, reason: str) -> bool:
        fallback = self.planner.plan(state["question"])
        if not fallback:
            return False
        fallback_sql = self._clean_sql(fallback)
        if fallback_sql == state.get("sql"):
            return False
        validation = self.guard.validate(fallback_sql)
        state["repair_attempts"] = state.get("repair_attempts", 0) + 1
        state["validation"] = validation
        if not validation.valid:
            return False
        state["sql"] = validation.normalized_sql
        state["used_llm_planner"] = False
        state.setdefault("warnings", []).append(reason)
        state.setdefault("warnings", []).extend(validation.warnings)
        return True

    def _write_insights(self, state: AgentState) -> AgentState:
        if state.get("clarification"):
            state["answer"] = state["clarification"]
            state["insights"] = ["当前问题缺少明确指标，Agent 已停止生成 SQL，避免误导性分析。"]
            state["chart_spec"] = ChartSpec(chart_type="table", title="Need clarification")
            state["confidence"] = 0.3
            return state
        if state.get("validation") and not state["validation"].valid:
            state["answer"] = "生成的 SQL 没有通过安全校验，因此没有执行。"
            state["insights"] = state["validation"].errors
            state["chart_spec"] = ChartSpec(chart_type="table", title="Validation failed")
            state["confidence"] = 0.2
            return state

        rows = state.get("rows", [])
        answer, insights, confidence = self.writer.write(state["question"], rows)
        state["answer"] = answer
        state["insights"] = insights
        state["chart_spec"] = recommend_chart(rows, title=self._chart_title(state["question"]))
        state["confidence"] = confidence
        return state

    def _to_response(self, state: AgentState) -> ChatResponse:
        validation = state.get("validation")
        return ChatResponse(
            answer=state.get("answer", ""),
            sql=state.get("sql", ""),
            rows=state.get("rows", []),
            chart_spec=state.get("chart_spec", ChartSpec()),
            insights=state.get("insights", []),
            warnings=list(dict.fromkeys(state.get("warnings", []))),
            confidence=state.get("confidence", 0.0),
            trace_id=str(uuid.uuid4()),
            trace=QueryTrace(
                retrieved_context=state.get("retrieved_context", []),
                memory_context=state.get("memory_context", []),
                memory=state.get("memory_snapshot", AgentMemorySnapshot()).trace_dict(),
                generated_sql=state.get("sql", ""),
                validation_result=validation.as_dict() if validation else {},
                repair_attempts=state.get("repair_attempts", 0),
                model_label=self.model_label,
            ),
        )

    def _build_memory_snapshot(self, request: ChatRequest) -> AgentMemorySnapshot:
        session_id = request.session_id or request.session_metadata.session_id or "default"
        metadata = request.session_metadata.model_copy(update={"session_id": session_id})
        datasource_id = request.datasource_id or self.semantic.project.get("datasource_id", "duckdb-local")

        profile_card = request.profile_card or self.profile_card
        if profile_card is None and self.memory_store is not None:
            profile_card = self.memory_store.load_profile_card(session_id, datasource_id)
            if profile_card is None:
                semantic_datasource_id = self.semantic.project.get("datasource_id")
                if semantic_datasource_id and semantic_datasource_id != datasource_id:
                    profile_card = self.memory_store.load_profile_card(session_id, semantic_datasource_id)

        topic_summary = None
        if self.memory_store is not None:
            topic_summary = self.memory_store.load_topic_summary(session_id)

        return AgentMemorySnapshot(
            session_metadata=metadata,
            profile_card=profile_card,
            topic_summary=topic_summary,
        )

    def _profile_confirmation_required(self, state: AgentState) -> bool:
        if not self.require_confirmed_profile:
            return False
        if self.semantic.project.get("source") != "csv":
            return False
        profile_card = state.get("memory_snapshot", AgentMemorySnapshot()).profile_card
        return profile_card is None or not profile_card.confirmed

    def _persist_topic_summary(self, request: ChatRequest, state: AgentState) -> None:
        if self.memory_store is None or not request.session_id:
            return
        if not state.get("sql"):
            return
        validation = state.get("validation")
        tables = sorted(validation.referenced_tables) if validation else []
        columns = self._referenced_profile_columns(state.get("sql", ""), state.get("memory_snapshot"))
        if not columns and state.get("rows"):
            columns = list(state["rows"][0].keys())[:12]
        topics = []
        if tables or columns:
            label = ", ".join(tables) if tables else "query result"
            if columns:
                label = f"{label}: {', '.join(columns[:6])}"
            topics.append(label)
        current = self.memory_store.load_topic_summary(request.session_id) or ConversationTopicSummary(
            session_id=request.session_id
        )
        self.memory_store.save_topic_summary(current.updated_with(topics, tables, columns))

    @staticmethod
    def _referenced_profile_columns(
        sql: str,
        snapshot: AgentMemorySnapshot | None,
    ) -> list[str]:
        if snapshot is None or snapshot.profile_card is None:
            return []
        found = []
        for column in snapshot.profile_card.columns:
            pattern = rf"(?<![A-Za-z0-9_]){re.escape(column.sql_column)}(?![A-Za-z0-9_])"
            if re.search(pattern, sql, flags=re.IGNORECASE):
                found.append(column.sql_column)
        return found

    @staticmethod
    def _clean_sql(sql: str) -> str:
        return re.sub(r"\n\s+", "\n", sql.strip())

    @staticmethod
    def _repair_sql(sql: str, error: str) -> str | None:
        if "syntax" in error.lower():
            return sql.replace("::", " AS ")
        return None

    @staticmethod
    def _chart_title(question: str) -> str:
        cleaned = question.strip()
        return cleaned[:48] + ("..." if len(cleaned) > 48 else "")

    @staticmethod
    def _format_model_label(model_provider: ModelProviderConfig) -> str:
        note = f" · {model_provider.note}" if model_provider.note else ""
        return f"{model_provider.provider_name}{note} · {model_provider.model_name}"
