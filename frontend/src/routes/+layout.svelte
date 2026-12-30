<script lang="ts">
	import { base } from '$app/paths';
	import { user, ready, isVolunteer, isAdvocate } from '$lib/session';
	import { loginHref } from '$lib/login';
	import { finishSignOut, sessionChanged, watchSession } from '$lib/signOut';
	import { keepDraftsOf } from '$lib/submitDraft';
	import { fade } from '$lib/motion';
	import AccountMenu from '$lib/AccountMenu.svelte';
	import Bell from '$lib/Bell.svelte';
	import SignOutForm from '$lib/SignOutForm.svelte';
	import Toast from '$lib/Toast.svelte';
	import '../app.css';
	import '@fontsource/pt-sans/400.css';
	import '@fontsource/pt-sans/700.css';
	import '@fontsource/pt-serif/400.css';
	import '@fontsource/pt-serif/700.css';
	import { navigating, page } from '$app/stores';
	import { onMount, tick, untrack, type Snippet } from 'svelte';
	import type { LayoutData } from './$types';

	let { children, data }: { children: Snippet; data: LayoutData } = $props();

	// `data.user` comes from +layout.ts on the server and on every navigation,
	// so the server's HTML and the hydrated page agree about who is signed in.
	// The store is a copy for components that have no access to page data.
	let currentUser = $derived(data.user ?? $user);
	$effect.pre(() => {
		if (data.user) user.set(data.user);
		ready.set(true);
	});

	// Drafts name people in danger: the next user finds none of someone else.
	$effect(() => {
		if (currentUser.authenticated) keepDraftsOf(currentUser.id);
	});
	onMount(() => {
		// A failed session check says nothing about a sign-out.
		if (!data.error) finishSignOut(currentUser);
		return watchSession(() => currentUser, () => location.reload());
	});

	// --- Mobile nav drawer (below 768px) ----------------------------------
	let drawerOpen = $state(false);
	let drawer = $state<HTMLElement | null>(null);
	let toggle = $state<HTMLButtonElement | null>(null);

	async function openDrawer() {
		drawerOpen = true;
		await tick();
		drawer?.querySelector<HTMLElement>('button, a')?.focus();
	}
	function closeDrawer() {
		if (!drawerOpen) return;
		drawerOpen = false;
		toggle?.focus();
	}
	// Escape closes the drawer; Tab stays inside it while it covers the page.
	function onDrawerKeydown(e: KeyboardEvent) {
		if (!drawerOpen || !drawer) return;
		if (e.key === 'Escape') closeDrawer();
		if (e.key !== 'Tab') return;
		const stops = [...drawer.querySelectorAll<HTMLElement>('a[href], button')];
		const edge = e.shiftKey ? stops[0] : stops[stops.length - 1];
		if (document.activeElement === edge || !drawer.contains(document.activeElement)) {
			e.preventDefault();
			(e.shiftKey ? stops[stops.length - 1] : stops[0]).focus();
		}
	}

	// Following a link closes the drawer.
	$effect(() => {
		void $page.url;
		untrack(closeDrawer);
	});

	// Lock body scroll while the drawer is open (mobile only — desktop
	// never opens the drawer, so this is a no-op there).
	$effect(() => {
		if (typeof document === 'undefined') return;
		if (drawerOpen) {
			document.body.style.overflow = 'hidden';
		} else {
			document.body.style.overflow = '';
		}
	});

	// The desktop bar and the mobile drawer render from this one list, so
	// they cannot drift apart.
	type NavItem = { href: string; label: string };
	let navItems = $derived.by<NavItem[]>(() => {
		const items: NavItem[] = [];
		if (currentUser.authenticated) items.push({ href: `${base}/dashboard`, label: 'Dashboard' });
		items.push(
			{ href: `${base}/persons`, label: 'Cases' },
			{ href: `${base}/statistics`, label: 'Statistics' },
			{ href: `${base}/testimonials`, label: 'Testimonials' },
		);
		if (isVolunteer(currentUser)) {
			items.push(
				{ href: `${base}/submit`, label: 'Submit' },
				{ href: `${base}/reports`, label: 'Reports' },
				{ href: `${base}/watchdog`, label: 'Watchdog' },
			);
		}
		if (isAdvocate(currentUser)) {
			items.push(
				{ href: `${base}/casework`, label: 'Casework' },
				{ href: `${base}/contacts`, label: 'Contacts' },
				{ href: `${base}/un-files`, label: 'UN files' },
			);
		}
		return items;
	});
	// While the next page's data loads, the menu already marks where you are
	// going, so a click answers at once however slow the connection is.
	let pathname = $derived($navigating?.to?.url.pathname ?? $page.url.pathname);
	const isCurrent = (href: string) => pathname.startsWith(href);
	// Logging in brings people back to the page they were reading. The case list
	// changes the address without a navigation, so it is read again on the click.
	const freshLogin = (e: MouseEvent) => {
		(e.currentTarget as HTMLAnchorElement).href = loginHref(window.location);
	};
</script>

<!-- Pages set their own <title> and description. A shared link shows the
     title, unless the page gives an og:title of its own. -->
<svelte:head>
	<link rel="canonical" href="{$page.url.origin}{$page.url.pathname}" />
	<meta property="og:url" content="{$page.url.origin}{$page.url.pathname}" />
</svelte:head>

<!-- Skip-to-content link (WCAG 2.4.1). Visually hidden until the user
     tabs to it; jumps focus past the header / nav drawer to the
     main content. -->
<a href="#main-content" class="skip-link">Skip to main content</a>

{#snippet navLink(item: NavItem, onclick?: () => void)}
	<li>
		<a
			href={item.href}
			class:active={isCurrent(item.href)}
			aria-current={isCurrent(item.href) ? 'page' : undefined}
			{onclick}
			data-sveltekit-preload-data="hover">{item.label}</a
		>
	</li>
{/snippet}

<header class="header-container">
	{#if $navigating}<div class="nav-progress" data-nav-pending aria-hidden="true"></div>{/if}
	<div class="main-header container-app">
		<a href="{base}/" class="logo">
			<p>Raise the Voices</p>
			<p class="logo-sub">Cases</p>
		</a>

		<!-- Hamburger: phones only. Toggles the drawer. -->
		<button
			type="button"
			class="nav-toggle"
			aria-label={drawerOpen ? 'Close navigation' : 'Open navigation'}
			aria-expanded={drawerOpen}
			aria-controls="primary-nav-drawer"
			bind:this={toggle}
			onclick={() => (drawerOpen ? closeDrawer() : openDrawer())}
		>
			<span class="nav-toggle-bar" aria-hidden="true"></span>
			<span class="nav-toggle-bar" aria-hidden="true"></span>
			<span class="nav-toggle-bar" aria-hidden="true"></span>
		</button>

		<nav class="main-navigation" aria-label="Primary">
			<ul>
				{#each navItems as item (item.href)}{@render navLink(item)}{/each}
			</ul>
		</nav>

		<!-- The bell sits outside <nav> so its dropdown panel is never
		     clipped by the nav's overflow. -->
		<div class="nav-actions">
			{#if currentUser.authenticated}
				<span class="nav-bell-slot"><Bell /></span>
				<AccountMenu username={currentUser.username ?? ''} />
			{:else}
				<a href={loginHref($page.url)} class="nav-login" onclick={freshLogin}>Login</a>
			{/if}
		</div>
	</div>
</header>

<!-- Mobile drawer: the same items in a slide-in panel. A scrim covers the
     rest of the viewport so tapping outside closes it. -->
{#if drawerOpen}
	<button
		type="button"
		class="nav-scrim"
		aria-label="Close navigation"
		onclick={closeDrawer}
		transition:fade
	></button>
{/if}
<svelte:window onkeydown={onDrawerKeydown} />
<nav
	id="primary-nav-drawer"
	bind:this={drawer}
	class="nav-drawer"
	class:nav-drawer-open={drawerOpen}
	aria-label="Primary"
	aria-hidden={!drawerOpen}
	inert={!drawerOpen}
>
	<button type="button" class="nav-close" onclick={closeDrawer}>Close menu</button>
	<ul>
		{#each navItems as item (item.href)}{@render navLink(item, closeDrawer)}{/each}
		{#if !currentUser.authenticated}
			<li><a href={loginHref($page.url)} onclick={(e) => { freshLogin(e); closeDrawer(); }}>Login</a></li>
		{/if}
	</ul>
	{#if currentUser.authenticated}
		<p class="nav-user">Signed in as <strong dir="auto">{currentUser.username}</strong></p>
		<ul>
			<li><a href="{base}/settings" onclick={closeDrawer}>Settings</a></li>
			<li class="nav-sign-out"><SignOutForm /></li>
		</ul>
	{/if}
</nav>

<Toast />

{#if $sessionChanged}
	<div class="session-notice" role="alert">
		<div class="container-app">
			{#if $sessionChanged.authenticated}
				<strong dir="auto">{$sessionChanged.username}</strong> is signed in on this browser now. What you
				wrote is still on this page, but it would be saved under that account.
			{:else}
				You have been signed out. What you wrote is still on this page.
				<a href={loginHref($page.url)} target="_blank" rel="noopener" onclick={freshLogin}>Log in again in a new tab</a>,
				then come back to this tab and save.
			{/if}
		</div>
	</div>
{/if}

<main id="main-content" class="page" tabindex="-1">
	<div class="container-app">
		{@render children()}
	</div>
</main>

<footer>
	<div class="container-app">
		<p><a href="https://raisethevoices.org">RaisetheVoices.org</a> — Every person matters.</p>
	</div>
</footer>

<style>
	.header-container {
		background: var(--color-primary);
	}
	/* Loading line across the top of the window between two pages. Only
	   `transform` moves; it sweeps, since the time left is unknown. */
	.nav-progress {
		position: fixed;
		inset: 0 auto auto 0;
		width: 40%;
		z-index: 1000;
		height: 3px;
		background: var(--color-text-light);
		/* Keeps the line visible over pale content once the header scrolls away. */
		box-shadow: 0 2px 0 var(--color-primary-deep);
		animation: nav-progress var(--motion-duration-shimmer) var(--motion-ease-loop) infinite;
	}
	@keyframes nav-progress {
		from { transform: translateX(-100%); }
		to { transform: translateX(250%); }
	}
	@media (prefers-reduced-motion: reduce) {
		.nav-progress { width: 100%; animation: none; }
	}
	.main-header {
		position: relative;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		min-height: 72px;
		padding-block: 0.5rem;
	}
	.logo {
		flex: 0 0 auto;
		font-family: var(--font-serif);
		font-size: 1.3rem;
		font-weight: 700;
		line-height: 1.2;
		white-space: nowrap;
		text-decoration: none;
	}
	.logo p { margin: 0; }
	.logo .logo-sub {
		font-family: 'PT Sans', sans-serif;
		font-size: 0.9375rem;
	}
	.logo,
	.logo:hover {
		color: var(--color-text-light);
	}

	.main-navigation {
		min-width: 0;
		margin-left: auto;
	}
	.main-navigation ul {
		display: flex;
		gap: clamp(0.6rem, 1.3vw, 1.25rem);
		overflow-x: auto;
		scrollbar-width: thin;
	}
	.main-navigation a {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		color: var(--color-text-light);
		font-size: 0.9375rem;
		font-weight: 700;
		white-space: nowrap;
		text-decoration: none;
		text-underline-offset: 7px;
		text-decoration-thickness: 2px;
	}
	.main-navigation a:hover,
	.main-navigation a.active {
		text-decoration-line: underline;
	}

	.nav-actions {
		display: inline-flex;
		align-items: center;
		gap: 0.5rem;
		flex: 0 0 auto;
	}
	.nav-bell-slot {
		display: inline-flex;
		align-items: center;
	}
	.nav-login {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		padding: 0 1rem;
		border: 1px solid #9fc0c2;
		border-radius: var(--radius-control);
		background: transparent;
		color: var(--color-text-light);
		font: inherit;
		font-size: 1rem;
		font-weight: 700;
		text-decoration: none;
		white-space: nowrap;
	}
	.nav-login:hover {
		background: var(--color-primary-deep);
		color: var(--color-text-light);
	}
	.nav-toggle {
		display: none;
		flex: 0 0 auto;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 5px;
		width: 44px;
		height: 44px;
		margin-left: auto;
		padding: 0;
		border: 0;
		border-radius: var(--radius-control);
		background: var(--color-primary-deep);
	}
	.nav-toggle-bar {
		width: 20px;
		height: 2px;
		background: var(--color-text-light);
	}

	/* Drawer */
	.nav-drawer {
		position: fixed;
		inset: 0 0 0 auto;
		width: min(86vw, 340px);
		padding: 1.25rem 1.25rem 2rem;
		display: none;
		background: var(--color-primary-deep);
		color: var(--color-text-light);
		transform: translateX(100%);
		visibility: hidden;
		transition:
			transform var(--motion-duration-drawer) var(--motion-ease-editorial),
			visibility 0s var(--motion-duration-drawer);
		z-index: 60;
		overflow-y: auto;
	}
	.nav-drawer-open {
		transform: translateX(0);
		visibility: visible;
		transition: transform var(--motion-duration-drawer) var(--motion-ease-editorial);
	}
	.nav-close {
		display: block;
		min-height: 44px;
		margin-left: auto;
		padding: 0;
		border: 0;
		background: none;
		color: var(--color-text-light);
		font: inherit;
		font-weight: 700;
		text-decoration: underline;
		text-underline-offset: 6px;
		cursor: pointer;
	}
	.nav-user {
		margin: 1.75rem 0 0.5rem;
		overflow-wrap: anywhere;
	}
	.nav-sign-out {
		min-height: 52px;
		padding: 4px 0;
		border-top: 1px solid #3d6266;
		font-size: 1.19rem;
	}
	.nav-drawer li a {
		display: flex;
		align-items: center;
		min-height: 52px;
		border-top: 1px solid #3d6266;
		color: var(--color-text-light);
		font-size: 1.19rem;
		font-weight: 700;
		text-decoration: none;
		text-underline-offset: 6px;
	}
	.nav-drawer li a:hover,
	.nav-drawer li a.active {
		text-decoration: underline;
	}
	.nav-scrim {
		position: fixed;
		inset: 0;
		display: none;
		background: var(--color-overlay);
		z-index: 55;
		border: 0;
		padding: 0;
		cursor: pointer;
	}

	@media (max-width: 767px) {
		.nav-toggle {
			display: flex;
		}
		.nav-drawer,
		.nav-scrim {
			display: block;
		}
		.main-navigation {
			display: none;
		}
		.main-header {
			gap: 0.5rem;
		}
		.logo {
			font-size: 1.15rem;
		}
	}
	@media (max-width: 359px) {
		.logo {
			font-size: 1rem;
		}
	}

	/* Stays in sight: the person may be half way down a long form. */
	.session-notice {
		position: sticky;
		top: 0;
		z-index: 50;
		padding-block: 0.9rem;
		background: var(--color-warn-bg);
		color: var(--color-warn-text);
		border-bottom: 1px solid currentColor;
	}
	.session-notice a {
		color: inherit;
		font-weight: 700;
	}

	main.page {
		max-width: none;
		padding: clamp(1.75rem, 4vw, 2.5rem) 0 clamp(3rem, 6vw, 4.5rem);
		min-height: calc(100vh - 220px);
		overflow-x: clip;
	}
	main.page:focus {
		outline: none;
	}
	footer {
		background: var(--color-primary-deep);
		color: var(--color-text-light);
		padding: 2rem 0;
	}
	footer p {
		margin: 0;
		font-size: 1rem;
	}
	footer a {
		color: inherit;
	}

	@media (prefers-reduced-motion: reduce) {
		.nav-drawer,
		.nav-scrim {
			transition: none !important;
			animation: none !important;
		}
	}
</style>
