<!--
  MediaItem: one file or link of a case. The link text says what it is; the
  line below says where it leads and, for the team, who else can see it.
-->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from './Icon.svelte';
	import type { Media } from './types';

	interface Props {
		media: Media & { original_url?: string | null; original_name?: string | null };
		/** Show who can see the item. Everything a visitor gets is public. */
		showVisibility?: boolean;
		actions?: Snippet;
	}
	let { media, showVisibility = false, actions }: Props = $props();

	const TYPES: Record<string, string> = {
		photo: 'Photo',
		video: 'Video',
		document: 'Document',
		link: 'Link',
	};
	const AUDIENCE: Record<string, string> = {
		public: 'Public',
		restricted: 'Restricted to the team',
		sensitive: 'Sensitive: advocates only',
	};

	const href = $derived(media.url || media.file || null);
	const type = $derived(TYPES[media.media_type] ?? 'File');
	const title = $derived(media.description || media.original_name || type);
	const source = $derived.by(() => {
		if (!media.url) return `${type}, uploaded file`;
		try {
			return new URL(media.url).hostname.replace(/^www\./, '');
		} catch {
			return media.url;
		}
	});
</script>

<div class="media-item">
	{#if href}
		<a {href} target="_blank" rel="noopener noreferrer" class="media-item-link">
			<span dir="auto">{title}</span>
			<span aria-hidden="true">↗</span>
		</a>
	{:else}
		<span class="media-item-link" dir="auto">{title}</span>
	{/if}
	<p class="media-item-meta">
		<span>{source}</span>
		{#if showVisibility}
			<span class="private-mark">
				{#if media.visibility !== 'public'}<Icon name="lock" size={15} />{/if}
				{AUDIENCE[media.visibility] ?? media.visibility}
			</span>
		{/if}
		{#if media.original_url}
			<a href={media.original_url} rel="noopener noreferrer" target="_blank">Download original</a>
		{/if}
	</p>
	{@render actions?.()}
</div>

<style>
	.media-item {
		display: flex;
		flex-direction: column;
		gap: 0.15rem;
		padding: 0.6rem 0;
		border-top: 1px solid var(--color-border-light);
	}
	.media-item-link {
		display: inline-flex;
		align-items: center;
		align-self: flex-start;
		gap: 0.4rem;
		min-height: 44px;
		font-weight: 700;
		overflow-wrap: anywhere;
	}
	.media-item-meta {
		display: flex;
		flex-wrap: wrap;
		gap: 0 1.25rem;
		margin: 0;
		color: var(--color-text-muted);
	}
</style>
