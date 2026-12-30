<!--
	Shown after a report was saved but some of its links were not: what failed,
	why, and a way to try just those again.
-->
<script lang="ts">
	import { addLinks, type FailedLink } from '$lib/reportForm';
	import { trackUnsaved } from '$lib/unsavedChanges';

	interface Props {
		saved: { person: number; report: number };
		failed: FailedLink[];
		/** What was saved, e.g. "The case is saved." */
		savedText: string;
		continueLabel: string;
		onContinue: () => void;
	}
	let { saved, failed = $bindable(), savedText, continueLabel, onContinue }: Props = $props();

	let trying = $state(false);
	let box: HTMLElement | null = $state(null);
	$effect(() => box?.focus());

	trackUnsaved(() => failed.length > 0);

	async function retry() {
		trying = true;
		failed = await addLinks(failed.map((row) => row.link), saved, { lookFirst: true });
		trying = false;
		if (failed.length === 0) onContinue();
	}
</script>

<div class="notice-warning" role="alert" tabindex="-1" bind:this={box}>
	<strong>
		{savedText} {failed.length === 1 ? 'One link was' : `${failed.length} links were`} not added:
	</strong>
	<ul>
		{#each failed as { link, message } (link.uid)}
			<li><span dir="ltr">{link.url}</span>: {message}</li>
		{/each}
	</ul>
	<div class="form-error-actions">
		<button type="button" class="btn" disabled={trying} onclick={retry}>
			{trying ? 'Trying…' : 'Try the links again'}
		</button>
		<button type="button" class="btn btn-secondary" disabled={trying} onclick={onContinue}>{continueLabel}</button>
	</div>
</div>
