/*
 * cases.js — the cases that need a voice, as a web component.
 *
 *   <cases-watchdog data-up="<this app's URL>"
 *                   data-app="<this app's URL>">
 *     The open, published cases that have gone longest without a report.
 *     One row per case: the masked name, the status, the disclosed
 *     location, and how long it has been since the last report.
 *
 * The component talks only to its own backend, given as `data-up`. It
 * writes nothing, and it never shows a case the backend did not give
 * it. With no cases to show, the card hides itself.
 *
 * Vanilla JS, no framework, no build step, no shadow DOM: the host
 * page styles it by tag name and by class name.
 */
(function () {
	'use strict';

	if (window.__casesEmbedLoaded) return;
	window.__casesEmbedLoaded = true;

	// The element's own attributes. `data-up` is the API to call;
	// `data-app` is the page the links point at. Neither is hard-coded:
	// the same file works wherever the app is served from.
	function up(host) {
		return (host.getAttribute('data-up') || '').replace(/\/+$/, '');
	}

	function appUrl(host) {
		return (host.getAttribute('data-app') || up(host)).replace(/\/+$/, '');
	}

	// A URL that is safe to put in an href. The backend builds the path;
	// this checks it before it is used.
	function safeUrl(url) {
		return typeof url === 'string' && /^https?:\/\//i.test(url);
	}

	function el(tag, className, text) {
		var node = document.createElement(tag);
		if (className) node.className = className;
		if (text !== undefined && text !== null) node.textContent = text;
		return node;
	}

	// "94 days since last report" — the wording the card shows.
	function staleText(days) {
		if (days === null || days === undefined) return 'No report yet';
		if (days === 1) return '1 day since last report';
		return days + ' days since last report';
	}

	// "detained" -> "Detained", for the status label the backend sends
	// when it has one. The backend's own label wins.
	function statusText(entry) {
		if (entry.status_label) return entry.status_label;
		if (!entry.status) return '';
		return entry.status.charAt(0).toUpperCase() + entry.status.slice(1);
	}

	// The reason a case is on the list: the status and where the case is,
	// in the order a person reads them.
	function reasonText(entry) {
		var status = statusText(entry);
		var place = entry.location && entry.location.display
			? entry.location.display
			: (entry.location && entry.location.country ? entry.location.country : '');
		if (status && place) return status + ', ' + place;
		return status || place || '';
	}

	function renderRow(host, entry) {
		var row = el('div', 'cases-row');

		// The name is the link to the case's own page in this app.
		var name = el('span', 'cases-name');
		var url = appUrl(host) + '/persons/' + entry.id;
		if (safeUrl(url)) {
			var link = document.createElement('a');
			link.className = 'cases-name';
			link.href = url;
			link.textContent = entry.display_name || 'A case';
			name = link;
		} else {
			name.textContent = entry.display_name || 'A case';
		}
		row.appendChild(name);

		var reason = reasonText(entry);
		if (reason) row.appendChild(el('span', 'cases-why', reason));

		// The server's severity (ok, warn, serious) is used as sent. A case
		// that has never had a report has no day count, and is serious.
		var never = entry.days_since_last_report === null
			|| entry.days_since_last_report === undefined;
		var severity = never ? 'serious' : entry.severity;
		var stale = el('span', 'cases-stale');
		if (severity) stale.className = 'cases-stale cases-' + severity;
		stale.textContent = staleText(entry.days_since_last_report);
		row.appendChild(stale);

		// Someone already follows this case. Said quietly, in the row.
		if (entry.adopter_name) {
			row.appendChild(el('span', 'cases-following', entry.adopter_name + ' is following'));
		}

		return row;
	}

	function render(host, entries) {
		host.textContent = '';
		var list = el('div', 'cases-list');
		entries.forEach(function (entry) {
			list.appendChild(renderRow(host, entry));
		});
		host.appendChild(list);
	}

	function hide(host) {
		// A card with nothing to show hides. No "Loading…", no empty
		// state, no sample rows.
		host.hidden = true;
		host.textContent = '';
	}

	function load(host) {
		var base = up(host);
		if (!base) {
			hide(host);
			return;
		}
		fetch(base + '/api/persons/attention/', {
			credentials: 'include',
			headers: { 'Accept': 'application/json' },
		}).then(function (response) {
			if (!response.ok) throw new Error('status ' + response.status);
			return response.json();
		}).then(function (payload) {
			var entries = (payload && payload.entries) || [];
			if (!entries.length) {
				hide(host);
				return;
			}
			host.hidden = false;
			render(host, entries);
		}).catch(function () {
			hide(host);
		});
	}

	function define() {
		if (customElements.get('cases-watchdog')) return;
		customElements.define('cases-watchdog', class extends HTMLElement {
			connectedCallback() {
				load(this);
			}
		});
	}

	if (document.readyState === 'loading') {
		document.addEventListener('DOMContentLoaded', define);
	} else {
		define();
	}
})();
