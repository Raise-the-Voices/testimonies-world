/**
 * The generated client's transport. Every call goes through `request()`, so
 * both clients share cookies, CSRF, time limits and `ApiError`. It returns the
 * body itself; orval.config.ts generates the types to match.
 */
import { request } from '../api';

export async function fetcher<T>(url: string, options: RequestInit = {}): Promise<T> {
	return request<T>(url.replace(/^\/api/, ''), options);
}
