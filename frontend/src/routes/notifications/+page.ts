import { allPages } from '$lib/allPages';
import { request } from '$lib/api';
import { NOTIFICATION_MAX_PAGES, type Notification } from '$lib/notification';
import type { Paginated } from '$lib/types';

export async function load({ fetch, url }) {
	const unread = url.searchParams.get('show') === 'unread' ? 'unread=1&' : '';
	try {
		const notifications = await allPages(
			(page) => request<Paginated<Notification>>(`/notifications/?${unread}page=${page}`, { fetch }),
			NOTIFICATION_MAX_PAGES,
		);
		return { notifications, error: null };
	} catch (e) {
		return { notifications: [] as Notification[], error: (e as Error).message };
	}
}
