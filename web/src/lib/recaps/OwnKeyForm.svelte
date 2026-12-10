<script lang="ts">
  import { Button, Text } from '@immich/ui';
  import { t } from '#lib/i18n.svelte.ts';
  import { accountPath, field, label, recaps, type AccountTestResult, type Health } from './recapsApi';

  let { store, onSaved }: { store: Health['accounts_store']; onSaved: () => void } = $props();

  let name = $state('');
  let url = $state('');
  let apiKey = $state('');
  let busy = $state(false);
  let tested = $state<AccountTestResult | null>(null);
  let problem = $state('');

  const upper = $derived(name.trim().toUpperCase().replace(/[^A-Z0-9]+/g, '_'));
  const ready = $derived(name.trim() !== '' && url.trim() !== '' && apiKey !== '');

  async function test() {
    busy = true;
    problem = '';
    const answer = await recaps<AccountTestResult>('POST', '/accounts/test', { name: name.trim(), url: url.trim(), api_key: apiKey });
    busy = false;
    if (answer.status === 200) tested = answer.body;
    else {
      tested = null;
      problem = answer.detail;
    }
  }

  async function save() {
    busy = true;
    problem = '';
    const answer = await recaps<unknown>('PUT', accountPath(name.trim()), { url: url.trim(), api_key: apiKey });
    busy = false;
    if (answer.status === 204) {
      // The key is the one secret on this page: gone from memory once the server has it.
      apiKey = '';
      onSaved();
    } else problem = answer.detail;
  }
</script>

<form class="flex flex-col gap-3" onsubmit={(event) => { event.preventDefault(); void save(); }} data-testid="own-key-form">
  <Text size="small">
    {t('The film is made from their library and lands in their own Immich. Their key is kept on this server and is never shown again. Ask them to create it in their own Immich (Account settings, API keys) and paste it here themselves.')}
  </Text>
  {#if store.writable}
    <Text size="small" color="muted">{t('The key is stored encrypted in this app.')}</Text>
  {:else}
    <div role="note" class="flex flex-col gap-1 rounded-lg border border-warning p-3 text-sm" data-testid="accounts-not-writable">
      <p>
        {store.reason === 'no_secret_key'
          ? t('This app cannot store keys because no secret key is set. Set them in the TrueNAS app instead.')
          : store.reason === 'set_in_env'
            ? t('The accounts are set in the environment of this app, so they cannot be changed here. Set them in the TrueNAS app instead.')
            : t('The accounts are set in config.yaml, so they cannot be changed here. Set them in the TrueNAS app instead.')}
      </p>
      <code>IMMICH_MEMORIES_IMMICH__ACCOUNTS__{upper || '<NAME>'}__URL</code>
      <code>IMMICH_MEMORIES_IMMICH__ACCOUNTS__{upper || '<NAME>'}__API_KEY</code>
    </div>
  {/if}
  <label class={label}>{t('Name')}<input class={field} bind:value={name} autocomplete="off" required /></label>
  <label class={label}>{t('Immich server URL')}<input class={field} type="url" placeholder="https://immich.example.com" bind:value={url} autocomplete="off" required /></label>
  <label class={label}>{t('API key')}<input class={field} type="password" bind:value={apiKey} autocomplete="new-password" disabled={!store.writable} required /></label>
  <div class="flex gap-2">
    <Button type="button" variant="outline" disabled={!ready || busy} onclick={test}>{t('Test')}</Button>
    <Button type="submit" disabled={!ready || busy}>{t('Save')}</Button>
  </div>
  {#if tested}
    <div role="status" class="flex flex-col gap-1" data-testid="account-test">
      {#if tested.reachable}
        <Text size="small">{t('Reachable as {name}.', { name: tested.user_name ?? '' })}</Text>
      {:else}
        <Text size="small" color="danger">{t('Not reachable.')} {tested.error ?? ''}</Text>
      {/if}
      {#if tested.missing_read.length}<Text size="small" color="danger">{t('Missing read permissions: {list}', { list: tested.missing_read.join(', ') })}</Text>{/if}
      {#if tested.missing_upload.length}<Text size="small" color="danger">{t('Missing upload permissions: {list}', { list: tested.missing_upload.join(', ') })}</Text>{/if}
    </div>
  {/if}
  {#if problem}<p role="alert" class="text-sm text-danger" data-testid="account-problem">{problem}</p>{/if}
</form>
