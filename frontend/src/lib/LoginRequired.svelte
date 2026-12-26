<!--
  LoginRequired: what a team page shows to someone without access. One
  heading, one sentence, one way forward, the same on every page.
-->
<script lang="ts">
	import { base } from '$app/paths';

	interface Props {
		/** Page name, used as the heading. */
		title: string;
		message: string;
		/** Path to return to after logging in, e.g. "/casework". */
		next: string;
	}
	let { title, message, next }: Props = $props();
</script>

<section class="state-card">
	<h1>{title}</h1>
	<p class="state-body">{message}</p>
	<div class="state-actions">
		<a class="btn" href="{base}/accounts/google/login/?next={base}{next}">Log in</a>
		<a class="btn btn-secondary" href="{base}/persons">Browse cases</a>
	</div>
</section>

<style>
	h1 {
		margin: 0;
	}
</style>
