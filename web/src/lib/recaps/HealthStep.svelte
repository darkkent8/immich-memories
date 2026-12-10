<script lang="ts">
  import { Text } from '@immich/ui';
  import { t } from '#lib/i18n.svelte.ts';
  import { card, MOODS, type Health } from './recapsApi';

  let { health }: { health: Health | null } = $props();

  const moodLabel = (mood: string) =>
    ({ happy: t('Happy'), calm: t('Calm'), energetic: t('Energetic'), tender: t('Tender'), nostalgic: t('Nostalgic') })[mood] ?? mood;
  const moods = $derived(
    MOODS.map((mood) => health?.music.moods.find((m) => m.mood === mood) ?? { mood, own: 0, bundled: 0 }),
  );
</script>

{#if health}
  <div class="grid gap-4 md:grid-cols-2" data-testid="recap-health">
    <section class={card} aria-labelledby="health-immich">
      <h2 id="health-immich" class="font-semibold">{t('Immich')}</h2>
      {#if health.immich.reachable}
        <Text>{t('Immich is reachable as {name}.', { name: health.immich.user_name ?? '' })}</Text>
      {:else}
        <Text color="danger">{t('Immich is not reachable.')} {health.immich.error ?? ''}</Text>
      {/if}
      {#if health.immich.missing_read.length}
        <Text color="danger">{t('Missing read permissions: {list}', { list: health.immich.missing_read.join(', ') })}</Text>
      {/if}
      {#if health.immich.missing_upload.length}
        <Text color="danger">{t('Missing upload permissions: {list}', { list: health.immich.missing_upload.join(', ') })}</Text>
      {/if}
      {#if health.immich.missing_share.length}
        <Text color="warning">{t('Missing sharing permissions (needed only for partner recaps): {list}', { list: health.immich.missing_share.join(', ') })}</Text>
      {/if}
      {#each health.accounts as account (account.name)}
        <div class="flex flex-col gap-1 border-t border-gray-200 pt-2 dark:border-gray-800" data-testid="recap-account-health">
          <p class="text-sm font-medium">{account.name}</p>
          {#if account.reachable}
            <Text size="small">{t('Reachable.')}</Text>
          {:else}
            <Text size="small" color="danger">{t('Not reachable.')} {account.error ?? ''}</Text>
          {/if}
          {#if account.missing_read.length}<Text size="small" color="danger">{t('Missing read permissions: {list}', { list: account.missing_read.join(', ') })}</Text>{/if}
          {#if account.missing_upload.length}<Text size="small" color="danger">{t('Missing upload permissions: {list}', { list: account.missing_upload.join(', ') })}</Text>{/if}
        </div>
      {/each}
    </section>
    <section class={card} aria-labelledby="health-encoder">
      <h2 id="health-encoder" class="font-semibold">{t('Video encoder')}</h2>
      <Text>{t('{backend} on {device}', { backend: health.encoder.backend, device: health.encoder.device })}</Text>
      <Text size="small">H.264: {health.encoder.h264 ? t('available') : t('not available')} · H.265: {health.encoder.h265 ? t('available') : t('not available')}</Text>
      <h2 class="mt-2 font-semibold">{t('Music')}</h2>
      <Text size="small">{health.music.own_dir_found ? t('Your music folder was found.') : t('No music folder was found.')}</Text>
      <ul class="flex flex-col gap-1 text-sm">
        {#each moods as mood (mood.mood)}
          <li>{t('{mood}: {own} of your own, {bundled} bundled', { mood: moodLabel(mood.mood), own: mood.own, bundled: mood.bundled })}</li>
        {/each}
      </ul>
      <Text size="small" color="muted">{t('A mood with no tracks of your own falls back to the bundled library.')}</Text>
    </section>
  </div>
{/if}
