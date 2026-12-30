<!--
	The next steps for one testimonial: send for review, approve, reject,
	archive, edit. The API decides again who may do what.
-->
<script lang="ts">
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import {
		testimonialsApproveCreate,
		testimonialsArchiveCreate,
		testimonialsRejectCreate,
		testimonialsSubmitCreate,
	} from '$lib/api/generated/endpoints';
	import DateText from '$lib/DateText.svelte';
	import { describeFailure, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import FormField from '$lib/FormField.svelte';
	import Modal from '$lib/Modal.svelte';
	import { isAdvocate } from '$lib/session';
	import { statusLabel } from '$lib/statusPresentation';
	import {
		canEdit,
		lastStep,
		transitionsFor,
		type Testimonial,
		type Transition,
	} from '$lib/testimonials';
	import { showToast } from '$lib/toast';
	import type { User } from '$lib/types';
	import { trackUnsaved } from '$lib/unsavedChanges';

	interface Props {
		testimonial: Testimonial;
		currentUser: User;
		/** Called with the row as it is after a step. */
		onUpdated: (row: Testimonial) => void;
	}
	let { testimonial, currentUser, onUpdated }: Props = $props();

	const MAX_NOTES = 2000;

	let steps = $derived(transitionsFor(testimonial, currentUser));
	let editable = $derived(canEdit(testimonial, currentUser));
	let last = $derived(lastStep(testimonial));

	let busy = $state(false);
	let failure = $state<FormFailure | null>(null);
	let rejecting = $state(false);
	let notes = $state('');
	trackUnsaved(() => rejecting && notes.trim() !== '');

	const labels: Record<Transition, string> = $derived({
		submit: testimonial.status === 'rejected' ? 'Submit for review again' : 'Submit for review',
		approve: 'Approve and publish',
		reject: 'Reject…',
		archive: 'Archive',
	});
	const done: Record<Transition, { text: string; tab: string }> = {
		submit: { text: 'Sent for review.', tab: 'review' },
		approve: { text: 'Published.', tab: 'published' },
		reject: { text: 'Rejected.', tab: 'rejected' },
		archive: { text: 'Archived.', tab: 'published' },
	};

	const send: Record<Transition, (id: number) => Promise<unknown>> = {
		submit: (id) => testimonialsSubmitCreate(id),
		approve: (id) => testimonialsApproveCreate(id),
		archive: (id) => testimonialsArchiveCreate(id),
		reject: (id) =>
			testimonialsRejectCreate(id, { body: JSON.stringify({ review_notes: notes.trim() }) }),
	};

	async function run(step: Transition) {
		if (busy) return;
		busy = true;
		failure = null;
		try {
			// Every step answers with the changed row.
			onUpdated((await send[step](testimonial.id)) as Testimonial);
			rejecting = false;
			showToast(done[step].text, { variant: 'success' });
			// Authors have no review list; they stay and see the new status.
			if (isAdvocate(currentUser)) await goto(`${base}/testimonials?tab=${done[step].tab}`);
		} catch (e) {
			failure = await describeFailure(e);
		} finally {
			busy = false;
		}
	}

	function start(step: Transition) {
		if (step !== 'reject') return run(step);
		failure = null;
		notes = '';
		rejecting = true;
	}
</script>

{#if steps.length > 0 || editable || (last && testimonial.status !== 'published')}
	<aside class="workflow-actions" aria-label="Next steps">
		<header class="workflow-header">
			<span class="badge badge-{testimonial.status}">{statusLabel(testimonial.status)}</span>
			{#if last}
				<p class="muted">{last.label} on <DateText value={last.at} /></p>
			{/if}
		</header>

		{#if testimonial.status === 'rejected' && testimonial.review_notes}
			<p class="review-notes" dir="auto"><strong>Reason:</strong> {testimonial.review_notes}</p>
		{/if}
		{#if !rejecting}<FormErrorBanner {failure} />{/if}

		{#if steps.includes('approve') && (testimonial.family_protected || testimonial.contact_protected)}
			<p>
				<strong>Read the text before you publish.</strong> Nothing is removed automatically.
				{#if testimonial.family_protected}Relatives must appear only by their role, not by name.{/if}
				{#if testimonial.contact_protected}No phone number, address or e-mail may be left in it.{/if}
			</p>
		{/if}

		<div class="record-actions action-buttons">
			{#each steps as step (step)}
				<button
					type="button"
					class="btn"
					class:btn-secondary={step === 'reject' || step === 'archive'}
					disabled={busy}
					onclick={() => start(step)}>{labels[step]}</button
				>
			{/each}
			{#if editable}
				<a class="row-action" href="{base}/testimonials/{testimonial.id}/edit">Edit</a>
			{/if}
		</div>
	</aside>
{/if}

<Modal
	open={rejecting}
	title="Reject this testimonial"
	dismissable={!busy}
	canClose={() => !notes.trim() || confirm('Close and lose the reason you wrote?')}
	onClose={() => (rejecting = false)}
>
	<div class="modal-body">
		<p>It goes back to its author, who sees your reason and can correct it.</p>
		<FormField id="reject-notes" label="Reason" required count={{ used: notes.length, max: MAX_NOTES }}>
			{#snippet children(a)}
				<textarea {...a} rows="6" bind:value={notes} dir="auto"></textarea>
			{/snippet}
		</FormField>
		<FormErrorBanner {failure} />
	</div>
	{#snippet footer()}
		<div class="modal-actions">
			<button type="button" class="btn btn-secondary" disabled={busy} onclick={() => (rejecting = false)}>Cancel</button>
			<button
				type="button"
				class="btn btn-danger"
				disabled={busy || !notes.trim() || notes.length > MAX_NOTES}
				onclick={() => run('reject')}>{busy ? 'Rejecting…' : 'Reject testimonial'}</button
			>
		</div>
	{/snippet}
</Modal>

<style>
	.workflow-actions {
		display: flex;
		flex-direction: column;
		gap: 0.9rem;
		margin-bottom: 2rem;
		padding-block: 1.25rem;
		border-block: 1px solid var(--color-border-light);
	}
	.workflow-header {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0 1rem;
	}
	.workflow-header p {
		margin: 0;
	}
	.workflow-actions :global(.form-error-banner) {
		margin: 0;
	}
	.review-notes {
		margin: 0;
		white-space: pre-line;
	}
	.action-buttons {
		gap: 0.75rem;
	}
</style>
