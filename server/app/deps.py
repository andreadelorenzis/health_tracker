import ipaddress
import secrets

from fastapi import Header, HTTPException, Request

from . import config


def require_token(authorization: str = Header(default="")):
    if not config.INGEST_TOKEN:
        raise HTTPException(503, "INGEST_TOKEN non configurato sul server")
    expected = f"Bearer {config.INGEST_TOKEN}"
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(401, "Token non valido")


def is_private_client(request: Request) -> bool:
    """Richiesta da questo PC o da una rete privata (LAN di casa)."""
    try:
        ip = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_private


def token_required(request: Request) -> bool:
    return not (config.DASHBOARD_NO_TOKEN and is_private_client(request))


def require_dashboard(request: Request, authorization: str = Header(default="")):
    """Operazioni fatte dalla dashboard: con DASHBOARD_NO_TOKEN, dalla rete privata non serve il token."""
    if token_required(request):
        require_token(authorization)
