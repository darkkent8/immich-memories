<script lang="ts">
  import { Button, Text } from '@immich/ui';
  import type { JobView } from '#lib/api.ts';
  import JobPanel from '#lib/JobPanel.svelte';
  import { t } from '#lib/i18n.svelte.ts';
  import { card, field, label, recaps, jobTitle, type HistoryEntry, type RecapJobView, type RecapPerson } from './recapsApi';

  let { jobs, people, job, problem, onRun, onCancel }: {
    jobs: RecapJobView[];
    people: RecapPerson[];
    job: JobView | null;
    problem: string;
    onRun: (name: string, period: string | null, remake: boolean) => void;
    onCancel: () => void;
  } = $props();

  const PLACEHOLDERS = { 'monthly-recap': 'YYYY-MM', 'yearly-recap': 'YYYY', 'weekly-recap': 'YYYY-Www', 'on-this-day': 'YYYY-MM-DD' } as const;
  let periods = $state<Record<string, string>>({});
  let remakes = $state<Record<string, boolean>>({});
  let albumUrl = $state('');
  let running = $derived(job?.status === 'running');

  // The finished film's album: the history row of the run that just ended.
  $effect(() => {
    albumUrl = '';
    const finished = job?.status === 'succeeded' ? job : null;
    if (!finished) return;
    void recaps<HistoryEntry[]>('GET', '/history').then((answer) => {
      const rows = answer.status === 200 ? answer.body : [];
      const row = rows.find((entry) => entry.run_id === finished.result_run_id) ?? rows.find((entry) => entry.album_url);
      albumUrl = row?.album_url ?? '';
    });
  });
</script>

<div class="flex flex-col gap-4" data-testid="recap-run">
  {#if problem}<p role="alert" class="text-sm text-danger" data-testid="run-problem">{problem}</p>{/if}
  {#if jobs.length === 0}<Text color="muted">{t('Set up a schedule first.')}</Text>{/if}
  <div class="grid gap-4 md:grid-cols-2">
    {#each jobs as view (view.job.name)}
      <section class={card} aria-label={jobTitle(view.job.name, people, jobs)} data-job={view.job.name}>
        <h2 class="font-semibold" title={view.job.name}>{jobTitle(view.job.name, people, jobs)}</h2>
        <label class={label}>{t('Period (optional)')}
          <input class={field} placeholder={PLACEHOLDERS[view.job.preset]} bind:value={periods[view.job.name]} />
        </label>
        <label class="flex items-center gap-2 text-sm"><input type="checkbox" bind:checked={remakes[view.job.name]} />{t('Remake')}</label>
        <div class="flex flex-wrap gap-2">
          <Button disabled={running} onclick={() => onRun(view.job.name, periods[view.job.name]?.trim() || null, !!remakes[view.job.name])}>{t('Run')}</Button>
          {#if view.job.preset === 'weekly-recap'}
            <Button disabled={running} onclick={() => onRun(view.job.name, 'this-week', !!remakes[view.job.name])}>{t('Run this week')}</Button>
          {/if}
        </div>
      </section>
    {/each}
  </div>
  {#if job}
    <JobPanel {job} {onCancel} />
    {#if albumUrl}
      <a class="text-primary underline" href={albumUrl} target="_blank" rel="noopener noreferrer" data-testid="album-link">{t('Open the album in Immich')}</a>
    {/if}
  {/if}
</div>
