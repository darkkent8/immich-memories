import type { components } from '../api-types';
import { goto } from '$app/navigation';
import { t } from '../i18n.svelte';

type Schemas = components['schemas'];
export type Health = Schemas['RecapHealth'];
export type Partner = Schemas['Partner'];
export type RecapPerson = Schemas['RecapPerson'];
export type RecapJob = Schemas['RecapJobConfig'];
export type RecapJobView = Schemas['RecapJobView'];
export type RecapPreview = Schemas['RecapPreview'];
export type HistoryEntry = Schemas['RecapHistoryEntry'];
export type AccountTestResult = Schemas['AccountTestResult'];

export type Step = 'health' | 'people' | 'schedules' | 'run' | 'history';
export const STEPS: { id: Step; title: () => string }[] = [
  { id: 'health', title: () => t('Health') },
  { id: 'people', title: () => t('People') },
  { id: 'schedules', title: () => t('Schedules') },
  { id: 'run', title: () => t('Run now') },
  { id: 'history', title: () => t('History') },
];

export const MOODS = ['happy', 'calm', 'energetic', 'tender', 'nostalgic'] as const;

export const field = 'rounded-lg border border-gray-300 bg-light px-3 py-2 dark:border-gray-700';
export const label = 'flex flex-col gap-1 text-sm font-medium';
export const card = 'flex flex-col gap-3 rounded-xl border border-gray-200 p-4 dark:border-gray-800';

export interface Answer<T> {
  status: number;
  body: T;
  detail: string;
}

/** Any verb against /api/v1/recaps; the answer carries the server's `detail` for the page to show. */
export async function recaps<T>(method: string, path: string, body?: unknown): Promise<Answer<T>> {
  const response = await fetch(`/api/v1/recaps${path}`, {
    method,
    headers: { accept: 'application/json', ...(body === undefined ? {} : { 'content-type': 'application/json' }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 401) await goto('/app/login', { replace: true });
  const parsed = await response.json().catch(() => null);
  const detail = typeof parsed?.detail === 'string' ? parsed.detail : response.ok ? '' : `${response.status} ${response.statusText}`;
  return { status: response.status, body: parsed as T, detail };
}

export const accountPath = (name: string) => `/accounts/${encodeURIComponent(name)}`;
export const jobPath = (name: string) => `/jobs/${encodeURIComponent(name)}`;

const SUFFIX = { 'monthly-recap': 'monthly', 'yearly-recap': 'yearly', 'weekly-recap': 'weekly', 'on-this-day': 'on-this-day' } as const;
const slug = (text: string) => text.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

/**
 * The name a person's recap jobs are saved under, as CLI and logs show it: their name, not an id.
 * A person who already has a job keeps its base, so monthly and yearly stay a pair.
 */
export function jobName(person: RecapPerson, preset: RecapJob['preset'], jobs: RecapJobView[]): string {
  const own = jobsOf(person, jobs)[0]?.job.name.replace(/-(monthly|yearly|weekly|on-this-day)$/, '');
  const taken = new Set(jobs.map((view) => view.job.name));
  // Only a partner is named by their display name; the primary and an account already have a name.
  const named = person.id.startsWith('partner:') ? slug(person.label) : slug(person.id);
  const start = own ?? (named || `partner-${person.id.replace(/^partner:/, '').slice(0, 8)}`);
  let base = start;
  for (let n = 2; !own && Object.values(SUFFIX).some((suffix) => taken.has(`${base}-${suffix}`)); n += 1) base = `${start}-${n}`;
  return `${base}-${SUFFIX[preset]}`;
}

/** "Sam · Monthly": what a job is called wherever a person reads it. */
export function jobTitle(name: string, people: RecapPerson[], jobs: RecapJobView[]): string {
  const view = jobs.find((v) => v.job.name === name);
  if (!view) return name;
  const owner = people.find((person) => jobsOf(person, [view]).length > 0);
  return `${owner?.label ?? name} · ${presetLabel(view.job.preset)}`;
}

export const presetLabel = (preset: RecapJob['preset']) =>
  ({ 'monthly-recap': t('Monthly'), 'yearly-recap': t('Yearly'), 'weekly-recap': t('Weekly'), 'on-this-day': t('On this day') })[preset];

export function day(value: string | null): string {
  if (!value) return '';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleDateString(undefined, { dateStyle: 'medium' });
}

/** The jobs a person's recaps run under: the primary, an account's own key, or a partner's photos. */
export function jobsOf(person: RecapPerson, jobs: RecapJobView[]): RecapJobView[] {
  return jobs.filter(({ job }) => {
    if (person.id === 'primary') return job.account === 'primary' && !job.partner_user_id;
    if (person.id.startsWith('partner:')) return job.partner_user_id === person.id.slice('partner:'.length);
    return job.account === person.id && !job.partner_user_id;
  });
}

/** A new, switched-off schedule for a person, named and worded the way the default film is. */
export function draftJob(person: RecapPerson, preset: RecapJob['preset'], jobs: RecapJobView[]): RecapJob {
  const partner = person.id.startsWith('partner:') ? person.id.slice('partner:'.length) : null;
  return {
    name: jobName(person, preset, jobs),
    preset,
    enabled: false,
    orientations: ['landscape'],
    recap_cards: true,
    min_pictures: 30,
    beat_sync: null,
    album: partner ? t("{name}'s Recaps {period}", { name: person.label, period: '{period}' }) : t('Recaps {period}', { period: '{period}' }),
    upload: true,
    account: partner ? 'primary' : person.id,
    partner_user_id: partner,
  };
}
