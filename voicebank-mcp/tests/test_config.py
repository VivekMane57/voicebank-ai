from sqlalchemy.engine import make_url

from voicebank_mcp.config import Settings


def test_channel_binding_postgres_url_uses_psycopg():
    settings = Settings(
        database_url=(
            "postgresql://user:password@localhost/voicebank"
            "?sslmode=require&channel_binding=require"
        )
    )

    url = make_url(settings.normalized_database_url)

    assert url.drivername == "postgresql+psycopg"
    assert url.query["sslmode"] == "require"
    assert url.query["channel_binding"] == "require"


def test_asyncpg_url_translates_required_ssl_mode():
    settings = Settings(database_url="postgresql://user:password@localhost/voicebank?sslmode=require")

    url = make_url(settings.normalized_database_url)

    assert url.drivername == "postgresql+asyncpg"
    assert url.query["ssl"] == "require"
    assert "sslmode" not in url.query
