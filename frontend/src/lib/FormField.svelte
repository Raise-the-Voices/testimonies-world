<!--
	One labelled field: label, who can see the answer, help and error. The
	control itself is passed in and spreads the attributes it is given.
-->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from '$lib/Icon.svelte';

	interface ControlAttributes {
		id: string;
		'aria-invalid': 'true' | undefined;
		'aria-describedby': string | undefined;
	}
	interface Props {
		id: string;
		label: string;
		error?: string;
		help?: string;
		required?: boolean;
		/** Who sees the answer; left out where it is obvious. */
		visibility?: 'public' | 'private';
		full?: boolean;
		/** Shows "120 / 5,000" for a long text. */
		count?: { used: number; max: number };
		children: Snippet<[ControlAttributes]>;
	}
	let { id, label, error, help, required = false, visibility, full = false, count, children }: Props =
		$props();

	let field: HTMLElement | null = $state(null);
	// A message goes once its answer is being changed, and may return on the next submit.
	let changed = $state(false);
	let shownError = $derived(changed ? undefined : error);
	$effect(() => {
		const form = field?.closest('form');
		const reset = () => (changed = false);
		form?.addEventListener('submit', reset, true);
		return () => form?.removeEventListener('submit', reset, true);
	});

	let describedBy = $derived(
		[shownError && `${id}-error`, help && `${id}-help`, count && `${id}-count`].filter(Boolean).join(' '),
	);
</script>

<div
	class="field"
	class:field-full={full}
	class:has-error={!!shownError}
	bind:this={field}
	oninput={() => (changed = true)}
>
	<label for={id}>
		{label}
		{#if required}<span class="required-mark" aria-hidden="true">*</span><span class="sr-only">required</span>{/if}
		{#if visibility === 'private'}
			<span class="private-mark"><Icon name="lock" size={15} /> private</span>
		{:else if visibility === 'public'}
			<span class="optional-mark">public</span>
		{/if}
	</label>
	{@render children({
		id,
		'aria-invalid': shownError ? 'true' : undefined,
		'aria-describedby': describedBy || undefined,
	})}
	{#if shownError}<p class="field-error" id="{id}-error" role="alert">{shownError}</p>{/if}
	{#if help || count}
		<div class="field-meta">
			<p class="field-help" id="{id}-help">{help}</p>
			{#if count}
				<p class="field-counter" class:over={count.used > count.max} id="{id}-count">
					{count.used.toLocaleString('en')} / {count.max.toLocaleString('en')}
				</p>
			{/if}
		</div>
	{/if}
</div>
