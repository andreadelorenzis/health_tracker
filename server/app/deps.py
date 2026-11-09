import secrets

from fastapi import Header, HTTPException

from . import config


def require_token(authorization: str = Header(default="")):
    if not config.INGEST_TOKEN:
        raise HTTPException(503, "INGEST_TOKEN non configurato sul server")
    expected = f"Bearer {config.INGEST_TOKEN}"
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Token non valido")
