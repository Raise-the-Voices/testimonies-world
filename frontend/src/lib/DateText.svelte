<!--
  DateText: a formatted date that keeps its order inside Arabic or Persian
  text. Shows `empty` when there is no readable date.
-->
<script lang="ts">
	import { formatDate, formatDateTime, formatMonthYear } from './dateFormat';

	interface Props {
		value: string | Date | null | undefined;
		precision?: 'day' | 'month' | 'time';
		empty?: string;
	}
	let { value, precision = 'day', empty = '' }: Props = $props();

	const text = $derived(
		precision === 'month'
			? formatMonthYear(value)
			: precision === 'time'
				? formatDateTime(value)
				: formatDate(value),
	);
	const machine = $derived(value instanceof Date ? value.toISOString() : (value ?? undefined));
</script>

{#if text}<time datetime={machine} dir="ltr">{text}</time>{:else}{empty}{/if}
