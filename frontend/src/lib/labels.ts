/** Names of the fixed choices the API accepts, shared by every form and list. */
import type {
	CaseworkActionType,
	CaseworkStatus,
	ContactRole,
	MedicalStatus,
	SourceType,
	Visibility,
} from './types';

export const sourceTypeLabels: Record<SourceType, string> = {
	firsthand: 'Firsthand',
	secondhand: 'Secondhand',
	news: 'News report',
	document: 'Document',
};

export const sourceTypeHelp: Record<SourceType, string> = {
	firsthand: 'From someone who witnessed or lived through the event.',
	secondhand: 'From someone close to the event: family, a neighbour, a colleague.',
	news: 'From a media report. Name the outlet in the source attribution.',
	document: 'From an official document, a court filing or an organization’s report.',
};

/** What each visibility means for readers. The API enforces it. */
export const visibilityLabels: Record<Visibility, string> = {
	restricted: 'Restricted: volunteers, advocates and admins',
	public: 'Public: anyone can see it',
	sensitive: 'Sensitive: advocates and admins only',
};

export const visibilitiesFor = (canMarkSensitive: boolean): Visibility[] =>
	canMarkSensitive ? ['restricted', 'public', 'sensitive'] : ['restricted', 'public'];

export const medicalStatusLabels: Record<MedicalStatus, string> = {
	unknown: 'Unknown',
	healthy: 'Healthy',
	health_concerns: 'Health concerns',
	critical: 'Critical',
	deceased: 'Deceased',
};

export const genderLabels: Record<string, string> = {
	M: 'Male',
	F: 'Female',
	O: 'Other',
	U: 'Unknown',
};

export const caseworkActionLabels: Record<CaseworkActionType, string> = {
	outreach: 'Outreach',
	legal_filing: 'Legal filing',
	media: 'Media',
	advocacy: 'Advocacy',
	investigation: 'Investigation',
	other: 'Other',
};

export const caseworkStatusLabels: Record<CaseworkStatus, string> = {
	open: 'Open',
	in_progress: 'In progress',
	done: 'Done',
};

export const contactRoleLabels: Record<ContactRole, string> = {
	family: 'Family',
	advocate: 'Advocate',
	lawyer: 'Lawyer',
	official: 'Official',
	journalist: 'Journalist',
	reporter: 'Reporter',
	other: 'Other',
};
