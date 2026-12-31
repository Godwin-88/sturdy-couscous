"""What a test does to the database that the platform itself may not (plan PAR2)."""

from contextlib import contextmanager


@contextmanager
def as_admin(conn):
    """Every right inside the block; the rights of ga_app again after it."""
    with conn.cursor() as cur:
        cur.execute("RESET ROLE")
    yield
    with conn.cursor() as cur:
        cur.execute("SET ROLE ga_app")
