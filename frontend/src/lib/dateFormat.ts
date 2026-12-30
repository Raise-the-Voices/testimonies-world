/**
 * Dates as pages show them and as the month field sends them. Values are ISO
 * strings (`YYYY-MM-DD`, `YYYY-MM` or a timestamp) or a `Date`.
 */

const MONTH_YEAR_RE = /^\d{4}-\d{2}$/;

/** `14 Mar 2026`, always the stored day. Empty for anything unreadable. */
export function formatFullDate(value: unknown): string {
	const d = toUtcDate(value);
	if (!d) return '';
	return d.toLocaleDateString('en-GB', {
		day: 'numeric',
		month: 'short',
		year: 'numeric',
		timeZone: 'UTC',
	});
}

/**
 * The one date format for pages: `14 Mar 2026`. A date without a time keeps
 * its day in every time zone; a timestamp is shown in the reader's own.
 * Render it through `DateText.svelte` when it stands next to other text.
 */
export function formatDate(value: unknown): string {
	if (typeof value === 'string' && value.includes('T')) {
		const d = new Date(value);
		return Number.isNaN(d.getTime())
			? ''
			: d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
	}
	return formatFullDate(value);
}

/** `14 Mar 2026, 09:05`, in the reader's time zone. */
export function formatDateTime(value: unknown): string {
	const d = value instanceof Date ? value : typeof value === 'string' && value ? new Date(value) : null;
	if (!d || Number.isNaN(d.getTime())) return '';
	const time = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
	return `${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}, ${time}`;
}

/** `2 February 2026`, for the case poster. Empty for anything unreadable. */
export function formatEditorialDate(value: unknown): string {
	const d = toUtcDate(value);
	if (!d) return '';
	return d.toLocaleDateString('en-GB', {
		day: 'numeric',
		month: 'long',
		year: 'numeric',
		timeZone: 'UTC',
	});
}

/** Midnight UTC of the stored day; `YYYY-MM` counts as the 1st. */
function toUtcDate(value: unknown): Date | null {
	if (value instanceof Date) {
		return Number.isNaN(value.getTime()) ? null : value;
	}
	if (typeof value !== 'string' || !value) return null;
	const m = value.match(/^(\d{4})-(\d{2})(?:-(\d{2}))?/);
	if (!m) return null;
	const day = m[3] ?? '01';
	const d = new Date(`${m[1]}-${m[2]}-${day}T00:00:00Z`);
	return Number.isNaN(d.getTime()) ? null : d;
}

function toYearMonth(value: unknown): { year: string; month: string } | null {
	const d = toUtcDate(value);
	if (!d) return null;
	return {
		year: String(d.getUTCFullYear()).padStart(4, '0'),
		month: String(d.getUTCMonth() + 1).padStart(2, '0'),
	};
}

/** `Mar 2024`. An unreadable string is returned as it is. */
export function formatMonthYear(value: unknown): string {
	const ym = toYearMonth(value);
	if (ym) return formatYearMonth(ym.year, ym.month);
	return typeof value === 'string' ? value : '';
}

/** The value of a month field: `2024-03`. */
export function isoToMonthYear(value: unknown): string {
	const ym = toYearMonth(value);
	if (ym) return `${ym.year}-${ym.month}`;
	return typeof value === 'string' ? value : '';
}

/** What the API stores for a month field: its first day. */
export function monthYearToIsoDate(yyyyMm: unknown): string {
	if (typeof yyyyMm !== 'string' || !yyyyMm) return '';
	if (!MONTH_YEAR_RE.test(yyyyMm)) return '';
	return `${yyyyMm}-01`;
}

function formatYearMonth(year: string, month: string): string {
	const d = new Date(Date.UTC(Number(year), Number(month) - 1, 1));
	if (Number.isNaN(d.getTime())) return `${year}-${month}`;
	return d.toLocaleDateString('en-US', {
		year: 'numeric',
		month: 'short',
		timeZone: 'UTC',
	});
}
