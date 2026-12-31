/**
 * Client hooks.
 *
 * Errors stay on the visitor's computer. The site holds data about people at risk,
 * so nothing is sent to an outside error service.
 */
import type { HandleClientError } from '@sveltejs/kit';

export const handleError: HandleClientError = ({ error }) => {
	console.error(error);
};
