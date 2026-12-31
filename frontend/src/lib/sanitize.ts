/**
 * User text for display, exactly as it was typed.
 *
 * Svelte escapes `{value}`, so the text must stay plain: escaping it here too
 * would show `&amp;` to readers. Never pass the result to `{@html}`.
 */
export function sanitizeText(input: string | null | undefined): string {
	return input ?? '';
}
