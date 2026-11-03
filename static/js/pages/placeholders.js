import { html } from '../lib.js';
import { t } from '../i18n.js';
import { PageHeader, Placeholder } from '../components/common.js';

export const SearchPage = () => html`<${PageHeader} title=${t('nav.search')} /><${Placeholder} stage="M3–M4" />`;
export const DoclingPage = () => html`<${PageHeader} title=${t('nav.docling')} /><${Placeholder} stage="M2" />`;
