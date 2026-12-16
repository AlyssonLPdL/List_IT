import { modal, lineModal, state, createListBtn, closeModal, closeLineModal } from './constants.js';
import { updateSelectedTags } from './tagsSystem.js';
const escapeHtml = v => String(v ?? '').replace(/[&<>"']/g,m=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const safeImageUrl = v => /^https?:\/\//i.test(String(v||'')) ? String(v) : '';

// ---------------------------- MODAL EVENTS ----------------------------
function initModalEvents() {
    // Abrir modal de criar lista
    createListBtn.addEventListener('click', () => {
        modal.classList.remove('hidden');
        modal.classList.add('show');
    });
    
    // Fechar modal de criar lista
    closeModal.addEventListener('click', () => {
        modal.classList.remove('show');
        modal.classList.add('hidden');
    });

    function fecharModalLine() {
        lineModal.classList.remove('show');
        lineModal.classList.add('hidden');
        state.selectedTags=[]; state.selectedMedia=null; state.formMode='add'; state.currentEditingId=null;
        updateSelectedTags();
        document.getElementById('selected-media-preview')?.classList.add('hidden');
    }
    closeLineModal.addEventListener('click', fecharModalLine);
    lineModal.addEventListener('click', e => { if (e.target === lineModal) fecharModalLine(); });
    modal.addEventListener('click', e => { if (e.target === modal) { modal.classList.remove('show'); modal.classList.add('hidden'); } });
    document.addEventListener('keydown', e => {
        if (e.key !== 'Escape') return;
        if (lineModal.classList.contains('show')) fecharModalLine();
        else if (modal.classList.contains('show')) { modal.classList.remove('show'); modal.classList.add('hidden'); }
        else if (imageTestModal?.classList.contains('show')) closeImageTestModalHandler();
        else {
            const exp=document.getElementById('export-modal');
            if (exp?.classList.contains('show')) { exp.classList.remove('show'); exp.classList.add('hidden'); }
        }
    });
    document.addEventListener('keydown', e => {
        if (e.key === '/' && !e.target.closest('input,textarea,select,[contenteditable="true"]')) {
            const search=document.getElementById('search-name');
            if (search) { e.preventDefault(); search.focus(); search.select(); }
        }
    });
}

// ---------------------------- MODAL DE TESTE DE IMAGEM ----------------------------
let imageTestModal, closeImageTestModal, imageTestForm, testImageName, testImageType, testImageResult;
let isImageTestInitialized = false;
let imageTestSeq = 0;

function initImageTestModal() {
    if (isImageTestInitialized) return;
    imageTestModal = document.getElementById('image-test-modal');
    closeImageTestModal = document.getElementById('close-image-test-modal');
    imageTestForm = document.getElementById('image-test-form');
    testImageName = document.getElementById('test-image-name');
    testImageType = document.getElementById('test-image-type');
    testImageResult = document.getElementById('test-image-result');

    if (!imageTestModal || !closeImageTestModal || !imageTestForm) {
        console.warn('Elementos do modal de teste de imagem não encontrados.');
        return;
    }

    // Fechar com o "X"
    closeImageTestModal.addEventListener('click', closeImageTestModalHandler);

    // Fechar clicando fora do conteúdo
    imageTestModal.addEventListener('click', outsideClickHandler);

    // Submissão do formulário
    imageTestForm.addEventListener('submit', handleImageTestSubmit);

    isImageTestInitialized = true;
}

function closeImageTestModalHandler() {
    imageTestSeq++;
    if (imageTestModal) {
        imageTestModal.classList.remove('show');
        imageTestModal.classList.add('hidden');
        if (testImageResult) testImageResult.innerHTML = '';
        if (testImageName) testImageName.value = '';
    }
}

function outsideClickHandler(e) {
    if (e.target === imageTestModal) {
        closeImageTestModalHandler();
    }
}

async function handleImageTestSubmit(e) {
    e.preventDefault();
    const nome = testImageName.value.trim();
    const tipo = testImageType.value;
    if (!nome) {
        testImageResult.innerHTML = `
            <div style="width: 100%; text-align: center; padding: 30px; color: #e74c3c;">
                <i class="fas fa-exclamation-circle" style="font-size: 30px; display: block; margin-bottom: 10px;"></i>
                <p style="font-weight: 600;">Digite um título para buscar.</p>
            </div>
        `;
        return;
    }
    
    const req=++imageTestSeq;
    // Mostra loader
    testImageResult.innerHTML = `
        <div style="width: 100%; text-align: center; padding: 40px;">
            <div style="display: inline-block; width: 40px; height: 40px; border: 4px solid #f3f3f3; border-top: 4px solid #4a6fc5; border-radius: 50%; animation: spin 0.8s linear infinite;"></div>
            <p style="margin-top: 15px; color: #666;">Buscando imagens para "${escapeHtml(nome)}"...</p>
        </div>
    `;
    
    try {
        const url = `/search_images?q=${encodeURIComponent(nome)}&type=${encodeURIComponent(tipo)}`;
        const response = await fetch(url);
        const data = await response.json().catch(()=>({}));
        if (req !== imageTestSeq) return;
        if (!response.ok) throw new Error(data.error || 'Erro na busca');

        if (data.error) {
            testImageResult.innerHTML = `
                <div style="width: 100%; text-align: center; padding: 30px; color: #e74c3c;">
                    <i class="fas fa-exclamation-triangle" style="font-size: 30px; display: block; margin-bottom: 10px;"></i>
                    <p style="font-weight: 600;">Erro: ${escapeHtml(data.error)}</p>
                </div>
            `;
            return;
        }

        if (data.image_urls && data.image_urls.length > 0) {
            let html = `
                <div style="width: 100%; margin-bottom: 15px;">
                    <p style="font-weight: 600; color: var(--color-text, #333);">
                        <i class="fas fa-check-circle" style="color: #27ae60;"></i>
                        Encontradas ${data.image_urls.length} imagem${data.image_urls.length > 1 ? 'ens' : ''}:
                    </p>
                </div>
            `;
            testImageResult.innerHTML = html;
            const grid=document.createElement('div'); grid.className='image-test-grid';
            data.image_urls.forEach((rawUrl,index)=>{
                const url=safeImageUrl(rawUrl,'');
                if(!url) return;
                const card=document.createElement('div'); card.className='image-result-item';
                const img=document.createElement('img'); img.src=url; img.alt=`Resultado ${index+1}`; img.loading='lazy';
                const badge=document.createElement('span'); badge.className='image-result-badge'; badge.textContent=`#${index+1}`;
                const actions=document.createElement('div'); actions.className='image-result-actions';
                const open=document.createElement('button'); open.type='button'; open.textContent='Abrir';
                open.addEventListener('click',()=>window.open(url,'_blank','noopener'));
                const copy=document.createElement('button'); copy.type='button'; copy.textContent='Copiar URL';
                copy.addEventListener('click',async()=>{ await navigator.clipboard.writeText(url); copy.textContent='Copiada!'; setTimeout(()=>copy.textContent='Copiar URL',1200); });
                actions.append(open,copy); card.append(img,badge,actions); grid.appendChild(card);
            });
            testImageResult.appendChild(grid);
            return;
        } else {
            testImageResult.innerHTML = `
                <div style="width: 100%; text-align: center; padding: 40px; color: #f39c12;">
                    <i class="fas fa-frown" style="font-size: 40px; display: block; margin-bottom: 15px; opacity: 0.5;"></i>
                    <p style="font-weight: 600;">Nenhuma imagem encontrada para "${escapeHtml(nome)}"</p>
                    <p style="font-size: 14px; color: #999;">Tente usar um nome diferente ou verificar o tipo selecionado.</p>
                </div>
            `;
        }
    } catch (error) {
        testImageResult.innerHTML = `
            <div style="width: 100%; text-align: center; padding: 30px; color: #e74c3c;">
                <i class="fas fa-exclamation-triangle" style="font-size: 30px; display: block; margin-bottom: 10px;"></i>
                <p style="font-weight: 600;">Erro na requisição: ${escapeHtml(error.message)}</p>
            </div>
        `;
    }
}

function showImageTestModal() {
    if (imageTestModal) {
        imageTestModal.classList.remove('hidden');
        imageTestModal.classList.add('show');
        // Limpa resultados anteriores
        if (testImageResult) testImageResult.innerHTML = '';
        if (testImageName) testImageName.value = '';
    }
}

// Exportar funções
export { initModalEvents, initImageTestModal, showImageTestModal };