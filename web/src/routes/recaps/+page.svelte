<script lang="ts">
  import { Heading, LoadingSpinner, Text } from '@immich/ui';
  import { onMount } from 'svelte';
  import { type JobView } from '#lib/api.ts';
  import { t } from '#lib/i18n.svelte.ts';
  import { followJob } from '#lib/job.svelte.ts';
  import HealthStep from '#lib/recaps/HealthStep.svelte';
  import HistoryStep from '#lib/recaps/HistoryStep.svelte';
  import PeopleStep from '#lib/recaps/PeopleStep.svelte';
  import RunStep from '#lib/recaps/RunStep.svelte';
  import SchedulesStep from '#lib/recaps/SchedulesStep.svelte';
  import { jobPath, recaps, STEPS, type Health, type Partner, type RecapJobView, type RecapPerson, type Step } from '#lib/recaps/recapsApi.ts';
  import { post } from '#lib/api.ts';

  let step = $state<Step>('health');
  let health = $state<Health | null>(null);
  let people = $state<RecapPerson[]>([]);
  let partners = $state<Partner[]>([]);
  let jobs = $state<RecapJobView[]>([]);
  let loaded = $state(false);
  let loadFailed = $state(false);
  let job = $state<JobView | null>(null);
  let runProblem = $state('');
  let stop: (() => void) | undefined;

  async function load() {
    const [h, p, pa, j] = await Promise.all([
      recaps<Health>('GET', '/health'),
      recaps<RecapPerson[]>('GET', '/people'),
      recaps<Partner[]>('GET', '/partners'),
      recaps<RecapJobView[]>('GET', '/jobs'),
    ]);
    loadFailed = [h, p, j].some((answer) => answer.status !== 200);
    if (h.status === 200) health = h.body;
    if (p.status === 200) people = p.body;
    partners = pa.status === 200 ? pa.body : [];
    if (j.status === 200) jobs = j.body;
    loaded = true;
  }
  onMount(() => {
    void load();
    return () => stop?.();
  });

  function follow(started: JobView) {
    job = started;
    stop?.();
    stop = followJob(started.id, (update) => (job = update));
  }

  async function run(name: string, period: string | null, remake: boolean) {
    runProblem = '';
    step = 'run';
    const answer = await recaps<JobView & { job?: JobView }>('POST', `${jobPath(name)}/run`, { period, remake });
    if (answer.status === 202) follow(answer.body);
    else if (answer.status === 409) runProblem = t('Another run or the nightly automation is running. Try again when it has finished.');
    else if (answer.status === 422) runProblem = answer.detail || t('Nothing is due for this schedule.');
    else runProblem = answer.detail;
  }

  async function cancel() {
    if (job) job = (await post<JobView>(`/jobs/${encodeURIComponent(job.id)}/cancel`, {})).body;
  }
</script>

<svelte:head><title>{t('Recaps')} · Immich Memories</title></svelte:head>

<div class="flex flex-col gap-6">
  <div class="flex flex-col gap-1">
    <Heading size="large" tag="h1">{t('Recaps')}</Heading>
    <Text color="muted">{t('Monthly and yearly films, made on a schedule for you and the people you share with.')}</Text>
  </div>

  <div role="tablist" aria-label={t('Recap steps')} class="flex flex-wrap gap-2">
    {#each STEPS as item (item.id)}
      <button type="button" role="tab" id={`tab-${item.id}`} aria-selected={step === item.id} aria-controls="recap-panel"
        class={['rounded-full border px-4 py-1.5 text-sm', step === item.id ? 'border-primary bg-primary/10 font-medium' : 'border-gray-200 dark:border-gray-800']}
        onclick={() => (step = item.id)}>{item.title()}</button>
    {/each}
  </div>

  <div role="tabpanel" id="recap-panel" aria-labelledby={`tab-${step}`}>
    {#if !loaded}
      <LoadingSpinner />
    {:else}
      {#if loadFailed}<p role="alert" class="mb-4 text-sm text-danger">{t('Some recap information could not be loaded.')}</p>{/if}
      {#if step === 'health'}
        <HealthStep {health} />
      {:else if step === 'people'}
        <PeopleStep {people} {partners} {jobs} {health} onChanged={load} />
      {:else if step === 'schedules'}
        <SchedulesStep {people} {jobs} onChanged={load} />
      {:else if step === 'run'}
        <RunStep {jobs} {people} {job} problem={runProblem} onRun={run} onCancel={cancel} />
      {:else}
        <HistoryStep {people} {jobs} busy={job?.status === 'running'} onRemake={(name, period) => run(name, period, true)} />
      {/if}
    {/if}
  </div>
</div>
