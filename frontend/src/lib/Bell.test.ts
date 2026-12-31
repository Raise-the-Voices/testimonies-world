// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';

vi.mock('$lib/notification', () => ({
	getUnreadCount: vi.fn(),
	getNotifications: vi.fn(),
	markOneRead: vi.fn(),
	markAllRead: vi.fn(),
}));

import * as api from '$lib/notification';
import { user } from '$lib/session';
import { navigationCalls } from '../test-stubs/app-navigation';
import Bell from './Bell.svelte';

const row = {
	id: 5, kind: 'status_done', casework: 9, actor: 1, actor_name: 'Nadia', casework_persons: ['A. B.'],
	is_read: false, read_at: null, created_at: '2026-01-01T00:00:00Z',
} as api.Notification;

beforeEach(() => {
	vi.resetAllMocks();
	Element.prototype.animate ??= () => ({ cancel() {}, finish() {} }) as unknown as Animation;
	user.set({ authenticated: true, username: 'nadia', groups: ['Advocate'] });
	navigationCalls.length = 0;
});
afterEach(() => {
	cleanup();
	vi.restoreAllMocks();
});

describe('Bell', () => {
	it('opens the casework record it is about', async () => {
		vi.mocked(api.getUnreadCount).mockResolvedValue({ count: 1 });
		vi.mocked(api.getNotifications).mockResolvedValue({ count: 1, next: null, previous: null, results: [row] });
		vi.mocked(api.markOneRead).mockResolvedValue({ ...row, is_read: true });
		render(Bell);
		await fireEvent.click(screen.getByRole('button', { name: /Notifications/ }));
		await fireEvent.click(await screen.findByRole('button', { name: /Nadia marked a record done/ }));
		expect(navigationCalls).toEqual(['/casework/new?id=9']);
		await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Notifications' })).toBeTruthy());
	});

	it('says that loading failed instead of "No notifications yet"', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		vi.mocked(api.getUnreadCount).mockRejectedValue(new Error('502'));
		vi.mocked(api.getNotifications).mockRejectedValue(new Error('502'));
		render(Bell);
		await fireEvent.click(screen.getByRole('button', { name: 'Notifications' }));
		expect(await screen.findByText(/Could not load your notifications/)).toBeTruthy();
		expect(screen.queryByText('No notifications yet.')).toBeNull();
	});
});
