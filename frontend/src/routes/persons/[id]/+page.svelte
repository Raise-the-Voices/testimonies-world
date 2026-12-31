<script lang="ts">
	import { base } from '$app/paths';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { allPages } from '$lib/allPages';
	import {
		getMedia,
		getRelationships,
		createRelationship,
		updateRelationship,
		deleteRelationship,
		deleteMedia,
		deletePerson,
		deleteReport,
	} from '$lib/api';
	import { inverse, relativeOf } from '$lib/family';
	import { user, isVolunteer, isAdvocate, isAdmin } from '$lib/session';
	import StatusBadge from '$lib/StatusBadge.svelte';
	import StatusHistoryTimeline from '$lib/StatusHistoryTimeline.svelte';
	import StatusTransitionBanner from '$lib/StatusTransitionBanner.svelte';
	import Skeleton from '$lib/Skeleton.svelte';
	import Modal from '$lib/Modal.svelte';
	import ConfirmModal from '$lib/ConfirmModal.svelte';
	import CaseInfoCardModal from '$lib/CaseInfoCardModal.svelte';
	import CaseAdoption from '$lib/CaseAdoption.svelte';
	import MediaUploadModal from '$lib/MediaUploadModal.svelte';
	import MediaItem from '$lib/MediaItem.svelte';
	import MediaImage from '$lib/MediaImage.svelte';
	import PersonPicker from '$lib/PersonPicker.svelte';
	import Icon from '$lib/Icon.svelte';
	import RelatedCases from '$lib/RelatedCases.svelte';
	import DateText from '$lib/DateText.svelte';
	import { expand, reveal } from '$lib/motion';
	import type { FamilyRelationshipRow, Media, Report } from '$lib/types';
	import { trackUnsaved } from '$lib/unsavedChanges';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	// Loaded by +page.ts. Assigned here only to drop a deleted report.
	let person = $derived(data.person);

	let currentUser = $derived(data.user ?? $user);
	const isTeam = $derived(isVolunteer(currentUser));
	// A volunteer manages their own reports and media, an Advocate everyone's.
	// The server decides; an unknown id leaves the choice to it.
	const userId = $derived((currentUser as { id?: number }).id);
	const mayManage = (owner: number | null | undefined) =>
		isAdvocate(currentUser) || (isTeam && (userId === undefined || owner === userId));

	// Only the team is told that a name is published in part.
	const withheld = $derived.by(() => {
		const list = person.withheld ?? [];
		const partial = person.public_identity_level === 'partial' && !list.includes('identity');
		return partial ? ['identity', ...list] : list;
	});
	const published = $derived(person.is_published !== false);
	// Tab titles and link previews leave this page, so they never carry a name
	// that is withheld from the public.
	const pageTitle = $derived(
		withheld.includes('identity')
			? `Case ${person.public_reference || person.id}`
			: person.name,
	);
	const shareText = $derived.by(() => {
		const text = (person.summary_narrative ?? '').replace(/\s+/g, ' ').trim();
		if (withheld.length || !published || !text) {
			return 'A documented case: status, reports and media.';
		}
		return text.length > 200 ? `${text.slice(0, 199).trimEnd()}…` : text;
	});
	const shareImage = $derived.by(() => {
		const src = person.profile_image_url;
		if (!src || withheld.length || !published) return null;
		return new URL(src, page.url.origin).href;
	});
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

	// Media type labels, for the delete dialog.
	const mediaTypeLabels: Record<string, string> = {
		photo: 'Photo',
		video: 'Video',
		document: 'Document',
		link: 'External link',
	};

	// Finds http(s):// and www. links in a narrative, without the punctuation
	// people leave after them.
	const URL_RE = /\b((?:https?:\/\/|www\.)[^\s<>"']+)/gi;
	function scanNarrative(text: string): Array<{ kind: 'text' | 'url'; value: string }> {
		if (!text) return [];
		const out: Array<{ kind: 'text' | 'url'; value: string }> = [];
		let last = 0;
		let m: RegExpExecArray | null;
		URL_RE.lastIndex = 0;
		while ((m = URL_RE.exec(text)) !== null) {
			if (m.index > last) out.push({ kind: 'text', value: text.slice(last, m.index) });
			let url = m[0];
			// Defensive null-guard: `m[0]` is a string by spec, but
			// belt-and-suspenders — `.match` on null throws.
			const trail = typeof url === 'string' && url ? url.match(/[),.;]+$/) : null;
			if (trail) url = url.slice(0, -trail[0].length);
			out.push({ kind: 'url', value: url });
			last = m.index + m[0].length;
		}
		if (last < text.length) out.push({ kind: 'text', value: text.slice(last) });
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

	// Narratives use newlines between paragraphs.
	function paragraphs(text: string): string[] {
		if (!text) return [];
		return text.split(/\n+/).map((s) => s.trim()).filter(Boolean);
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
		const out: Array<{ kind: 'text' | 'date'; value: string }> = [];
		let last = 0;
		let m: RegExpExecArray | null;
		DATE_RE.lastIndex = 0;
		while ((m = DATE_RE.exec(text)) !== null) {
			if (m.index > last) out.push({ kind: 'text', value: text.slice(last, m.index) });
			out.push({ kind: 'date', value: m[0] });
			last = m.index + m[0].length;
		}
		if (last < text.length) out.push({ kind: 'text', value: text.slice(last) });
		return out;
	}

	// Same cases as /un-files, apart from those only a report marks as one
	const isDisappearance = $derived.by(
		() =>
			['disappeared', 'ongoing_enforced_disappearance'].includes(person.current_status ?? '') ||
			(person.categories ?? []).some((c) => c.name === 'Enforced disappearance'),
	);
	let expandedId: number | null = $state(null);

	const genderLabels: Record<string, string> = { M: 'Male', F: 'Female', O: 'Other', U: 'Unknown' };
	const tierLabels: Record<number, string> = {
		1: 'Strong evidence (tier 1 of 3)',
		2: 'Average evidence (tier 2 of 3)',
		3: 'Weak evidence (tier 3 of 3)',
	};
	const medicalLabels: Record<string, string> = {
		unknown: 'Unknown',
		healthy: 'Healthy',
		health_concerns: 'Health concerns',
		critical: 'Critical',
		deceased: 'Deceased',
	};

	// Everything below belongs to one case: a reply that arrives after the
	// reader moved on to another one is dropped.
	const isCurrent = (id: number) => person.id === id;

	async function loadMedia(id: number) {
		loadingMedia = true;
		mediaError = '';
		try {
			const rows = await allPages((n) =>
				getMedia({ person: String(id), page_size: '500', page: String(n) }),
			);
			if (!isCurrent(id)) return;
			// Newest first.
			mediaList = rows.sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''));
		} catch (e: unknown) {
			if (!isCurrent(id)) return;
			mediaError = e instanceof Error ? e.message : 'Failed to load media for this case.';
		}
		loadingMedia = false;
	}

	async function loadRelationships(id: number) {
		loadingRelationships = true;
		relationshipError = '';
		try {
			const rows = await allPages((n) => {
				const params = { person: String(id), page: String(n) };
				return getRelationships(params);
			});
			if (!isCurrent(id)) return;
			relationships = rows;
		} catch (e: unknown) {
			if (!isCurrent(id)) return;
			relationshipError = e instanceof Error ? e.message : "Couldn't load family links.";
		}
		loadingRelationships = false;
	}

	// Runs for each case, also when Back or a family link changes only the id.
	const caseId = $derived(person.id);
	$effect(() => {
		const id = caseId;
		untrack(() => {
			expandedId = null;
			mediaList = [];
			relationships = [];
			deleteTarget = null;
			reportDeleteTarget = null;
			personDeleteOpen = false;
			relationshipFormOpen = false;
			relationshipDelTarget = null;
			uploadOpen = false;
			editTarget = null;
			caseCardOpen = false;
			void loadMedia(id);
			void loadRelationships(id);
		});
	});

	function openUpload() {
		editTarget = null;
		uploadOpen = true;
	}

	function openEdit(m: Media) {
		editTarget = m;
		uploadOpen = true;
	}

	function onMediaSaved(saved: Media) {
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
			mediaList = mediaList.filter((m) => m.id !== id);
			deleteTarget = null;
		} catch (e: unknown) {
			deleteError =
				e instanceof Error ? e.message : "Couldn't delete that media item.";
		} finally {
			deleting = false;
		}
	}

	/* Report delete. The server refuses someone else's report (403), and the
	   dialog shows its reason. */
	function startReportDelete(r: Report) {
		reportDeleteTarget = r;
		reportDeleteError = '';
	}

	function cancelReportDelete() {
		reportDeleteTarget = null;
		reportDeleteError = '';
	}

	async function confirmReportDelete() {
		if (!reportDeleteTarget) return;
		reportDeleting = true;
		try {
			await deleteReport(reportDeleteTarget.id);
			const gone = reportDeleteTarget.id;
			person = { ...person, reports: (person.reports ?? []).filter((r) => r.id !== gone) };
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
	   A new link is stored from this person's side: person_b is the relative
	   and the type says what they are to this person. */

	const RELATIONSHIP_TYPE_LABELS: Record<FamilyRelationshipRow['relationship_type'], string> = {
		parent: 'Parent',
		child: 'Child',
		sibling: 'Sibling',
		spouse: 'Spouse',
		other: 'Other relative',
	};

	trackUnsaved(() => relationshipFormOpen);

	const otherPerson = (rel: FamilyRelationshipRow) => relativeOf(rel, person.id);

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
		relationshipFormType = other.kind;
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
					// The form asks what they are to this person; the row may be
					// stored from the other side.
					relationship_type:
						editingRel.person_a === person.id ? relationshipFormType : inverse(relationshipFormType),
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

</script>

<svelte:head>
	<title>{pageTitle} — Testimonies.world</title>
	<meta name="description" content={shareText} />
	<meta property="og:title" content="{pageTitle} — Testimonies.world" />
	<meta property="og:description" content={shareText} />
	<meta property="og:type" content="profile" />
	{#if shareImage}<meta property="og:image" content={shareImage} />{/if}
</svelte:head>

<div class="case-columns">
	<!-- The person: first in the page, the narrow column on a desktop. -->
	<aside class="case-aside" aria-label="About the person">
		{#if isTeam}
			<div class="team-actions">
				<a href="{base}/persons/{person.id}/edit" class="btn">Edit case</a>
				{#if isAdvocate(currentUser) && isDisappearance}
					<a href="{base}/un-files/{person.id}" class="btn btn-secondary">UN file</a>
				{/if}
				{#if isAdmin(currentUser)}
					<button type="button" class="btn btn-danger" onclick={startPersonDelete}>Delete case</button>
				{/if}
			</div>
		{/if}
		<section class="case-person" use:reveal>
			<h1 dir="auto">{person.name}</h1>
			<div class="portrait case-portrait">
				<!-- Shown when there is no photo, or when the photo fails to load. -->
				<span class="portrait-name" aria-hidden="true" dir="auto">{person.name}</span>
				{#if person.profile_image_url}
					{#key person.profile_image_url}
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
					{/key}
				{/if}
			</div>
			<div class="case-facts">
				{#if person.profile_image_original_url}
					<p><a href={person.profile_image_original_url} target="_blank" rel="noopener noreferrer">Download original photograph</a></p>
				{/if}
				{#if isTeam && !published}
					<p class="private-mark"><Icon name="lock" size={15} /> Draft: only the team can see this case</p>
				{/if}
				{#if withheld.length > 0}
					<p class="notice">
						{isTeam ? 'Not shown to the public' : 'Withheld to protect the person and the family'}:
						{withheld.join(', ')}.
					</p>
				{/if}
				{#if isTeam && person.legal_name}
					<p>
						Legal name: <bdi>{person.legal_name}</bdi>
						<span class="private-mark"><Icon name="lock" size={15} /> team only, for verification</span>
					</p>
				{/if}
				{#if person.aliases}
					<p class="muted">Also known as <bdi>{person.aliases}</bdi></p>
				{/if}
				{#if person.current_status}
					<div><StatusBadge status={person.current_status} /></div>
				{/if}
				{#if person.status_history && person.status_history.length > 0}
					<StatusTransitionBanner events={person.status_history} />
				{/if}
				{#if person.status_history}
					<StatusHistoryTimeline events={person.status_history} />
				{/if}
				<dl class="facts">
					{#snippet fact(label: string, value: string | null | undefined)}
						{#if value}
							<div>
								<dt>{label}</dt>
								<dd dir="auto">{value}</dd>
							</div>
						{/if}
					{/snippet}
					{@render fact('Country', person.country)}
					{@render fact('Location', person.rough_location)}
					{#if person.last_known_date}
						<div>
							<dt>Last known</dt>
							<dd><DateText value={person.last_known_date} precision="month" /></dd>
						</div>
					{/if}
					{@render fact('Ethnicity', person.ethnicity)}
					{@render fact('Gender', genderLabels[person.gender ?? ''] ?? person.gender)}
					{#if person.date_of_birth}
						<div>
							<dt>Date of birth</dt>
							<dd><DateText value={person.date_of_birth} /></dd>
						</div>
					{/if}
					{#if person.age_at_incident != null}
						{@render fact('Age at the time', String(person.age_at_incident))}
					{/if}
					{@render fact('Occupation', person.occupation)}
					{#if person.medical_status !== 'deceased'}
						{@render fact('Medical', medicalLabels[person.medical_status] ?? person.medical_status)}
					{/if}
				</dl>
				{@render source()}
			</div>
		</section>

		{#if person.categories && person.categories.length > 0}
			<section use:reveal={{ index: 1 }}>
				<h2 class="aside-title">Categories</h2>
				<ul class="meta-list">
					{#each person.categories as cat (cat.id)}
						<li>{cat.name}</li>
					{/each}
				</ul>
			</section>
		{/if}

		{#if person.quality_tier}
			<section use:reveal={{ index: 2 }}>
				<h2 class="aside-title">Evidence</h2>
				<p class="meta-tier">{tierLabels[person.quality_tier] ?? `Tier ${person.quality_tier}`}</p>
			</section>
		{/if}

		{#if relationships.length > 0 || isTeam}
			<section use:reveal={{ index: 3 }}>
				<div class="section-head">
					<h2 class="aside-title">Family</h2>
					{#if isTeam}
						<button type="button" class="link-btn" onclick={startRelCreate}>Add family link</button>
					{/if}
				</div>
				{#if relationshipError}
					<div class="form-error" role="alert">
						<span class="form-error-icon" aria-hidden="true">!</span>
						<span>{relationshipError}</span>
					</div>
					<button type="button" class="btn btn-secondary" onclick={() => loadRelationships(person.id)}>Retry</button>
				{:else if loadingRelationships}
					<Skeleton variant="text" width="80%" />
					<Skeleton variant="text" width="60%" />
				{:else if relationships.length === 0}
					<p class="muted meta-empty">No family links yet.</p>
				{:else}
					<ul class="meta-family-list">
						{#each relationships as rel (rel.id)}
							{@const other = otherPerson(rel)}
							<li class="meta-family-row">
								<a href="{base}/persons/{other.id}" class="meta-family-name" dir="auto">{other.name}</a>
								<span class="muted meta-family-type">{RELATIONSHIP_TYPE_LABELS[other.kind] ?? other.kind}</span>
								{#if isTeam}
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
										{#if isAdvocate(currentUser)}
											<button
												type="button"
												class="row-action row-action-danger"
												aria-label="Delete relationship with {other.name}"
												title="Delete"
												onclick={() => startRelDelete(rel)}
											>
												<Icon name="trash-fill" size={18} filled />
											</button>
										{/if}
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
				<dt>Added</dt>
				<dd><DateText value={person.created_at} /></dd>
			</div>
			<div>
				<dt>Updated</dt>
				<dd><DateText value={person.updated_at} /></dd>
			</div>
		</dl>

		<!-- Hides itself when nothing is related. -->
		<RelatedCases personId={person.id} />
	</aside>

	<div class="case-main">
		<div class="case-actions">
			{#if isTeam}
				{#key person.id}<CaseAdoption personId={person.id} />{/key}
			{/if}
			<button type="button" class="btn" onclick={() => (caseCardOpen = true)}>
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
						<p dir="auto">
							{#each scanNarrativeDates(para) as part, j (j)}
								{#if part.kind === 'date'}
									<strong class="summary-date"><bdi>{part.value}</bdi></strong>
								{:else}
									{part.value}
								{/if}
							{/each}
						</p>
					{/each}
				</div>
				{@render source()}
			</div>
		{/if}

		<div class="section-head">
			<h2>Reports ({person.reports?.length || 0})</h2>
			{#if isTeam}
				<a href="{base}/persons/{person.id}/report" class="btn btn-secondary">Add report</a>
			{/if}
		</div>
		{#if person.reports && person.reports.length > 0}
			{#each person.reports as report, reportIndex (report.id)}
				{@const open = expandedId === report.id}
				{@const type = sourceTypeLabels[report.source_type] || report.source_type}
				{@const title = report.source_attribution || type || 'Report'}
				<article class="report" use:reveal={{ index: reportIndex }}>
					<div class="report-card-header">
						<h3 class="report-heading">
							<button
								type="button"
								class="report-card-toggle"
								aria-expanded={open}
								aria-controls={open ? `report-body-${report.id}` : undefined}
								onclick={() => (expandedId = open ? null : report.id)}
							>
								<span class="report-card-title" dir="auto">{title}</span>
								<span class="report-card-date small muted">
									{#if report.date_start}
										<DateText value={report.date_start} />{#if report.date_end}
											to <DateText value={report.date_end} />{/if}
									{:else}
										Added <DateText value={report.created_at} />
									{/if}
								</span>
								{#if report.is_private || type !== title}
									<span class="report-card-kind">
										{#if type !== title}<span class="small muted">{type}</span>{/if}
										{#if report.is_private}
											<span class="private-mark"><Icon name="lock" size={15} /> Private: only the team can see this</span>
										{/if}
									</span>
								{/if}
								<span class="report-card-chevron" class:open aria-hidden="true">▸</span>
							</button>
						</h3>
						{#if mayManage(report.created_by)}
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
								<p class="small muted">Location: <bdi>{report.rough_location}</bdi></p>
							{/if}
							{#if report.narrative}
								<p class="report-card-narrative" dir="auto">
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
							{:else}
								<p class="muted">
									{isTeam ? 'This report has no text.' : 'The text of this report is not published.'}
								</p>
							{/if}
							{#if report.suspected_reason}
								<p class="mt-1" dir="auto"><strong>Suspected reason:</strong> <bdi>{report.suspected_reason}</bdi></p>
							{/if}
							{#if report.official_reason}
								<p class="mt-1" dir="auto"><strong>Official reason:</strong> <bdi>{report.official_reason}</bdi></p>
							{/if}
							{#if report.sources?.length}
								<h4 class="report-sources-title">Sources</h4>
								<ul class="report-sources">
									{#each report.sources as source (source.id)}
										<li>
											<strong>{sourceTypeLabels[source.source_type] ?? source.source_type}</strong>
											{#if source.source_attribution}<bdi>{source.source_attribution}</bdi>{/if}
											{#if source.date_start}<span class="small muted"><DateText value={source.date_start} /></span>{/if}
											{#if isTeam && source.is_private}
												<span class="private-mark"><Icon name="lock" size={15} /> Private: only the team can see this</span>
											{/if}
											{#if source.narrative}<p class="report-card-narrative" dir="auto">{source.narrative}</p>{/if}
										</li>
									{/each}
								</ul>
							{/if}
							{#each report.media_files ?? [] as media (media.id)}
								<MediaItem {media} showVisibility={isTeam} />
							{/each}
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
			{#if isTeam}
				<button type="button" class="btn btn-secondary" onclick={openUpload}>Add media link</button>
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
				<button type="button" class="btn btn-secondary btn-sm" onclick={() => loadMedia(person.id)}>Retry</button>
			</div>
		{:else if mediaList.length === 0}
			<p class="muted">
				{withheld.includes('photograph') && !isTeam
					? 'Photographs of this case are withheld.'
					: 'No media attached yet.'}
			</p>
		{:else}
			<div class="media-list fade-in-stagger">
				{#each mediaList as media (media.id)}
					<MediaItem {media} showVisibility={isTeam}>
						{#snippet actions()}
							{#if mayManage(media.uploaded_by)}
								{@const name = media.description || mediaTypeLabels[media.media_type] || 'media item'}
								<div class="media-item-actions">
									<button
										type="button"
										class="row-action"
										aria-label="Edit {name}"
										title="Edit"
										onclick={() => openEdit(media)}
									>
										<Icon name="pencil-fill" size={18} filled />
									</button>
									<button
										type="button"
										class="row-action row-action-danger"
										aria-label="Delete {name}"
										title="Delete"
										onclick={() => startDelete(media)}
									>
										<Icon name="trash-fill" size={18} filled />
									</button>
								</div>
							{/if}
						{/snippet}
					</MediaItem>
				{/each}
			</div>
		{/if}
	</div>
</div>

{#snippet source()}
	{#if person.authoritative_source}
		<div class="source-row">
			<span class="muted">Source</span>
			{#if person.authoritative_url}
				<a href={person.authoritative_url} target="_blank" rel="noopener noreferrer">
					<bdi>{person.authoritative_source}</bdi>
					<span aria-hidden="true">↗</span>
				</a>
			{:else}
				<bdi>{person.authoritative_source}</bdi>
			{/if}
		</div>
	{/if}
{/snippet}

<!-- Media upload / edit modal -->
<MediaUploadModal
	open={uploadOpen}
	media={editTarget}
	personId={person.id}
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
{#if personDeleteOpen}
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
{#if relationshipFormOpen}
	<Modal
		open
		title={editingRel ? 'Edit family link' : 'Add family link'}
		onClose={cancelRelForm}
	>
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
						excludeIds={[person.id]}
					/>
				</div>
			{/if}
			<label class="form-field" for="rel-type">
				<span class="form-label">What they are to <bdi>{person.name}</bdi></span>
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
	</Modal>
{/if}

<!-- Family relationship delete confirm dialog -->
{#if relationshipDelTarget}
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
	/* The person comes first; a desktop sets them in the right column. */
	@media (min-width: 50em) {
		.case-columns {
			grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
			align-items: start;
		}
		.case-aside {
			grid-area: 1 / 2;
		}
		.case-main {
			grid-area: 1 / 1;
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
	.report-heading {
		flex: 1 1 260px;
		min-width: 0;
		margin: 0;
		font: inherit;
	}
	.report-card-toggle {
		width: 100%;
		min-height: 48px;
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		column-gap: 1rem;
		padding: 0.4rem 0;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		text-align: start;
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
	.report-card-kind {
		grid-row: 3;
		display: flex;
		flex-wrap: wrap;
		gap: 0 1.25rem;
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

	.report-sources-title {
		margin: 1.25rem 0 0.5rem;
		font-size: 1.05rem;
	}
	.report-sources {
		display: grid;
		gap: 0.75rem;
		margin: 0 0 1rem;
		padding: 0;
		list-style: none;
	}
	.report-sources li {
		padding-inline-start: 0.9rem;
		border-inline-start: 3px solid var(--color-border-light);
	}
	.report-sources p { margin: 0.25rem 0 0; }

	.media-item-actions,
	.meta-family-actions {
		display: flex;
		gap: 1.25rem;
	}
	/* The first icon lines up with the text above it. */
	.media-item-actions {
		margin-inline-start: -13px;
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
