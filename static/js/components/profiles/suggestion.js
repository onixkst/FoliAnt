// Первый запуск: «обнаружена видеокарта X, создать профиль под неё» и готовый профиль под железо.
import { html, useEffect, useState } from '../../lib.js';
import { toast, reportError } from '../../store.js';
import { t } from '../../i18n.js';
import { get, post } from '../../api.js';
import { Icon } from '../../icons.js';
import { refreshSettings } from '../../profiles-api.js';

export function ProfileSuggestion() {
  const [s, setS] = useState(null);
  useEffect(() => { get('/profiles/suggest').then(setS).catch(() => {}); }, []);
  if (!s || !s.suggest) return null;
  const hw = s.hardware && s.hardware.recommended ? s.hardware : null;
  const dismiss = () => { post('/profiles/suggest/dismiss').catch(() => {}); setS(null); };
  const create = async () => {
    try { await post('/profiles', { name: s.name, label: s.label }); toast('success', 'profile.saved'); setS(null); } catch (e) { reportError(e); }
  };
  const applyHardware = async () => {
    try {
      await post(`/hardware-profiles/${encodeURIComponent(hw.recommended)}/apply`, {});
      await refreshSettings();
      toast('success', 'hwp.applied_short');
      dismiss();
    } catch (e) { reportError(e); }
  };
  return html`<div class="banner info profile-suggest" role="status"><${Icon} name="info" size=${16} /> <span>${t('profile.suggest', { gpu: s.gpu })}</span>
    ${hw ? html`<span>${t('hwp.suggest', { vram: hw.vram_gb, ram: hw.ram_gb })}</span><button type="button" class="btn small primary" onClick=${applyHardware}>${t('hwp.suggest_apply')}</button>` : null}
    <button type="button" class="btn small primary" onClick=${create}>${t('profile.suggest_create')}</button>
    <button type="button" class="btn small" onClick=${dismiss}>${t('profile.suggest_dismiss')}</button></div>`;
}
