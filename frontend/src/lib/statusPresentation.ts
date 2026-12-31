/** Testimonial status labels, shared by the card and the workflow buttons. */
export const STATUS_LABEL: Record<string, string> = {
	draft: 'Draft',
	under_review: 'Under review',
	published: 'Published',
	rejected: 'Rejected',
	archived: 'Archived',
};

/**
 * Inline-friendly human label for compact rendering (cards, table
 * cells, etc.). Falls back to `slug.replace('_', ' ')` so an
 * unrecognised status doesn't render as a raw enum value.
 */
export function statusLabel(status: string): string {
	return STATUS_LABEL[status] ?? status.replace(/_/g, ' ');
}
