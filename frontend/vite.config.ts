import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

// The dev server passes API, sign-in and photo requests to a backend on this
// machine. VITE_API_PROXY_TARGET points it at another one. Do not use the
// live site for development: what you submit there becomes a real record.
const proxyTarget = process.env.VITE_API_PROXY_TARGET ?? 'http://127.0.0.1:8040';
const proxyIsHttps = proxyTarget.startsWith('https://');

export default defineConfig({
	plugins: [sveltekit()],
	server: {
		allowedHosts: ['demos.linkedtrust.us', 'localhost', '127.0.0.1', 'cases.raisethevoices.org'],
		proxy: {
			'/testimonies/api': {
				target: proxyTarget,
				changeOrigin: true,
				secure: proxyIsHttps,
				rewrite: (path) => path.replace(/^\/testimonies\/api/, '/api'),
			},
			'/testimonies/accounts/': {
				target: proxyTarget,
				changeOrigin: true,
				secure: proxyIsHttps,
				rewrite: (path) => path.replace(/^\/testimonies\/accounts/, '/accounts'),
			},
			// Public media — the profile photographs. nginx serves these
			// off disk in production and Django serves them in DEBUG, at
			// the bare /public-media/ path. The dev server proxies them
			// like the other app paths so the photograph is served from
			// the app's own origin: the card's export reads the image
			// into a canvas, and a cross-origin image taints it.
			'/testimonies/public-media/': {
				target: proxyTarget,
				changeOrigin: true,
				secure: proxyIsHttps,
				rewrite: (path) => path.replace(/^\/testimonies\/public-media/, '/public-media'),
			},
		},
	}
});
