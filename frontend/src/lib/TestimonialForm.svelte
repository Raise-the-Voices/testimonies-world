<!-- Write a new testimonial, or change one (`testimonial` given). -->
<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { goto } from '$app/navigation';
	import { allPages } from '$lib/allPages';
	import {
		testimonialsCreate,
		testimonialsList,
		testimonialsPartialUpdate,
		testimonialsSubmitCreate,
	} from '$lib/api/generated/endpoints';
	import type { TestimonialWriteRequest } from '$lib/api/generated/endpoints.schemas';
	import { createOnce } from '$lib/createOnce';
	import { describeFailure, invalidForm, type FormFailure } from '$lib/formError';
	import FormErrorBanner from '$lib/FormErrorBanner.svelte';
	import FormField from '$lib/FormField.svelte';
	import { focusFirstInvalid } from '$lib/formFocus';
	import Icon from '$lib/Icon.svelte';
	import PersonPicker from '$lib/PersonPicker.svelte';
	import { testimonialProblems } from '$lib/schemas/testimonialForm';
	import type { Testimonial } from '$lib/testimonials';
	import { showToast } from '$lib/toast';
	import { warnBeforeLeaving } from '$lib/unsavedChanges';

	interface Props {
		testimonial?: Testimonial;
		/** Only advocates and admins may name a source publicly. */
		canNameSource: boolean;
	}
	let { testimonial, canNameSource }: Props = $props();

	const initial = untrack(() => ({
		title: testimonial?.title ?? '',
		country: testimonial?.country ?? '',
		region: testimonial?.region ?? '',
		incident_date: testimonial?.incident_date ?? '',
		language: testimonial?.language ?? 'en',
		summary: testimonial?.summary ?? '',
		narrative: testimonial?.narrative ?? '',
		outcome: testimonial?.outcome ?? '',
		verification_level: testimonial?.verification_level ?? '',
		source_visibility: testimonial?.source_visibility ?? ('hidden' as const),
		public_source_label: testimonial?.public_source_label ?? '',
		location_visibility: testimonial?.location_visibility ?? ('public_region' as const),
		family_protected: testimonial?.family_protected ?? true,
		contact_protected: testimonial?.contact_protected ?? true,
		person: testimonial?.linked_person_id ?? null,
	}));
	let form = $state({ ...initial, person: initial.person as number | null });

	const FIELDS = [
		'title', 'country', 'region', 'incident_date', 'language', 'summary', 'narrative', 'outcome',
		'verification_level', 'source_visibility', 'public_source_label', 'location_visibility', 'person',
	];

	let saving = $state<'' | 'draft' | 'review'>('');
	let failure = $state<FormFailure | null>(null);
	let errors = $derived(failure?.fieldErrors ?? {});
	let formEl: HTMLFormElement | null = $state(null);

	/** Set once the row exists, so pressing a button again never adds another. */
	let savedId = $state(untrack(() => testimonial?.id ?? null));
	let lastSaved = JSON.stringify(initial);
	warnBeforeLeaving(() => JSON.stringify(form) !== lastSaved);

	const body = (): TestimonialWriteRequest => ({
		...form,
		incident_date: form.incident_date || null,
		verification_level: (form.verification_level || undefined) as TestimonialWriteRequest['verification_level'],
	});

	const once = createOnce<TestimonialWriteRequest, { readonly id: number }>(
		(values: TestimonialWriteRequest) => testimonialsCreate(values),
		async (values) =>
			(await allPages((page) => testimonialsList({ status: 'draft', page }))).find(
				(row) => row.title === values.title?.trim() && row.narrative === values.narrative?.trim(),
			),
		(row, values) => testimonialsPartialUpdate(row.id, values),
	);

	async function save(then: 'draft' | 'review') {
		if (saving) return;
		const problems = testimonialProblems({
			...form,
			verification_level: form.verification_level || undefined,
		});
		if (Object.keys(problems).length > 0) {
			failure = invalidForm(problems);
			await focusFirstInvalid(formEl ?? undefined);
			return;
		}
		saving = then;
		failure = null;
		let draftSaved = false;
		try {
			const sent = JSON.stringify(form);
			if (savedId === null) savedId = (await once.create(body())).id;
			else await testimonialsPartialUpdate(savedId, body());
			lastSaved = sent;
			draftSaved = true;
			if (then === 'review') await testimonialsSubmitCreate(savedId);
			showToast(
				then === 'review' ? 'Sent for review.' : testimonial ? 'Your changes are saved.' : 'Draft saved.',
				{ variant: 'success' },
			);
			await goto(`${base}/testimonials/${savedId}`, { replaceState: !!testimonial });
		} catch (e) {
			failure = await describeFailure(e);
			if (draftSaved)
				failure.message = `It is saved as a draft, but it was not sent for review. ${failure.message}`;
			await focusFirstInvalid(formEl ?? undefined);
		} finally {
			saving = '';
		}
	}
</script>

<div class="form-narrow">
	<form
		bind:this={formEl}
		novalidate
		onsubmit={(e) => {
			e.preventDefault();
			save((e.submitter as HTMLButtonElement | null)?.value === 'review' ? 'review' : 'draft');
		}}
	>
		<section class="form-section" aria-labelledby="t-what">
			<h2 id="t-what" class="form-section-title">What it is about</h2>
			<div class="form-grid">
				<FormField id="title" label="Title" required full error={errors.title} help="For example “Detention in Erbil, March 2024”.">
					{#snippet children(a)}<input {...a} bind:value={form.title} maxlength="255" dir="auto" />{/snippet}
				</FormField>
				<FormField id="country" label="Country" required error={errors.country}>
					{#snippet children(a)}<input {...a} bind:value={form.country} maxlength="100" dir="auto" />{/snippet}
				</FormField>
				<FormField id="region" label="Region or province" error={errors.region}>
					{#snippet children(a)}<input {...a} bind:value={form.region} maxlength="255" dir="auto" />{/snippet}
				</FormField>
				<FormField id="incident-date" label="Date of the incident" error={errors.incident_date} help="Leave it empty if the day is not known.">
					{#snippet children(a)}<input {...a} type="date" bind:value={form.incident_date} />{/snippet}
				</FormField>
				<FormField id="language" label="Language of the text" error={errors.language}>
					{#snippet children(a)}
						<select {...a} bind:value={form.language}>
							<option value="en">English</option>
							<option value="ar">Arabic</option>
							<option value="fa">Farsi</option>
							<option value="es">Spanish</option>
							<option value="fr">French</option>
						</select>
					{/snippet}
				</FormField>
				<div class="field-full">
					<PersonPicker
						value={form.person}
						onChange={(id) => (form.person = id)}
						inputId="testimonial-person"
						error={errors.person}
					/>
				</div>
			</div>
		</section>

		<section class="form-section" aria-labelledby="t-text">
			<h2 id="t-text" class="form-section-title">The testimony</h2>
			<div class="field-stack">
				<FormField id="summary" label="Summary" required error={errors.summary} help="One or two paragraphs.">
					{#snippet children(a)}<textarea {...a} rows="3" bind:value={form.summary} dir="auto"></textarea>{/snippet}
				</FormField>
				<FormField id="narrative" label="Full account" required error={errors.narrative}>
					{#snippet children(a)}<textarea {...a} rows="8" bind:value={form.narrative} dir="auto"></textarea>{/snippet}
				</FormField>
				<FormField id="outcome" label="Outcome" error={errors.outcome}>
					{#snippet children(a)}<textarea {...a} rows="3" bind:value={form.outcome} dir="auto"></textarea>{/snippet}
				</FormField>
				<FormField id="verification" label="Verification" error={errors.verification_level}>
					{#snippet children(a)}
						<select {...a} bind:value={form.verification_level}>
							<option value="">Not set</option>
							<option value="level_1_reported">Level 1: reported</option>
							<option value="level_2_partially_verified">Level 2: partially verified</option>
							<option value="level_3_corroborated">Level 3: corroborated</option>
							<option value="level_4_documented">Level 4: documented</option>
						</select>
					{/snippet}
				</FormField>
			</div>
		</section>

		<section class="form-section" aria-labelledby="t-privacy">
			<h2 id="t-privacy" class="form-section-title">What readers may know</h2>
			<p class="form-section-desc">
				<span class="private-mark"><Icon name="lock" size={15} /></span>
				Hidden details stay with the team after the testimonial is published.
			</p>
			<div class="form-grid">
				<FormField id="source-visibility" label="Source" error={errors.source_visibility}>
					{#snippet children(a)}
						<select {...a} bind:value={form.source_visibility}>
							<option value="hidden">Hidden</option>
							<option value="public_anonymous">Shown without a name</option>
							{#if canNameSource || form.source_visibility === 'public_named'}
								<option value="public_named">Shown with the name</option>
							{/if}
						</select>
					{/snippet}
				</FormField>
				<FormField
					id="public-source-label"
					label="Source, as readers see it"
					visibility={form.source_visibility === 'hidden' ? 'private' : 'public'}
					error={errors.public_source_label}
					help="For example “Family member” or “Local witness”."
				>
					{#snippet children(a)}<input {...a} bind:value={form.public_source_label} maxlength="255" dir="auto" />{/snippet}
				</FormField>
				<FormField id="location-visibility" label="Place" error={errors.location_visibility}>
					{#snippet children(a)}
						<select {...a} bind:value={form.location_visibility}>
							<option value="hidden">Hidden</option>
							<option value="public_country">Country only</option>
							<option value="public_region">Country and region</option>
							<option value="public_precise">Exact place</option>
						</select>
					{/snippet}
				</FormField>
			</div>
			<label class="check-row">
				<input type="checkbox" bind:checked={form.family_protected} />
				<span>Relatives must not be named. Write their role instead, such as “his sister”</span>
			</label>
			<label class="check-row">
				<input type="checkbox" bind:checked={form.contact_protected} />
				<span>Contact details must not appear in the text</span>
			</label>
		</section>

		<FormErrorBanner {failure} shownFields={FIELDS} />
		<div class="form-actions">
			{#if testimonial}
				<button type="submit" class="btn" disabled={!!saving}>{saving ? 'Saving…' : 'Save changes'}</button>
				<a class="btn btn-secondary" href="{base}/testimonials/{testimonial.id}">Cancel</a>
			{:else}
				<p class="form-actions-note">Nothing is public until an advocate has reviewed and approved it.</p>
				<button type="submit" class="btn btn-secondary" disabled={!!saving}
					>{saving === 'draft' ? 'Saving…' : 'Save as draft'}</button
				>
				<button type="submit" value="review" class="btn" disabled={!!saving}
					>{saving === 'review' ? 'Sending…' : 'Submit for review'}</button
				>
			{/if}
		</div>
	</form>
</div>
