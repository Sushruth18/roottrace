/**
 * Runtime config from Vite env (frontend/.env.local; see .env.example).
 * API_BASE_URL "" means same origin: calls go to /api, proxied to :8000 in dev.
 */
const env = import.meta.env

export const API_BASE_URL: string = (env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')

export const USE_MOCKS: boolean = (env.VITE_USE_MOCKS ?? 'true').toLowerCase() !== 'false'
