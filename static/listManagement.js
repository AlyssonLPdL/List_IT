import { sidebarLists, state, listForm, modal } from './constants.js';
import { showListDetails } from './lineManagement.js';

let listsCache = [];
async function loadLists() {
    try {
        const response = await fetch('/listas');
        if (!response.ok) throw new Error('Erro ao carregar as listas');
        const listas = await response.json();
        listsCache = Array.isArray(listas) ? listas : [];
        sidebarLists.innerHTML = '';
        if (!listsCache.length) {
            sidebarLists.innerHTML = '<p class="sidebar-empty">Nenhuma lista ainda.</p>';
            return listsCache;
        }
        listsCache.forEach(lista => {
            const listItem = document.createElement('button');
            listItem.type = 'button';
            listItem.className = 'list-item';
            listItem.dataset.listId = lista.id;
            listItem.textContent = lista.nome;
            if (Number(state.currentList?.id) === Number(lista.id)) listItem.classList.add('active');
            listItem.addEventListener('click', () => {
                sidebarLists.querySelectorAll('.list-item').forEach(el => el.classList.toggle('active', el === listItem));
                showListDetails(lista);
            });
            sidebarLists.appendChild(listItem);
        });
        return listsCache;
    } catch (error) {
        console.error('Erro:', error);
        sidebarLists.innerHTML = '<p class="sidebar-empty">Erro ao carregar as listas.</p>';
        return [];
    }
}

listForm.addEventListener('submit', async e => {
    e.preventDefault();
    const input = document.getElementById('list-name');
    const listName = input.value.trim();
    if (!listName) { input.focus(); return; }
    const submit = listForm.querySelector('[type="submit"]');
    if (submit?.disabled) return;
    if (submit) submit.disabled = true;
    try {
        const response = await fetch('/listas', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ nome: listName })
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || data.erro || 'Erro ao criar lista');
        modal.classList.remove('show');
        modal.classList.add('hidden');
        listForm.reset();
        await loadLists();
        if (data.id) showListDetails({ id: data.id, nome: data.nome || listName });
    } catch (error) {
        alert(error.message || 'Erro ao criar lista.');
    } finally {
        if (submit) submit.disabled = false;
    }
});

export { loadLists };
