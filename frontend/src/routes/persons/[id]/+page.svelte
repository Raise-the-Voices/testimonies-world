<script lang="ts">
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { createLoader } from '$lib/dataLoader.svelte';
	import {
		getPerson,
		getMedia,
		getRelationships,
		createRelationship,
		updateRelationship,
		deleteRelationship,
		deleteMedia,
		deletePerson,
		deleteReport,
	} from '$lib/api';
	import { user, isVolunteer, isAdvocate } from '$lib/session';
	import StatusBadge from '$lib/StatusBadge.svelte';
	import StatusHistoryTimeline from '$lib/StatusHistoryTimeline.svelte';
	import StatusTransitionBanner from '$lib/StatusTransitionBanner.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import ConfirmModal from '$lib/ConfirmModal.svelte';
	import CaseInfoCardModal from '$lib/CaseInfoCardModal.svelte';
	import CaseAdoption from '$lib/CaseAdoption.svelte';
	import MediaUploadModal from '$lib/MediaUploadModal.svelte';
	import MediaImage from '$lib/MediaImage.svelte';
	import PersonPicker from '$lib/PersonPicker.svelte';
	import Icon from '$lib/Icon.svelte';
	import RelatedCases from '$lib/RelatedCases.svelte';
	import { formatMonthYear } from '$lib/dateFormat';
	import { expand, reveal } from '$lib/motion';
	import { sanitizeText } from '$lib/sanitize';
	import type { FamilyRelationshipRow, Media, Paginated, Person, Report } from '$lib/types';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// Page size the media gallery asks the API for per request. Not a
	// display cap — mediaLoader keeps following `next` past it. Mirrors
	// `MediaPagination.max_page_size` in cases/views.py so we don't ask
	// for a page the server silently trims.
	const MEDIA_PAGE_SIZE = 500;

	// SSR-hydrated auth (see +layout.svelte for the full rationale).
	let currentUser = $derived(data.user ?? $user);
	let mediaList = $state<Media[]>([]);
	let loadingMedia = $state(true);
	let mediaError = $state('');
	let uploadOpen = $state(false);
	let editTarget = $state<Media | null>(null);
	/* Case information card — the poster view of this case. */
	let caseCardOpen = $state(false);
	let deleteTarget = $state<Media | null>(null);
	let deleting = $state(false);
	let deleteError = $state('');

	/* Report delete state — mirrors the Media pattern but uses `report*`
	   prefixes to avoid name collisions with the Media delete state above. */
	let reportDeleteTarget = $state<Report | null>(null);
	let reportDeleting = $state(false);
	let reportDeleteError = $state('');

	/* Person delete state — only one person in scope (this page IS the
	   person), so no `personDeleteTarget` object is needed; we reuse
	   the `person` value itself. Distinct `person*` names avoid
	   collisions with the media / report delete state above. */
	let personDeleteOpen = $state(false);
	let personDeleting = $state(false);
	let personDeleteError = $state('');

	/* Family relationships state — full CRUD via /api/relationships/.
	   We store the *full row* (not the flattened display shape) so we
	   have the `id` for edit/delete. The "other person" is chosen with
	   PersonPicker (typeahead over /api/persons/?search=) rather than a
	   pre-loaded <select>: the catalog is large and the old dropdown
	   could only offer the first page of it. */
	let relationships = $state<FamilyRelationshipRow[]>([]);
	let loadingRelationships = $state(true);
	let relationshipError = $state('');

	// Create/edit form state.
	let relationshipFormOpen = $state(false);
	let editingRel = $state<FamilyRelationshipRow | null>(null);
	let relationshipSaving = $state(false);
	let relationshipFormOtherId = $state<number | ''>('');
	let relationshipFormType = $state<FamilyRelationshipRow['relationship_type']>('sibling');
	let relationshipFormNotes = $state('');
	let relationshipFormError = $state('');

	// Delete state.
	let relationshipDelTarget = $state<FamilyRelationshipRow | null>(null);
	let relationshipDeleting = $state(false);
	let relationshipDeleteError = $state('');

	// Permission helper: only advocates+admin can put media in the
	// 'sensitive' tier. Mirrors backend `_can_mark_sensitive` in
	// cases/views.py.
	const canMarkSensitive = $derived(isAdvocate(currentUser));

	// Source-type display labels (mirror backend Report.SourceType.choices)
	const sourceTypeLabels: Record<string, string> = {
		firsthand: 'Firsthand',
		secondhand: 'Secondhand',
		news: 'News',
		document: 'Document',
	};

	// Media type / visibility display labels — mirror backend
	// Media.MediaType + Media.Visibility.
	const mediaTypeLabels: Record<string, string> = {
		photo: 'Photo',
		video: 'Video',
		document: 'Document',
		link: 'External link',
	};
	const visibilityLabels: Record<string, string> = {
		public: 'Public',
		restricted: 'Restricted',
		sensitive: 'Sensitive',
	};

	// URL extraction — finds http(s):// and bare www. links in narrative text,
	// trims trailing punctuation users commonly leave after pasting URLs.
	//
	// Defence-in-depth (audit item M14): the raw narrative is run through
	// `sanitizeText` before scanning so any HTML that snuck past server-
	// side validation is removed before it's interpolated into the page
	// (and before it's fed into the URL detector, which would otherwise
	// treat an attacker-controlled <a href="javascript:..."> as a URL).
	const URL_RE = /\b((?:https?:\/\/|www\.)[^\s<>"']+)/gi;
	function scanNarrative(text: string): Array<{ kind: 'text' | 'url'; value: string }> {
		if (!text) return [];
		const safe = sanitizeText(text);
		const out: Array<{ kind: 'text' | 'url'; value: string }> = [];
		let last = 0;
		let m: RegExpExecArray | null;
		URL_RE.lastIndex = 0;
		while ((m = URL_RE.exec(safe)) !== null) {
			if (m.index > last) out.push({ kind: 'text', value: safe.slice(last, m.index) });
			let url = m[0];
			// Defensive null-guard: `m[0]` is a string by spec, but
			// belt-and-suspenders — `.match` on null throws.
			const trail = typeof url === 'string' && url ? url.match(/[),.;]+$/) : null;
			if (trail) url = url.slice(0, -trail[0].length);
			out.push({ kind: 'url', value: url });
			last = m.index + m[0].length;
		}
		if (last < safe.length) out.push({ kind: 'text', value: safe.slice(last) });
		return out;
	}
	function domainOf(url: string): string {
		try {
			const u = new URL(url.startsWith('http') ? url : 'http://' + url);
			return u.hostname.replace(/^www\./, '');
		} catch {
			return url;
		}
	}
	function normalizeUrl(url: string): string {
		return url.startsWith('http') ? url : 'https://' + url;
	}

	// Paragraph split — narrative uses newlines between paragraphs.
	// Returns trimmed non-empty paragraphs. Sanitised before splitting
	// so a row whose narrative contains raw HTML doesn't render it.
	function paragraphs(text: string): string[] {
		if (!text) return [];
		const safe = sanitizeText(text);
		return safe.split(/\n+/).map((s) => s.trim()).filter(Boolean);
	}

	// Date detection — bold temporal milestones for scannability.
	// Covers: "July 25, 2025", "25 July 2025", "Jul 25, 2025", "2025-07-25",
	// plus ordinal suffixes (1st, 2nd, 3rd, 4th, ...).
	const MONTH_RE =
		'(?:January|February|March|April|May|June|July|August|' +
		'September|October|November|December|' +
		'Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)';
	const DATE_RE = new RegExp(
		'\\b(?:' +
			// Month-name + day + year: "July 25, 2025" or "Jul 25 2025"
			MONTH_RE + '\\s+\\d{1,2}(?:st|nd|rd|th)?,?\\s+\\d{4}' +
			// Day + month-name + year: "25 July 2025"
			'|\\d{1,2}\\s+' + MONTH_RE + '\\s+\\d{4}' +
			// ISO: "2025-07-25"
			'|\\d{4}-\\d{2}-\\d{2}' +
			')\\b',
		'gi',
	);
	function scanNarrativeDates(text: string): Array<{ kind: 'text' | 'date'; value: string }> {
		if (!text) return [];
		const safe = sanitizeText(text);
		const out: Array<{ kind: 'text' | 'date'; value: string }> = [];
		let last = 0;
		let m: RegExpExecArray | null;
		DATE_RE.lastIndex = 0;
		while ((m = DATE_RE.exec(safe)) !== null) {
			if (m.index > last) out.push({ kind: 'text', value: safe.slice(last, m.index) });
			out.push({ kind: 'date', value: m[0] });
			last = m.index + m[0].length;
		}
		if (last < safe.length) out.push({ kind: 'text', value: safe.slice(last) });
		return out;
	}

	let person: Person | null = $state(null);
	// Same cases as /un-files, apart from those only a report marks as one
	const isDisappearance = $derived.by(
		() =>
			['disappeared', 'ongoing_enforced_disappearance'].includes(person?.current_status ?? '') ||
			(person?.categories ?? []).some((c) => c.name === 'Enforced disappearance'),
	);
	let loading = $state(true);
	let error: string = $state('');
	let expandedId: number | null = $state(null);

	let currentId = $derived(page.params.id);

	// Three independent loaders. Each owns its own AbortController + token,
	// so navigating 123 → 456 aborts the in-flight 123 fetch in each loader
	// and discards any buffered response that slips past the abort. Each
	// loader auto-cancels on component unmount via its internal onDestroy.
	const personLoader = createLoader((signal, id: string) =>
		getPerson(id, { signal }),
	);
	const mediaLoader = createLoader(async (signal, personId: number) => {
		// Unified media for the person — every row where `person_id=<id>`,
		// regardless of whether it's also bound to a report. The previous
		// `report__isnull=true` filter (which excluded report-bound media
		// from this section) was reverted: report-bound media used to
		// render inside the per-report card, but the volunteer flow needs
		// every file visible in one gallery so /submit attachments don't
		// get lost behind collapsed report cards.
		//
		// Visibility filtering still applies server-side via
		// MediaViewSet.get_queryset (cases/views.py) — anon viewers see
		// public-only, advocates see sensitive.
		//
		// `page_size` is the size we ASK for, not a display cap: the loop
		// below keeps following DRF's `next` until the server stops
		// offering one, so the section shows every row no matter how many
		// a case has. MediaPagination.max_page_size (500) bounds a single
		// request — an unscoped /api/media/ sweep stays guarded.
		const first = await getMedia(
			{ person: String(personId), page_size: String(MEDIA_PAGE_SIZE) },
			{ signal },
		);
		const rows: Media[] = Array.isArray(first) ? [...first] : [...(first.results ?? [])];
		// Follow `next` by page number rather than by the absolute URL DRF
		// hands back, so every call goes through the same api.ts client
		// (base path, credentials, error shape) as the rest of the page.
		let cursor: string | null = Array.isArray(first) ? null : first.next;
		let pageNo = 1;
		while (cursor) {
			const next: Paginated<Media> | Media[] = await getMedia(
				{
					person: String(personId),
					page_size: String(MEDIA_PAGE_SIZE),
					page: String(pageNo + 1),
				},
				{ signal },
			);
			// Unpaginated response — no more pages to follow.
			if (Array.isArray(next)) break;
			const batch = next.results ?? [];
			// Defensive: an empty page with a `next` link would spin the
			// loop. Nothing to append, so stop.
			if (batch.length === 0) break;
			rows.push(...batch);
			pageNo += 1;
			cursor = next.next;
		}
		// Newest first. `created_at` is optional in the Media type, so coerce
		// undefined to 0 (treat missing as oldest) rather than letting
		// `new Date(undefined)` throw.
		return rows.sort((a, b) => {
			const at = a.created_at ? new Date(a.created_at).getTime() : 0;
			const bt = b.created_at ? new Date(b.created_at).getTime() : 0;
			return bt - at;
		});
	});
	const relationshipsLoader = createLoader((signal, personId: number) =>
		getRelationships({ person: String(personId) }, { signal }),
	);

	const medicalLabels: Record<string, string> = {
		unknown: 'Unknown',
		healthy: 'Healthy',
		health_concerns: 'Health Concerns',
		critical: 'Critical',
		deceased: 'Deceased',
	};

	async function load() {
		// Reset per-page UI that doesn't survive a person switch. Without
		// these resets, an expanded report card or an open delete-modal from
		// the previous person would carry over to the new one.
		expandedId = null;
		deleteTarget = null;
		reportDeleteTarget = null;
		personDeleteOpen = false;
		relationshipFormOpen = false;
		relationshipDelTarget = null;
		uploadOpen = false;
		editTarget = null;

		loading = true;
		error = '';
		try {
			const p = await personLoader.load(currentId!);
			if (p === undefined) return; // cancelled mid-flight
			person = p;

			loadingMedia = true;
			mediaError = '';
			loadingRelationships = true;
			relationshipError = '';

			// Media + relationships fire in parallel; each loader handles
			// its own cancellation independently if the user navigates on.
			// `Promise.allSettled` (not `Promise.all`) so a single failing
			// secondary fetch — a 403 from /api/relationships/ for an anon
			// visitor before C6+M1 was relaxed, a 502 from a flaky upstream,
			// a network blip on media — does not reject the whole batch and
			// trip the outer try/catch. Each loader's failure becomes an
			// inline error inside its own section (mediaError / relationshipError)
			// instead of a page-level error that hides every other column.
			const [m, r] = await Promise.allSettled([
				mediaLoader.load(p.id),
				relationshipsLoader.load(p.id),
			]);
			if (m.status === 'fulfilled' && m.value !== undefined) {
				// mediaLoader returns Media[] (it merges person-direct +
				// report-relayed queries internally), so the value is
				// always an array.
				mediaList = m.value;
				loadingMedia = false;
			} else if (m.status === 'rejected') {
				loadingMedia = false;
				mediaError =
					m.reason instanceof Error
						? m.reason.message
						: 'Failed to load media for this case.';
			}
			if (r.status === 'fulfilled' && r.value !== undefined) {
				relationships = Array.isArray(r.value)
					? r.value
					: r.value.results ?? [];
				loadingRelationships = false;
			} else {
				// Relationships failed. Anon visitors on the public case
				// page may hit this — the family sidebar hides itself when
				// `relationships` is empty AND the viewer isn't a volunteer
				// (see the wrapper at line ~1069). For authenticated
				// volunteers / advocates we surface the message inline
				// rather than silently swallowing it, matching the
				// mediaError pattern above.
				loadingRelationships = false;
				relationships = [];
				const isAuthed =
					isAdvocate(currentUser) || isVolunteer(currentUser);
				if (isAuthed) {
					const reason =
						r.status === 'rejected' ? r.reason : undefined;
					relationshipError =
						reason instanceof Error
							? reason.message
							: "Couldn't load family links — try again.";
				} else {
					relationshipError = '';
				}
			}
		} catch (e: unknown) {
			error = e instanceof Error ? e.message : 'Failed to load case.';
		} finally {
			loading = false;
		}
	}

	async function retryMedia() {
		if (!person) return;
		loadingMedia = true;
		mediaError = '';
		try {
			const m = await mediaLoader.load(person.id);
			if (m === undefined) return;
			// mediaLoader returns Media[].
			mediaList = m;
		} catch (e: unknown) {
			mediaError =
				e instanceof Error ? e.message : 'Failed to load media for this case.';
			mediaList = [];
		} finally {
			loadingMedia = false;
		}
	}

	function openUpload() {
		editTarget = null;
		uploadOpen = true;
	}

	function openEdit(m: Media) {
		editTarget = m;
		uploadOpen = true;
	}

	function onMediaSaved(saved: Media) {
		// Single unified gallery: every Media row lives in `mediaList`
		// regardless of whether it's also bound to a report. The
		// report-card media embed was removed in favour of this list, so
		// there's no second surface to keep in sync. Idempotent: edit
		// replaces the existing entry by id, create prepends.
		const idx = mediaList.findIndex((m) => m.id === saved.id);
		if (idx >= 0) {
			mediaList[idx] = saved;
		} else {
			mediaList = [saved, ...mediaList];
		}
	}

	function startDelete(m: Media) {
		deleteTarget = m;
		deleteError = '';
	}

	function cancelDelete() {
		deleteTarget = null;
		deleteError = '';
	}

	async function confirmDelete() {
		if (!deleteTarget) return;
		deleting = true;
		try {
			const id = deleteTarget.id;
			await deleteMedia(id);
			// Unified gallery. The row only lives on `mediaList` now
			// (the report-card media embed was removed); filter it out
			// so the next render doesn't show a stale row.
			mediaList = mediaList.filter((m) => m.id !== id);
			deleteTarget = null;
		} catch (e: unknown) {
			deleteError =
				e instanceof Error ? e.message : "Couldn't delete that media item.";
		} finally {
			deleting = false;
		}
	}

	/* Report delete — optimistic remove from `person.reports`. The backend
	   may return 403 if the current user isn't the author (and isn't staff /
	   advocate); we surface that via `reportDeleteError` rather than silently
	   hiding the buttons, so the user understands why the action failed. */
	function startReportDelete(r: Report) {
		reportDeleteTarget = r;
		reportDeleteError = '';
	}

	function cancelReportDelete() {
		reportDeleteTarget = null;
		reportDeleteError = '';
	}

	async function confirmReportDelete() {
		if (!reportDeleteTarget || !person) return;
		reportDeleting = true;
		try {
			await deleteReport(reportDeleteTarget.id);
			person.reports = (person.reports ?? []).filter(
				(r) => r.id !== reportDeleteTarget!.id,
			);
			// If the user had this report's body open, collapse it.
			if (expandedId === reportDeleteTarget.id) expandedId = null;
			reportDeleteTarget = null;
		} catch (e: unknown) {
			reportDeleteError =
				e instanceof Error ? e.message : "Couldn't delete that report.";
		} finally {
			reportDeleting = false;
		}
	}

	/* Person delete — hard delete; on success we navigate away because
	   the page itself is gone. The destination reads `?deleted=1` and
	   surfaces a transient success banner (see /persons/+page.svelte).
	   CASCADE on the FKs in cases/models.py means reports, media, and
	   family links vanish along with the Person row; the audit row in
	   AuditLog is the only surviving trace. */
	function startPersonDelete() {
		personDeleteOpen = true;
		personDeleteError = '';
	}

	function cancelPersonDelete() {
		if (personDeleting) return;
		personDeleteOpen = false;
		personDeleteError = '';
	}

	async function confirmPersonDelete() {
		if (!person) return;
		personDeleting = true;
		try {
			await deletePerson(person.id);
			personDeleteOpen = false;
			// `goto` preserves the `base` prefix automatically. The query
			// param drives the success banner on /persons.
			await goto(`${base}/persons?deleted=1`);
		} catch (e: unknown) {
			personDeleteError =
				e instanceof Error ? e.message : "Couldn't delete that case.";
			personDeleting = false;
		}
		// On success we navigate away — keep `personDeleting = true` so the
		// modal button stays disabled during the redirect (no flicker).
	}

	/* --- Family relationship handlers ------------------------------------
	   Mirrors the media / report / case delete patterns: distinct
	   `relationship*` state, inline error via `.form-error`, in-place
	   list refresh on success. The create/edit form posts
	   `person_a = currentPerson.id, person_b = otherPerson.id` — we
	   fix the direction so the same row doesn't get re-created in the
	   opposite direction by mistake. */

	const RELATIONSHIP_TYPE_LABELS: Record<FamilyRelationshipRow['relationship_type'], string> = {
		parent: 'Parent',
		child: 'Child',
		sibling: 'Sibling',
		spouse: 'Spouse',
		other: 'Other relative',
	};

	// The "other" side from the current person's perspective.
	function otherPerson(rel: FamilyRelationshipRow): { id: number; name: string } {
		if (rel.person_a === person?.id) return { id: rel.person_b, name: rel.person_b_name };
		return { id: rel.person_a, name: rel.person_a_name };
	}

	function resetRelForm() {
		editingRel = null;
		relationshipFormOtherId = '';
		relationshipFormType = 'sibling';
		relationshipFormNotes = '';
		relationshipFormError = '';
		relationshipSaving = false;
	}

	function startRelCreate() {
		resetRelForm();
		relationshipFormOpen = true;
	}

	function startRelEdit(rel: FamilyRelationshipRow) {
		editingRel = rel;
		const other = otherPerson(rel);
		relationshipFormOtherId = other.id;
		relationshipFormType = rel.relationship_type;
		relationshipFormNotes = rel.notes ?? '';
		relationshipFormError = '';
		relationshipSaving = false;
		relationshipFormOpen = true;
	}

	function cancelRelForm() {
		if (relationshipSaving) return;
		relationshipFormOpen = false;
		resetRelForm();
	}

	async function submitRelForm() {
		if (!person) return;
		if (relationshipFormOtherId === '' || relationshipFormOtherId === person.id) {
			relationshipFormError = 'Pick a different person to relate to.';
			return;
		}
		relationshipSaving = true;
		relationshipFormError = '';
		try {
			if (editingRel) {
				// Edit preserves direction (we never change person_a/person_b).
				// The backend validator accepts a PATCH that omits them.
				const updated = await updateRelationship(editingRel.id, {
					relationship_type: relationshipFormType,
					notes: relationshipFormNotes,
				});
				relationships = relationships.map((r) =>
					r.id === updated.id ? updated : r,
				);
			} else {
				const created = await createRelationship({
					person_a: person.id,
					person_b: relationshipFormOtherId,
					relationship_type: relationshipFormType,
					notes: relationshipFormNotes,
				});
				relationships = [...relationships, created];
			}
			relationshipFormOpen = false;
			resetRelForm();
		} catch (e: unknown) {
			relationshipFormError =
				e instanceof Error ? e.message : "Couldn't save the relationship.";
		} finally {
			relationshipSaving = false;
		}
	}

	function startRelDelete(rel: FamilyRelationshipRow) {
		relationshipDelTarget = rel;
		relationshipDeleteError = '';
	}

	function cancelRelDelete() {
		if (relationshipDeleting) return;
		relationshipDelTarget = null;
		relationshipDeleteError = '';
	}

	async function confirmRelDelete() {
		if (!relationshipDelTarget) return;
		relationshipDeleting = true;
		try {
			await deleteRelationship(relationshipDelTarget.id);
			relationships = relationships.filter((r) => r.id !== relationshipDelTarget!.id);
			relationshipDelTarget = null;
		} catch (e: unknown) {
			relationshipDeleteError =
				e instanceof Error ? e.message : "Couldn't delete that link.";
		} finally {
			relationshipDeleting = false;
		}
	}

	// Refetch whenever the route param changes (Back/Forward between
	// different person IDs). Each createLoader handles its own
	// cancellation; calling load() aborts the prior in-flight fetch for
	// each loader before issuing the new one.
	$effect(() => {
		void currentId;
		void load();
	});
</script>

<svelte:head>
	<title>{person ? person.name : 'Loading...'} — Testimonies.world</title>
	<meta name="description" content="Person detail — status, reports, media, family relationships, and casework history." />
	<meta property="og:description" content="Person detail — status, reports, media, family relationships, and casework history." />
	<meta property="og:type" content="profile" />
	<meta name="twitter:description" content="Person detail — status, reports, media, family relationships, and casework history." />
</svelte:head>

{#if loading}
	<div class="case-columns" aria-busy="true" role="status" aria-label="Loading case">
		<div class="case-main">
			<div class="section-head"><h2>Summary</h2></div>
			<Skeleton variant="text-block" lines={4} />
			<div class="section-head"><h2>Reports</h2></div>
			<Skeleton variant="rect" height="6rem" />
			<div class="section-head"><h2>Media</h2></div>
			<Skeleton variant="rect" height="6rem" />
		</div>
		<div class="case-aside">
			<div class="portrait case-portrait"></div>
			<Skeleton variant="text-block" lines={6} />
		</div>
	</div>
{:else if error}
	<div class="error-state" role="alert">
		<p class="error-state-message">Could not load this case: {error}</p>
		<button type="button" class="btn btn-secondary" onclick={load}>Retry</button>
	</div>
{:else if person}
	<div class="case-columns">
		<!-- Main content (reports, media) -->
		<div class="case-main">
			<div class="case-actions">
				{#if isVolunteer(currentUser)}
					<CaseAdoption personId={person.id} />
				{/if}
				<button
					type="button"
					class="btn"
					onclick={() => (caseCardOpen = true)}
				>
					<Icon name="file-text" size={16} />
					<span>Case card</span>
				</button>
			</div>
			{#if person.summary_narrative}
				<div class="section-head">
					<h2>Summary</h2>
				</div>
				<div use:reveal>
						<div class="summary-narrative">
							{#each paragraphs(person.summary_narrative) as para, i (i)}
								<p>
									{#each scanNarrativeDates(para) as part, j (j)}
										{#if part.kind === 'date'}
											<strong class="summary-date">{part.value}</strong>
										{:else}
											{part.value}
										{/if}
									{/each}
								</p>
							{/each}
						</div>
					{#if person.authoritative_source}
						<div class="source-row">
							<span class="muted">Source:</span>
							{#if person.authoritative_url}
								<a
									href={person.authoritative_url}
									target="_blank"
									rel="noopener noreferrer"
									
								>
									<span>{person.authoritative_source}</span>
									<span  aria-hidden="true">↗</span>
								</a>
							{:else}
								<span>{person.authoritative_source}</span>
							{/if}
						</div>
					{/if}
				</div>
			{/if}

			<div class="section-head">
				<h2>Reports ({person.reports?.length || 0})</h2>
				{#if isVolunteer(currentUser)}
					<a
						href="{base}/persons/{person.id}/report"
						class="btn btn-secondary">Add Report</a
					>
				{/if}
			</div>
			{#if person.reports && person.reports.length > 0}
				{#each person.reports as report, reportIndex (report.id)}
					{@const open = expandedId === report.id}
					{@const title = report.source_attribution || sourceTypeLabels[report.source_type] || 'Report'}
					<article class="report" use:reveal={{ index: reportIndex }}>
						<div class="report-card-header">
							<button
								type="button"
								class="report-card-toggle"
								aria-expanded={open}
								aria-controls="report-body-{report.id}"
								onclick={() => (expandedId = open ? null : report.id)}
							>
								<span class="badge badge-source-{report.source_type}">
									{sourceTypeLabels[report.source_type] || report.source_type}
								</span>
								<span class="report-card-title">{title}</span>
								<span class="report-card-date small muted">
									{#if report.date_start}
										{report.date_start}{#if report.date_end} — {report.date_end}{/if}
									{:else}
										{new Date(report.created_at).toLocaleDateString()}
									{/if}
								</span>
								<span class="report-card-chevron" class:open aria-hidden="true">▸</span>
							</button>
							{#if isVolunteer(currentUser)}
								<div class="report-card-actions" role="group" aria-label="Report actions">
									<a
										href="{base}/persons/{person.id}/report?id={report.id}"
										class="row-action"
										aria-label="Edit report: {title}"
										title="Edit"
									>
										<Icon name="pencil-fill" size={18} filled />
									</a>
									<button
										type="button"
										class="row-action row-action-danger"
										aria-label="Delete report: {title}"
										title="Delete"
										onclick={() => startReportDelete(report)}
									>
										<Icon name="trash-fill" size={18} filled />
									</button>
								</div>
							{/if}
						</div>
						{#if open}
							<div id="report-body-{report.id}" class="report-card-body" transition:expand>
								{#if report.rough_location}
									<p class="small muted">Location: {sanitizeText(report.rough_location)}</p>
								{/if}
								<p class="report-card-narrative">
									{#each scanNarrative(report.narrative) as part, i (i)}
										{#if part.kind === 'url'}
											<a
												href={normalizeUrl(part.value)}
												target="_blank"
												rel="noopener noreferrer"
												class="report-link-btn"
												title={part.value}
											>
												<span>{domainOf(part.value)}</span>
												<span class="report-link-icon" aria-hidden="true">↗</span>
											</a>
										{:else}
											{part.value}
										{/if}
									{/each}
								</p>
								{#if report.suspected_reason}
									<p class="mt-1"><strong>Suspected reason:</strong> {sanitizeText(report.suspected_reason)}</p>
								{/if}
								{#if report.official_reason}
									<p class="mt-1"><strong>Official reason:</strong> {sanitizeText(report.official_reason)}</p>
								{/if}
							</div>
						{/if}
					</article>
				{/each}
			{:else}
				<p class="muted mt-1">No reports yet.</p>
			{/if}

			<div class="section-head">
				<h2>
					Media
					{#if mediaList.length > 0}
						<span class="count-pill" aria-label="{mediaList.length} items">{mediaList.length}</span>
					{/if}
				</h2>
				{#if isVolunteer(currentUser) && person}
					<button
						type="button"
						class="btn btn-secondary"
						title="Add media link — paste a URL"
						aria-label="Add media link"
						onclick={openUpload}
					>
						Add media link
					</button>
				{/if}
			</div>

			{#if loadingMedia}
				<div class="media-skeleton">
					<Skeleton variant="card" />
					<Skeleton variant="card" />
				</div>
			{:else if mediaError}
				<div class="media-error" role="alert">
					<p>{mediaError}</p>
					<button type="button" class="btn btn-secondary btn-sm" onclick={retryMedia}>Retry</button>
				</div>
			{:else if mediaList.length === 0}
				<div class="media-empty">
					<p class="muted">
						{isVolunteer(currentUser)
							? 'No media attached yet. Click "+ Add media link" to paste a link to external evidence.'
							: 'No media attached yet.'}
					</p>
				</div>
			{:else}
				<div class="media-list fade-in-stagger">
					{#each mediaList as media (media.id)}
						<div class="media-item">
							<a
								href={media.url}
								target="_blank"
								rel="noopener noreferrer"
								class="media-item-link"
								title={media.description || media.url}
							>
								<span class="media-item-domain">{domainOf(media.url ?? '')}</span>
								<span aria-hidden="true">↗</span>
							</a>
							<div class="media-item-body">
								<span class="media-item-visibility visibility-{media.visibility}">
									{visibilityLabels[media.visibility] || media.visibility}
								</span>
								{#if media.description}
									<p class="media-item-description">{media.description}</p>
								{/if}
								{#if isVolunteer(currentUser)}
									<div class="media-item-actions">
										<button
											type="button"
											class="row-action"
											aria-label="Edit {media.description || media.url}"
											title="Edit"
											onclick={() => openEdit(media)}
										>
											<Icon name="pencil-fill" size={18} filled />
										</button>
										<button
											type="button"
											class="row-action row-action-danger"
											aria-label="Delete {media.description || media.url}"
											title="Delete"
											onclick={() => startDelete(media)}
										>
											<Icon name="trash-fill" size={18} filled />
										</button>
									</div>
								{/if}
							</div>
						</div>
					{/each}
				</div>
			{/if}
		</div>

		<!-- Sidebar -->
		<aside class="case-aside">
			{#if isVolunteer(currentUser)}
				<!--
					Action group: Edit and Delete are siblings inside a flex
					container — never nest a <button> inside an <a> (HTML
					forbids interactive descendants, and it triggers an a11y
					warning under Svelte's a11y rules). This mirrors the
					sibling pattern in `.report-card-header` above.
				-->
				<div class="team-actions">
					<a
						href="{base}/persons/{person.id}/edit"
						class="btn">Edit Case</a
					>
					{#if isAdvocate(currentUser) && isDisappearance}
						<a href="{base}/un-files/{person.id}" class="btn btn-secondary">UN file</a>
					{/if}
					<button
						type="button"
						class="btn btn-danger"
						onclick={startPersonDelete}
					>Delete Case</button>
				</div>
			{/if}
			<section class="case-person" use:reveal>
				<h1>{person.name}</h1>
				<div class="portrait case-portrait">
					<!-- Shown when there is no photo, or when the photo fails to load. -->
					<span class="portrait-name" aria-hidden="true">{person.name}</span>
					{#if person.profile_image_url}
						<MediaImage
							src={person.profile_image_url}
							alt={person.name}
							class="profile-photo"
							loading="eager"
							fetchpriority="high"
							decoding="sync"
							width="380"
							height="456"
						/>
					{/if}
				</div>
				<div class="case-facts">
					{#if person.legal_name}
						<p class="muted">Legal name: {person.legal_name}</p>
					{/if}
					{#if person.aliases}
						<p class="muted">{person.aliases}</p>
					{/if}
					<div>
						<StatusBadge status={person.current_status} />
					</div>
					<!-- Transition banner — the headline "what changed?"
					     callout. Renders ONLY when there's a current_status
					     flip in the history. Sibling component to the timeline
					     below; the timeline handles the full feed including
					     medical_status / date / source / verification rows. -->
					{#if person.status_history && person.status_history.length > 0}
						<StatusTransitionBanner events={person.status_history} />
					{/if}
					<!-- Status history — auto-captured on every PATCH that
					     touches one of the status-ish fields. See
					     PersonViewSet.perform_update (backend/cases/views.py)
					     and PersonDetailSerializer.get_status_history
					     (backend/cases/serializers.py) for the wire shape. -->
					{#if person.status_history}
						<StatusHistoryTimeline events={person.status_history} />
					{/if}
					<dl class="facts">
						<div>
							<dt>Country</dt>
							<dd>{person.country}</dd>
						</div>
						{#if person.rough_location}
							<div>
								<dt>Location</dt>
								<dd>{person.rough_location}</dd>
							</div>
						{/if}
						{#if person.last_known_date}
							<div>
								<dt>Last known</dt>
								<dd>{formatMonthYear(person.last_known_date)}</dd>
							</div>
						{/if}
						{#if person.ethnicity}
							<div>
								<dt>Ethnicity</dt>
								<dd>{person.ethnicity}</dd>
							</div>
						{/if}
						{#if person.gender}
							<div>
								<dt>Gender</dt>
								<dd>{person.gender}</dd>
							</div>
						{/if}
						{#if person.date_of_birth}
							<div>
								<dt>DOB</dt>
								<dd>{person.date_of_birth}</dd>
							</div>
						{/if}
						{#if medicalLabels[person.medical_status] !== 'Deceased'}
							<div>
								<dt>Medical</dt>
								<dd>{medicalLabels[person.medical_status] || person.medical_status}</dd>
							</div>
						{/if}
					</dl>
					{#if person.authoritative_source}
						<div class="source-row">
							<span class="muted">Source</span>
							{#if person.authoritative_url}
								<a
									href={person.authoritative_url}
									target="_blank"
									rel="noopener noreferrer"
									
								>
									<span>{person.authoritative_source}</span>
									<span  aria-hidden="true">↗</span>
								</a>
							{:else}
								<span>{person.authoritative_source}</span>
							{/if}
						</div>
					{/if}
				</div>
			</section>

			{#if person.categories && person.categories.length > 0}
				<section use:reveal={{ index: 1 }}>
					<h3 class="aside-title">Categories</h3>
					<ul class="meta-list">
						{#each person.categories as cat (cat.id)}
							<li>{cat.name}</li>
						{/each}
					</ul>
				</section>
			{/if}

			{#if person.quality_tier}
				<section use:reveal={{ index: 2 }}>
					<h3 class="aside-title">Evidence Tier</h3>
					<p class="meta-tier">{person.quality_tier}</p>
				</section>
			{/if}

			{#if loadingRelationships || relationships.length > 0 || isVolunteer(currentUser)}
				<section use:reveal={{ index: 3 }}>
					<div class="section-head">
						<h3 class="aside-title">Family</h3>
						{#if isVolunteer(currentUser)}
							<button
								type="button"
								class="row-action"
								aria-label="Add family relationship"
								title="Add family relationship"
								onclick={startRelCreate}
							>
								<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
									<path fill="currentColor" d="M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z" />
								</svg>
							</button>
						{/if}
					</div>
					{#if relationshipError}
						<div class="form-error" role="alert">
							<span class="form-error-icon" aria-hidden="true">!</span>
							<span>{relationshipError}</span>
						</div>
					{/if}
					{#if loadingRelationships}
						<Skeleton variant="text" width="80%" />
						<Skeleton variant="text" width="60%" />
					{:else if relationships.length === 0}
						<p class="muted meta-empty">No family links yet.</p>
					{:else}
						<ul class="meta-family-list">
							{#each relationships as rel (rel.id)}
								{@const other = otherPerson(rel)}
								<li class="meta-family-row">
									<a href="{base}/persons/{other.id}" class="meta-family-name">
										{other.name}
									</a>
									<span class="muted meta-family-type">
										{RELATIONSHIP_TYPE_LABELS[rel.relationship_type] ?? rel.relationship_type}
									</span>
									{#if isVolunteer(currentUser)}
										<span class="meta-family-actions" role="group" aria-label="Relationship actions">
											<button
												type="button"
												class="row-action"
												aria-label="Edit relationship with {other.name}"
												title="Edit"
												onclick={() => startRelEdit(rel)}
											>
												<Icon name="pencil-fill" size={18} filled />
											</button>
											<button
												type="button"
												class="row-action row-action-danger"
												aria-label="Delete relationship with {other.name}"
												title="Delete"
												onclick={() => startRelDelete(rel)}
											>
												<Icon name="trash-fill" size={18} filled />
											</button>
										</span>
									{/if}
								</li>
							{/each}
						</ul>
					{/if}
				</section>
			{/if}

			<dl class="facts" use:reveal={{ index: 4 }}>
				<div>
					<dt>Created</dt>
					<dd>{new Date(person.created_at).toLocaleDateString()}</dd>
				</div>
				<div>
					<dt>Updated</dt>
					<dd>{new Date(person.updated_at).toLocaleDateString()}</dd>
				</div>
			</dl>

			<!-- Related cases (last sidebar element). The component
			     self-hides when the backend returns an empty list,
			     so most-empty-case UX is just "no sidebar widget". -->
			<RelatedCases personId={person.id} />
		</aside>
	</div>
{/if}

<!-- Media upload / edit modal -->
<MediaUploadModal
	open={uploadOpen}
	media={editTarget}
	personId={person?.id}
	hidePerson={true}
	canMarkSensitive={canMarkSensitive}
	onSaved={onMediaSaved}
	onClose={() => (uploadOpen = false)}
/>

<!-- Case information card — the poster view of this case -->
<CaseInfoCardModal
	open={caseCardOpen}
	person={person}
	onClose={() => (caseCardOpen = false)}
/>

<!-- Delete media confirm dialog -->
{#if deleteTarget}
	{@const mediaTarget = deleteTarget}
	<ConfirmModal
		open
		stage={deleting ? 'pending' : 'confirming'}
		title="Delete media?"
		body=""
		destructive
		onConfirm={confirmDelete}
		onCancel={cancelDelete}
	>
		{#snippet bodyContent()}
			<div class="confirm-rich-body">
				{#if deleteError}
					<div class="form-error" role="alert">
						<span class="form-error-icon" aria-hidden="true">!</span>
						<span>{deleteError}</span>
					</div>
				{/if}
				<p>
					This will permanently delete
					<strong>{mediaTarget.description || mediaTypeLabels[mediaTarget.media_type] || 'this media item'}</strong>.
					It cannot be recovered.
				</p>
			</div>
		{/snippet}
	</ConfirmModal>
{/if}

<!-- Delete report confirm dialog — mirrors the media dialog but warns
     about the Media FK cascade (cases/models.py: Media.report CASCADE). -->
{#if reportDeleteTarget}
	{@const reportTarget = reportDeleteTarget}
	<ConfirmModal
		open
		stage={reportDeleting ? 'pending' : 'confirming'}
		title="Delete report?"
		body=""
		destructive
		onConfirm={confirmReportDelete}
		onCancel={cancelReportDelete}
	>
		{#snippet bodyContent()}
			<div class="confirm-rich-body">
				{#if reportDeleteError}
					<div class="form-error" role="alert">
						<span class="form-error-icon" aria-hidden="true">!</span>
						<span>{reportDeleteError}</span>
					</div>
				{/if}
				<p>
					This will permanently delete
					<strong>{reportTarget.source_attribution || sourceTypeLabels[reportTarget.source_type] || 'this report'}</strong>
					<strong>and any media attached to it</strong>. It cannot be recovered.
				</p>
			</div>
		{/snippet}
	</ConfirmModal>
{/if}

<!-- Delete case confirm dialog — sibling to the report / media dialogs.
     Warns the volunteer that the entire case (reports, media, family
     links) will be cascaded away. On success we redirect to the catalog
     with `?deleted=1`, which surfaces a transient banner there. -->
{#if personDeleteOpen && person}
	{@const targetPerson = person}
	<ConfirmModal
		open
		stage={personDeleting ? 'pending' : 'confirming'}
		title="Delete case?"
		body=""
		destructive
		onConfirm={confirmPersonDelete}
		onCancel={cancelPersonDelete}
	>
		{#snippet bodyContent()}
			<div class="confirm-rich-body">
				{#if personDeleteError}
					<div class="form-error" role="alert">
						<span class="form-error-icon" aria-hidden="true">!</span>
						<span>{personDeleteError}</span>
					</div>
				{/if}
				<p>
					This will permanently delete
					<strong>{targetPerson.name}</strong>
					and <strong>every report, piece of media, and family link</strong>
					attached to this case. It cannot be recovered.
				</p>
			</div>
		{/snippet}
	</ConfirmModal>
{/if}

<!-- Family relationship create / edit modal -->
{#if relationshipFormOpen && person}
	<div class="modal-overlay" onclick={cancelRelForm} role="presentation"></div>
	<div class="modal" role="dialog" aria-modal="true" aria-labelledby="rel-form-title">
		<header class="modal-header">
			<h2 id="rel-form-title">
				{editingRel ? 'Edit family link' : 'Add family link'}
			</h2>
			<button
				type="button"
				class="modal-close"
				aria-label="Close"
				onclick={cancelRelForm}
				disabled={relationshipSaving}
			>×</button>
		</header>
		<div class="modal-body">
			{#if relationshipFormError}
				<div class="form-error" role="alert">
					<span class="form-error-icon" aria-hidden="true">!</span>
					<span>{relationshipFormError}</span>
				</div>
			{/if}
			<p class="muted small">
				Linking <strong>{person.name}</strong>
				{#if editingRel}
					{@const other = otherPerson(editingRel)}
					to <strong>{other.name}</strong>.
				{:else}
					to another person on the platform.
				{/if}
			</p>
			{#if !editingRel}
				<div class="form-field">
					<PersonPicker
						value={relationshipFormOtherId === '' ? null : relationshipFormOtherId}
						onChange={(id) => { relationshipFormOtherId = id ?? ''; }}
						disabled={relationshipSaving}
						label="Person"
						inputId="rel-other"
						excludeIds={person ? [person.id] : []}
					/>
				</div>
			{/if}
			<label class="form-field" for="rel-type">
				<span class="form-label">Relationship</span>
				<select
					id="rel-type"
					class="form-select"
					bind:value={relationshipFormType}
					disabled={relationshipSaving}
				>
					{#each Object.entries(RELATIONSHIP_TYPE_LABELS) as [value, label] (value)}
						<option {value}>{label}</option>
					{/each}
				</select>
			</label>
			<label class="form-field" for="rel-notes">
				<span class="form-label">Notes <span class="muted">(optional)</span></span>
				<textarea
					id="rel-notes"
					class="form-textarea"
					bind:value={relationshipFormNotes}
					rows="2"
					disabled={relationshipSaving}
				></textarea>
			</label>
			<div class="modal-actions">
				<button type="button" class="btn btn-secondary" onclick={cancelRelForm} disabled={relationshipSaving}>
					Cancel
				</button>
				<button type="button" class="btn btn-primary" onclick={submitRelForm} disabled={relationshipSaving}>
					{relationshipSaving ? 'Saving…' : (editingRel ? 'Save' : 'Add')}
				</button>
			</div>
		</div>
	</div>
{/if}

<!-- Family relationship delete confirm dialog -->
{#if relationshipDelTarget && person}
	{@const other = otherPerson(relationshipDelTarget)}
	{@const anchorPerson = person}
	<ConfirmModal
		open
		stage={relationshipDeleting ? 'pending' : 'confirming'}
		title="Remove family link?"
		body=""
		confirmLabel="Remove"
		cancelLabel="Cancel"
		destructive
		onConfirm={confirmRelDelete}
		onCancel={cancelRelDelete}
	>
		{#snippet bodyContent()}
			<div class="confirm-rich-body">
				{#if relationshipDeleteError}
					<div class="form-error" role="alert">
						<span class="form-error-icon" aria-hidden="true">!</span>
						<span>{relationshipDeleteError}</span>
					</div>
				{/if}
				<p>
					Remove the link between
					<strong>{anchorPerson.name}</strong> and
					<strong>{other.name}</strong>?
					It cannot be recovered.
				</p>
			</div>
		{/snippet}
	</ConfirmModal>
{/if}

<style>
	.case-columns {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 2.5rem 4.5rem;
	}
	/* On a phone the person comes first, then the reports. */
	.case-aside {
		order: -1;
	}
	@media (min-width: 50em) {
		.case-columns {
			grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
		}
		.case-aside {
			order: 0;
		}
	}
	.case-main,
	.case-aside {
		min-width: 0;
	}
	.case-aside {
		display: flex;
		flex-direction: column;
		gap: 2rem;
	}
	.case-person {
		display: flex;
		flex-direction: column;
		gap: 1rem;
	}
	.case-person h1 {
		margin: 0;
		font-size: clamp(2rem, 3.4vw, 2.6rem);
		line-height: 1.1;
		overflow-wrap: anywhere;
	}
	.case-portrait {
		width: 100%;
		max-width: 380px;
		aspect-ratio: 1 / 1;
		border-radius: var(--radius-card);
	}
	.case-facts {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.case-facts p {
		margin: 0;
	}
	.source-row {
		display: flex;
		flex-wrap: wrap;
		gap: 0 0.75rem;
		overflow-wrap: anywhere;
	}
	.summary-narrative + .source-row {
		margin-top: 1rem;
	}
	.summary-narrative {
		display: flex;
		flex-direction: column;
		gap: 0.9rem;
		max-width: 620px;
		font-family: var(--font-serif);
		font-size: 1.25rem;
		line-height: 1.55;
	}
	.case-actions,
	.team-actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.75rem;
	}
	.case-actions {
		justify-content: flex-end;
		margin-bottom: 1.5rem;
	}
	.section-head:not(:first-child) {
		margin-top: 2.5rem;
	}

	/* Reports: a ruled list; the heading opens the account below it. */
	.report {
		border-top: 1px solid var(--color-border-light);
		padding: 0.6rem 0;
	}
	.report-card-header {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0 1.25rem;
	}
	.report-card-toggle {
		flex: 1 1 260px;
		min-width: 0;
		min-height: 48px;
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		column-gap: 1rem;
		padding: 0.4rem 0;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		text-align: left;
		cursor: pointer;
	}
	.report-card-title {
		grid-row: 1;
		font-size: 1.19rem;
		font-weight: 700;
		overflow-wrap: anywhere;
	}
	.report-card-toggle:hover .report-card-title {
		text-decoration: underline;
	}
	.report-card-date {
		grid-row: 2;
	}
	.report-card-toggle :global(.badge) {
		grid-row: 3;
	}
	.report-card-chevron {
		grid-column: 2;
		grid-row: 1 / span 3;
		align-self: center;
		color: var(--color-primary);
		transition: transform var(--motion-duration-accordion) var(--motion-ease-editorial);
	}
	.report-card-chevron.open {
		transform: rotate(90deg);
	}
	.report-card-actions {
		display: flex;
		gap: 1.25rem;
	}
	.report-card-body {
		max-width: 640px;
		padding: 0.25rem 0 1rem;
	}
	.report-card-body p {
		margin: 0 0 0.6rem;
		line-height: 1.6;
	}
	.report-card-narrative {
		font-size: 1.125rem;
		white-space: pre-line;
	}

	.media-item {
		display: flex;
		flex-direction: column;
		gap: 0.15rem;
		padding: 0.6rem 0;
		border-top: 1px solid var(--color-border-light);
	}
	.media-item-link {
		gap: 0.4rem;
		align-self: flex-start;
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		font-weight: 700;
		overflow-wrap: anywhere;
	}
	.media-item-visibility,
	.media-item-description {
		margin: 0;
		color: var(--color-text-muted);
	}
	.media-item-actions,
	.meta-family-actions {
		display: flex;
		gap: 1.25rem;
	}

	.aside-title,
	.case-aside :global(.status-history-heading),
	.case-aside :global(.related-cases-title) {
		margin: 0 0 0.75rem;
		font-family: var(--font-serif);
		font-size: 1.375rem;
		font-weight: 700;
		line-height: 1.25;
		color: var(--color-text);
	}
	.meta-family-row {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		align-items: center;
		gap: 0 1.25rem;
		padding: 0.7rem 0;
		border-top: 1px solid var(--color-border-light);
	}
	.meta-list {
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.meta-tier {
		margin: 0;
	}
	.section-head .aside-title {
		margin: 0;
	}
	.meta-family-name {
		font-weight: 700;
	}

	@media (prefers-reduced-motion: reduce) {
		.report-card-chevron {
			transition: none;
		}
	}
</style>
