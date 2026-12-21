from sqlalchemy import create_engine

from core.config import DATABASE_URL

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    connect_args={"options": "-c statement_timeout=30000"},
)


def es_violacion_unica(exc, constraint: str | None = None) -> bool:
    """True si `exc` es una violación de unicidad (SQLSTATE 23505).

    Si se pasa `constraint`, exige además que sea esa restricción puntual.
    Tolera psycopg2 (`pgcode`) y psycopg3 (`sqlstate`).
    """
    orig = getattr(exc, "orig", None)
    sqlstate = getattr(orig, "pgcode", None) or getattr(orig, "sqlstate", None)
    if sqlstate != "23505":
        return False
    if constraint is None:
        return True
    return getattr(getattr(orig, "diag", None), "constraint_name", None) == constraint
