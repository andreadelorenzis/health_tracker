"""Application logic errors, independent of FastAPI.

Routes turn them into HTTP responses (handlers in main.py), agent tools into text for the model.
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
