import { describe, expect, it } from 'vitest';
import { sanitizeText } from './sanitize';

describe('sanitizeText', () => {
	it('keeps the text exactly as it was typed', () => {
		for (const text of ['Salt & Pepper <3', 'She said "no"', "O'Brien", 'سطر أول\nسطر ثان'])
			expect(sanitizeText(text)).toBe(text);
	});

	it('turns a missing value into an empty string', () => {
		expect(sanitizeText(null)).toBe('');
		expect(sanitizeText(undefined)).toBe('');
	});
});
