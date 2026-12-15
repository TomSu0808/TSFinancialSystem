"""数据库连接与初始化。

默认单文件 SQLite（data.db），地址可由环境变量覆盖：
  - DATABASE_URL：直接指定完整连接串（如上云切到 PostgreSQL）。
  - DATA_DIR：只改 SQLite 文件所在目录（上云时指向挂载的持久卷，
    数据就不会随容器重建而丢失）。
两者都不设时，落在 backend/ 目录下，本地开发行为不变。
"""
import os
from pathlib import Path

from sqlalchemy import text
from sqlmodel import SQLModel, Session, create_engine

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    data_dir = Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parent)
    data_dir.mkdir(parents=True, exist_ok=True)
    DB_PATH = data_dir / "data.db"
    DATABASE_URL = f"sqlite:///{DB_PATH}"

IS_SQLITE = DATABASE_URL.startswith("sqlite")

# check_same_thread=False 允许 FastAPI 多线程访问同一 SQLite 连接（仅 SQLite 需要）
engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"check_same_thread": False} if IS_SQLITE else {},
)


def _table_exists(conn, table: str) -> bool:
    """判断表是否存在，兼容 SQLite 和 PostgreSQL。"""
    if IS_SQLITE:
        rows = conn.execute(text(f'PRAGMA table_info("{table}")')).fetchall()
        return bool(rows)
    else:
        result = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = :t"
            ),
            {"t": table},
        ).fetchone()
        return result is not None


def _column_exists(conn, table: str, col: str) -> bool:
    """判断列是否存在，兼容 SQLite 和 PostgreSQL。"""
    if IS_SQLITE:
        rows = conn.execute(text(f'PRAGMA table_info("{table}")')).fetchall()
        return any(row[1] == col for row in rows)
    else:
        result = conn.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :t AND column_name = :c"
            ),
            {"t": table, "c": col},
        ).fetchone()
        return result is not None


def _migrate_add_user_id() -> None:
    """给历史已存在的表补缺失列（create_all 不会改已有表）。

    幂等：列已存在则跳过。兼容 SQLite 和 PostgreSQL。
    """
    # 表名 -> 需要补的列（列名: SQL 类型片段）
    wanted = {
        "user": {
            "email_normalized": "VARCHAR",
            "email_verified": "INTEGER DEFAULT 0",
            "email_verified_at": "DATETIME",
            "password_changed_at": "DATETIME",
            "last_login_at": "DATETIME",
            "status": "VARCHAR DEFAULT 'active'",
            "security_question_key": "VARCHAR",
            "security_answer_hash": "VARCHAR",
            "security_question_updated_at": "DATETIME",
        },
        "platform": {"user_id": "INTEGER", "allow_negative_cash": "BOOLEAN DEFAULT FALSE"},
        "holding": {
            "user_id": "INTEGER",
            "source": "VARCHAR DEFAULT 'manual'",
            "status": "VARCHAR DEFAULT 'open'",
            "realized_pnl": "FLOAT DEFAULT 0",
            "realized_pnl_incomplete": "BOOLEAN DEFAULT FALSE",
            "realized_income": "FLOAT DEFAULT 0",
            "cost_value": "FLOAT",
        },
        "note": {
            "user_id": "INTEGER",
            "related_holding_id": "INTEGER",
            "source_report_id": "INTEGER",
            "symbol": "VARCHAR",
            "note_type": "VARCHAR DEFAULT 'general'",
            "status": "VARCHAR DEFAULT 'active'",
            "tags": "VARCHAR",
            "metric": "VARCHAR",
            "review_date": "VARCHAR",
            "trigger_condition": "VARCHAR",
            "report_version": "INTEGER",
            "last_reviewed_at": "DATETIME",
        },
        "snapshot": {"user_id": "INTEGER", "day": "VARCHAR"},
        "dailypnl": {"details_json": "TEXT DEFAULT '[]'"},
        "automationrun": {"user_id": "INTEGER"},
        "transaction": {
            "holding_id": "INTEGER",
            "cash_currency": "VARCHAR",
            "fx_rate": "FLOAT",
        },
        "importsession": {
            "platform_id": "INTEGER",
            "broker_type": "VARCHAR DEFAULT ''",
            "file_name": "VARCHAR",
            "detected_fields": "TEXT",
            "user_mapping": "TEXT",
            "rows_json": "TEXT",
            "summary_json": "TEXT",
            "status": "VARCHAR DEFAULT 'previewed'",
            "created_transaction_count": "INTEGER DEFAULT 0",
            "skipped_duplicate_count": "INTEGER DEFAULT 0",
            "created_at": "DATETIME",
        },
        "reconsnapshot": {
            "import_session_id": "INTEGER",
            "platform_id": "INTEGER",
            "symbol": "VARCHAR DEFAULT ''",
            "name": "VARCHAR DEFAULT ''",
            "currency": "VARCHAR",
            "broker_quantity": "FLOAT",
            "system_quantity": "FLOAT",
            "quantity_diff": "FLOAT",
            "broker_cost": "FLOAT",
            "system_cost": "FLOAT",
            "cost_diff": "FLOAT",
            "status": "VARCHAR DEFAULT 'matched'",
            "detail_json": "TEXT",
            "created_at": "DATETIME",
        },
        "researchreport": {
            "user_id": "INTEGER",
            "template_key": "VARCHAR DEFAULT ''",
            "title": "VARCHAR DEFAULT ''",
            "target_name": "VARCHAR DEFAULT ''",
            "symbol": "VARCHAR",
            "market": "VARCHAR",
            "report_language": "VARCHAR DEFAULT 'zh'",
            "related_holding_id": "INTEGER",
            "status": "VARCHAR DEFAULT 'draft'",
            "input_context_md": "TEXT",
            "skill_md": "TEXT",
            "prompt_md": "TEXT",
            "report_md": "TEXT",
            "sources_json": "TEXT",
            "error_message": "TEXT",
            "provider": "VARCHAR",
            "model": "VARCHAR",
            "base_url": "VARCHAR",
            "user_ai_key_id": "INTEGER",
            "provider_response_id": "VARCHAR",
            "parent_report_id": "INTEGER",
            "version": "INTEGER DEFAULT 1",
            "execution_mode": "VARCHAR DEFAULT 'standard'",
            "engine": "VARCHAR",
            "engine_version": "VARCHAR",
            "engine_commit": "VARCHAR",
            "report_json": "TEXT",
            "multi_agent_json": "TEXT",
            "input_snapshot_json": "TEXT",
            "usage_json": "TEXT",
            "budget_json": "TEXT",
            "source_status_json": "TEXT",
            "data_cutoff": "VARCHAR",
            "idempotency_key": "VARCHAR",
            "progress_stage": "VARCHAR",
            "started_at": "DATETIME",
            "completed_at": "DATETIME",
            "created_at": "DATETIME",
            "updated_at": "DATETIME",
        },
    }
    with engine.connect() as conn:
        for table, columns in wanted.items():
            if not _table_exists(conn, table):
                continue  # 表还不存在（首次启动由 create_all 负责）
            for col, col_type in columns.items():
                if not _column_exists(conn, table, col):
                    conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {col} {col_type}'))
        conn.commit()


def _migrate_ai_providers() -> None:
    """只保留 gpt / deepseek 两个 Provider，并把 DeepSeek 默认模型收敛到 flash。

    一次性、幂等：
    - 删除 glm / claude 的已存 Key（这两个 Provider 已从系统中移除）。
    - 把 DeepSeek Key 的 default_model 从已退役的别名改到 deepseek-flash。
    - 历史投研报告不改写：当时用 v4-pro 生成的记录保留原样，追问仍可继续。
    """
    wanted = {"provider": "VARCHAR", "default_model": "VARCHAR"}
    with engine.begin() as conn:
        if not _table_exists(conn, "useraikey"):
            return
        for col, col_type in wanted.items():
            if not _column_exists(conn, "useraikey", col):
                return  # 表结构异常，交给 create_all
        removed = conn.execute(
            text('DELETE FROM "useraikey" WHERE lower(provider) IN (\'glm\', \'claude\', \'anthropic\', \'zhipu\')')
        ).rowcount
        conn.execute(
            text(
                'UPDATE "useraikey" SET default_model = :new '
                "WHERE lower(provider) = 'deepseek' AND ("
                "default_model IS NULL OR trim(default_model) = '' "
                "OR lower(default_model) IN ("
                "'deepseek-v4-pro', 'deepseek-v4-flash', 'deepseek-v4-flash-vision-exp')"
                ")"
            ),
            {"new": "deepseek-flash"},
        )
    if removed:
        print(f"[MIGRATE] 已移除 {removed} 条已停用 Provider（GLM/Claude）的 AI Key")


def init_db() -> None:
    """建表（已存在则跳过）+ 轻量迁移。在应用启动时调用。"""
    # 确保模型已被导入并注册到 SQLModel.metadata
    import models  # noqa: F401

    SQLModel.metadata.create_all(engine)
    if not IS_SQLITE:
        # PostgreSQL 原生枚举不会由 create_all 自动扩展。
        with engine.begin() as conn:
            conn.execute(text("ALTER TYPE txnaction ADD VALUE IF NOT EXISTS 'adjust'"))
            conn.execute(text("ALTER TYPE txnaction ADD VALUE IF NOT EXISTS 'cash_adjust'"))
    _migrate_add_user_id()  # 兼容 SQLite 和 PostgreSQL
    _migrate_ai_providers()  # 只保留 gpt / deepseek，DeepSeek 默认模型收敛到 flash
    # 提醒功能已移除；解除旧记录对持仓的引用，避免阻止删除持仓或恢复备份。
    # 仅处理旧表，不再创建提醒表，保留历史提醒文本。
    with engine.begin() as conn:
        for table in ('alertevent', 'alertrule'):
            if _table_exists(conn, table) and _column_exists(conn, table, 'holding_id'):
                conn.execute(text(f'UPDATE "{table}" SET holding_id = NULL WHERE holding_id IS NOT NULL'))
    from cash_service import rebuild_sale_cash
    with Session(engine) as session:
        rebuild_sale_cash(session)
        session.commit()


def get_session():
    """FastAPI 依赖：每个请求一个 Session。"""
    with Session(engine) as session:
        yield session
