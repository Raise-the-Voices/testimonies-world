/**
 * The unfinished /submit form, kept in this browser so a closed tab or a crash
 * loses nothing. One draft per user id, dropped after a week, on submit, on
 * sign-out and when someone else signs in. An expired session keeps it. It never holds private answers: other people may use the computer.
 */
import { PRIVATE_PERSON_FIELDS, type PersonForm } from './personForm';
import { publicReportPart, type ReportForm } from './reportForm';

/** Raise it when the stored shape changes; older drafts are then dropped. */
const SCHEMA_VERSION = 4;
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
	/** Also the end of the storage key. */
	userId: number;
	savedAt: string; // ISO 8601
	payload: Record<string, unknown>;
}

function keyFor(userId: number): string {
	return `${STORAGE_PREFIX}${userId}`;
}

function isBrowser(): boolean {
	return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';
}

/**
 * Returns the parsed draft for the user, or null if none exists,
 * if it's older than TTL, if the payload is corrupt, or if the
 * schema version has changed.
 */
export function loadDraft(userId: number | undefined): SubmitDraft | null {
	if (!isBrowser() || !userId) return null;
	let raw: string | null;
	try {
		raw = window.localStorage.getItem(keyFor(userId));
	} catch {
		return null;
	}
	if (!raw) return null;

	let parsed: SubmitDraft;
	try {
		parsed = JSON.parse(raw) as SubmitDraft;
	} catch {
		// Corrupt payload — drop it.
		clearDraft(userId);
		return null;
	}

	if (parsed.schemaVersion !== SCHEMA_VERSION) {
		// Schema bump: drop the stale payload rather than try to
		// migrate it. A wrong-shape draft restored into a changed
		// form is a worse user experience than no draft at all.
		clearDraft(userId);
		return null;
	}

	if (!parsed.savedAt || typeof parsed.savedAt !== 'string') {
		clearDraft(userId);
		return null;
	}

	const ageMs = Date.now() - new Date(parsed.savedAt).getTime();
	if (Number.isNaN(ageMs) || ageMs > TTL_DAYS * 24 * 60 * 60 * 1000) {
		clearDraft(userId);
		return null;
	}

	return parsed;
}

// Written when a sign-out starts, read by the next page that opens. See signOut.ts.
const SIGNING_OUT = 'sign_out_started';

export function markSigningOut(): void {
	if (!isBrowser()) return;
	try {
		window.localStorage.setItem(SIGNING_OUT, '1');
	} catch {
		// Storage is blocked, so there is nothing saved either.
	}
}

/** The sign-out did not happen, or was left behind by more work. */
export function unmarkSigningOut(): void {
	if (!isBrowser()) return;
	try {
		window.localStorage.removeItem(SIGNING_OUT);
	} catch {
		// Storage is blocked, so there is nothing saved either.
	}
}

export function wasSigningOut(): boolean {
	try {
		return isBrowser() && window.localStorage.getItem(SIGNING_OUT) !== null;
	} catch {
		return false;
	}
}

/** Store the draft. False when the browser refuses (private mode, full disk). */
export function saveDraft(userId: number | undefined, payload: Record<string, unknown>): boolean {
	if (!isBrowser() || !userId) return false;
	const draft: SubmitDraft = {
		schemaVersion: SCHEMA_VERSION,
		userId,
		savedAt: new Date().toISOString(),
		payload,
	};
	try {
		window.localStorage.setItem(keyFor(userId), JSON.stringify(draft));
		// Somebody who is still typing did not sign out.
		unmarkSigningOut();
		return true;
	} catch {
		return false;
	}
}

export function clearDraft(userId: number | undefined): void {
	if (!isBrowser() || !userId) return;
	try {
		window.localStorage.removeItem(keyFor(userId));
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

/** Someone is signed in: remove the drafts of everybody else. */
export function keepDraftsOf(userId: number | undefined): void {
	if (!isBrowser() || !userId) return;
	try {
		for (const key of Object.keys(window.localStorage)) {
			if (key.startsWith(STORAGE_PREFIX) && key !== keyFor(userId)) window.localStorage.removeItem(key);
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
