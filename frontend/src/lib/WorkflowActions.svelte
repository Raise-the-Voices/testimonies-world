<!--
	WorkflowActions — role-aware action bar for a single testimonial.

	Surfaces the state-machine transitions (submit / approve / reject /
	publish / archive / re-submit) and the "Edit draft" affordance for
	the current viewer. Server is the source of truth for authorization
	— we render the buttons the viewer *might* be allowed to use, and
	let the backend reject with a typed 400/403 if the row state or
	ownership doesn't match. Errors surface inline so the user gets
	unambiguous feedback (the same silent-failure UX the queue page
	fixes for the Review queue tab on /testimonials).

	The shape is consistent with the Review queue tab on
	/testimonials:
	  - one in-flight action at a time (`busy` guard)
	  - 4-second auto-dismiss success banner
	  - inline reject modal (notes required, same contract as backend)
	  - error banner stays until user dismisses
-->
<script lang="ts">
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import {
		testimonialsSubmitCreate,
		testimonialsApproveCreate,
		testimonialsRejectCreate,
		testimonialsArchiveCreate,
		testimonialsRetrieve,
	} from '$lib/api/generated/endpoints';
	import type { TestimonialPublic } from '$lib/api/generated/endpoints.schemas';
	import { isAdvocate } from '$lib/session';
	import Modal from '$lib/Modal.svelte';
	import { STATUS_LABEL } from '$lib/statusPresentation';
	import { showToast } from '$lib/toast';
	import type { User } from '$lib/types';

	/* Wire-shape extends TestimonialPublic with the workflow metadata
	   fields returned by `TestimonialInternalSerializer` (which is what
	   the backend returns for any authenticated GET). The fields are
	   in the JSON payload today; we widen the type here so the
	   workflow card can show the submit/review timestamps without a
	   separate fetch. Anonymous GETs use the public serializer and
	   don't include these — they don't need workflow either, since
	   the visibility gate filters the buttons below. */
	type WorkflowFields = {
		created_by?: number | null;
		submitted_at?: string | null;
		reviewed_at?: string | null;
		approved_at?: string | null;
		archived_at?: string | null;
		published_at?: string | null;
	};
	type Props = {
		testimonial: TestimonialPublic & WorkflowFields;
		currentUser: User;
		/* Called after a successful transition with the freshly-
		   fetched row payload, so the parent can re-render with
		   the new status. The component also re-fetches the row
		   internally to keep its own state in sync (status pill +
		   button set). The callback is the documented child-to-
		   parent state-refresh idiom — using `bind:` would force
		   the parent to give up its `derived` prop binding. */
		onUpdated?: (row: TestimonialPublic & WorkflowFields) => void;
	};

	let { testimonial, currentUser, onUpdated }: Props = $props();

	let id = $derived(testimonial.id);
	let status = $derived(testimonial.status);
	let isAuthed = $derived(currentUser.authenticated);
	let canReviewPublish = $derived(isAdvocate(currentUser));

	// In-flight guard + banners — same shape as the queue page.
	let busy = $state(false);
	let actionError = $state<string | null>(null);
	let actionSuccess = $state<string | null>(null);
	let actionSuccessTimer: ReturnType<typeof setTimeout> | null = null;

	// Inline reject modal state. Notes are required per the backend's
	// transition contract — see TestimonialViewSet.reject().
	let rejectOpen = $state(false);
	let rejectNotes = $state('');
	let rejectSaving = $state(false);

	/* The visibility matrix: which transitions are *plausible* for
	   the current viewer. Server is the authz boundary — a button
	   shown here is a hint, not a guarantee. The error banner
	   surfaces the real rejection.
	   - draft     : Volunteer can submit; Advocate+ same
	   - under_review: Advocate+ can approve or reject
	   - approved  : Advocate+ can publish
	   - published : Advocate+ can archive
	   - rejected  : Volunteer or Advocate+ can re-submit
	   - archived  : terminal (no transitions in this UI) */
	const visibleActions = $derived.by<readonly TransitionAction[]>(() => {
		if (!isAuthed) return [];
		switch (status) {
			case 'draft':
				return ['submit'];
			case 'under_review':
				return canReviewPublish ? ['approve', 'reject'] : [];
			case 'published':
				return canReviewPublish ? ['archive'] : [];
			case 'rejected':
				return ['submit'];
			case 'archived':
				return [];
			default:
				return [];
		}
	});

	// Friendly labels for the action buttons + success banner copy.
	// Mirrors the queue page's ACTION_LABEL map so copy stays
	// consistent across surfaces.
	type TransitionAction = 'submit' | 'approve' | 'reject' | 'publish' | 'archive';
	const ACTION_LABEL: Record<TransitionAction, string> = {
		submit: 'Submit for review',
		approve: 'Approve',
		reject: 'Reject…',
		publish: 'Publish',
		archive: 'Archive',
	};
	const ACTION_SUCCESS_LABEL: Record<TransitionAction, string> = {
		submit: 'Submitted for review',
		approve: 'Approved',
		reject: 'Rejected',
		publish: 'Published',
		archive: 'Archived',
	};

	// Re-submit from `rejected` uses the same backend action as the
	// draft→under_review path (TestimonialViewSet.submit accepts both
	// from_states). The user-visible verb differs, though, so the
	// button label tracks the current status.
	const submitLabel = $derived(
		status === 'rejected' ? 'Re-submit for review' : ACTION_LABEL.submit,
	);
	const submitSuccessLabel = $derived(
		status === 'rejected' ? 'Re-submitted for review' : ACTION_SUCCESS_LABEL.submit,
	);

	// Visible only on draft rows for an authenticated user. Server
	// enforces authorship (403 if not the author + not staff), but
	// the list query already scopes Volunteers to own drafts so
	// reaching a draft page via the UI implies edit permission for
	// that user — Advocate+ can always edit drafts in the queue.
	const canEditDraft = $derived(status === 'draft' && isAuthed);

	// Status pill — uses the centralised label from
	// $lib/statusPresentation so a new status is added in one place.
	// `status` is widened to string at the type level because the
	// public schema types `status` as a string union; STATUS_LABEL
	// keys by string so any value passes through safely (a typo
	// would just fall back to status.replace('_', ' ') via the
	// helper, not break).
	const pillLabel = $derived(STATUS_LABEL[status] ?? status);

	// Sub-line for the latest workflow timestamp. Pick the most
	// recent non-null field — they're mutually exclusive in normal
	// flow (each transition stamps exactly one of these).
	const lastTransition = $derived.by<{ label: string; at: string } | null>(() => {
		const candidates: Array<{ label: string; at: string | null | undefined }> = [
			{ label: 'Submitted for review', at: testimonial.submitted_at },
			{ label: 'Reviewed', at: testimonial.reviewed_at },
			{ label: 'Approved', at: testimonial.approved_at },
			{ label: 'Published', at: testimonial.published_at },
			{ label: 'Archived', at: testimonial.archived_at },
		];
		const next = candidates.find((c) => !!c.at);
		return next ? { label: next.label, at: next.at as string } : null;
	});

	function formatDate(iso: string | null | undefined): string {
		if (!iso) return '';
		return new Date(iso).toLocaleDateString(undefined, {
			year: 'numeric',
			month: 'short',
			day: 'numeric',
		});
	}

	/* Single action dispatcher. Same shape as the queue page's
	   ACTION_DISPATCH map — keeps the call sites uniform and lets a
	   new transition be added with one line. The submit action is
	   conditional on the current status (re-submit from rejected
	   uses the same endpoint), so it isn't in the map directly. */
	async function runTransition(action: TransitionAction) {
		if (busy) return;
		if (action === 'reject') {
			rejectNotes = '';
			rejectOpen = true;
			return;
		}
		busy = true;
		actionError = null;
		try {
			switch (action) {
				case 'submit':
					await testimonialsSubmitCreate(id, {});
					break;
				case 'approve':
					await testimonialsApproveCreate(id, {});
					break;
				case 'archive':
					await testimonialsArchiveCreate(id, {});
					break;
			}
			await refreshRow();
			const label =
				action === 'submit' ? submitSuccessLabel : ACTION_SUCCESS_LABEL[action];
			// Post-action navigation: send the user to the list page
			// scoped to the destination tab. submit → review queue,
			// approve (single-step to published) / publish → published,
			// archive → published. Each redirect fires a toast on
			// the destination page.
			const tab = postActionTab(action);
			showToast(`${label}.`, { variant: 'success' });
			await goto(`${base}/testimonials?tab=${tab}`);
		} catch (e) {
			actionError =
				e instanceof Error
					? `${ACTION_LABEL[action]} failed: ${e.message}`
					: `${ACTION_LABEL[action]} failed.`;
		} finally {
			busy = false;
		}
	}

	async function submitReject() {
		const notes = rejectNotes.trim();
		if (!notes) return;
		rejectSaving = true;
		actionError = null;
		try {
			await testimonialsRejectCreate(id, {
				method: 'POST',
				body: JSON.stringify({ review_notes: notes }),
				headers: { 'Content-Type': 'application/json' },
			});
			rejectOpen = false;
			rejectNotes = '';
			await refreshRow();
			showToast(`${ACTION_SUCCESS_LABEL.reject}.`, { variant: 'success' });
			await goto(`${base}/testimonials?tab=rejected`);
		} catch (e) {
			actionError =
				e instanceof Error ? `Reject failed: ${e.message}` : 'Reject failed.';
		} finally {
			rejectSaving = false;
		}
	}

	/** Map a successful transition to the list-page tab that should
	 *  receive the post-action redirect. Keeps the navigation
	 *  decision in one place (rather than scattered across each
	 *  call site). */
	function postActionTab(action: TransitionAction): 'review' | 'published' {
		if (action === 'submit') return 'review';
		return 'published';
	}

	/* Re-fetch the row so the status pill + button set reflect the
	   new state. The transition endpoints all return the updated row
	   payload, but we re-fetch to stay uniform with the queue page
	   (and to pick up server-side stamp changes — submitted_at,
	   approved_at, etc. — that the response shape might not surface
	   on every transition). */
	async function refreshRow(): Promise<TestimonialPublic & WorkflowFields> {
		const fresh = await testimonialsRetrieve(id);
		const row = fresh as unknown as TestimonialPublic & WorkflowFields;
		// Notify the parent with the refreshed row so its `derived`
		// binding can re-render with the new fields. Svelte 5 props
		// are reactive at the parent binding; the child cannot
		// mutate the parent's source. `bind:testimonial` was the
		// alternative — see the prop docstring for why we chose a
		// callback instead.
		onUpdated?.(row);
		return row;
	}

	function flashSuccess(msg: string) {
		actionSuccess = msg;
		if (actionSuccessTimer) clearTimeout(actionSuccessTimer);
		actionSuccessTimer = setTimeout(() => {
			actionSuccess = null;
			actionSuccessTimer = null;
		}, 4000);
	}

	function closeRejectModal() {
		rejectOpen = false;
		rejectNotes = '';
	}
</script>

{#if isAuthed && (visibleActions.length > 0 || canEditDraft)}
	<aside class="workflow-actions" aria-label="Workflow actions">
		<header class="workflow-header">
			<span class="badge badge-{status}">
				{pillLabel}
			</span>
			{#if lastTransition}
				<p class="muted">
					{lastTransition.label} on
					<time datetime={lastTransition.at}>{formatDate(lastTransition.at)}</time>
				</p>
			{/if}
		</header>

		{#if actionError}
			<div class="form-error" role="alert">{actionError}</div>
		{/if}
		{#if actionSuccess}
			<div class="action-success" role="status">{actionSuccess}</div>
		{/if}

		<div class="record-actions action-buttons">
			{#each visibleActions as action (action)}
				<button
					type="button"
					class="btn"
					class:btn-secondary={action === 'reject' || action === 'archive'}
					class:action-btn-danger={action === 'reject'}
					disabled={busy}
					onclick={() => runTransition(action)}
				>
					{busy ? 'Working…' : (action === 'submit' ? submitLabel : ACTION_LABEL[action])}
				</button>
			{/each}
			{#if canEditDraft}
				<a class="row-action" href="{base}/testimonials/{id}/edit">
					Edit draft →
				</a>
			{/if}
		</div>
	</aside>
{/if}

{#if rejectOpen}
	<Modal
		open={rejectOpen}
		onClose={closeRejectModal}
	>
		{#snippet header()}
			<div class="reject-header">
				<h2>Reject testimonial #{id}</h2>
				<p>This action sends the draft back to the submitter.</p>
			</div>
		{/snippet}

		<div class="modal-body">
			<p>
				Rejection requires a reason. The submitter will see this note on their draft so they can
				address it before re-submitting.
			</p>

			<div class="field">
				<label for="reject-notes">Reason <span class="required-mark" aria-hidden="true">*</span></label>
				<textarea
					id="reject-notes"
					rows="6"
					maxlength="2000"
					bind:value={rejectNotes}
					placeholder="e.g. Source unreliable; needs re-verification."
				></textarea>
				<p class="field-counter" aria-live="polite">{rejectNotes.trim().length} characters</p>
			</div>
		</div>

		{#snippet footer()}
			<div class="modal-actions">
				<button
					type="button"
					class="btn btn-secondary"
					onclick={closeRejectModal}
					disabled={rejectSaving}
				>
					Cancel
				</button>
				<button
					type="button"
					class="btn btn-danger reject-btn-confirm"
					disabled={!rejectNotes.trim() || rejectSaving}
					onclick={submitReject}
				>
					{rejectSaving ? 'Rejecting…' : 'Reject testimonial'}
				</button>
			</div>
		{/snippet}
	</Modal>
{/if}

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
	.workflow-actions .form-error {
		margin: 0;
	}
	.action-buttons {
		gap: 0.75rem;
	}
	.action-success {
		color: var(--color-success);
		font-weight: 700;
	}
	.reject-header h2,
	.reject-header p {
		margin: 0;
	}
</style>
