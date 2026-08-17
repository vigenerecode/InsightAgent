from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pandas as pd


class DuckDBClient:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def query(self, sql: str) -> list[dict[str, Any]]:
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"DuckDB database not found: {self.db_path}. Run `python scripts/build_demo_data.py` first."
            )
        with duckdb.connect(str(self.db_path), read_only=True) as connection:
            df = connection.execute(sql).fetchdf()
        return df.replace({pd.NA: None}).to_dict(orient="records")

    def query_df(self, sql: str) -> pd.DataFrame:
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"DuckDB database not found: {self.db_path}. Run `python scripts/build_demo_data.py` first."
            )
        with duckdb.connect(str(self.db_path), read_only=True) as connection:
            return connection.execute(sql).fetchdf()
