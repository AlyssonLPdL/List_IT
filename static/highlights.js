import { getClasseExtra, escapeHtml, safeImageUrl, parseTags } from './utils.js';
import { showItemDetails } from './lineManagement.js';
import { state } from './constants.js';

let currentItems = [];
let currentList = null;
let requestSeq = 0;

async function showHighlights(lista) {
    currentList = lista;
    const req = ++requestSeq;
    const container = document.querySelector('.highlights-list');
    if (!container) return;
    bindContainer(container);
    container.innerHTML = '<p class="highlights-empty">Carregando verificações…</p>';
    try {
        const res = await fetch(`/to_highlight/${lista.id}`);
        if (!res.ok) throw new Error('Erro ao buscar destaques');
        let itens = await res.json();
        if (req !== requestSeq || currentList?.id !== lista.id) return;
        if (!Array.isArray(itens)) itens = [];

        const toggle = document.getElementById('toggle-censure');
        const showPutariaManhwa = !!toggle?.checked;
        itens = itens.filter(item => {
            const isPutaria = getClasseExtra(item) === 'Putaria';
            const isManhwa = String(item.conteudo || '').trim().toLowerCase() === 'manhwa';
            return showPutariaManhwa || !(isPutaria && isManhwa);
        });
        itens.sort((a, b) => String(a.nome || '').localeCompare(String(b.nome || ''), 'pt-BR', { sensitivity: 'base' }));
        currentItems = itens;
        render(container);
        bindToggle(toggle);
    } catch (error) {
        if (req !== requestSeq) return;
        console.error('Erro ao carregar destaques:', error);
        currentItems = [];
        container.innerHTML = '<p class="highlights-empty">Não foi possível carregar as verificações.</p>';
    }
}

function render(container) {
    if (!currentItems.length) {
        container.innerHTML = '<p class="highlights-empty">Nenhum item pendente.</p>';
        return;
    }
    container.innerHTML = currentItems.map(item => `
        <article class="highlight-item ${escapeHtml(getClasseExtra(item))}" data-id="${item.id}" tabindex="0" role="button" aria-label="Abrir ${escapeHtml(item.nome)}">
            <img src="${escapeHtml(safeImageUrl(item.imagem_url))}" alt="" loading="lazy">
            <div class="highlight-copy">
                <p class="highlight-text">${escapeHtml(item.nome)}</p>
                <span>${escapeHtml(item.conteudo || '')}${item.episodio != null ? ` · ${escapeHtml(item.episodio)}` : ''}</span>
            </div>
            <button type="button" data-verify="${item.id}">Verificado ✔️</button>
        </article>`).join('');
}

function bindContainer(container) {
    if (container.dataset.bound === '1') return;
    container.dataset.bound = '1';
    container.addEventListener('click', async event => {
        const verify = event.target.closest('[data-verify]');
        if (verify) {
            event.stopPropagation();
            const id = Number(verify.dataset.verify);
            verify.disabled = true;
            try {
                const res = await fetch(`/highlighted/${id}`, { method: 'POST' });
                if (!res.ok) throw new Error('Falha ao verificar');
                currentItems = currentItems.filter(item => Number(item.id) !== id);
                if (state.currentNavSource === 'highlights') {
                    state.currentNavList = state.currentNavList.filter(item => Number(item.id) !== id);
                    state.allIds = state.currentNavList.map(item => item.id);
                    state.currentIdx = state.allIds.findIndex(x => Number(x) === Number(state.currentItem?.id));
                }
                render(container);
            } catch (e) {
                verify.disabled = false;
                alert('Não foi possível marcar como verificado.');
            }
            return;
        }
        const card = event.target.closest('.highlight-item');
        if (!card) return;
        const item = currentItems.find(x => Number(x.id) === Number(card.dataset.id));
        if (item) showItemDetails(item, currentItems, { source: 'highlights', columns: 1 });
    });
    container.addEventListener('keydown', event => {
        if (!['Enter', ' '].includes(event.key)) return;
        const card = event.target.closest('.highlight-item');
        if (!card || event.target.closest('button')) return;
        event.preventDefault();
        card.click();
    });
}

function bindToggle(toggle) {
    if (!toggle || toggle.dataset.highlightsBound === '1') return;
    toggle.dataset.highlightsBound = '1';
    toggle.addEventListener('change', () => { if (currentList) showHighlights(currentList); });
}

export { showHighlights };
