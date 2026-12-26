<script lang="ts">
	import { base } from '$app/paths';
	import { user, ready, loadSession, isVolunteer, isAdvocate } from '$lib/session';
	import { clearDraft } from '$lib/submitDraft';
	import { fade } from '$lib/motion';
	import Bell from '$lib/Bell.svelte';
	import Icon from '$lib/Icon.svelte';
	import Toast from '$lib/Toast.svelte';
	import '../app.css';
	import '@fontsource/pt-sans/400.css';
	import '@fontsource/pt-sans/700.css';
	import '@fontsource/pt-serif/400.css';
	import '@fontsource/pt-serif/700.css';
	import { page } from '$app/stores';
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

	// Two groups of destinations. Everyone sees the public ones; the team
	// pages follow the same role checks as before. The desktop bars and the
	// mobile drawer render from these lists, so they cannot drift apart.
	type NavItem = { href: string; label: string };
	const publicNav: NavItem[] = [
		{ href: `${base}/persons`, label: 'Cases' },
		{ href: `${base}/statistics`, label: 'Statistics' },
		{ href: `${base}/testimonials`, label: 'Testimonials' },
	];
	let teamNav = $derived.by<NavItem[]>(() => {
		const items: NavItem[] = [];
		if (currentUser.authenticated) items.push({ href: `${base}/dashboard`, label: 'Dashboard' });
		if (isVolunteer(currentUser)) {
			items.push(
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
	const isCurrent = (href: string) => $page.url.pathname.startsWith(href);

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
	<div class="main-header container-app" class:has-team={currentUser.authenticated}>
		<a href="{base}/" class="logo">Raise the Voices<span class="sr-only"> Cases</span></a>

		<!-- Public pages. For visitors this row stays visible on phones too
		     (three links fit); signed-in users get the drawer instead. -->
		<nav class="main-navigation" aria-label="Primary">
			<ul>
				{#each publicNav as item (item.href)}{@render navLink(item)}{/each}
			</ul>
		</nav>

		<!-- The bell sits outside <nav> so its dropdown panel is never
		     clipped by the nav's overflow. -->
		<div class="nav-actions">
			{#if currentUser.authenticated}
				<span class="nav-bell-slot"><Bell /></span>
				<a href="{base}/settings" class="nav-avatar" title={currentUser.username} aria-label="Your settings"
					>{currentUser.username?.charAt(0).toUpperCase()}</a
				>
				<!-- Phones only. Toggles the drawer. -->
				<button
					type="button"
					class="nav-toggle"
					aria-label={drawerOpen ? 'Close navigation' : 'Open navigation'}
					aria-expanded={drawerOpen}
					aria-controls="primary-nav-drawer"
					onclick={() => (drawerOpen = !drawerOpen)}
				>
					<span class="nav-toggle-bars" aria-hidden="true"><i></i><i></i><i></i></span>
					Menu
				</button>
			{:else}
				<a href="{base}/accounts/google/login/?next={base}/" class="nav-login">Log in</a>
			{/if}
		</div>
	</div>

	{#if teamNav.length > 0}
		<div class="team-bar">
			<div class="container-app team-bar-inner">
				<nav class="team-navigation" aria-label="Team pages">
					<ul>
						{#each teamNav as item (item.href)}{@render navLink(item)}{/each}
					</ul>
				</nav>
				{#if isVolunteer(currentUser)}
					<a href="{base}/submit" class="team-submit" aria-current={isCurrent(`${base}/submit`) ? 'page' : undefined}
						>Submit a case</a
					>
				{/if}
			</div>
		</div>
	{/if}
</header>

<!-- Mobile drawer: the same destinations in a slide-in panel. A scrim
     covers the rest of the viewport so tapping outside closes it. -->
{#if currentUser.authenticated}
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
		aria-label="Menu"
		aria-hidden={!drawerOpen}
		inert={!drawerOpen}
	>
		<button type="button" class="nav-drawer-close" onclick={closeDrawer}>
			Close <Icon name="x" size={20} />
		</button>
		{#if isVolunteer(currentUser)}
			<a href="{base}/submit" class="team-submit" onclick={closeDrawer}>Submit a case</a>
		{/if}
		<ul>
			{#each teamNav as item (item.href)}{@render navLink(item, closeDrawer)}{/each}
		</ul>
		<ul>
			{#each publicNav as item (item.href)}{@render navLink(item, closeDrawer)}{/each}
		</ul>
		<ul>
			<li><a href="{base}/settings" onclick={closeDrawer}>Settings</a></li>
		</ul>
	</nav>
{/if}

<Toast />

<main id="main-content" class="page" tabindex="-1">
	<div class="container-app">
		{@render children()}
	</div>
</main>

<footer>
	<div class="container-app footer-inner">
		<p class="footer-line">Every person matters.</p>
		<p>
			Part of <a href="https://raisethevoices.org">RaisetheVoices.org</a>. Journalists and NGOs can
			ask us for data exports.
		</p>
	</div>
</footer>

<style>
	.header-container {
		background: var(--color-primary);
	}
	.main-header {
		display: flex;
		align-items: center;
		gap: 0.25rem 2.5rem;
		padding-block: 0.625rem;
	}
	.logo {
		flex: 0 0 auto;
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		font-family: var(--font-serif);
		font-size: 1.44rem;
		font-weight: 700;
		white-space: nowrap;
		text-decoration: none;
	}
	.logo,
	.logo:hover {
		color: var(--color-text-light);
	}

	/* Both bars share one link style: plain words, underlined where you are. */
	.main-navigation,
	.team-navigation {
		min-width: 0;
	}
	.main-navigation ul,
	.team-navigation ul {
		display: flex;
		gap: clamp(0.9rem, 2vw, 1.5rem);
	}
	.main-navigation a,
	.team-navigation a {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		color: var(--color-text-light);
		font-size: 1rem;
		font-weight: 700;
		white-space: nowrap;
		text-decoration: none;
		text-underline-offset: 7px;
		text-decoration-thickness: 2px;
	}
	.main-navigation a:hover,
	.main-navigation a.active,
	.team-navigation a:hover,
	.team-navigation a.active {
		text-decoration-line: underline;
	}

	.nav-actions {
		margin-left: auto;
		display: inline-flex;
		align-items: center;
		gap: 0.5rem;
		flex: 0 0 auto;
	}
	.nav-bell-slot {
		display: inline-flex;
		align-items: center;
	}
	.nav-login,
	.nav-toggle {
		display: inline-flex;
		align-items: center;
		gap: 0.6rem;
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
	.nav-login:hover,
	.nav-toggle:hover {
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
		text-decoration: none;
	}
	.nav-avatar,
	.nav-avatar:hover {
		color: var(--color-text-light);
	}
	.nav-toggle {
		display: none;
		padding: 0 0.75rem;
	}
	.nav-toggle-bars {
		display: flex;
		flex-direction: column;
		gap: 4px;
		width: 18px;
	}
	.nav-toggle-bars i {
		height: 2px;
		background: currentColor;
	}

	/* Second bar: the team's own pages. */
	.team-bar {
		background: var(--color-primary-deep);
	}
	.team-bar-inner {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 1.5rem;
		min-height: 60px;
	}
	.team-submit {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-height: 44px;
		padding: 0 1rem;
		border-radius: var(--radius-control);
		background: var(--color-bg-white);
		color: var(--color-primary-deep);
		font-size: 1rem;
		font-weight: 700;
		white-space: nowrap;
		text-decoration: none;
	}
	.team-submit:hover {
		background: var(--color-surface);
	}

	/* Drawer */
	.nav-drawer {
		position: fixed;
		inset: 0 0 0 auto;
		width: min(86vw, 340px);
		padding: 0.625rem 1.25rem 2rem;
		display: none;
		flex-direction: column;
		gap: 1.5rem;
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
	.nav-drawer-close {
		align-self: flex-end;
		display: inline-flex;
		align-items: center;
		gap: 0.5rem;
		min-height: 44px;
		padding: 0;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		font-weight: 700;
	}
	.nav-drawer .team-submit {
		min-height: 50px;
		flex: none;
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

	@media (max-width: 899px) {
		.nav-toggle {
			display: inline-flex;
		}
		.nav-drawer {
			display: flex;
		}
		.nav-scrim {
			display: block;
		}
		.team-bar,
		.nav-avatar,
		.has-team .main-navigation {
			display: none;
		}
	}
	/* Visitors on a phone: name and Log in on one row, pages on the next. */
	@media (max-width: 639px) {
		.main-header:not(.has-team) {
			flex-wrap: wrap;
			justify-content: space-between;
		}
		.main-header:not(.has-team) .main-navigation {
			order: 3;
			flex: 1 0 100%;
		}
	}
	@media (max-width: 359px) {
		.logo {
			font-size: 1.2rem;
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
		padding: 2.5rem 0;
	}
	.footer-inner {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		justify-content: space-between;
		gap: 0.75rem 2rem;
		font-size: 1rem;
	}
	.footer-inner p {
		margin: 0;
	}
	.footer-inner .footer-line {
		font-family: var(--font-serif);
		font-size: 1.375rem;
		font-weight: 700;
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
