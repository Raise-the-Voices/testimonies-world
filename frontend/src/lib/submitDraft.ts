/**
 * The unfinished /submit form, kept in this browser so a closed tab or a crash
 * loses nothing. One draft per account, dropped after a week, on submit and on
 * sign-out. It never holds private answers: other people may use the computer.
 */
import { PRIVATE_PERSON_FIELDS, type PersonForm } from './personForm';
import { publicReportPart, type ReportForm } from './reportForm';

/** Raise it when the stored shape changes; older drafts are then dropped. */
const SCHEMA_VERSION = 3;
const STORAGE_PREFIX = 'submit_form_draft_';
const TTL_DAYS = 7;

/** The part of the form that may be stored in the browser. */
export function draftPayload(person: PersonForm, report: ReportForm): Record<string, unknown> {
	const publicPerson: Partial<PersonForm> = { ...person };
	for (const field of PRIVATE_PERSON_FIELDS) delete publicPerson[field];
	return { person: publicPerson, report: publicReportPart(report) };
}

export interface SubmitDraft {
	schemaVersion: number;
	/** Stable per-user identifier — used as the localStorage key
	 *  suffix so drafts are isolated per user even on shared browsers. */
	username: string;
	savedAt: string; // ISO 8601
	payload: Record<string, unknown>;
}

function keyFor(username: string): string {
	return `${STORAGE_PREFIX}${username}`;
}

function isBrowser(): boolean {
	return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';
}

/**
 * Returns the parsed draft for the user, or null if none exists,
 * if it's older than TTL, if the payload is corrupt, or if the
 * schema version has changed.
 */
export function loadDraft(username: string): SubmitDraft | null {
	if (!isBrowser() || !username) return null;
	let raw: string | null;
	try {
		raw = window.localStorage.getItem(keyFor(username));
	} catch {
		return null;
	}
	if (!raw) return null;

	let parsed: SubmitDraft;
	try {
		parsed = JSON.parse(raw) as SubmitDraft;
	} catch {
		// Corrupt payload — drop it.
		clearDraft(username);
		return null;
	}

	if (parsed.schemaVersion !== SCHEMA_VERSION) {
		// Schema bump: drop the stale payload rather than try to
		// migrate it. A wrong-shape draft restored into a changed
		// form is a worse user experience than no draft at all.
		clearDraft(username);
		return null;
	}

	if (!parsed.savedAt || typeof parsed.savedAt !== 'string') {
		clearDraft(username);
		return null;
	}

	const ageMs = Date.now() - new Date(parsed.savedAt).getTime();
	if (Number.isNaN(ageMs) || ageMs > TTL_DAYS * 24 * 60 * 60 * 1000) {
		clearDraft(username);
		return null;
	}

	return parsed;
}

/** Store the draft. False when the browser refuses (private mode, full disk). */
export function saveDraft(username: string, payload: Record<string, unknown>): boolean {
	if (!isBrowser() || !username) return false;
	const draft: SubmitDraft = {
		schemaVersion: SCHEMA_VERSION,
		username,
		savedAt: new Date().toISOString(),
		payload,
	};
	try {
		window.localStorage.setItem(keyFor(username), JSON.stringify(draft));
		return true;
	} catch {
		return false;
	}
}

export function clearDraft(username: string): void {
	if (!isBrowser() || !username) return;
	try {
		window.localStorage.removeItem(keyFor(username));
	} catch {
		// Storage is blocked, so there is nothing saved either.
	}
}

/** Remove every draft on this device, whoever wrote it. Called on sign-out. */
export function clearAllDrafts(): void {
	if (!isBrowser()) return;
	try {
		for (const key of Object.keys(window.localStorage)) {
			if (key.startsWith(STORAGE_PREFIX)) window.localStorage.removeItem(key);
		}
	} catch {
		// Storage is blocked, so there is nothing saved either.
	}
}

/**
 * Format the savedAt timestamp as a friendly relative duration.
 * "just now" / "5m ago" / "2h ago" / "yesterday" / "3d ago".
 * Returns 'never' for missing/invalid timestamps.
 */
export function formatDraftAge(savedAt: string | null | undefined): string {
	if (!savedAt) return 'never';
	const then = new Date(savedAt).getTime();
	if (Number.isNaN(then)) return 'never';
	const diffMs = Date.now() - then;
	if (diffMs < 60_000) return 'just now';
	const mins = Math.floor(diffMs / 60_000);
	if (mins < 60) return `${mins}m ago`;
	const hours = Math.floor(mins / 60);
	if (hours < 24) return `${hours}h ago`;
	const days = Math.floor(hours / 24);
	return days === 1 ? 'yesterday' : `${days}d ago`;
}
