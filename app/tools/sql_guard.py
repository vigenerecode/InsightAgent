from __future__ import annotations

import re
from dataclasses import dataclass, field

try:
    import sqlglot
    from sqlglot import exp
except Exception:  # pragma: no cover - fallback for a partially installed environment
    sqlglot = None
    exp = None


FORBIDDEN_KEYWORDS = {
    "alter",
    "attach",
    "copy",
    "create",
    "delete",
    "drop",
    "insert",
    "merge",
    "pragma",
    "replace",
    "truncate",
    "update",
    "vacuum",
}


@dataclass
class SQLValidationResult:
    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    normalized_sql: str = ""
    referenced_tables: set[str] = field(default_factory=set)

    def as_dict(self) -> dict[str, object]:
        return {
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "normalized_sql": self.normalized_sql,
            "referenced_tables": sorted(self.referenced_tables),
        }


class SQLGuard:
    def __init__(self, allowed_tables: set[str], row_limit: int = 200) -> None:
        self.allowed_tables = {table.lower() for table in allowed_tables}
        self.row_limit = row_limit

    def validate(self, sql: str) -> SQLValidationResult:
        sql = sql.strip().rstrip(";")
        errors: list[str] = []
        warnings: list[str] = []

        if not sql:
            return SQLValidationResult(valid=False, errors=["SQL is empty"])
        if ";" in sql:
            errors.append("Only one SQL statement is allowed")

        keyword_hits = FORBIDDEN_KEYWORDS & set(re.findall(r"\b[a-zA-Z_]+\b", sql.casefold()))
        if keyword_hits:
            errors.append(f"Forbidden SQL keywords found: {', '.join(sorted(keyword_hits))}")

        if sqlglot is None:
            return self._fallback_validate(sql, errors, warnings)

        try:
            statements = sqlglot.parse(sql, read="duckdb")
        except Exception as exc:
            errors.append(f"SQL parse error: {exc}")
            return SQLValidationResult(valid=False, errors=errors)

        if len(statements) != 1:
            errors.append("Only one SQL statement is allowed")
            return SQLValidationResult(valid=False, errors=errors)

        parsed = statements[0]
        if not isinstance(parsed, (exp.Select, exp.Union)) and not (
            isinstance(parsed, exp.With) and isinstance(parsed.this, exp.Select)
        ):
            errors.append("Only SELECT queries are allowed")

        cte_names = {cte.alias_or_name.lower() for cte in parsed.find_all(exp.CTE)}
        referenced_tables = {
            table.name.lower()
            for table in parsed.find_all(exp.Table)
            if table.name and table.name.lower() not in cte_names
        }
        unknown_tables = referenced_tables - self.allowed_tables
        if unknown_tables:
            errors.append(f"Unknown or unauthorized tables: {', '.join(sorted(unknown_tables))}")

        normalized = parsed.sql(dialect="duckdb")
        if not self._has_limit(parsed):
            warnings.append(f"SQLGuard 已自动追加 LIMIT {self.row_limit}，用于避免一次性返回过多数据。")
            normalized = f"{normalized.rstrip(';')} LIMIT {self.row_limit}"

        return SQLValidationResult(
            valid=not errors,
            errors=errors,
            warnings=warnings,
            normalized_sql=normalized,
            referenced_tables=referenced_tables,
        )

    def _fallback_validate(
        self, sql: str, errors: list[str], warnings: list[str]
    ) -> SQLValidationResult:
        if not re.match(r"^\s*(with|select)\b", sql, flags=re.IGNORECASE):
            errors.append("Only SELECT queries are allowed")
        referenced_tables = {
            match.group(1).lower()
            for match in re.finditer(r"\b(?:from|join)\s+([a-zA-Z_][\w]*)", sql, re.IGNORECASE)
        }
        unknown_tables = referenced_tables - self.allowed_tables
        if unknown_tables:
            errors.append(f"Unknown or unauthorized tables: {', '.join(sorted(unknown_tables))}")
        normalized = sql
        if not re.search(r"\blimit\s+\d+\b", sql, flags=re.IGNORECASE):
            warnings.append(f"SQLGuard 已自动追加 LIMIT {self.row_limit}，用于避免一次性返回过多数据。")
            normalized = f"{sql} LIMIT {self.row_limit}"
        return SQLValidationResult(
            valid=not errors,
            errors=errors,
            warnings=warnings,
            normalized_sql=normalized,
            referenced_tables=referenced_tables,
        )

    @staticmethod
    def _has_limit(parsed: "exp.Expression") -> bool:
        return parsed.args.get("limit") is not None
