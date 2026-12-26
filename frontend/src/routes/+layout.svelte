<script lang="ts">
	import { base } from '$app/paths';
	import { user, ready, loadSession, isVolunteer, isAdvocate } from '$lib/session';
	import { clearDraft } from '$lib/submitDraft';
	import { fade } from '$lib/motion';
	import Bell from '$lib/Bell.svelte';
	import Toast from '$lib/Toast.svelte';
	import '../app.css';
	import '@fontsource/pt-sans/400.css';
	import '@fontsource/pt-sans/700.css';
	import '@fontsource/pt-serif/400.css';
	import '@fontsource/pt-serif/700.css';
	import { navigating, page } from '$app/stores';
	import { goto } from '$app/navigation';
	import { onMount, type Snippet } from 'svelte';
	import type { LayoutData } from './$types';

	let { children, data }: { children: Snippet; data: LayoutData } = $props();

	// SSR-hydrated auth state. `data.user` is populated by the root
	// +layout.ts on every navigation (server and client), so the
	// SSR HTML and post-hydration HTML render against the SAME auth
	// state — no flicker on hard refresh of /dashboard, /casework,
	// /submit, etc.
	//
	// Why not just `$user`? Because `$user` is a module-level writable
	// that defaults to `{ authenticated: false }` during SSR. Reading
	// from it on the server would render the unauthenticated chrome
	// ("you must be logged in", no Dashboard nav link, ...) and the
	// client hydration would then snap to the authenticated state —
	// the exact flicker we're trying to eliminate.
	//
	// `?? $user` is the fallback for client-side reactivity (logout,
	// cross-tab session expiry, etc.) where the store changes without
	// a fresh +layout.ts run.
	let currentUser = $derived(data.user ?? $user);

	// Seed the global session store from the SSR data on the client.
	// `$effect.pre` is client-only — it runs before child `$effect`s
	// fire on hydration, so any child that subscribes to `$user`
	// (e.g. the Bell's reactive isAdvocate check) sees the hydrated
	// value on first render. The store itself is not the SSR source
	// of truth — `data.user` is — this just keeps the global store
	// in sync for client-side mutations.
	$effect.pre(() => {
		if (data.user) user.set(data.user);
		ready.set(true);
	});
	let prevAuthenticated = $state<boolean | null>(null);

	// --- Logout cleanup -------------------------------------------------
	// When the user transitions from authenticated → unauthenticated
	// (e.g. clicks Logout, session expires, or another tab logs them
	// out), wipe any submit-form drafts they had on this browser.
	// This protects sensitive human-rights data on shared/public
	// browsers — the same reason the rest of the platform
	// audit-logs sensitive access. Drafts are keyed by userId, so
	// account A logging out doesn't touch account B's draft.
	$effect(() => {
		const authed = currentUser.authenticated;
		if (prevAuthenticated === null) {
			prevAuthenticated = authed;
			return;
		}
		if (prevAuthenticated && !authed && currentUser.username) {
			clearDraft(currentUser.username);
		}
		prevAuthenticated = authed;
	});

	// Cross-tab logout: when another tab logs the user out, the
	// 'storage' event fires here. The session cookie is shared — a
	// logout in tab A invalidates the session in tab B too. We
	// re-read /api/session/ via the client-side path, which doesn't
	// need cookie forwarding (cookies travel with every fetch via
	// `credentials: 'include'`).
	if (typeof window !== 'undefined') {
		window.addEventListener('storage', (e) => {
			if (e.key === null || e.key === 'sessionid') {
				loadSession();
			}
		});
	}

	// --- Mobile nav drawer ---------------------------------------------
	// Hamburger button is visible <768px; tapping it opens a slide-in
	// drawer with the same nav items as the desktop nav. The drawer
	// auto-closes on route change (any nav click inside the drawer
	// triggers $page.url update → reactive `closeDrawer()`).
	let drawerOpen = $state(false);

	function closeDrawer() {
		drawerOpen = false;
	}

	// Auto-close on route change — clicking a nav link should land
	// the user on the new page with the drawer collapsed, not still
	// hanging open over the destination.
	$effect(() => {
		// Touch $page.url so this effect re-runs on every navigation.
		void $page.url;
		closeDrawer();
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

	// Close drawer on Escape.
	onMount(() => {
		const onKey = (e: KeyboardEvent) => {
			if (e.key === 'Escape' && drawerOpen) closeDrawer();
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	});
</script>

<!-- Site-wide SEO defaults. Per-page <svelte:head> blocks emit
     <title>, og:description, og:type — those override or extend
     these. canonical + og:title are derived from the current URL
     so each page gets a unique shareable link. -->
<svelte:head>
	<link rel="canonical" href="{$page.url.origin}{$page.url.pathname}" />
	<meta property="og:title" content={`${$page.url.pathname === '/' ? 'Testimonies.world' : $page.url.pathname.replace(/^\//, '').replace(/\/$/, '').replace(/^./, (c) => c.toUpperCase())} — Testimonies.world`} />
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
			onclick={() => (drawerOpen = !drawerOpen)}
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
				<span class="nav-avatar" title={currentUser.username}>{currentUser.username?.charAt(0).toUpperCase()}</span>
			{:else}
				<a href="{base}/accounts/google/login/?next={base}/" class="nav-login">Login</a>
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
<nav
	id="primary-nav-drawer"
	class="nav-drawer"
	class:nav-drawer-open={drawerOpen}
	aria-label="Primary"
	aria-hidden={!drawerOpen}
	inert={!drawerOpen}
>
	<ul>
		{#each navItems as item (item.href)}{@render navLink(item, closeDrawer)}{/each}
		{#if !currentUser.authenticated}
			<li><a href="{base}/accounts/google/login/?next={base}/" onclick={closeDrawer}>Login</a></li>
		{/if}
	</ul>
</nav>

<Toast />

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
	.nav-avatar {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 44px;
		height: 44px;
		border-radius: 50%;
		background: var(--color-primary-deep);
		font-size: 1rem;
		font-weight: 700;
		color: var(--color-text-light);
		cursor: default;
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
