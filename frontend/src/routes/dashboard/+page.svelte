<!--
  /dashboard - the operator command center.

  Layout (desktop, single column at all breakpoints - the dashboard
  reads top-to-bottom so the user can track which card they're on
  without their eyes jumping between columns):

    +-------------------------------------------------+
    | Header: title + scope badge + Refresh btn       |
    +-------------------------------------------------+
    | 4-tile summary row (open / my work / notifs / stale)
    +-------------------------------------------------+
    | Quick actions                                   |
    +-------------------------------------------------+
    | Recent activity                                 |
    +-------------------------------------------------+
    | Status breakdown                                |
    +-------------------------------------------------+
    | Recently updated cases                          |
    +-------------------------------------------------+
    | My recent casework (Advocate/Admin only)        |
    +-------------------------------------------------+

  Anti-flicker design
  -------------------
  - Each section is independently wrapped with a fixed `min-height`
    so swapping skeleton → content never reflows the page.
  - Skeleton → content transitions use `transition:fade` from
    `$lib/motion` (240 ms) so the swap is a soft crossfade, not a
    hard cut. Reduced motion turns them off entirely.
  - Auth state derives from `data.user` (SSR-hydrated by +layout.ts)
    instead of the global `$user` store. Without this, the SSR HTML
    would render the unauthenticated chrome and the client hydration
    would snap to the authenticated state — the classic "you must be
    logged in" flash on hard refresh.
  - Skeletons render only when data is genuinely loading (initial
    soft-nav load, manual refresh). Hard refresh with SSR success
    renders real content directly — no skeleton at all.
-->
<script lang="ts">
	import { base } from '$app/paths';
	import { invalidateAll } from '$app/navigation';
	import { fade } from '$lib/motion';
	import StatusBadge from '$lib/StatusBadge.svelte';
	import DashboardCard from '$lib/DashboardCard.svelte';
	import StatisticsCard from '$lib/StatisticsCard.svelte';
	import QuickActions from '$lib/QuickActions.svelte';
	import StatusBreakdownChart from '$lib/StatusBreakdownChart.svelte';
	import ErrorCard from '$lib/ErrorCard.svelte';
	import { isAdvocate, isAdmin, isVolunteer } from '$lib/session';
	import Skeleton from '$lib/Skeleton.svelte';
	import ActivityItem from '$lib/ActivityItem.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let refreshing = $state(false);
	async function refresh() {
		refreshing = true;
		try {
			await invalidateAll();
		} finally {
			refreshing = false;
		}
	}

	// Per-section loading state. Hard refresh with successful SSR
	// renders real content directly (data.data is hydrated). Skeletons
	// only show on initial soft-nav load OR while `refreshing` is true.
	const loading = $derived(!data.data || refreshing);

	// SSR-hydrated auth. See +layout.svelte for the full rationale —
	// in short, reading from `data.user` instead of `$user` keeps the
	// SSR HTML and post-hydration HTML identical, killing the flicker.
	const currentUser = $derived(data.user);

	const scopeLabel = $derived(data.data?.scope ?? null);
	const showCaseworkSection = $derived(isAdvocate(currentUser) || isAdmin(currentUser));

	// Role-aware quick action list. Each entry uses the role gate from
	// $lib/session at render time so the set adapts to the user.
	type QuickAction = {
		label: string;
		description: string;
		href: string;
		visible: boolean;
	};
	const allActions: QuickAction[] = $derived([
		{
			label: 'Submit a case',
			description: 'Document someone new facing oppression.',
			href: '/submit',
			visible: isVolunteer(currentUser),
		},
		{
			label: 'Browse cases',
			description: 'Search and filter the full case catalog.',
			href: '/persons',
			visible: true,
		},
		{
			label: 'Open watchdog',
			description: 'Cases needing fresh reporting.',
			href: '/watchdog',
			visible: isVolunteer(currentUser),
		},
		{
			label: 'Review reports',
			description: 'Latest report submissions across cases.',
			href: '/reports',
			visible: isVolunteer(currentUser),
		},
		{
			label: 'Open casework',
			description: 'Track advocacy actions and follow-ups.',
			href: '/casework',
			visible: isAdvocate(currentUser),
		},
		{
			label: 'Open contacts',
			description: 'Always-private contacts registry.',
			href: '/contacts',
			visible: isAdvocate(currentUser),
		},
		{
			label: 'Audit log',
			description: 'Full system activity (admin).',
			href: '/dashboard/audit-logs',
			visible: isAdmin(currentUser),
		},
	]);
	const visibleActions = $derived(allActions.filter((a) => a.visible));

	function formatRelative(iso: string | null | undefined): string {
		if (!iso) return '';
		const then = new Date(iso).getTime();
		if (Number.isNaN(then)) return '';
		const diffMs = Date.now() - then;
		const mins = Math.floor(diffMs / 60000);
		if (mins < 1) return 'just now';
		if (mins < 60) return `${mins}m ago`;
		const hours = Math.floor(mins / 60);
		if (hours < 24) return `${hours}h ago`;
		const days = Math.floor(hours / 24);
		if (days < 30) return `${days}d ago`;
		return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
	}

	function personHref(id: number): string {
		return `${base}/persons/${id}`;
	}

	function caseworkHref(id: number): string {
		return `${base}/casework/new?id=${id}`;
	}
</script>

<svelte:head>
	<title>Dashboard - Testimonies.world</title>
	<meta name="description" content="Operator command center — open cases, your work, recent activity, and quick actions across the platform." />
	<meta property="og:description" content="Operator command center — open cases, your work, recent activity, and quick actions across the platform." />
	<meta property="og:type" content="website" />
	<meta name="twitter:description" content="Operator command center — open cases, your work, recent activity, and quick actions across the platform." />
</svelte:head>

<!-- Per-section fallback snippets for `<svelte:boundary>`. Declared at the
     top of the template so each snippet is a single hoisted declaration
     in the component scope (which is what the boundary's `failed={...}`
     prop references). The alternative — declaring `{#snippet failed}`
     directly inside each boundary — collides at parse time because
     Svelte hoists snippet declarations to the component scope; declaring
     the reserved `failed` name six times in the same component trips
     rollup's "Identifier 'failed' has already been declared". See the
     summary section comment for the full rationale. -->
{#snippet failed_summary(error: unknown, reset: () => void)}
	<div class="dashboard-section summary-section">
		<ErrorCard
			title="Couldn't render the summary"
			message="This section hit an unexpected error. The rest of the dashboard is still working."
			kind="server"
			retry={reset}
		/>
	</div>
{/snippet}
{#snippet failed_actions(error: unknown, reset: () => void)}
	<div class="dashboard-section quick-actions-section">
		<ErrorCard
			title="Couldn't render quick actions"
			kind="server"
			retry={reset}
		/>
	</div>
{/snippet}
{#snippet failed_activity(error: unknown, reset: () => void)}
	<div class="dashboard-section activity-section">
		<ErrorCard
			title="Couldn't render recent activity"
			kind="server"
			retry={reset}
		/>
	</div>
{/snippet}
{#snippet failed_status(error: unknown, reset: () => void)}
	<div class="dashboard-section status-section">
		<ErrorCard
			title="Couldn't render the status breakdown"
			kind="server"
			retry={reset}
		/>
	</div>
{/snippet}
{#snippet failed_recent_persons(error: unknown, reset: () => void)}
	<div class="dashboard-section recent-persons-section">
		<ErrorCard
			title="Couldn't render recently updated cases"
			kind="server"
			retry={reset}
		/>
	</div>
{/snippet}
{#snippet failed_recent_casework(error: unknown, reset: () => void)}
	<div class="dashboard-section recent-casework-section">
		<ErrorCard
			title="Couldn't render recent casework"
			kind="server"
			retry={reset}
		/>
	</div>
{/snippet}

<div class="dashboard-page">
	<header class="page-header">
		<div>
			<h1>Dashboard</h1>
			<p class="page-subtitle">
				What's happening, what needs attention, and one click to the right place.
			</p>
		</div>
		<div class="header-actions">
			{#if scopeLabel}
				<span class="muted" title="Your access scope">
					{scopeLabel === 'staff' ? 'Admin' : scopeLabel === 'advocate' ? 'Advocate' : 'Volunteer'}
				</span>
			{/if}
			<button
				type="button"
				class="btn btn-secondary"
				onclick={refresh}
				disabled={refreshing}
				aria-label="Refresh dashboard"
			>
				<span>{refreshing ? 'Refreshing...' : 'Refresh'}</span>
			</button>
		</div>
	</header>

	{#if data.error}
		<DashboardCard variant="error" title="Couldn't load the dashboard">
			<p>{data.error}</p>
			<button type="button" class="btn btn-secondary" onclick={refresh}>
				Try again
			</button>
		</DashboardCard>
	{:else}
		<!-- === SECTION: Summary row (4 tiles) ===
		     min-height matches the real KPI tile geometry so the swap
		     doesn't reflow. Wrapped in svelte:boundary so a render-time
		     crash in this section (e.g. a malformed `value` prop) doesn't
		     take down the rest of the dashboard.

		     The fallback snippet is named `failed_summary` (not the
		     reserved `failed`) because Svelte 5 hoists snippet
		     declarations to the component scope; declaring `failed`
		     inside multiple `<svelte:boundary>` blocks in the same
		     component collides at parse time (rollup
		     "Identifier 'failed' has already been declared"). Pass the
		     snippet as a `failed` prop instead — `<svelte:boundary>`
		     accepts any snippet reference via that prop. See
		     `node_modules/svelte/src/compiler/phases/3-transform/client/visitors/SvelteBoundary.js`
		     for the special-case. -->
		<svelte:boundary
			failed={failed_summary}
			onerror={(e) => console.error('[dashboard] summary section failed:', e)}
		>
			<div class="dashboard-section summary-section">
				{#if loading}
					<div class="section-inner" transition:fade>
						<div class="summary-row" aria-hidden="true">
							{#each Array(4) as _, i (i)}
								<Skeleton variant="rect" height="6rem" />
							{/each}
						</div>
					</div>
				{:else if data.data}
					<div class="section-inner" transition:fade>
						<section class="summary-row" aria-label="Platform summary">
							<StatisticsCard
								variant="kpi"
								label="Total cases"
								value={data.data.summary.open_cases}
								hint="All persons, including drafts."
								href="{base}/persons"
							/>
							<StatisticsCard
								variant="kpi"
								label="Stale cases"
								value={data.data.summary.stale_cases}
								hint="Not released, not deceased."
								href="{base}/watchdog"
							/>
							{#if isAdvocate(currentUser) || isAdmin(currentUser)}
								<StatisticsCard
									variant="kpi"
									label="My open casework"
									value={data.data.summary.my_open_casework}
									hint="Open and in progress."
									href="{base}/casework"
								/>
							{:else}
								<StatisticsCard
									variant="kpi"
									label="My reports"
									value={data.data.recent_reports.length}
									hint="Most recent across all cases."
									href="{base}/reports"
								/>
							{/if}
							<StatisticsCard
								variant="kpi"
								label="Unread notifications"
								value={data.data.summary.unread_notifications}
								hint={isAdvocate(currentUser) ? 'Advocate in-app alerts.' : 'Account-level alerts.'}
							/>
						</section>
					</div>
				{/if}
			</div>
		</svelte:boundary>

		<!-- === SECTION: Quick actions ===
		     min-height matches the QuickActions grid (2 rows × ~3.5rem
		     action tiles + card chrome). Wrapped in svelte:boundary so a
		     crash in QuickActions.svelte doesn't kill the whole page.
		     See the summary section above for why the fallback is
		     passed as a prop rather than declared as a `failed`
		     snippet inside the boundary. -->
		<svelte:boundary
			failed={failed_actions}
			onerror={(e) => console.error('[dashboard] quick-actions section failed:', e)}
		>
			<div class="dashboard-section quick-actions-section">
				{#if loading}
					<div class="section-inner" transition:fade>
						<DashboardCard title="Quick actions" subtitle="One click to the right place.">
							<div class="quick-actions" aria-hidden="true">
								{#each Array(6) as _, i (i)}
									<Skeleton variant="rect" height="3.5rem" />
								{/each}
							</div>
						</DashboardCard>
					</div>
				{:else if data.data}
					<div class="section-inner" transition:fade>
						<DashboardCard title="Quick actions" subtitle="One click to the right place.">
							{#if visibleActions.length === 0}
								<p class="empty-state">No actions available for your role.</p>
							{:else}
								<QuickActions actions={visibleActions} />
							{/if}
						</DashboardCard>
					</div>
				{/if}
			</div>
		</svelte:boundary>

		<!-- === SECTION: Recent activity ===
		     min-height matches ~5 activity rows + card chrome.
		     Wrapped in svelte:boundary so a crash here doesn't kill
		     the other dashboard sections. See the summary section for
		     why the fallback is passed as a prop. -->
		<svelte:boundary
			failed={failed_activity}
			onerror={(e) => console.error('[dashboard] activity section failed:', e)}
		>
		<div class="dashboard-section activity-section">
			{#if loading}
				<div class="section-inner" transition:fade>
					<DashboardCard title="Recent activity" subtitle="Your activity across the platform.">
						<div class="feed-skel" aria-hidden="true">
							{#each Array(5) as _, i (i)}
								<Skeleton variant="rect" height="2.6rem" />
							{/each}
						</div>
					</DashboardCard>
				</div>
			{:else if data.data}
				<div class="section-inner" transition:fade>
					<DashboardCard
						title="Recent activity"
						subtitle={scopeLabel === 'staff'
							? 'System-wide audit log.'
							: scopeLabel === 'advocate'
								? 'Your activity plus casework events.'
								: 'Your activity across the platform.'}
					>
						{#snippet trailing()}
							{#if isAdmin(currentUser)}
								<a href="{base}/dashboard/audit-logs" class="section-link">
									View all
								</a>
							{/if}
						{/snippet}
						{#if data.data.activity.length === 0}
							<p class="empty-state">No recent activity.</p>
						{:else}
							<!-- activity-feed + ActivityItem — the same
							     pattern the full audit-log page uses, so
							     the two surfaces read as one product. -->
							<ul class="activity-feed">
								{#each data.data.activity as a (a.id)}
									<ActivityItem
										user={a.user}
										action={a.action}
										targetType={a.target_type}
										targetId={a.target_id}
										when={formatRelative(a.timestamp)}
									/>
								{/each}
							</ul>
						{/if}
					</DashboardCard>
				</div>
			{/if}
		</div>
		</svelte:boundary>

		<!-- === SECTION: Status breakdown ===
		     min-height matches the chart bar + legend grid.
		     Wrapped in svelte:boundary. See the summary section for
		     why the fallback is passed as a prop. -->
		<svelte:boundary
			failed={failed_status}
			onerror={(e) => console.error('[dashboard] status-breakdown section failed:', e)}
		>
		<div class="dashboard-section status-section">
			{#if loading}
				<div class="section-inner" transition:fade>
					<DashboardCard title="Status breakdown" subtitle="Open cases by current status.">
						<div class="status-skel" aria-hidden="true">
							<Skeleton variant="rect" height="0.75rem" width="100%" />
							<div class="status-legend-skel">
								{#each Array(6) as _, i (i)}
									<Skeleton variant="rect" height="1rem" width="60%" />
								{/each}
							</div>
						</div>
					</DashboardCard>
				</div>
			{:else if data.data}
				<div class="section-inner" transition:fade>
					<DashboardCard title="Status breakdown" subtitle="Open cases by current status.">
						<StatusBreakdownChart counts={data.data.by_status} />
					</DashboardCard>
				</div>
			{/if}
		</div>
		</svelte:boundary>

		<!-- === SECTION: Recently updated cases ===
		     min-height matches ~5 person rows + card chrome.
		     Wrapped in svelte:boundary. See the summary section for
		     why the fallback is passed as a prop. -->
		<svelte:boundary
			failed={failed_recent_persons}
			onerror={(e) => console.error('[dashboard] recent-persons section failed:', e)}
		>
		<div class="dashboard-section recent-persons-section">
			{#if loading}
				<div class="section-inner" transition:fade>
					<DashboardCard title="Recently updated cases" subtitle="Latest five published cases.">
						<div class="feed-skel" aria-hidden="true">
							{#each Array(5) as _, i (i)}
								<Skeleton variant="rect" height="3rem" />
							{/each}
						</div>
					</DashboardCard>
				</div>
			{:else if data.data}
				<div class="section-inner" transition:fade>
					<DashboardCard title="Recently updated cases" subtitle="Latest five published cases.">
						{#snippet trailing()}
							<a href="{base}/persons" class="section-link">
								Browse all
							</a>
						{/snippet}
						{#if data.data.recent_persons.length === 0}
							<p class="empty-state">No published cases yet.</p>
						{:else}
							<ul class="ruled-list">
								{#each data.data.recent_persons as p (p.id)}
									<li class="person-row">
										<a href={personHref(p.id)}>
											<span class="person-name">{p.name}</span>
											<span class="person-country">{p.country}</span>
											<StatusBadge status={p.current_status} />
											<span class="person-when">{formatRelative(p.updated_at)}</span>
										</a>
									</li>
								{/each}
							</ul>
						{/if}
					</DashboardCard>
				</div>
			{/if}
		</div>
		</svelte:boundary>

		<!-- === SECTION: Recent casework (Advocate / Admin only) ===
		     Role gate reads from `currentUser` which is SSR-hydrated
		     (data.user), so this section is server-rendered with the
		     correct visibility — no flash on hard refresh.
		     Wrapped in svelte:boundary. -->
		{#if showCaseworkSection}
		<svelte:boundary
			failed={failed_recent_casework}
			onerror={(e) => console.error('[dashboard] recent-casework section failed:', e)}
		>
			<div class="dashboard-section recent-casework-section">
				{#if loading}
					<div class="section-inner" transition:fade>
						<DashboardCard title="My recent casework" subtitle="Latest five advocacy actions.">
							<div class="feed-skel" aria-hidden="true">
								{#each Array(5) as _, i (i)}
									<Skeleton variant="rect" height="3rem" />
								{/each}
							</div>
						</DashboardCard>
					</div>
				{:else if data.data}
					<div class="section-inner" transition:fade>
						<DashboardCard
							title={isAdmin(currentUser) ? 'Recent casework' : 'My recent casework'}
							subtitle="Latest five advocacy actions."
						>
							{#snippet trailing()}
								<a href="{base}/casework" class="section-link">
									View all
								</a>
							{/snippet}
							{#if data.data.recent_casework.length === 0}
								<p class="empty-state">No recent casework records.</p>
							{:else}
								<ul class="ruled-list">
									{#each data.data.recent_casework as cw (cw.id)}
										<li class="casework-row">
											<a href={caseworkHref(cw.id)}>
												<span class="cw-desc">{cw.description}</span>
												<span class="cw-pills">
													<span class="cw-action">{cw.action_type.replace(/_/g, ' ')}</span>
													<span class="cw-status cw-status-{cw.status}">{cw.status.replace(/_/g, ' ')}</span>
												</span>
												<span class="cw-meta">
													<span>{cw.date}</span>
													{#if cw.performed_by_name}
														<span>{cw.performed_by_name}</span>
													{/if}
												</span>
											</a>
										</li>
									{/each}
								</ul>
							{/if}
						</DashboardCard>
					</div>
				{/if}
			</div>
		</svelte:boundary>
		{/if}
	{/if}
</div>

<style>
	.dashboard-page {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 2.75rem 4rem;
	}
	.dashboard-page > .page-header {
		margin: 0;
	}
	/* Two columns on a desktop: what happened, and what to do next. */
	@media (min-width: 960px) {
		.dashboard-page {
			grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
			align-items: start;
		}
		.dashboard-page > :global(*) {
			grid-column: 1;
		}
		.dashboard-page > .page-header,
		.summary-section {
			grid-column: 1 / -1;
		}
		.quick-actions-section,
		.status-section {
			grid-column: 2;
		}
		.quick-actions-section,
		.activity-section {
			grid-row: 3;
		}
		.status-section,
		.recent-persons-section {
			grid-row: 4;
		}
	}

	.summary-row {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(45%, 170px), 1fr));
		gap: 1.5rem;
		padding: 1.5rem 0;
		border-block: 1px solid var(--color-border-light);
	}
	.feed-skel,
	.status-skel,
	.status-legend-skel,
	.quick-actions {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.header-actions {
		display: flex;
		align-items: center;
		gap: 1rem;
	}
	.empty-state {
		padding: 0;
		align-items: flex-start;
		text-align: left;
	}

	.person-row a,
	.casework-row a {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		gap: 0.15rem 1.25rem;
		color: var(--color-text);
		text-decoration: none;
	}
	.person-name,
	.cw-desc {
		font-weight: 700;
		overflow-wrap: anywhere;
	}
	.person-name {
		color: var(--color-primary);
		text-decoration: underline;
		text-underline-offset: 0.18em;
	}
	.cw-desc {
		font-weight: 400;
	}
	.casework-row a:hover .cw-desc {
		text-decoration: underline;
	}
	.person-country {
		grid-row: 2;
	}
	.person-country,
	.person-when,
	.cw-meta,
	.cw-action {
		font-size: 0.94rem;
		color: var(--color-text-muted);
	}
	.person-when {
		grid-column: 2;
		grid-row: 2;
		text-align: right;
	}
	.cw-pills {
		display: flex;
		flex-direction: column;
		align-items: flex-end;
		font-size: 0.94rem;
		font-weight: 700;
	}
	.cw-action {
		font-weight: 400;
	}
	.cw-meta {
		grid-column: 1;
		display: flex;
		flex-wrap: wrap;
		gap: 0 0.75rem;
	}

	@media (prefers-reduced-motion: reduce) {
		.dashboard-page :global(*) {
			animation-duration: 0s !important;
			transition-duration: 0s !important;
		}
	}
</style>
