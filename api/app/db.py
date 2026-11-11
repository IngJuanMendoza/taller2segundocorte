"""Acceso a PostgreSQL (psycopg 3 + pool de conexiones)."""
import json
from contextlib import contextmanager

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

_pool: ConnectionPool | None = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        conninfo = (
            f"host={config.DB_HOST} port={config.DB_PORT} dbname={config.DB_NAME} "
            f"user={config.DB_USER} connect_timeout=5"
        )
        _pool = ConnectionPool(conninfo, min_size=1, max_size=10,
                               kwargs={"row_factory": dict_row, "password": config.db_password()},
                               check=ConnectionPool.check_connection, open=True)
    return _pool


@contextmanager
def conexion():
    with pool().connection() as conn:
        yield conn


def auditar(conn, accion: str, resultado: str, *, actor: str | None = None,
            documento_id=None, persona_id=None, detalle: dict | None = None) -> None:
    conn.execute(
        """INSERT INTO auditoria (accion, resultado, actor, documento_id, persona_id, detalle)
           VALUES (%s, %s, %s, %s, %s, %s::jsonb)""",
        (accion, resultado, actor, documento_id, persona_id,
         json.dumps(detalle or {}, default=str, ensure_ascii=False)),
    )


def auditar_aparte(accion: str, resultado: str, **kw) -> None:
    """Registra en auditoria con su propia transaccion (sobrevive a rollbacks)."""
    with conexion() as conn:
        auditar(conn, accion, resultado, **kw)
