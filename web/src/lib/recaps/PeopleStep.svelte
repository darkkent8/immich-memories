<script lang="ts">
  import { Button, Text } from '@immich/ui';
  import { t } from '#lib/i18n.svelte.ts';
  import OwnKeyForm from './OwnKeyForm.svelte';
  import PartnerForm from './PartnerForm.svelte';
  import { accountPath, card, recaps, type Health, jobTitle, type Partner, type RecapJobView, type RecapPerson } from './recapsApi';

  let { people, partners, jobs, health, onChanged }: { people: RecapPerson[]; partners: Partner[]; jobs: RecapJobView[]; health: Health | null; onChanged: () => void } = $props();

  let route = $state<'own' | 'partner' | null>(null);
  let problem = $state('');

  const routeLabel = (person: RecapPerson) =>
    person.route === 'primary' ? t('Your own library') : person.route === 'own_key' ? t('Their own Immich key') : t('Partner sharing');
  const sourceLabel = (source: RecapPerson['key_source']) =>
    source === 'env' ? t('set in the app environment') : source === 'config' ? t('set in the config file') : source === 'store' ? t('stored encrypted in the app') : '';

  async function remove(person: RecapPerson) {
    problem = '';
    const answer = await recaps<unknown>('DELETE', accountPath(person.id));
    if (answer.status === 204) onChanged();
    else problem = answer.detail;
  }
  const saved = () => {
    route = null;
    onChanged();
  };
</script>

<div class="flex flex-col gap-4" data-testid="recap-people">
  <ul class="flex flex-col gap-2">
    {#each people as person (person.id)}
      <li class="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-gray-200 px-4 py-3 dark:border-gray-800" data-person={person.id}>
        <div class="flex flex-col">
          <span class="font-medium">{person.label}</span>
          <Text size="small" color="muted">
            {routeLabel(person)}{#if person.route === 'own_key'} · {person.has_key ? t('key present') : t('no key yet')} {sourceLabel(person.key_source) ? `(${sourceLabel(person.key_source)})` : ''}{/if}
            · {person.jobs.length ? person.jobs.map((name) => jobTitle(name, people, jobs)).join(', ') : t('no schedule yet')}
          </Text>
        </div>
        {#if person.route === 'own_key' && person.key_source === 'store'}
          <Button size="small" variant="outline" color="danger" onclick={() => remove(person)} aria-label={t('Remove {name}', { name: person.label })}>{t('Remove')}</Button>
        {/if}
      </li>
    {/each}
  </ul>
  {#if problem}<p role="alert" class="text-sm text-danger">{problem}</p>{/if}

  <div class="flex gap-2" role="group" aria-label={t('Add a person')}>
    <Button variant={route === 'own' ? 'filled' : 'outline'} onclick={() => (route = route === 'own' ? null : 'own')}>{t('Add a person with their own Immich key')}</Button>
    <Button variant={route === 'partner' ? 'filled' : 'outline'} onclick={() => (route = route === 'partner' ? null : 'partner')}>{t('Add a partner who shares their library')}</Button>
  </div>
  {#if route}
    <section class={card} aria-label={t('Add a person')}>
      {#if route === 'own'}
        <h2 class="font-semibold">{t('Their own Immich key')}</h2>
        <OwnKeyForm store={health?.accounts_store ?? { writable: true }} onSaved={saved} />
      {:else}
        <h2 class="font-semibold">{t('Partner sharing')}</h2>
        <PartnerForm {partners} {people} {jobs} {health} onSaved={saved} />
      {/if}
    </section>
  {/if}
</div>
