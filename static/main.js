import { initTheme } from './utils.js';
import { initModalEvents, initImageTestModal } from './modalEvents.js';
import { loadLists } from './listManagement.js';
import { showAllTags } from './tagsSystem.js';
import { showListDetails, showItemDetails } from './lineManagement.js';

document.addEventListener('DOMContentLoaded', async () => {
    initTheme();
    initModalEvents();
    initImageTestModal();
    showAllTags();
    const listas = await loadLists();
    const params = new URLSearchParams(location.search);
    const listId = Number(params.get('list'));
    const itemId = Number(params.get('item'));
    if (listId) {
        const lista = listas.find(l => Number(l.id) === listId);
        if (lista) {
            const linhas = await showListDetails(lista);
            if (itemId && Array.isArray(linhas)) {
                const visible = window.__itensVisiveis || linhas;
                const item = linhas.find(i => Number(i.id) === itemId);
                if (item) showItemDetails(item, visible.some(i=>Number(i.id)===itemId) ? visible : linhas, { source:'grid' });
            }
        }
    }
});
