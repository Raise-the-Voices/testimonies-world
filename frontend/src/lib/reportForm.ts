/**
 * What a report form holds, and how it is sent. Used for the first report of a
 * new case and for reports added later.
 */
import { allPages } from './allPages';
import { request } from './api';
import { ApiError } from './api/errors';
import { describeFailure } from './formError';
import { sourceTypeLabels } from './labels';
import type { Media, Paginated, Report, ReportSource, SourceType, Visibility } from './types';

export interface SourceEntry {
	/** Key of the row on the page, unrelated to any stored id. */
	uid: number;
	/** Set once the source is stored. */
	id?: number;
	/** Empty until someone chooses. */
	source_type: SourceType | '';
	source_attribution: string;
	date_start: string;
	narrative: string;
	is_private: boolean;
}

/** A link to evidence somewhere else; files are not taken here. */
export interface LinkEntry {
	uid: number;
	url: string;
	description: string;
	visibility: Visibility;
}

export interface ReportForm {
	source_type: SourceType | '';
	source_attribution: string;
	reporter_name: string;
	reporter_contact: string;
	date_start: string;
	date_end: string;
	rough_location: string;
	narrative: string;
	suspected_reason: string;
	official_reason: string;
	is_private: boolean;
	sources: SourceEntry[];
	links: LinkEntry[];
}

export const MAX_TEXT = 20_000;
const MAX_LINE = { source_attribution: 500, reporter_name: 255, reporter_contact: 500, rough_location: 255 };
const LINK = /^https?:\/\/\S+$/i;

/** Every key that has a place for its error in <ReportFields>. */
export const REPORT_FIELD_KEYS = [
	'source_type',
	'source_attribution',
	'reporter_name',
	'reporter_contact',
	'date_start',
	'date_end',
	'rough_location',
	'narrative',
	'suspected_reason',
	'official_reason',
];

let lastUid = 0;

export const newSource = (): SourceEntry => ({
	uid: ++lastUid,
	source_type: '',
	source_attribution: '',
	date_start: '',
	narrative: '',
	is_private: false,
});

export const newLink = (): LinkEntry => ({
	uid: ++lastUid,
	url: '',
	description: '',
	visibility: 'restricted',
});

export function emptyReport(): ReportForm {
	return {
		source_type: '',
		source_attribution: '',
		reporter_name: '',
		reporter_contact: '',
		date_start: '',
		date_end: '',
		rough_location: '',
		narrative: '',
		suspected_reason: '',
		official_reason: '',
		is_private: false,
		sources: [],
		links: [],
	};
}

/** Left out for anyone without a role; see `hasPrivateFields` for people. */
export const hasPrivateReportFields = (report: Report): boolean => 'reporter_name' in report;

export function reportFromApi(report: Report): ReportForm {
	return {
		...emptyReport(),
		source_type: report.source_type,
		source_attribution: report.source_attribution ?? '',
		reporter_name: report.reporter_name ?? '',
		reporter_contact: report.reporter_contact ?? '',
		date_start: report.date_start ?? '',
		date_end: report.date_end ?? '',
		rough_location: report.rough_location ?? '',
		narrative: report.narrative ?? '',
		suspected_reason: report.suspected_reason ?? '',
		official_reason: report.official_reason ?? '',
		is_private: !!report.is_private,
		sources: storedSources(report),
	};
}

export const storedSources = (report: { sources?: ReportSource[] }): SourceEntry[] =>
	(report.sources ?? []).map((s) => ({
		uid: ++lastUid,
		id: s.id,
		source_type: s.source_type,
		source_attribution: s.source_attribution ?? '',
		date_start: s.date_start ?? '',
		narrative: s.narrative ?? '',
		is_private: !!s.is_private,
	}));

const isBlankSource = (s: SourceEntry) =>
	!s.source_type && !s.source_attribution.trim() && !s.narrative.trim() && !s.date_start;
const isBlankLink = (l: LinkEntry) => !l.url.trim() && !l.description.trim();

/** Take away rows nobody filled in, so row numbers match what is sent. */
export function dropBlankRows(form: ReportForm): void {
	form.sources = form.sources.filter((s) => !isBlankSource(s));
	form.links = form.links.filter((l) => !isBlankLink(l));
}

/** The report's own values. Sources and links have their own requests on edit. */
function toWire(form: ReportForm): Record<string, unknown> {
	const { sources: _sources, links: _links, date_start, date_end, ...text } = form;
	const wire: Record<string, unknown> = {
		...text,
		date_start: date_start || null,
		date_end: date_end || null,
	};
	for (const [key, value] of Object.entries(wire))
		if (typeof value === 'string') wire[key] = value.trim();
	return wire;
}

const sourceWire = (s: SourceEntry) => ({
	source_type: s.source_type,
	source_attribution: s.source_attribution.trim(),
	date_start: s.date_start || null,
	narrative: s.narrative.trim(),
	is_private: s.is_private,
});

export function newReportPayload(form: ReportForm): Record<string, unknown> {
	return {
		...toWire(form),
		sources: form.sources.map(sourceWire),
	};
}

/** Only what was changed, as in `changedPersonFields`. */
export function changedReportFields(form: ReportForm, loaded: ReportForm): Record<string, unknown> {
	const before = toWire(loaded);
	return Object.fromEntries(
		Object.entries(toWire(form)).filter(([key, value]) => value !== before[key]),
	);
}

export function reportProblems(form: ReportForm): Record<string, string> {
	const problems: Record<string, string> = {};
	if (!form.source_type) problems.source_type = 'Choose where this report comes from.';
	if (!form.narrative.trim()) problems.narrative = 'Tell us what happened. One sentence is enough.';
	for (const [key, max] of Object.entries(MAX_LINE))
		if (form[key as keyof typeof MAX_LINE].trim().length > max)
			problems[key] = `Please keep this under ${max} characters.`;
	for (const key of ['narrative', 'suspected_reason', 'official_reason'] as const)
		if (form[key].length > MAX_TEXT)
			problems[key] = `Please keep this under ${MAX_TEXT.toLocaleString('en')} characters.`;
	if (form.date_start && form.date_end && form.date_end < form.date_start)
		problems.date_end = 'The end date must be on or after the start date.';
	form.sources.forEach((source, i) => {
		if (!source.source_type) problems[`sources.${i}.source_type`] = 'Choose a source type.';
	});
	form.links.forEach((link, i) => {
		if (!LINK.test(link.url.trim()))
			problems[`links.${i}.url`] = 'Add a web address that starts with http:// or https://';
	});
	return problems;
}

/** The keys of the row errors the page can show, for <FormErrorBanner>. */
export function rowFieldKeys(form: ReportForm): string[] {
	return [
		...form.sources.flatMap((_, i) =>
			['source_type', 'source_attribution', 'date_start', 'narrative'].map((k) => `sources.${i}.${k}`),
		),
		...form.links.map((_, i) => `links.${i}.url`),
	];
}

/**
 * Bring the sources of a saved report up to date, one request per change.
 * `before` holds the stored ones the form started from; others are left alone.
 * New entries get their id as they are saved, so trying again repeats nothing.
 */
export async function saveSources(
	report: number,
	entries: SourceEntry[],
	before: SourceEntry[],
): Promise<void> {
	const text = (s: SourceEntry) => JSON.stringify(sourceWire(s));
	/** Entries without an id may be stored already, when an answer was lost. */
	const claim = (stored: SourceEntry[]) => {
		for (const entry of entries.filter((e) => e.id === undefined))
			entry.id = stored.find(
				(s) => text(s) === text(entry) && !entries.some((e) => e.id === s.id),
			)?.id;
	};
	const known = [...before];
	claim(known);
	if (entries.some((e) => e.id === undefined)) {
		const sources = await allPages((page) =>
			request<Paginated<ReportSource>>(`/sources/?report=${report}&page=${page}`),
		);
		known.push(...storedSources({ sources }));
		claim(known);
	}
	for (const old of before.filter((s) => !entries.some((e) => e.id === s.id)))
		await request(`/sources/${old.id}/`, { method: 'DELETE' }).catch((e) => {
			// Already gone, for example when the first answer was lost.
			if (!(e instanceof ApiError && e.status === 404)) throw e;
		});
	for (const [i, entry] of entries.entries()) {
		const old = known.findLast((s) => s.id === entry.id);
		if (old && text(old) === text(entry)) continue;
		try {
			const saved = await request<ReportSource>(entry.id ? `/sources/${entry.id}/` : '/sources/', {
				method: entry.id ? 'PATCH' : 'POST',
				body: JSON.stringify({ report, ...sourceWire(entry) }),
			});
			entry.id = saved.id;
		} catch (e) {
			if (e instanceof ApiError)
				e.fieldErrors = Object.fromEntries(
					Object.entries(e.fieldErrors).map(([key, value]) => [`sources.${i}.${key}`, value]),
				);
			throw e;
		}
	}
}

export interface FailedLink {
	link: LinkEntry;
	message: string;
}

/**
 * Add the links to a saved report, one request each. Returns the ones that
 * failed, so they can be tried again without repeating the others.
 *
 * `lookFirst` is for a second try: a link whose answer was lost may be saved
 * already, so the saved links are read first and those are not sent again. When
 * they cannot be read, nothing is sent.
 */
export async function addLinks(
	links: LinkEntry[],
	to: { person: number; report: number },
	{ lookFirst = false }: { lookFirst?: boolean } = {},
): Promise<FailedLink[]> {
	const failed: FailedLink[] = [];
	let saved = new Set<string>();
	if (lookFirst && links.length > 0) {
		try {
			const rows = await allPages((page) =>
				request<Paginated<Media>>(`/media/?report=${to.report}&page=${page}`),
			);
			saved = new Set(rows.filter((m) => m.media_type === 'link').map((m) => (m.url ?? '').trim()));
		} catch (e) {
			const failure = await describeFailure(e);
			return links.map((link) => ({ link, message: failure.message }));
		}
	}
	for (const link of links) {
		if (saved.has(link.url.trim())) continue;
		try {
			await request<Media>('/media/', {
				method: 'POST',
				body: JSON.stringify({
					...to,
					media_type: 'link',
					url: link.url.trim(),
					description: link.description.trim(),
					visibility: link.visibility,
				}),
			});
		} catch (e) {
			const failure = await describeFailure(e);
			failed.push({ link, message: Object.values(failure.fieldErrors)[0] ?? failure.message });
		}
	}
	return failed;
}

/** What a draft in the browser may hold: nothing that readers may not see. */
export function publicReportPart(form: ReportForm): Partial<ReportForm> {
	if (form.is_private) return { is_private: true };
	const { reporter_name: _name, reporter_contact: _contact, ...rest } = form;
	return {
		...rest,
		sources: form.sources.filter((s) => !s.is_private),
		links: form.links.filter((l) => l.visibility === 'public'),
	};
}

/** Rebuild a stored report. Rows get fresh keys: stored ones can repeat. */
export function restoreReport(stored: unknown): ReportForm {
	const form = { ...emptyReport(), ...onlyKnown(stored, emptyReport()) };
	if (!(form.source_type in sourceTypeLabels)) form.source_type = '';
	form.sources = form.sources.map((s) => {
		const blank = newSource();
		return { ...blank, ...onlyKnown(s, blank), uid: blank.uid };
	});
	form.links = form.links.map((l) => {
		const blank = newLink();
		return { ...blank, ...onlyKnown(l, blank), uid: blank.uid };
	});
	return form;
}

/** Keep the stored values that still have the type the form expects. */
export function onlyKnown<T extends object>(stored: unknown, blank: T): Partial<T> {
	if (typeof stored !== 'object' || stored === null) return {};
	return Object.fromEntries(
		Object.entries(stored).filter(([key, value]) => {
			if (!(key in blank)) return false;
			const expected = blank[key as keyof T];
			if (expected === null) return value === null || typeof value === 'number';
			return Array.isArray(expected) ? Array.isArray(value) : typeof value === typeof expected;
		}),
	) as Partial<T>;
}
