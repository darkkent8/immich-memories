<script lang="ts">
  import { t } from '#lib/i18n.svelte.ts';
  import JobEditor from './JobEditor.svelte';
  import { draftJob, jobsOf, type RecapJobView, type RecapPerson } from './recapsApi';

  let { people, jobs, onChanged }: { people: RecapPerson[]; jobs: RecapJobView[]; onChanged: () => void } = $props();

  const PRESETS = ['monthly-recap', 'yearly-recap', 'weekly-recap', 'on-this-day'] as const;
</script>

<div class="flex flex-col gap-6" data-testid="recap-schedules">
  {#each people as person (person.id)}
    {@const mine = jobsOf(person, jobs)}
    <section class="flex flex-col gap-3" aria-labelledby={`schedule-${person.id}`}>
      <h2 id={`schedule-${person.id}`} class="text-lg font-semibold">{person.label}</h2>
      <div class="grid gap-4 md:grid-cols-2">
        {#each PRESETS as preset (preset)}
          {@const existing = mine.find((view) => view.job.preset === preset)}
          <JobEditor job={existing?.job ?? draftJob(person, preset, jobs)} saved={!!existing} onSaved={onChanged} />
        {/each}
      </div>
    </section>
  {/each}
</div>
