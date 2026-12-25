import { describe, expect, it } from 'vitest';

import fields from './disappearanceFields.json';
import {
	fieldOrder,
	gibberishMessage,
	isGibberish,
	nameAndPlaceFields,
	validateDisappearanceForm as validate,
} from './disappearanceForm';

const future = () => {
	const d = new Date();
	d.setDate(d.getDate() + 2);
	return d.toISOString().slice(0, 10);
};

describe('valid answers', () => {
	it('an empty, partly filled or full file has no errors', () => {
		expect(validate({})).toEqual({});
		expect(validate({ given_names: 'Ali', age: null, disappearance_date: '' })).toEqual({});
		expect(
			validate({
				given_names: 'Ali',
				date_of_birth: '1990-01-01',
				age: 30,
				id_issue_date: '2010-05-05',
				disappearance_date: '2020-01-02',
				perpetrator_type: 'state',
				gender: 'F',
				seen_after: '',
			}),
		).toEqual({});
	});

	it('missing answers are never an error here', () => {
		expect(validate({ given_names: '', disappearance_place: '', submitter_contact: '' })).toEqual({});
	});

	it('allows the extremes: age 0 and 120, today, a text at its limit', () => {
		const today = new Date();
		const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
		expect(validate({ age: 0 })).toEqual({});
		expect(validate({ age: 120 })).toEqual({});
		expect(validate({ disappearance_date: iso })).toEqual({});
		expect(validate({ given_names: 'a b'.repeat(1).padEnd(fields.limits.given_names, 'x') })).toEqual({});
	});
});

describe('wrong values', () => {
	it('text over its limit, named by box', () => {
		const errors = validate({ given_names: 'x'.repeat(256), id_number: '1'.repeat(101), address: 'y'.repeat(501) });
		expect(Object.keys(errors).sort()).toEqual(['address', 'given_names', 'id_number']);
		expect(errors.id_number).toMatch(/100/);
	});

	it('counts the limit after trimming, like the backend', () => {
		expect(validate({ given_names: `  ${'ab'.repeat(127)}c  ` })).toEqual({});
	});

	it('a choice that is not in the list', () => {
		const errors = validate({ perpetrator_type: 'aliens', gender: 'X', seen_after: 'maybe' });
		expect(Object.keys(errors).sort()).toEqual(['gender', 'perpetrator_type', 'seen_after']);
	});

	it('every listed choice is accepted', () => {
		for (const [field, values] of Object.entries(fields.choices)) {
			for (const value of values) expect(validate({ [field]: value })).toEqual({});
		}
	});

	it('a date that is not real, or is in the future', () => {
		for (const field of ['disappearance_date', 'date_of_birth', 'id_issue_date', 'consent_date']) {
			expect(validate({ [field]: '2020-02-30' })[field]).toMatch(/not a real date/);
			expect(validate({ [field]: '2020-13-01' })[field]).toMatch(/not a real date/);
			expect(validate({ [field]: 'tomorrow' })[field]).toMatch(/not a real date/);
			expect(validate({ [field]: future() })[field]).toMatch(/future/);
		}
	});

	it('age must be a whole number from 0 to 120', () => {
		for (const bad of [-1, 121, 1.5, 999]) expect(validate({ age: bad }).age).toMatch(/0 to 120/);
		for (const good of [0, 1, 120, null, '']) expect(validate({ age: good })).toEqual({});
	});

	it('date of birth after the day they disappeared is an error on the date of birth', () => {
		const errors = validate({ date_of_birth: '2021-01-01', disappearance_date: '2020-01-02' });
		expect(errors.date_of_birth).toMatch(/after the day they disappeared/);
		expect(errors.disappearance_date).toBeUndefined();
	});

	it('the same day is fine', () => {
		expect(validate({ date_of_birth: '2020-01-02', disappearance_date: '2020-01-02' })).toEqual({});
	});

	it('identity document issued before the birth', () => {
		const errors = validate({ date_of_birth: '1990-01-01', id_issue_date: '1989-12-31' });
		expect(errors.id_issue_date).toMatch(/before the date of birth/);
	});

	it('date order is still checked when another box is wrong', () => {
		const errors = validate({
			given_names: '?????',
			age: 500,
			date_of_birth: '2021-01-01',
			disappearance_date: '2020-01-02',
		});
		expect(Object.keys(errors).sort()).toEqual(['age', 'date_of_birth', 'given_names']);
	});

	it('gives one message per box, the first problem', () => {
		const errors = validate({ date_of_birth: future(), disappearance_date: '2020-01-01' });
		expect(errors.date_of_birth).toMatch(/future/);
	});
});

describe('gibberish in names and places only', () => {
	it('rejects symbols only and one repeated character', () => {
		for (const field of nameAndPlaceFields) {
			expect(validate({ [field]: '???' })[field]).toBe(gibberishMessage);
			expect(validate({ [field]: ' - - ' })[field]).toBe(gibberishMessage);
			expect(validate({ [field]: 'aaaaa' })[field]).toBe(gibberishMessage);
			expect(validate({ [field]: '٠٠٠٠٠' })[field]).toBe(gibberishMessage);
		}
	});

	it('keeps real names: one word, Arabic, Urdu, apostrophes, hyphens, other scripts', () => {
		for (const name of [
			'Ali', 'A', 'محمد', 'عبد الرحمن', 'محمّد', 'محمد علی', 'ناصر خان', "O'Brien", 'Jean-Luc',
			'Zoë', '李明', 'Smith & Sons', 'Aaaa', 'Al-Hajj 2', '12 Main st',
		]) {
			expect(isGibberish(name), name).toBe(false);
			expect(validate({ given_names: name, place_of_birth: name })).toEqual({});
		}
	});

	it('does not judge boxes that are not names or places', () => {
		expect(validate({ circumstances: '?????', occupation: 'aaaaa', internal_notes: '-----' })).toEqual({});
	});

	it('empty is not gibberish', () => {
		expect(isGibberish('')).toBe(false);
		expect(isGibberish('   ')).toBe(false);
	});
});

describe('box list', () => {
	it('fieldOrder covers every box the backend lists, once', () => {
		const known = new Set([...Object.keys(fields.limits), ...Object.keys(fields.choices)]);
		for (const field of known) expect(fieldOrder, field).toContain(field);
		expect(new Set(fieldOrder).size).toBe(fieldOrder.length);
	});

	it('every name and place box exists on the page', () => {
		for (const field of nameAndPlaceFields) expect(fieldOrder).toContain(field);
	});
});
