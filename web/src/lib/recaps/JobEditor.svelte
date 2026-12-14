<script lang="ts">
  import { Button, Text } from '@immich/ui';
  import { onMount } from 'svelte';
  import { t, tn } from '#lib/i18n.svelte.ts';
  import { card, day, field, jobPath, label, presetLabel, recaps, type RecapJob, type RecapPreview } from './recapsApi';

  let { job, saved, onSaved }: { job: RecapJob; saved: boolean; onSaved: () => void } = $props();

  // WHY: the parent keys this component on the saved job, so a fresh one is built when it changes.
  // svelte-ignore state_referenced_locally
  let draft = $state<RecapJob>({ ...job, orientations: [...job.orientations] });
  let preview = $state<RecapPreview | null>(null);
  let problem = $state('');
  let busy = $state(false);
  let done = $state(false);

  const beat = $derived(draft.beat_sync == null ? 'default' : draft.beat_sync ? 'on' : 'off');
  const ORIENTATIONS = [
    ['landscape', () => t('Landscape')],
    ['portrait', () => t('Portrait')],
  ] as const;

  // svelte-ignore state_referenced_locally
  const loadPreview = async (now = saved) => {
    if (!now) return;
    const answer = await recaps<RecapPreview>('GET', `${jobPath(job.name)}/preview`);
    preview = answer.status === 200 ? answer.body : null;
  };
  onMount(() => void loadPreview());

  const CARD_KINDS = [
    ['totals', () => t('Photo count')],
    ['people', () => t('Most photographed')],
    ['places', () => t('Favourite places')],
    ['streak', () => t('Longest streak')],
    ['busiest', () => t('Busiest day or month')],
  ] as const;

  // WHY: unset means every card, so ticking all of them is stored as unset.
  function toggleCard(value: (typeof CARD_KINDS)[number][0], on: boolean) {
    const chosen = draft.recap_card_kinds?.length ? draft.recap_card_kinds : CARD_KINDS.map(([kind]) => kind);
    const next = CARD_KINDS.map(([kind]) => kind).filter((kind) => (kind === value ? on : chosen.includes(kind)));
    draft.recap_card_kinds = next.length === CARD_KINDS.length || next.length === 0 ? null : next;
  }

  function toggleOrientation(value: 'landscape' | 'portrait', on: boolean) {
    draft.orientations = on ? [...draft.orientations.filter((o) => o !== value), value] : draft.orientations.filter((o) => o !== value);
  }

  async function save() {
    busy = true;
    problem = '';
    done = false;
    const answer = await recaps<unknown>('PUT', jobPath(draft.name), draft);
    busy = false;
    if (answer.status === 200) {
      done = true;
      onSaved();
      await loadPreview(true);
    } else problem = answer.detail;
  }
</script>

<section class={card} aria-label={presetLabel(draft.preset)} data-job={draft.name}>
  <h3 class="font-semibold">{presetLabel(draft.preset)}</h3>
  <label class="flex items-center gap-2 text-sm"><input type="checkbox" bind:checked={draft.enabled} />{t('Make this recap automatically')}</label>
  <fieldset class="flex flex-wrap gap-4 text-sm">
    <legend class="mb-1 font-medium">{t('Orientations')}</legend>
    {#each ORIENTATIONS as [value, name] (value)}
      <label class="flex items-center gap-2">
        <input type="checkbox" checked={draft.orientations.includes(value)} onchange={(event) => toggleOrientation(value, event.currentTarget.checked)} />{name()}
      </label>
    {/each}
  </fieldset>
  {#if draft.preset === 'on-this-day'}
    <label class={label}>{t('Minimum pictures that day')}
      <input class={field} type="number" min="1" bind:value={draft.min_pictures} />
      <span class="text-xs font-normal text-gray-600 dark:text-gray-400">{t("A film is made when an earlier year has at least this many pictures on today's date.")}</span>
    </label>
  {:else}
    <label class="flex items-center gap-2 text-sm"><input type="checkbox" bind:checked={draft.recap_cards} />{t('Add recap cards')}</label>
  {/if}
  {#if draft.preset !== 'on-this-day' && draft.recap_cards}
    <fieldset class="flex flex-wrap gap-4 text-sm">
      <legend class="mb-1 font-medium">{t('Cards to add')}</legend>
      {#each CARD_KINDS as [value, name] (value)}
        <label class="flex items-center gap-2">
          <input type="checkbox" checked={!draft.recap_card_kinds?.length || draft.recap_card_kinds.includes(value)} onchange={(event) => toggleCard(value, event.currentTarget.checked)} />{name()}
        </label>
      {/each}
    </fieldset>
  {/if}
  <label class={label}>{t('Cut to the beat')}
    <select class={field} value={beat} onchange={(event) => {
      const value = event.currentTarget.value;
      draft.beat_sync = value === 'default' ? null : value === 'on';
    }}>
      <option value="default">{t('Default')}</option>
      <option value="on">{t('On')}</option>
      <option value="off">{t('Off')}</option>
    </select>
  </label>
  <label class={label}>{t('Album name')}
    <input class={field} bind:value={draft.album} />
    <span class="text-xs font-normal text-gray-600 dark:text-gray-400">{draft.preset === 'monthly-recap' ? t('Use {period}, {year}, {month} and {month_name} in the name.') : t('Use {period} and {year} in the name.')}</span>
  </label>
  {#if preview}
    <div data-testid="job-preview">
      {#if preview.next_run}
        <Text size="small">{t('Next film: {date} for {period}', { date: day(preview.next_run), period: preview.period ?? '' })}</Text>
      {/if}
      <Text size="small" color="muted">{tn('{n} recap already made', '{n} recaps already made', preview.already_made.length)}</Text>
    </div>
  {/if}
  <div class="flex items-center gap-3">
    <Button disabled={busy || draft.orientations.length === 0} onclick={save}>{t('Save')}</Button>
    {#if done}<span role="status" class="text-sm">{t('Saved.')}</span>{/if}
  </div>
  {#if problem}<p role="alert" class="text-sm text-danger">{problem}</p>{/if}
</section>
