/**
 * What a case needs before it is sent. Keys are the API's own names, so these
 * messages and the API's go to the same fields. The API checks everything again.
 */
import { z } from 'zod';

import { isRealText, notRealText, zodToFieldErrors } from './formErrors';

const dateString = z
	.union([z.literal(''), z.string().regex(/^\d{4}-\d{2}-\d{2}$/, 'Use YYYY-MM-DD.')])
	.optional();

/** `Person.Status` in the backend. */
const currentStatusEnum = z.enum([
	'detained',
	'disappeared',
	'restricted_movement',
	'released',
	'deceased',
	'unknown',
	'stateless',
	'rights_restricted',
	'ongoing_enforced_disappearance',
	'found_alive',
	'found_dead',
	'case_closed',
	'other',
]);

const medicalStatusEnum = z.enum([
	'unknown',
	'healthy',
	'health_concerns',
	'critical',
	'deceased',
]);

const genderEnum = z.enum(['M', 'F', 'O', 'U', '']);

const qualityTier = z.union([z.literal(1), z.literal(2), z.literal(3), z.null()]).optional();

const categoryIds = z.array(z.number().int().positive()).optional();

const aliasesField = z.union([z.string(), z.array(z.string())]).optional();

export const personWriteRequestSchema = z
	.object({
		name: z
			.string()
			.trim()
			.min(1, 'Name is required.')
			.min(2, 'Name needs at least 2 characters.')
			.max(255, 'Name is too long (max 255 characters).'),
		country: z
			.string()
			.trim()
			.min(1, 'Country is required.')
			.max(100, 'Country name is too long (max 100 characters).'),
		current_status: currentStatusEnum,
		medical_status: medicalStatusEnum,
		rough_location: z.string().trim().max(255, 'Rough location is too long (max 255 characters).'),
		precise_location: z.string().trim().max(500, 'Precise location is too long (max 500 characters).'),
		summary_narrative: z
			.string()
			.trim()
			.max(10_000, 'Summary is too long (max 10000 characters).'),
		ethnicity: z.string().trim().max(100, 'Ethnicity is too long (max 100 characters).'),
		gender: genderEnum.optional(),
		last_known_date: dateString,
		age_at_incident: z
			.number()
			.int('Enter an age between 0 and 150.')
			.min(0, 'Enter an age between 0 and 150.')
			.max(150, 'Enter an age between 0 and 150.')
			.optional(),
		// The form leaves blank optional fields out of the payload, so these
		// must accept a missing key.
		occupation: z.string().trim().max(255, 'Occupation is too long (max 255 characters).').optional(),
		legal_name: z.string().trim().max(255, 'Legal name is too long (max 255 characters).').optional(),
		aliases: aliasesField,
		quality_tier: qualityTier,
		medical_notes: z.string().trim().max(5000, 'Medical notes are too long (max 5000 characters).').optional(),
		authoritative_source: z.string().trim().max(255, 'Authoritative source is too long (max 255 characters).').optional(),
		authoritative_url: z
			.string()
			.trim()
			.refine(
				(v) => v === '' || /^https?:\/\//i.test(v),
				'URL must start with http:// or https://',
			)
			.optional(),
		is_published: z.boolean(),
		category_ids: categoryIds,
	})
	.superRefine((data, ctx) => {
		const summary = data.summary_narrative?.trim() ?? '';
		if (summary.length > 0 && !isRealText(summary)) {
			ctx.addIssue({
				code: 'custom',
				path: ['summary_narrative'],
				message: notRealText('Summary'),
			});
		}
	});

export type PersonWriteRequestInput = z.infer<typeof personWriteRequestSchema>;

export function validatePersonWriteRequest(
	payload: Record<string, unknown>,
):
	| { ok: true; data: PersonWriteRequestInput }
	| { ok: false; errors: Record<string, string> } {
	const result = personWriteRequestSchema.safeParse(payload);
	if (result.success) {
		return { ok: true, data: result.data };
	}
	return { ok: false, errors: zodToFieldErrors(result.error) };
}
