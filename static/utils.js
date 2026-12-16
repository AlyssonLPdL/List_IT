// ---------------------------- UTILS ----------------------------
import {
    mainInfoContentId, tagsContainerId, themeToggle
} from './constants.js';
import { getAllTagsFlat } from './tagsSystem.js';
import { showItems } from './lineManagement.js';

function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, m => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[m]));
}
function normalizeText(value) {
    return String(value ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
}
function parseTags(tags) {
    if (Array.isArray(tags)) return tags.map(t => String(t).trim()).filter(Boolean);
    return String(tags ?? '').split(',').map(t => t.trim()).filter(Boolean);
}
function parseSinonimos(value) {
    if (Array.isArray(value)) return value.map(v => String(v).trim()).filter(Boolean);
    if (value == null || value === '') return [];
    const raw = String(value).trim();
    try {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) return parsed.map(v => String(v).trim()).filter(Boolean);
        if (parsed != null && parsed !== '') return [String(parsed).trim()].filter(Boolean);
    } catch {}
    return raw.split(/[,;|]/).map(v => v.trim().replace(/^[\["']+|[\]"']+$/g, '')).filter(Boolean);
}
function safeImageUrl(value, fallback='https://via.placeholder.com/300x450/1a1e28/6a7184?text=Sem+Capa') {
    const url = String(value ?? '').trim();
    if (/^(https?:\/\/|data:image\/|\/static\/)/i.test(url)) return url;
    return fallback;
}

// Função para extrair nome base e número romano (se houver)
function extractBaseAndNumber(nome) {
    nome = String(nome ?? '');
    const romanRegex = /\b(?:I{1,3}|IV|V?I{0,3}|IX|X{0,3})\b/;
    const match = nome.match(romanRegex);
    let numeroRomano = match ? match[0] : null;
    let nomeBase = nome.replace(romanRegex, '').trim();
    return { nomeBase, numeroRomano };
}

// Converte número romano para número decimal
function romanToDecimal(roman) {
    if (!roman) return -1; // Sem número romano vem primeiro
    const romanMap = { I: 1, II: 2, III: 3, IV: 4, V: 5, VI: 6, VII: 7, VIII: 8, IX: 9, X: 10 };
    return romanMap[roman] || 99;
}

// Função para configurar o ResizeObserver para ajustar altura dos containers
let resizeObserverInstance=null;
function initResizeObserver() {
    if (resizeObserverInstance) return resizeObserverInstance;
    const resizeObserver = new ResizeObserver((entries) => {
        entries.forEach(entry => {
            if (entry.target === mainInfoContentId) {
                // Pequeno delay para garantir que o DOM esteja atualizado
                setTimeout(() => {
                    // Ajusta a altura do container de tags baseado no conteúdo principal
                    const mainInfoHeight = mainInfoContentId.offsetHeight;
                    tagsContainerId.style.height = `${Math.max(240, mainInfoHeight - 40)}px`;
                    
                    // Ajusta a altura do .tags-container-div para 85% da altura do container
                    const tagsContainerDiv = tagsContainerId.querySelector('.tags-container-div');
                    if (tagsContainerDiv) {
                        // Calcula 85% da altura do container pai
                        const containerHeight = tagsContainerId.offsetHeight;
                        tagsContainerDiv.style.maxHeight = `${containerHeight * 0.85}px`;
                        tagsContainerDiv.style.height = `${containerHeight * 0.85}px`; // Adiciona height também
                        
                    }
                }, 100);
            }
        });
    });
    
    if (mainInfoContentId) resizeObserver.observe(mainInfoContentId);
    if (tagsContainerId) resizeObserver.observe(tagsContainerId);
    resizeObserverInstance=resizeObserver;
    return resizeObserver;
}

// Verificar preferência de tema ao carregar a página
function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem('darkTheme'); } catch {}
    const isDark = saved === null
        ? window.matchMedia?.('(prefers-color-scheme: dark)').matches
        : saved === 'true';
    document.body.classList.toggle('dark-theme', !!isDark);
    if (themeToggle) themeToggle.checked = !!isDark;
    themeToggle?.addEventListener('change', () => {
        document.body.classList.toggle('dark-theme', themeToggle.checked);
        try { localStorage.setItem('darkTheme', String(themeToggle.checked)); } catch {}
    });
}

function applyFilter(linhas) {
    showItems(linhas);
}

function getEpisodeLabel(contentType) {
    const ct = String(contentType ?? '').toLowerCase();
    if (ct === 'filme') return 'Filmes';
    if (['manga', 'manhwa', 'webtoon', 'novel'].includes(ct)) return 'Capítulos';
    return 'Episódio';
}

function getClasseExtra(item) {
    const tags = new Set(parseTags(item?.tags));
    const has = (...names) => names.some(name => tags.has(name));
    const romanceForte = has('Beijo') && has('Romance do bom') && has('Namoro', 'Casamento', 'Noivado');
    if (has('Goat') && romanceForte) return 'BestLove';
    if (has('Goat')) return 'Goat';
    if (String(item?.status ?? '').trim() === 'Cancelado') return 'Cancelado';
    if (romanceForte) return 'Love';
    if (has('Ecchi') && has('Nudez', 'Censurado') && (
        has('Incesto', 'Sexo', 'Yuri', 'Vida Escolar', 'Dormitorios') ||
        ['Mediano', 'Ruim', 'Horrivel'].includes(String(item?.opiniao ?? '').trim())
    )) return 'Putaria';
    if (has('Ação', 'Shounen') && has('Ação') && has('Shounen') &&
        ['Recomendo', 'Muito Bom', 'Bom', 'Favorito'].includes(String(item?.opiniao ?? '').trim()) &&
        !has('Dormitorio', 'Dormitorios') && !(has('Fez Filho(s)') && has('Gravidez'))) return 'Pika';
    return '';
}

function getStatusIcon(status) {
    switch (String(status ?? '').toLowerCase()) {
        case 'concluido':
            return '<i class="icon-concluido fas fa-check" title="Concluído"></i>';
        case 'assistir':
            return '<i class="icon-assistir fas fa-bookmark" title="Ver"></i>';
        case 'ler':
            return '<i class="icon-ler fas fa-bookmark" title="Ler"></i>';
        case 'vendo':
            return '<i class="icon-vendo fas fa-eye" title="Vendo"></i>';
        case 'lendo':
            return '<i class="icon-lendo fas fa-eye" title="Lendo"></i>';
        case 'dropado':
            return '<i class="icon-dropado fas fa-eye-slash" title="Dropado"></i>';
        case 'cancelado':
            return '<i class="icon-cancelado fas fa-ghost" title="Cancelado"></i>';
        case 'conheço':
            return '<i class="icon-conheco fas fa-question" title="Conheço"></i>';
        default:
            return ''; // vazio se não corresponder a nenhum
    }

}
function getOpiniaoIcon(opiniao) {
    const opiniaoFormatada = String(opiniao ?? '').toLowerCase();
    switch (opiniaoFormatada) {
        case 'favorito':
            return '<i class="opiniao-favorito fas fa-star" title="Favorito" style="color:#ffe200;"></i>';
        case 'muito bom':
            return '<i class="opiniao-muito-bom fas fa-face-laugh-beam" title="Muito Bom" style="color:#f1c40f;"></i>';
        case 'recomendo':
            return '<i class="opiniao-recomendo fas fa-thumbs-up" title="Recomendo" style="color:#2ecc71;"></i>';
        case 'bom':
            return '<i class="opiniao-bom fas fa-smile" title="Bom" style="color:#27ae60;"></i>';
        case 'mediano':
            return '<i class="opiniao-mediano fas fa-meh" title="Mediano" style="color:#f39c12;"></i>';
        case 'ruim':
            return '<i class="opiniao-ruim fas fa-frown" title="Ruim" style="color:#e67e22;"></i>';
        case 'horrivel':
            return '<i class="opiniao-horrivel fas fa-skull-crossbones" title="Horrível" style="color:#c0392b;"></i>';
        case 'não vi':
            return '<i class="opiniao-nao-vi fas fa-question-circle" title="Não vi" style="color:#95a5a6;"></i>';
        default:
            return '';
    }
}



// Exportar funções utilitárias
export {
    extractBaseAndNumber, romanToDecimal, initResizeObserver, initTheme,
    applyFilter, getEpisodeLabel, getClasseExtra, getStatusIcon, getOpiniaoIcon, getAllTagsFlat,
    escapeHtml, normalizeText, parseTags, parseSinonimos, safeImageUrl
};