import os

# Point the app at the local unix-socket Postgres before any app import.
os.environ.setdefault(
    "DATABASE_URL", "postgresql://hexin@/hexin?host=/tmp&port=15432"
)
os.environ.setdefault("REDIS_URL", "redis://stub:6379/0")
os.environ.setdefault("PROJECT_ID", "hexin-test")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-0123456789")
os.environ.setdefault("SEED_DEMO", "false")

import pytest  # noqa: E402
from psycopg import sql  # noqa: E402

from core.bootstrap import migrate  # noqa: E402
from core.db import transaction  # noqa: E402
from core.passwords import encode_password  # noqa: E402
from domain.seed import seed  # noqa: E402

TRUNCATE_TABLES = [
    "morphology_slots", "morphology_boxes", "archived_slides",
    "slide_evaluations", "slide_findings", "silhouette_anchors",
    "droplet_observations", "teaching_slides", "observation_stations",
    "reference_versions", "jobs", "audit_events", "users",
]


class _StubRedis:
    def ping(self):
        return True

    def set(self, *args, **kwargs):
        return True

    def exists(self, *args):
        return 1


@pytest.fixture(scope="session", autouse=True)
def database():
    migrate()
    yield


@pytest.fixture(autouse=True)
def clean_tables(monkeypatch):
    # Worker readiness would otherwise need a live Redis server.
    import core.readiness as readiness

    monkeypatch.setattr(readiness, "cache", _StubRedis())
    with transaction() as conn:
        conn.execute(
            sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY CASCADE").format(
                sql.SQL(", ").join(sql.Identifier(name) for name in TRUNCATE_TABLES)
            )
        )


@pytest.fixture
def conn():
    with transaction() as connection:
        yield connection


@pytest.fixture
def demo_data(conn):
    """Seed the standard station, reference library (version 1) and demo users."""
    for role in ("admin", "operator", "viewer"):
        conn.execute(
            "INSERT INTO users(username,password,role) VALUES (%s,%s,%s)",
            (role, encode_password(f"{role}-pass"), role),
        )
    seed(conn)
    conn.commit()
    return {"station": "STAGE-GL7", "ref_slide": "REF-GL7"}
