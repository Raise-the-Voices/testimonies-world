<!--
  LoginRequired: what a team page shows to someone without access, the same on
  every page. It stands in for the whole page, so it carries the h1.
-->
<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { user } from './session';

	interface Props {
		message: string;
		/** Path to return to after logging in, e.g. "/casework". */
		next: string;
	}
	let { message, next }: Props = $props();

	const currentUser = $derived(page.data.user ?? $user);
</script>

{#if currentUser.authenticated}
	<h1>This page is for the team</h1>
	<p>
		You are signed in as <strong dir="auto">{currentUser.username}</strong>, but this account does not
		have the role this page needs. An administrator can give it to you: write to them through
		<a href="https://raisethevoices.org">RaisetheVoices.org</a>.
	</p>
	<p><a href="{base}/persons">Browse published cases</a></p>
{:else}
	<h1>Please log in</h1>
	<p>{message}</p>
	<p><a class="btn" href="{base}/accounts/google/login/?next={base}{next}">Log in</a></p>
{/if}
