export type FieldType = 'short_text' | 'long_text' | 'number' | 'mcq';

export interface CustomField {
  id: string;
  type: FieldType;
  label: string;
  required: boolean;
  options?: string[]; // Used only for MCQ
}
