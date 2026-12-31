import { base } from '$app/paths';

/** The login that brings people back to `url`, with its filters. */
export const loginHref = (url: { pathname: string; search: string }): string =>
	`${base}/accounts/google/login/?next=${encodeURIComponent(url.pathname + url.search)}`;
