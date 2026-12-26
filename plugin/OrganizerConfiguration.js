(() => {
  const pluginId = 'da35bd4b-e35d-4c10-8f72-5dc31af89e31';
  const page = document.querySelector('#organizerConfigPage');
  const form = document.querySelector('#organizerConfigurationForm');
  const input = document.querySelector('#organizerApiKey');
  const status = document.querySelector('#organizerApiKeyStatus');
  const badge = document.querySelector('#organizerKeyBadge');
  const save = document.querySelector('#organizerSaveKey');
  const clear = document.querySelector('#organizerClearApiKey');
  const toggle = document.querySelector('#organizerToggleKey');
  const api = window.ApiClient;
  const dashboard = window.Dashboard;

  if (!page || !form || !input || !api || !dashboard) return;

  function showStatus(text, error = false) {
    status.textContent = text;
    status.classList.toggle('error', error);
  }

  async function loadStatus() {
    try {
      const config = await api.getPluginConfiguration(pluginId);
      const saved = Boolean(config.ApiKey && config.ApiKey.trim());
      badge.textContent = saved ? 'Clé enregistrée' : 'Clé api.env';
      badge.dataset.state = saved ? 'saved' : 'fallback';
      clear.hidden = !saved;
      showStatus(saved
        ? 'Une clé est enregistrée. Saisis une nouvelle valeur uniquement pour la remplacer.'
        : 'Aucune clé enregistrée dans Jellyfin. Organizer utilisera api.env si le fichier est présent.');
    } catch {
      badge.textContent = 'Indisponible';
      delete badge.dataset.state;
      clear.hidden = true;
      showStatus('Impossible de lire la configuration de Jellyfin.', true);
    }
  }

  async function saveKey(value) {
    save.disabled = true;
    dashboard.showLoadingMsg();
    try {
      const config = await api.getPluginConfiguration(pluginId);
      config.ApiKey = value;
      const result = await api.updatePluginConfiguration(pluginId, config);
      dashboard.processPluginConfigurationUpdateResult(result);
      input.value = '';
      await loadStatus();
      showStatus(value ? 'Clé enregistrée.' : 'La clé Jellyfin enregistrée a été supprimée.');
    } catch {
      showStatus('Enregistrement impossible. Vérifie la connexion au serveur Jellyfin.', true);
    } finally {
      dashboard.hideLoadingMsg();
      save.disabled = false;
    }
  }

  page.addEventListener('pageshow', loadStatus);
  loadStatus();

  toggle.addEventListener('click', () => {
    const reveal = input.type === 'password';
    input.type = reveal ? 'text' : 'password';
    toggle.textContent = reveal ? 'Masquer' : 'Afficher';
    toggle.setAttribute('aria-pressed', String(reveal));
    input.focus();
  });

  form.addEventListener('submit', event => {
    event.preventDefault();
    const value = input.value.trim();
    if (!value) {
      showStatus('Saisis une clé avant de l’enregistrer.', true);
      input.focus();
      return;
    }
    saveKey(value);
  });

  clear.addEventListener('click', () => {
    if (confirm('Supprimer la clé enregistrée dans Jellyfin et utiliser api.env à la place ?')) {
      saveKey('');
    }
  });
})();
