<script lang="ts" module>
	/**
	 * Every status a case can have (Person.Status on the backend), in the order
	 * lists and charts use: ongoing situations, then how cases ended.
	 */
	export const STATUS_VALUES = [
		'detained',
		'disappeared',
		'ongoing_enforced_disappearance',
		'restricted_movement',
		'rights_restricted',
		'stateless',
		'released',
		'found_alive',
		'deceased',
		'found_dead',
		'case_closed',
		'other',
		'unknown',
	] as const;
	export type StatusValue = (typeof STATUS_VALUES)[number];

	export const statusLabels: Record<string, string> = {
		detained: 'Detained',
		disappeared: 'Disappeared',
		// "Alleged" is part of the wording of the documentation form.
		ongoing_enforced_disappearance: 'Ongoing alleged enforced disappearance',
		restricted_movement: 'Restricted movement',
		rights_restricted: 'Rights restricted',
		stateless: 'Stateless',
		released: 'Released',
		found_alive: 'Found alive',
		deceased: 'Deceased',
		found_dead: 'Found dead',
		case_closed: 'Case closed',
		other: 'Other',
		unknown: 'Unknown',
	};
</script>

<script lang="ts">
	/**
	 * StatusBadge: a coloured dot and the status word (see `.badge` in
	 * app.css). The colour repeats what the word says; it never replaces it.
	 *
	 * Usage:
	 *   <StatusBadge status={person.current_status} />
	 */

	let {
		status,
		label,
	}: {
		status: string;
		label?: string;
	} = $props();

	/** For a value outside the list, such as a medical status in the history. */
	const readable = (value: string) =>
		value.charAt(0).toUpperCase() + value.slice(1).replace(/_/g, ' ');
</script>

<span class="badge badge-{status}">{label || statusLabels[status] || readable(status)}</span>
