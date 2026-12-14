<script lang="ts">
  import { Button, Text } from '@immich/ui';
  import { t } from '#lib/i18n.svelte.ts';
  import { field, label, jobName, recaps, type Health, type Partner, type RecapJob, type RecapJobView, type RecapPerson } from './recapsApi';

  let { partners, people, jobs, health, onSaved }: { partners: Partner[]; people: RecapPerson[]; jobs: RecapJobView[]; health: Health | null; onSaved: () => void } = $props();

  let chosen = $state('');
  let busy = $state(false);
  let problem = $state('');

  // A partner who already has a job is on the Schedules step; offering them again would only add a twin.
  const free = $derived(partners.filter((p) => !jobs.some((view) => view.job.partner_user_id === p.user_id)));
  const partner = $derived(free.find((p) => p.user_id === chosen));
  const missingShare = $derived(health?.immich.missing_share ?? []);

  // A partner is a person with a schedule: the first one is created here, monthly and off until it is looked at.
  async function add() {
    if (!partner) return;
    busy = true;
    problem = '';
    const asPerson = people.find((p) => p.id === `partner:${partner.user_id}`) ?? { id: `partner:${partner.user_id}`, label: partner.name, route: 'partner' as const, has_key: false, key_source: null, jobs: [] };
    const job: RecapJob = {
      name: jobName({ ...asPerson, label: partner.name }, 'monthly-recap', jobs),
      preset: 'monthly-recap',
      enabled: false,
      orientations: ['landscape'],
      recap_cards: true,
      min_pictures: 30,
      album: t("{name}'s Recaps {period}", { name: partner.name, period: '{period}' }),
      upload: true,
      account: 'primary',
      partner_user_id: partner.user_id,
    };
    const answer = await recaps<unknown>('PUT', `/jobs/${encodeURIComponent(job.name)}`, job);
    busy = false;
    if (answer.status === 200) onSaved();
    else problem = answer.detail;
  }
</script>

<div class="flex flex-col gap-3" data-testid="partner-form">
  <Text size="small">
    {t('They need no key. They share their whole library with you in Immich (Account settings, Partner sharing) and you turn on "Show in timeline" for them. The film is made on your account from their photos only, and the album is shared with them as a viewer.')}
  </Text>
  {#if missingShare.length}
    <Text size="small" color="warning">{t('Your key is missing sharing permissions: {list}', { list: missingShare.join(', ') })}</Text>
  {/if}
  {#if free.length === 0}
    <Text size="small" color="muted">{t('Nobody shares their library with you yet.')}</Text>
  {:else}
    <label class={label}>{t('Partner')}
      <select class={field} bind:value={chosen}>
        <option value="">{t('Choose a partner')}</option>
        {#each free as p (p.user_id)}<option value={p.user_id}>{p.name} ({p.email})</option>{/each}
      </select>
    </label>
    {#if partner && !partner.in_timeline}
      <p role="alert" class="text-sm text-warning" data-testid="partner-timeline-warning">
        {t('Turn on "Show in timeline" for {name} in Immich, or the film will come out empty.', { name: partner.name })}
      </p>
    {/if}
    <div><Button disabled={!partner || busy} onclick={add}>{t('Add partner')}</Button></div>
  {/if}
  {#if problem}<p role="alert" class="text-sm text-danger">{problem}</p>{/if}
</div>
