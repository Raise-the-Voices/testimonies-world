<!--
	Every question about one report, shared by the submit page and <ReportForm>.
-->
<script lang="ts">
	import FormField from '$lib/FormField.svelte';
	import MediaField from '$lib/MediaField.svelte';
	import SourcesField from '$lib/SourcesField.svelte';
	import { sourceTypeHelp, sourceTypeLabels } from '$lib/labels';
	import { MAX_TEXT, type ReportForm } from '$lib/reportForm';

	interface Props {
		form: ReportForm;
		errors: Record<string, string>;
		title: string;
		canMarkSensitive: boolean;
		/** Once a report exists, its media are changed on the case page. */
		withLinks?: boolean;
		/** A private report stays private for anyone but an advocate. */
		privateIsFixed?: boolean;
	}
	let {
		form = $bindable(),
		errors,
		title,
		canMarkSensitive,
		withLinks = true,
		privateIsFixed = false,
	}: Props = $props();

	let visibility: 'public' | 'private' = $derived(form.is_private ? 'private' : 'public');
</script>

<section class="form-section" aria-labelledby="sec-report">
	<h2 id="sec-report" class="form-section-title">{title}</h2>
	<div class="field-stack">
		<FormField
			id="narrative"
			label="What happened?"
			required
			{visibility}
			error={errors.narrative}
			help="Dates, names, places: the more concrete the better."
			count={{ used: form.narrative.length, max: MAX_TEXT }}
		>
			{#snippet children(a)}
				<textarea {...a} rows="6" bind:value={form.narrative} required dir="auto"></textarea>
			{/snippet}
		</FormField>

		<div class="form-grid">
			<FormField
				id="source_type"
				label="Source type"
				required
				error={errors.source_type}
				help={form.source_type ? sourceTypeHelp[form.source_type] : 'Who does this account come from?'}
			>
				{#snippet children(a)}
					<select {...a} bind:value={form.source_type} required>
						<option value="" disabled>Choose one</option>
						{#each Object.entries(sourceTypeLabels) as [value, label] (value)}
							<option {value}>{label}</option>
						{/each}
					</select>
				{/snippet}
			</FormField>

			<FormField
				id="source_attr"
				label="Source attribution"
				{visibility}
				error={errors.source_attribution}
				help="For example “family member” or a newspaper’s name. Do not name someone at risk."
			>
				{#snippet children(a)}
					<input {...a} bind:value={form.source_attribution} dir="auto" autocomplete="off" />
				{/snippet}
			</FormField>

			<FormField id="reporter_name" label="Reporter’s name" visibility="private" error={errors.reporter_name} help="Who told us.">
				{#snippet children(a)}
					<input {...a} bind:value={form.reporter_name} dir="auto" autocomplete="off" />
				{/snippet}
			</FormField>

			<FormField
				id="reporter_contact"
				label="Reporter’s contact"
				visibility="private"
				error={errors.reporter_contact}
				help="Email, phone or Signal, so the team can follow up."
			>
				{#snippet children(a)}
					<input {...a} bind:value={form.reporter_contact} dir="auto" autocomplete="off" />
				{/snippet}
			</FormField>

			<FormField id="report_date" label="Date of the event" error={errors.date_start}>
				{#snippet children(a)}
					<input {...a} type="date" bind:value={form.date_start} />
				{/snippet}
			</FormField>

			<FormField id="report_date_end" label="End date" error={errors.date_end} help="Only if it lasted more than a day.">
				{#snippet children(a)}
					<input {...a} type="date" bind:value={form.date_end} />
				{/snippet}
			</FormField>

			<FormField
				id="report_location"
				label="Location of the event"
				{visibility}
				full
				error={errors.rough_location}
				help="The region or city only."
			>
				{#snippet children(a)}
					<input {...a} bind:value={form.rough_location} dir="auto" autocomplete="off" />
				{/snippet}
			</FormField>

			<FormField id="suspected_reason" label="Suspected reason" {visibility} error={errors.suspected_reason} help="What sources believe the reason is.">
				{#snippet children(a)}
					<textarea {...a} rows="3" bind:value={form.suspected_reason} dir="auto"></textarea>
				{/snippet}
			</FormField>

			<FormField id="official_reason" label="Official reason" {visibility} error={errors.official_reason} help="What the state officially charged.">
				{#snippet children(a)}
					<textarea {...a} rows="3" bind:value={form.official_reason} dir="auto"></textarea>
				{/snippet}
			</FormField>
		</div>

		<label class="check-row">
			<input
				id="report_is_private"
				type="checkbox"
				bind:checked={form.is_private}
				disabled={privateIsFixed}
				aria-describedby="report_is_private-help"
			/>
			<span>
				<strong>Keep this report private</strong>
				<span class="field-help" id="report_is_private-help">
					Only volunteers, advocates and admins can read a private report.
					{#if privateIsFixed}
						Only an advocate or an administrator can make a private report public again.
					{/if}
				</span>
			</span>
		</label>
	</div>
</section>

<section class="form-section" aria-labelledby="sec-sources">
	<h2 id="sec-sources" class="form-section-title">More sources</h2>
	<p class="form-section-desc">Other witnesses, articles or documents that support this report.</p>
	<div><SourcesField bind:entries={form.sources} {errors} /></div>
</section>

{#if withLinks}
	<section class="form-section" aria-labelledby="sec-media">
		<h2 id="sec-media" class="form-section-title">Links to evidence</h2>
		<p class="form-section-desc">Articles, documents, videos or images that are already online.</p>
		<div><MediaField bind:entries={form.links} {errors} {canMarkSensitive} /></div>
	</section>
{/if}
