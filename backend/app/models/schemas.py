from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    environment: str


class MeResponse(BaseModel):
    user_id: str
    email: str | None = None
    role: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
