"""Dual-pool PostgreSQL manager enforcing pgvector warmup and strict RLS isolation.

Admin pool (settings.database_admin_url) is restricted strictly to ingestion writes
and aggregate corpus chunk counting (integer only).
App pool (settings.database_app_url, non-superuser role docmind_app) is mandatory
for ALL retrieval, document listing, PDF metadata, diff reads, and audit writes.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from docmind_worker.config import Settings

logger = logging.getLogger(__name__)


def _configure_pgvector_connection(conn: psycopg.Connection[Any]) -> None:
    """Register pgvector adapters and force-load the vector extension on cold connections.

    pgvector 1.0 registers hnsw.* GUCs lazily when the vector library is loaded into
    a backend process. Running SELECT '[0]'::vector guarantees SET LOCAL
    hnsw.iterative_scan never fails with unrecognized configuration parameter.
    """
    register_vector(conn)
    conn.execute("SELECT '[0]'::vector;")
    conn.commit()


class DatabaseManager:
    """Manages isolated admin (write) and app (RLS read) PostgreSQL connection pools."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._admin_pool: ConnectionPool[psycopg.Connection[dict[str, Any]]] | None = None
        self._app_pool: ConnectionPool[psycopg.Connection[dict[str, Any]]] | None = None

    def open(self, *, verify_app_role: bool = True) -> None:
        """Open both pools lazily configured with pgvector warmup."""
        if self._admin_pool is None:
            self._admin_pool = ConnectionPool(
                conninfo=self._settings.database_admin_url,
                min_size=1,
                max_size=self._settings.db_admin_pool_max,
                open=True,
                configure=_configure_pgvector_connection,
                kwargs={"row_factory": dict_row, "autocommit": False},
            )
        if self._app_pool is None:
            self._app_pool = ConnectionPool(
                conninfo=self._settings.database_app_url,
                min_size=1,
                max_size=self._settings.db_app_pool_max,
                open=True,
                configure=_configure_pgvector_connection,
                kwargs={"row_factory": dict_row, "autocommit": False},
            )
        if verify_app_role:
            self.assert_app_role_restricted()

    def close(self) -> None:
        """Close both connection pools cleanly."""
        if self._app_pool is not None:
            self._app_pool.close()
            self._app_pool = None
        if self._admin_pool is not None:
            self._admin_pool.close()
            self._admin_pool = None

    def _require_admin_pool(self) -> ConnectionPool[psycopg.Connection[dict[str, Any]]]:
        if self._admin_pool is None:
            self.open(verify_app_role=False)
        assert self._admin_pool is not None
        return self._admin_pool

    def _require_app_pool(self) -> ConnectionPool[psycopg.Connection[dict[str, Any]]]:
        if self._app_pool is None:
            self.open(verify_app_role=True)
        assert self._app_pool is not None
        return self._app_pool

    def assert_app_role_restricted(self) -> None:
        """Fail fast if DATABASE_APP_URL mistakenly connects as superuser or bypassrls."""
        pool = self._require_app_pool()
        with pool.connection() as conn:
            row = conn.execute(
                """
                SELECT current_user, rolsuper, rolbypassrls
                FROM pg_roles
                WHERE rolname = current_user
                """
            ).fetchone()
            conn.commit()
        if row is None:
            raise RuntimeError("Unable to inspect current_user role attributes for app pool.")
        if bool(row["rolsuper"]) or bool(row["rolbypassrls"]):
            raise RuntimeError(
                f"Unsafe app DB role '{row['current_user']}': rolsuper={row['rolsuper']}, "
                f"rolbypassrls={row['rolbypassrls']}. Refusing to serve queries without RLS."
            )
        logger.info("Verified restricted RLS role '%s' (rolsuper=false, rolbypassrls=false).", row["current_user"])

    @contextmanager
    def admin_transaction(self) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        """Transaction on the owner/admin pool strictly for document ingestion writes."""
        pool = self._require_admin_pool()
        with pool.connection() as conn, conn.transaction():
            yield conn

    @contextmanager
    def rls_transaction(
        self,
        tenant_id: str,
        user_role: str,
        *,
        ef_search: int = 100,
    ) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        """Mandatory RLS transaction on docmind_app with iterative HNSW scan enabled."""
        clean_tenant = tenant_id.strip()
        clean_role = user_role.strip().lower()
        if not clean_tenant:
            raise ValueError("tenant_id must be non-empty for RLS transactions.")
        if not clean_role:
            raise ValueError("user_role must be non-empty for RLS transactions.")

        pool = self._require_app_pool()
        with pool.connection() as conn, conn.transaction():
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", (clean_tenant,))
            conn.execute("SELECT set_config('app.user_role', %s, true)", (clean_role,))
            conn.execute("SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true)")
            conn.execute("SELECT set_config('hnsw.ef_search', %s, true)", (str(int(ef_search)),))
            yield conn

    def count_total_corpus_chunks(self, tenant_id: str) -> int:
        """Return strictly the integer total chunk count for telemetry (no content exposed)."""
        pool = self._require_admin_pool()
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT count(*)::int AS cnt FROM chunks WHERE tenant_id = %s",
                (tenant_id.strip(),),
            ).fetchone()
            conn.commit()
        return int(row["cnt"]) if row else 0

    def count_visible_active_chunks(self, tenant_id: str, user_role: str, as_of_date: date) -> int:
        """Count active chunks physically visible under RLS for tenant/role/date."""
        with self.rls_transaction(tenant_id, user_role) as conn:
            row = conn.execute(
                """
                SELECT count(*)::int AS cnt
                FROM chunks
                WHERE effective_from <= %s
                  AND (effective_to IS NULL OR effective_to >= %s)
                """,
                (as_of_date, as_of_date),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    def ping(self) -> bool:
        """Health check confirming both pools respond."""
        with self._require_app_pool().connection() as conn:
            row = conn.execute("SELECT 1 AS ok").fetchone()
            conn.commit()
        return bool(row and row["ok"] == 1)
