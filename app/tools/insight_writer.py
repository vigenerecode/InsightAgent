from __future__ import annotations

from typing import Any

import pandas as pd


class InsightWriter:
    """Turns query results or uploaded reports into concise analyst-style insights."""

    def write(self, question: str, rows: list[dict[str, Any]]) -> tuple[str, list[str], float]:
        if not rows:
            return (
                "没有查到符合条件的数据。可以放宽时间范围或检查筛选条件。",
                ["结果集为空，当前无法判断趋势或异常。"],
                0.45,
            )

        df = pd.DataFrame(rows)
        insights = self._insights_from_df(df)
        answer = self._headline(question, df, insights)
        confidence = 0.78 if len(df) >= 3 else 0.68
        return answer, insights, confidence

    def interpret_dataframe(self, df: pd.DataFrame, report_name: str) -> dict[str, list[str] | str]:
        safe_df = df.copy()
        insights = self._insights_from_df(safe_df)
        anomalies = self._anomalies_from_df(safe_df)
        next_steps = self._next_steps(safe_df)
        summary = f"{report_name} 共包含 {len(safe_df)} 行、{len(safe_df.columns)} 列。{insights[0] if insights else '建议先明确核心指标再继续分析。'}"
        return {
            "summary": summary,
            "insights": insights,
            "anomalies": anomalies,
            "next_steps": next_steps,
        }

    def _headline(self, question: str, df: pd.DataFrame, insights: list[str]) -> str:
        first_numeric = self._numeric_columns(df)
        if len(df) == 1 and first_numeric:
            values = ", ".join(f"{col}={self._format_value(df.iloc[0][col])}" for col in first_numeric[:3])
            return f"针对“{question}”，查询结果为：{values}。"
        return f"针对“{question}”，已返回 {len(df)} 条结果。{insights[0] if insights else ''}".strip()

    def _insights_from_df(self, df: pd.DataFrame) -> list[str]:
        insights: list[str] = []
        numeric_columns = self._numeric_columns(df)
        category_columns = [
            col
            for col in df.columns
            if col not in numeric_columns and not pd.api.types.is_datetime64_any_dtype(df[col])
        ]

        for column in numeric_columns[:3]:
            series = pd.to_numeric(df[column], errors="coerce").dropna()
            if series.empty:
                continue
            max_idx = series.idxmax()
            min_idx = series.idxmin()
            if category_columns:
                label_col = category_columns[0]
                insights.append(
                    f"{label_col}={df.loc[max_idx, label_col]} 的 {column} 最高，为 {self._format_value(series.loc[max_idx])}；"
                    f"{label_col}={df.loc[min_idx, label_col]} 最低，为 {self._format_value(series.loc[min_idx])}。"
                )
            else:
                insights.append(
                    f"{column} 的均值为 {self._format_value(series.mean())}，最大值为 {self._format_value(series.max())}。"
                )

        if len(df) >= 2 and numeric_columns:
            column = numeric_columns[0]
            series = pd.to_numeric(df[column], errors="coerce").dropna()
            if len(series) >= 2:
                delta = series.iloc[-1] - series.iloc[0]
                direction = "上升" if delta > 0 else "下降" if delta < 0 else "持平"
                insights.append(f"{column} 从首行到末行整体{direction}，变化量为 {self._format_value(delta)}。")

        return insights[:5] or ["结果表已生成，可进一步按时间、品类或渠道拆分查看。"]

    def _anomalies_from_df(self, df: pd.DataFrame) -> list[str]:
        anomalies: list[str] = []
        for column in self._numeric_columns(df):
            series = pd.to_numeric(df[column], errors="coerce").dropna()
            if len(series) < 4 or series.std() == 0:
                continue
            threshold = series.mean() + 1.5 * series.std()
            high_points = df.loc[series[series > threshold].index]
            for _, row in high_points.head(3).iterrows():
                label = self._row_label(row, exclude=column)
                anomalies.append(f"{label} 的 {column} 明显偏高，为 {self._format_value(row[column])}。")
        return anomalies or ["未发现明显的高波动异常点。"]

    def _next_steps(self, df: pd.DataFrame) -> list[str]:
        columns = set(df.columns)
        steps = ["按时间维度查看趋势，确认变化是否持续。"]
        if {"category", "refund_rate"} & columns:
            steps.append("继续按退款原因和品牌拆分，定位售后异常来源。")
        if {"traffic_source", "conversion_rate"} & columns:
            steps.append("对比各流量来源的转化漏斗，检查是否存在投放质量问题。")
        steps.append("抽取 Top/Bottom 分组做样本复核，避免只看聚合指标。")
        return steps[:4]

    @staticmethod
    def _numeric_columns(df: pd.DataFrame) -> list[str]:
        return [
            column
            for column in df.columns
            if pd.api.types.is_numeric_dtype(df[column]) and not column.lower().endswith("_id")
        ]

    @staticmethod
    def _format_value(value: Any) -> str:
        if pd.isna(value):
            return "N/A"
        if isinstance(value, float):
            if abs(value) < 1:
                return f"{value:.2%}"
            return f"{value:,.2f}"
        return str(value)

    @staticmethod
    def _row_label(row: pd.Series, exclude: str) -> str:
        for column, value in row.items():
            if column != exclude and not pd.api.types.is_number(value):
                return f"{column}={value}"
        return "该分组"
