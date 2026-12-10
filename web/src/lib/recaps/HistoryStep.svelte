<script lang="ts">
  import { Button, Text } from '@immich/ui';
  import { t } from '#lib/i18n.svelte.ts';
  import { day, field, jobTitle, label, recaps, type HistoryEntry, type RecapJobView, type RecapPerson } from './recapsApi';

  let { people, jobs, busy, onRemake }: { people: RecapPerson[]; jobs: RecapJobView[]; busy: boolean; onRemake: (job: string, period: string) => void } = $props();

  let person = $state('');
  let rows = $state<HistoryEntry[]>([]);
  let failed = $state(false);

  $effect(() => {
    const asked = person;
    void recaps<HistoryEntry[]>('GET', `/history${asked ? `?person=${encodeURIComponent(asked)}` : ''}`).then((answer) => {
      if (asked !== person) return;
      failed = answer.status !== 200;
      rows = failed ? [] : answer.body;
    });
  });

  const orientation = (value: string | null) => (value === 'portrait' ? t('Portrait') : value === 'landscape' ? t('Landscape') : (value ?? ''));
</script>

<div class="flex flex-col gap-4" data-testid="recap-history">
  <label class={label}>{t('Person')}
    <select class="{field} max-w-xs" bind:value={person}>
      <option value="">{t('Everyone')}</option>
      {#each people as p (p.id)}<option value={p.id}>{p.label}</option>{/each}
    </select>
  </label>
  {#if failed}<p role="alert" class="text-sm text-danger">{t('The history could not be loaded.')}</p>{/if}
  {#if rows.length === 0 && !failed}
    <Text color="muted">{t('No recaps made yet.')}</Text>
  {:else}
    <div class="overflow-x-auto">
      <table class="w-full text-left text-sm">
        <thead>
          <tr class="border-b border-gray-200 dark:border-gray-800">
            <th class="p-2">{t('Person')}</th><th class="p-2">{t('Recap')}</th><th class="p-2">{t('Period')}</th><th class="p-2">{t('Orientation')}</th>
            <th class="p-2">{t('Status')}</th><th class="p-2">{t('Date')}</th><th class="p-2">{t('Album')}</th><th class="p-2"></th>
          </tr>
        </thead>
        <tbody>
          {#each rows as row (row.run_id)}
            <tr class="border-b border-gray-100 dark:border-gray-900">
              <td class="p-2">{people.find((p) => p.id === row.person)?.label ?? row.person}</td>
              <td class="p-2" title={row.job ?? ''}>{row.job ? jobTitle(row.job, people, jobs) : ''}</td>
              <td class="p-2">{row.period ?? ''}</td>
              <td class="p-2">{orientation(row.orientation)}</td>
              <td class="p-2">{row.status}</td>
              <td class="p-2">{day(row.completed_at)}</td>
              <td class="p-2">
                {#if row.album_url}<a class="text-primary underline" href={row.album_url} target="_blank" rel="noopener noreferrer">{row.album ?? t('Open')}</a>{:else}{row.album ?? ''}{/if}
              </td>
              <td class="p-2">
                {#if row.job && row.period}
                  <Button size="small" variant="outline" disabled={busy} onclick={() => onRemake(row.job ?? '', row.period ?? '')} aria-label={t('Remake {period}', { period: row.period })}>{t('Remake')}</Button>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</div>
