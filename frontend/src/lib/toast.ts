/**
 * One short notice at a time, shown by <Toast>. It lives outside the pages, so
 * it can be shown just before moving to another one.
 */
import { writable } from 'svelte/store';

export type ToastVariant = 'success' | 'error' | 'info' | 'warning';

export interface Toast {
	id: number;
	message: string;
	variant: ToastVariant;
	durationMs: number;
}

const _toast = writable<Toast | null>(null);
export const toast = { subscribe: _toast.subscribe };

let _nextId = 1;
let _currentTimer: ReturnType<typeof setTimeout> | null = null;

function clearTimer(): void {
	if (_currentTimer !== null) {
		clearTimeout(_currentTimer);
		_currentTimer = null;
	}
}

export function showToast(
	message: string,
	options: {
		variant?: ToastVariant;
		durationMs?: number;
	} = {},
): number {
	clearTimer();
	const id = _nextId++;
	const next: Toast = {
		id,
		message,
		variant: options.variant ?? 'info',
		durationMs: options.durationMs ?? 4000,
	};
	_toast.set(next);
	_currentTimer = setTimeout(() => {
		_toast.update((t) => (t && t.id === id ? null : t));
		_currentTimer = null;
	}, next.durationMs);
	return id;
}

export function dismissToast(): void {
	clearTimer();
	_toast.set(null);
}
