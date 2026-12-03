"""Tests for SQLGlot AST-based SQL security validator."""

import pytest

from app.services.sql_validator import SQLValidationError, SQLValidator


@pytest.fixture()
def validator() -> SQLValidator:
    return SQLValidator(max_rows=50)


def test_valid_select_with_parameters_and_cte(validator: SQLValidator):
    sql = """
    WITH camp_totals AS (
        SELECT c.campaign_name, SUM(ds.amount_spent) AS total_spend
        FROM daily_spends ds
        JOIN campaigns c ON c.campaign_id = ds.campaign_id
        WHERE ds.spend_date BETWEEN :start_date AND :end_date
        GROUP BY c.campaign_name
    )
    SELECT campaign_name, total_spend FROM camp_totals ORDER BY total_spend DESC
    """
    validated = validator.validate(
        sql,
        parameters={"start_date": "2026-11-01", "end_date": "2026-12-03"},
    )
    assert "LIMIT 50" in validated.sql.upper()
    assert validated.parameter_names == frozenset({"start_date", "end_date"})


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "DROP TABLE campaigns",
        "DELETE FROM daily_spends WHERE spend_id = 1",
        "INSERT INTO platforms (platform_name) VALUES ('TikTok')",
        "UPDATE campaigns SET status = 'paused'",
        "ALTER TABLE campaigns ADD COLUMN foo TEXT",
        "TRUNCATE TABLE daily_spends",
        "CREATE TABLE evil (id INT)",
        "SELECT * FROM campaigns; DROP TABLE daily_spends;",
        "SELECT * FROM daily_spends WHERE 1=1; DELETE FROM campaigns;",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT * FROM information_schema.columns",
        "SELECT * FROM users",
        "SELECT pg_sleep(10)",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT version()",
        "SELECT * INTO temp_copy FROM campaigns",
    ],
)
def test_rejects_unsafe_or_disallowed_sql(validator: SQLValidator, malicious_sql: str):
    with pytest.raises(SQLValidationError):
        validator.validate(malicious_sql, parameters={})


def test_rejects_missing_bind_parameters(validator: SQLValidator):
    sql = "SELECT * FROM campaigns WHERE campaign_name = :campaign_name"
    with pytest.raises(SQLValidationError, match="Missing SQL query parameters"):
        validator.validate(sql, parameters={})


def test_caps_excessive_limit(validator: SQLValidator):
    sql = "SELECT campaign_name FROM campaigns LIMIT 5000"
    validated = validator.validate(sql, parameters={})
    assert "LIMIT 50" in validated.sql.upper()
