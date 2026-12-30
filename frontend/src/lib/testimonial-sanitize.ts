/**
 * Keep raw Git merge markers out of the public pages: a damaged import once put
 * them into testimonial text.
 */

// Matchers. Anchored to the start of a line (or the start of input)
// because git's <<<<<<<, =======, >>>>>>> always appear on their
// own line. We catch both orphan markers and balanced <<<<<<< blocks.
const CONFLICT_MARKER = /^\s*(<<<<<<<|=======|>>>>>>>)\s*$/m;
const CONFLICT_BLOCK = /<<<<<<<[\s\S]+?=======[\s\S]+?>>>>>>>/;
const CONFLICT_PREFIX = /^\s*(<<<<<<<|=======|>>>>>>>)\s*/gm;

export type TestimonialLikeText = string | null | undefined;

/**
 * True if the input text resembles a Git merge-conflict block.
 * Conservative — false positives are OK (we'd just hide a row that
 * had legit text starting with those chars), false negatives leave
 * raw text rendered.
 */
export function isCorruptConflictText(s: TestimonialLikeText): boolean {
	if (s == null) return false;
	const t = String(s);
	if (CONFLICT_MARKER.test(t)) return true;
	if (CONFLICT_BLOCK.test(t)) return true;
	return false;
}

/**
 * Strips Git conflict markers and surrounding whitespace. Returns
 * an empty string if the input looks like a conflict block (the
 * caller should treat empty as "skip rendering").
 */
export function safeText(s: TestimonialLikeText): string {
	if (s == null) return '';
	const t = String(s);
	if (isCorruptConflictText(t)) return '';
	return t.replace(CONFLICT_PREFIX, '').trim();
}

/**
 * True if a testimonial row is so corrupted that ALL of its
 * display-relevant text fields are empty after sanitisation.
 * We hide such rows from lists and detail pages.
 */
export function isEmptyAfterSanitization(row: {
	title?: TestimonialLikeText;
	summary?: TestimonialLikeText;
	country?: TestimonialLikeText;
	public_location_display?: TestimonialLikeText;
}): boolean {
	return (
		safeText(row.title) === '' &&
		safeText(row.summary) === '' &&
		safeText(row.country) === '' &&
		safeText(row.public_location_display) === ''
	);
}
