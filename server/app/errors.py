"""Errori della logica applicativa, indipendenti da FastAPI.

Le route li trasformano in risposte HTTP (handler in main.py), i tool dell'agente in testo per il modello.
"""


class ServiceError(Exception):
    status = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class NotFound(ServiceError):
    status = 404


class Unavailable(ServiceError):
    status = 503


class Conflict(ServiceError):
    status = 409
