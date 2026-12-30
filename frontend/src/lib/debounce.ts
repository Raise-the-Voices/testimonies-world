export type Debounced<Args extends unknown[]> = ((...args: Args) => void) & {
	/** Drop the pending call, for example when the page closes. */
	cancel: () => void;
};

/** Call `fn` only after `delay` ms without another call. */
export function debounce<Args extends unknown[]>(fn: (...args: Args) => void, delay: number): Debounced<Args> {
	let timer: ReturnType<typeof setTimeout> | undefined;
	const wrapped = (...args: Args) => {
		clearTimeout(timer);
		timer = setTimeout(() => fn(...args), delay);
	};
	return Object.assign(wrapped, { cancel: () => clearTimeout(timer) });
}
