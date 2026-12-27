import type { components } from '../api/schema'

export type LabelItem = components['schemas']['LabelItem']
export type ProgressResponse = components['schemas']['ProgressResponse']
export type Label = components['schemas']['Label']
export type LabelValue = components['schemas']['LabelCreateRequest']['label']
export type Severity = NonNullable<components['schemas']['LabelCreateRequest']['severity']>
export type SourceTypeFilter = NonNullable<LabelItem['source_type']>
export type LanguageFilter = NonNullable<LabelItem['language']>
