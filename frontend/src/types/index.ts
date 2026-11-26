/** Mirrors backend/app/models/schemas.py */

export interface HealthResponse {
  status: string
  environment: string
}

export interface MeResponse {
  user_id: string
  email: string | null
  role: string
}

export interface ApiErrorBody {
  error: {
    code: string
    message: string
    request_id?: string
    details?: unknown
  }
}
