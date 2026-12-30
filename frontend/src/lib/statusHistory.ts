import type { StatusHistoryEntry } from './types';

/** One change as the backend writes it: "<field>: <before> → <after>". */
export interface StatusChange {
	field: string;
	prev: string;
	current: string;
}

/** Null for a hand-written row, or one with no text at all. */
export function parseChange(description: unknown): StatusChange | null {
	const m =
		typeof description === 'string' ? /^([^:]+):\s*(.+?)\s*→\s*(.+)$/.exec(description) : null;
	return m && { field: m[1].trim(), prev: m[2].trim(), current: m[3].trim() };
}

export function newestFirst(events: StatusHistoryEntry[]): StatusHistoryEntry[] {
	const time = (e: StatusHistoryEntry) => e.created_at ?? e.event_date ?? '';
	return [...events].sort((a, b) => time(b).localeCompare(time(a)));
}
