"""AST-based SQL security validator using SQLGlot."""

import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError


ALLOWED_TABLES: frozenset[str] = frozenset(
    {"platforms", "campaigns", "ad_sets", "daily_spends"}
)

FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Alter,
    exp.Create,
    exp.Command,
    exp.Merge,
    exp.Set,
    exp.Show,
    exp.Explain if hasattr(exp, "Explain") else exp.Command,
    exp.Into,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.CurrentVersion,
)

FORBIDDEN_FUNCTIONS: frozenset[str] = frozenset(
    {
        "pg_sleep",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "lo_import",
        "lo_export",
        "dblink",
        "dblink_exec",
        "query_to_xml",
        "current_setting",
        "set_config",
        "inet_server_addr",
        "inet_client_addr",
        "version",
        "copy",
    }
)

_PARAM_PATTERN = re.compile(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)")


class SQLValidationError(ValueError):
    """Raised when generated SQL violates read-only or allowlist rules."""


@dataclass(frozen=True)
class ValidatedSQL:
    """Validated SQL query and extracted parameter names."""

    sql: str
    parameter_names: frozenset[str]


class SQLValidator:
    """Validates LLM-generated SQL against strict read-only and allowlist policies."""

    def __init__(
        self,
        allowed_tables: frozenset[str] = ALLOWED_TABLES,
        max_rows: int = 100,
    ) -> None:
        self.allowed_tables = allowed_tables
        self.max_rows = max_rows

    def validate(
        self,
        sql: str,
        parameters: dict[str, object] | None = None,
        required_data_source: str | None = None,
    ) -> ValidatedSQL:
        """
        Validate that `sql` is a single, safe PostgreSQL SELECT query.

        Raises SQLValidationError if any check fails.
        """
        if not sql or not sql.strip():
            raise SQLValidationError("SQL query is empty.")

        cleaned = sql.strip().rstrip(";").strip()
        if not cleaned:
            raise SQLValidationError("SQL query is empty.")

        # Reject obvious multi-statement semicolons outside string literals
        try:
            expressions = sqlglot.parse(cleaned, read="postgres")
        except ParseError as exc:
            raise SQLValidationError(f"Invalid SQL syntax: {exc}") from exc

        if len(expressions) != 1 or expressions[0] is None:
            raise SQLValidationError("Multiple or empty SQL statements are not allowed.")

        ast = expressions[0]

        if not isinstance(ast, (exp.Select, exp.Union)):
            raise SQLValidationError(
                f"Only SELECT queries are permitted; got {type(ast).__name__}."
            )

        # Walk AST for forbidden statement/clause nodes
        for node in ast.walk():
            if isinstance(node, FORBIDDEN_NODE_TYPES):
                raise SQLValidationError(
                    f"Disallowed SQL construct detected: {type(node).__name__}."
                )
            if isinstance(node, exp.Anonymous):
                func_name = node.name.lower()
                if func_name in FORBIDDEN_FUNCTIONS:
                    raise SQLValidationError(
                        f"Disallowed SQL function detected: {func_name}."
                    )
            if isinstance(node, exp.Func):
                func_name = node.sql_name().lower()
                if func_name in FORBIDDEN_FUNCTIONS:
                    raise SQLValidationError(
                        f"Disallowed SQL function detected: {func_name}."
                    )

        # Collect CTE names so they are not flagged as unknown tables
        cte_names: set[str] = set()
        for cte in ast.find_all(exp.CTE):
            alias = cte.alias_or_name
            if alias:
                cte_names.add(alias.lower())

        # Validate every referenced table against allowlist + CTE names
        for table in ast.find_all(exp.Table):
            if table.db:
                schema_name = table.db.lower()
                if schema_name not in {"public"}:
                    raise SQLValidationError(
                        f"Access to schema '{table.db}' is not permitted."
                    )
            table_name = table.name.lower()
            if not table_name:
                continue
            if table_name not in self.allowed_tables and table_name not in cte_names:
                raise SQLValidationError(
                    f"Table '{table.name}' is not in the allowed table list."
                )

        # Enforce LIMIT cap on top-level query while preserving :param placeholders
        limit_node = ast.args.get("limit")
        rendered_sql = cleaned
        if limit_node is None:
            rendered_sql = f"{cleaned} LIMIT {self.max_rows}"
        else:
            limit_expr = limit_node.expression
            if isinstance(limit_expr, exp.Literal) and limit_expr.is_int:
                if int(limit_expr.this) > self.max_rows:
                    rendered_sql = f"SELECT * FROM ({cleaned}) AS _bounded_query LIMIT {self.max_rows}"
            else:
                rendered_sql = f"SELECT * FROM ({cleaned}) AS _bounded_query LIMIT {self.max_rows}"

        # Extract named parameters (:param) outside single-quoted string literals
        sql_without_strings = re.sub(r"'[^']*'", "''", cleaned)
        param_names = frozenset(_PARAM_PATTERN.findall(sql_without_strings))

        provided_params = set((parameters or {}).keys())
        missing_params = param_names - provided_params
        if missing_params:
            raise SQLValidationError(
                f"Missing SQL query parameters: {', '.join(sorted(missing_params))}"
            )

        # Enforce strict data_source isolation when required_data_source is specified
        if required_data_source:
            scoped_tables = {"campaigns", "ad_sets", "daily_spends"}
            referenced_tables = {t.name.lower() for t in ast.find_all(exp.Table) if t.name}
            if referenced_tables & scoped_tables:
                has_data_source_col = any(
                    col.name.lower() == "data_source" for col in ast.find_all(exp.Column)
                )
                if not has_data_source_col:
                    raise SQLValidationError(
                        f"Query must filter by data_source = :data_source for active source '{required_data_source}'."
                    )
                if (parameters or {}).get("data_source") != required_data_source:
                    raise SQLValidationError(
                        f"Query parameter 'data_source' must equal '{required_data_source}'."
                    )

        return ValidatedSQL(sql=rendered_sql, parameter_names=param_names)
