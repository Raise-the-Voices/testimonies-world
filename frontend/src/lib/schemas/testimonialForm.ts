/**
 * What a testimonial needs before it is sent. Keys are the API's own names, so
 * these messages and the API's go to the same fields.
 */
import { z } from 'zod';
import { isRealText, notRealText, zodToFieldErrors } from './formErrors';
import {
	TestimonialSourceVisibilityEnum,
	TestimonialLocationVisibilityEnum,
} from '$lib/api/generated/endpoints.schemas';

const sourceVisibilityEnum = z.enum(
	Object.values(TestimonialSourceVisibilityEnum) as [
		'public_named',
		'public_anonymous',
		'hidden',
	],
);

const locationVisibilityEnum = z.enum(
	Object.values(TestimonialLocationVisibilityEnum) as [
		'public_precise',
		'public_region',
		'public_country',
		'hidden',
	],
);

const newTestimonialSchema = z
	.object({
		title: z
			.string()
			.trim()
			.min(1, 'Title is required.')
			.min(
				5,
				'Title needs at least 5 characters.',
			),
		country: z
			.string()
			.trim()
			.min(1, 'Country is required.')
			.min(2, 'Country needs at least 2 characters.'),
		region: z.string().trim(),
		incident_date: z.string().nullable(),
		language: z.string(),
		summary: z
			.string()
			.trim()
			.min(1, 'Summary is required for readers.')
			.min(
				20,
				'Summary needs at least 20 characters.',
			)
			.refine(isRealText, { message: notRealText('Summary') }),
		narrative: z
			.string()
			.trim()
			.min(1, 'Narrative is required.')
			.min(
				50,
				'Narrative needs at least 50 characters.',
			)
			.refine(isRealText, { message: notRealText('Narrative') }),
		outcome: z.string().trim(),
		verification_level: z.string().optional(),
		source_visibility: sourceVisibilityEnum,
		public_source_label: z.string().trim(),
		location_visibility: locationVisibilityEnum,
		family_protected: z.boolean(),
		contact_protected: z.boolean(),
		person: z.number().int().positive().nullable().optional(),
	})
	.superRefine((data, ctx) => {
		// Cross-field rule: when the source is shown to readers (i.e.
		// anything other than 'hidden'), the public label needs to
		// describe their role.
		if (
			data.source_visibility !== 'hidden' &&
			data.public_source_label.length < 3
		) {
			ctx.addIssue({
				code: 'custom',
				path: ['public_source_label'],
				message:
					'Describe the source for readers, for example “Family member”.',
			});
		}
	});

export type NewTestimonialInput = z.infer<typeof newTestimonialSchema>;

/** The first message for each field that needs attention. */
export function testimonialProblems(form: NewTestimonialInput): Record<string, string> {
	const result = newTestimonialSchema.safeParse(form);
	return result.success ? {} : zodToFieldErrors(result.error);
}
