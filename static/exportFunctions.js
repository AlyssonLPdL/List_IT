import { refreshSequenceDisplay } from './sequenceManagement.js';
import { bindSinopseButton } from './lineManagement.js';
import { getEpisodeLabel, escapeHtml, parseTags, safeImageUrl } from './utils.js';

// ---------------------------- HELPERS ----------------------------
function getExportType(item) {
    const c = (item?.conteudo || '').toLowerCase().trim();
    return (c === 'anime' || c === 'filme') ? 'anime' : 'manga';
}

function parseSinonimos(sinonimosData) {
    if (!sinonimosData) return [];

    if (Array.isArray(sinonimosData)) return sinonimosData.filter(Boolean);

    if (typeof sinonimosData === 'string') {
        // tenta JSON
        try {
            const parsed = JSON.parse(sinonimosData);
            if (Array.isArray(parsed)) return parsed.filter(Boolean);
        } catch { }

        // fallback: "a; b; c"
        return sinonimosData.split(';').map(s => s.trim()).filter(Boolean);
    }

    return [];
}

function normalizeTitle(s) {
    return (s ?? '')
        .toString()
        .normalize('NFD')
        .replace(/[\u0300-\u036f]/g, '') // remove acentos
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, ' ')     // troca pontuação por espaço
        .trim()
        .replace(/\s+/g, ' ');
}

function levenshtein(a, b) {
    a = a ?? '';
    b = b ?? '';
    const m = a.length, n = b.length;
    if (m === 0) return n;
    if (n === 0) return m;

    const dp = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
    for (let i = 0; i <= m; i++) dp[i][0] = i;
    for (let j = 0; j <= n; j++) dp[0][j] = j;

    for (let i = 1; i <= m; i++) {
        const ca = a.charCodeAt(i - 1);
        for (let j = 1; j <= n; j++) {
            const cb = b.charCodeAt(j - 1);
            const cost = ca === cb ? 0 : 1;
            dp[i][j] = Math.min(
                dp[i - 1][j] + 1,
                dp[i][j - 1] + 1,
                dp[i - 1][j - 1] + cost
            );
        }
    }
    return dp[m][n];
}

function similarityRatio(a, b) {
    const na = normalizeTitle(a);
    const nb = normalizeTitle(b);
    if (!na || !nb) return 0;
    if (na === nb) return 1;

    const dist = levenshtein(na, nb);
    const maxLen = Math.max(na.length, nb.length);
    return maxLen === 0 ? 1 : 1 - dist / maxLen; // 0..1
}

function hasNonASCII(s) {
    // qualquer char acima de 0x7F (kanji/kana/acentos etc)
    return /[^\x00-\x7F]/.test(s ?? '');
}

/**
 * Regras:
 * - tenta usar sinonimos[0]
 * - se sinonimo[0] for muito parecido com o nome (>= threshold), usa sinonimo[1]
 * - se sinonimo[1] tiver não-ASCII, usa sinonimo[2]
 */
function getSmartSinonimo(nome, sinonimosData, threshold = 0.82) {
    const sinonimos = parseSinonimos(sinonimosData);
    if (!sinonimos.length) return '';

    const s1 = sinonimos[0] || '';
    const s2 = sinonimos[1] || '';
    const s3 = sinonimos[2] || '';

    // Se o primeiro é praticamente o nome, pula pro segundo
    if (s2 && similarityRatio(nome, s1) >= threshold) {
        // Se o segundo é "kanji/kana/etc", pega o terceiro
        if (s3 && hasNonASCII(s2)) return s3;
        return s2;
    }

    return s1;
}

// Placeholder embutido: funciona offline e nunca bloqueia a exportação.
const SEM_CAPA = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="600" height="900"><defs>' +
    '<linearGradient id="g" x1="0" y1="0" x2="1" y2="1">' +
    '<stop offset="0" stop-color="#2a2138"/><stop offset="1" stop-color="#0d0b14"/></linearGradient></defs>' +
    '<rect width="600" height="900" fill="url(#g)"/>' +
    '<text x="300" y="440" font-family="Arial" font-size="42" font-weight="bold" fill="#f3d98b" text-anchor="middle">LIST-IT</text>' +
    '<text x="300" y="492" font-family="Arial" font-size="26" fill="#cfc6dd" text-anchor="middle">Sem capa</text></svg>');

// Escolhe tags que cabem no card; o restante vira "+N" em vez de estourar o layout.
function pickTags(tagsArray, maxTags, maxChars) {
    const tags = [];
    let used = 0;
    for (const tag of tagsArray) {
        if (tags.length >= maxTags) break;
        if (tags.length && used + tag.length > maxChars) break;
        tags.push(tag);
        used += tag.length + 4;
    }
    return { tags, extraTags: Math.max(0, tagsArray.length - tags.length), used };
}

// Sinônimo idêntico ao título não acrescenta nada e só ocupa uma linha do card.
function visibleSinonimo(item) {
    const sinonimo = getSmartSinonimo(item.nome, item.sinonimos);
    return similarityRatio(item.nome, sinonimo) >= 0.98 ? '' : sinonimo;
}

// Função auxiliar para aguardar carregamento de imagens
function waitForImages(container, timeout = 10000) {
    const images = Array.from(container.querySelectorAll('img'));
    const promises = images.map(img => {
        if (!img.src) return Promise.resolve();

        if (img.complete) return Promise.resolve();

        return new Promise(resolve => {
            let resolved = false;
            const onDone = () => { if (!resolved) { resolved = true; resolve(); } };

            // Forçar recarregamento limpando cache
            img.addEventListener('load', onDone, { once: true });
            img.addEventListener('error', () => {
                console.warn('Erro ao carregar imagem:', img.src);
                if (img.alt === 'Capa' || img.classList.contains('cover-image')) {
                    img.src = SEM_CAPA;
                }
                onDone();
            }, { once: true });

            setTimeout(onDone, timeout);
        });
    });

    return Promise.all(promises);
}

function smartTagOrganization(tags, containerWidth, maxRows = 7) {
    if (!Array.isArray(tags) || tags.length === 0) return [];

    const measureWidth = (() => {
        const canvas = document.createElement("canvas");
        const ctx = canvas.getContext("2d");
        ctx.font = "bold 11px Arial";
        return (tag) => {
            const textWidth = Math.ceil(ctx.measureText(tag).width);
            const bubbleWidth = textWidth + 3 + 3 + 1 + 1; // padding + border
            return Math.min(bubbleWidth, containerWidth);
        };
    })();

    const items = tags
        .map(t => ({ text: t, width: Math.ceil(measureWidth(t)) }))
        .sort((a, b) => a.width - b.width);

    const rows = [];
    let remaining = items.slice();

    for (let r = 0; r < maxRows && remaining.length > 0; r++) {
        const C = Math.floor(containerWidth);

        const dpCount = new Int32Array(C + 1);
        const dpUsed = new Int32Array(C + 1);
        const parent = Array.from({ length: C + 1 }, () => null);

        for (let idx = 0; idx < remaining.length; idx++) {
            const w = Math.min(Math.floor(remaining[idx].width), C);
            if (w <= 0) continue;

            for (let cap = C; cap >= w; cap--) {
                const prevCap = cap - w;
                const candidateCount = dpCount[prevCap] + 1;
                const candidateUsed = dpUsed[prevCap] + w;

                if (
                    candidateCount > dpCount[cap] ||
                    (candidateCount === dpCount[cap] && candidateUsed > dpUsed[cap])
                ) {
                    dpCount[cap] = candidateCount;
                    dpUsed[cap] = candidateUsed;
                    parent[cap] = { prev: prevCap, idx };
                }
            }
        }

        let bestCap = 0;
        for (let cap = 0; cap <= C; cap++) {
            if (
                dpCount[cap] > dpCount[bestCap] ||
                (dpCount[cap] === dpCount[bestCap] && dpUsed[cap] > dpUsed[bestCap])
            ) {
                bestCap = cap;
            }
        }

        if (dpCount[bestCap] === 0) {
            const single = remaining.find(it => it.width <= C);
            if (!single) break;

            rows.push([single]);
            const key = single.text + "||" + single.width;
            remaining = remaining.filter(it => (it.text + "||" + it.width) !== key);
            continue;
        }

        const chosenIndices = new Set();
        let cur = bestCap;
        while (cur > 0 && parent[cur]) {
            const entry = parent[cur];
            chosenIndices.add(entry.idx);
            cur = entry.prev;
        }

        const chosen = [];
        for (let i = 0; i < remaining.length; i++) {
            if (chosenIndices.has(i)) chosen.push(remaining[i]);
        }

        const chosenSet = new Set(chosen.map(x => x.text + "||" + x.width));
        remaining = remaining.filter(it => !chosenSet.has(it.text + "||" + it.width));

        rows.push(chosen);
    }

    return rows;
}

function snapshotItem(item) {
    return {
        ...item,
        tags: Array.isArray(item?.tags) ? [...item.tags] : item?.tags,
        sinonimos: Array.isArray(item?.sinonimos) ? [...item.sinonimos] : item?.sinonimos,
    };
}

// ---------------------------- TEMPLATE ----------------------------
// forcedType: null | 'anime' | 'manga'
function generateTemplateHTML(rawItem, forcedType = null) {
    const item = snapshotItem(rawItem);
    const type = forcedType ?? getExportType(item);

const tagsArray = parseTags(item.tags);

    // Adiciona cache buster para evitar reuso de imagens cacheadas
    const cb = Date.now() + '_' + Math.random().toString(16).slice(2);
    const rawCover = String(item.imagem_url || '').trim();
    const coverUrl = /^https?:\/\//i.test(rawCover)
        ? `/proxy_image?url=${encodeURIComponent(rawCover)}&cb=${cb}`
        : (/^(\/static\/|data:image\/)/i.test(rawCover) ? rawCover : SEM_CAPA);

    // -------- TEMPLATE ANIME (streaming/player) --------
    if (type === 'anime') {
        const sinopse = String(item.sinopse || '').replace(/<[^>]*>/g, '').trim();
        const sinonimo = visibleSinonimo(item);
        const episodeLabel = getEpisodeLabel(item.conteudo);
        const { tags, extraTags, used: tagChars } = pickTags(tagsArray, 8, 72);
        const titleLength = String(item.nome || '').length;
        const titleSize = titleLength <= 34 ? 48 : titleLength <= 62 ? 41 : 35;
        const sinopseLines = (titleLength > 62 || tagChars > 52) ? 2
            : (titleLength > 34 || tagChars > 40) ? 3 : 4;
        return `
        <div class="template-container anime-card" style="width:960px;height:540px;position:relative;overflow:hidden;background:#07070d;color:#fff;font-family:Inter,Arial,sans-serif;">
          <img src="${escapeHtml(coverUrl)}" alt="" crossorigin="anonymous" style="position:absolute;inset:-36px;width:calc(100% + 72px);height:calc(100% + 72px);object-fit:cover;filter:blur(28px) saturate(1.25);opacity:.62;">
          <div style="position:absolute;inset:0;background:linear-gradient(90deg,rgba(5,5,12,.97) 0%,rgba(5,5,12,.88) 42%,rgba(5,5,12,.28) 72%,rgba(5,5,12,.08) 100%),linear-gradient(0deg,rgba(5,5,12,.96),transparent 42%),linear-gradient(180deg,rgba(5,5,12,.72),transparent 28%);"></div>
          <img src="${escapeHtml(coverUrl)}" alt="Capa" crossorigin="anonymous" style="position:absolute;right:0;top:0;width:43%;height:100%;object-fit:cover;object-position:center;mask-image:linear-gradient(90deg,transparent,#000 24%);-webkit-mask-image:linear-gradient(90deg,transparent,#000 24%);">

          <header style="position:absolute;top:0;left:0;right:0;height:64px;padding:0 34px;display:flex;align-items:center;justify-content:space-between;z-index:3;">
            <div style="display:flex;align-items:center;gap:11px;">
              <span style="width:36px;height:36px;border-radius:11px;display:grid;place-items:center;background:linear-gradient(145deg,#fff0bd,#d6b25e 58%,#9a7428);color:#241a05;font-size:17px;box-shadow:0 10px 24px rgba(214,178,94,.28);">♛</span>
              <strong style="font-family:Cinzel,serif;font-size:21px;letter-spacing:.04em;">LIST-IT <span style="color:#f3d98b;">PLAY</span></strong>
            </div>
            <div style="display:flex;align-items:center;gap:18px;color:rgba(255,255,255,.82);font-size:13px;font-weight:700;">
              <span>Início</span><span>Minha lista</span><span style="color:#fff;border-bottom:2px solid #e50914;padding-bottom:4px;">Detalhes</span>
              <span style="width:34px;height:34px;border-radius:50%;display:grid;place-items:center;background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.22);">⌕</span>
            </div>
          </header>

          <main style="position:absolute;left:44px;top:82px;width:560px;z-index:3;">
            <div style="display:flex;align-items:center;gap:9px;margin-bottom:10px;">
              <span style="padding:6px 10px;border-radius:5px;background:#e50914;white-space:nowrap;line-height:1;flex:none;font-size:11px;font-weight:900;letter-spacing:.12em;">▶ AGORA</span>
              <span style="color:#f3d98b;font-size:12px;font-weight:900;letter-spacing:.16em;text-transform:uppercase;">${escapeHtml(item.conteudo || 'Obra')}</span>
              <span style="color:rgba(255,255,255,.68);font-size:12px;font-weight:700;">${escapeHtml(item.status || '')}</span>
            </div>
            <h1 style="margin:0;font-size:${titleSize}px;line-height:1.06;letter-spacing:-.03em;padding-bottom:4px;font-weight:900;text-shadow:0 8px 34px rgba(0,0,0,.65);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">${escapeHtml(item.nome || 'Sem título')}</h1>
            ${sinonimo ? `<p style="margin:8px 0 0;color:rgba(255,255,255,.72);line-height:1.25;font-size:14px;font-style:italic;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(sinonimo)}</p>` : ''}
            <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:14px;">
              <span class="stream-chip">★ ${escapeHtml(item.opiniao || 'Sem opinião')}</span>
              <span class="stream-chip">${escapeHtml(episodeLabel)} ${escapeHtml(item.episodio ?? '—')}</span>
              <span class="stream-chip">${escapeHtml(item.status || '—')}</span>
            </div>
            <p style="margin:14px 0 0;width:520px;color:rgba(255,255,255,.88);font-size:14.5px;line-height:1.48;display:-webkit-box;-webkit-line-clamp:${sinopseLines};-webkit-box-orient:vertical;overflow:hidden;text-shadow:0 3px 16px rgba(0,0,0,.7);">${escapeHtml(sinopse || 'Sinopse ainda não cadastrada.')}</p>
            <div style="display:flex;align-items:center;gap:11px;margin-top:18px;">
              <span style="height:44px;padding:0 24px;white-space:nowrap;line-height:1;flex:none;border-radius:10px;display:inline-flex;align-items:center;gap:10px;background:#fff;color:#111;font-size:16px;font-weight:900;box-shadow:0 14px 32px rgba(0,0,0,.35);">▶ Continuar</span>
              <span style="height:44px;padding:0 19px;white-space:nowrap;line-height:1;flex:none;border-radius:10px;display:inline-flex;align-items:center;gap:9px;background:rgba(255,255,255,.17);border:1px solid rgba(255,255,255,.2);backdrop-filter:blur(12px);font-size:15px;font-weight:800;">＋ Minha lista</span>
              <span style="width:44px;height:44px;flex:none;border-radius:50%;display:grid;place-items:center;background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.22);font-size:19px;">♡</span>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:14px;width:545px;">
              ${tags.map(t=>`<span class="stream-tag">${escapeHtml(t)}</span>`).join('')}
              ${extraTags?`<span class="stream-tag">+${extraTags}</span>`:''}
            </div>
          </main>

          <footer style="position:absolute;left:34px;right:34px;bottom:22px;z-index:4;">
            <div style="height:5px;border-radius:999px;background:rgba(255,255,255,.28);overflow:hidden;"><div style="width:68%;height:100%;border-radius:999px;background:#e50914;box-shadow:0 0 16px rgba(229,9,20,.8);"></div></div>
            <div style="display:flex;align-items:center;justify-content:space-between;margin-top:12px;color:rgba(255,255,255,.9);">
              <div style="display:flex;align-items:center;gap:19px;font-size:19px;"><span>▶</span><span>↺</span><span>↻</span><span style="font-size:13px;font-weight:800;white-space:nowrap;line-height:1;">${escapeHtml(episodeLabel)} ${escapeHtml(item.episodio ?? '—')}</span></div>
              <div style="display:flex;align-items:center;gap:18px;font-size:17px;"><span style="font-size:12px;font-weight:900;letter-spacing:.08em;">HD</span><span>▣</span><span>⛶</span></div>
            </div>
          </footer>
          <style>
            .template-container *{box-sizing:border-box} img{display:block}
            .stream-chip{white-space:nowrap;line-height:1;flex:none;padding:8px 12px;border-radius:999px;background:rgba(255,255,255,.13);border:1px solid rgba(255,255,255,.2);backdrop-filter:blur(10px);font-size:12.5px;font-weight:800}
            .stream-tag{white-space:nowrap;line-height:1;flex:none;padding:6px 10px;border-radius:999px;background:rgba(0,0,0,.38);border:1px solid rgba(255,255,255,.18);color:rgba(255,255,255,.9);font-size:11px;font-weight:750}
          </style>
        </div>`;
    }

    // -------- TEMPLATE MANGA/MANHWA (livro + quadrinhos) --------
    if (type === 'manga') {
        const backgroundUrl = '/static/img/card-Manga.png';
        const sinopse = String(item.sinopse || '').replace(/<[^>]*>/g, '').trim();
        const sinonimo = visibleSinonimo(item);
        const episodeLabel = getEpisodeLabel(item.conteudo);
        const { tags, extraTags, used: tagChars } = pickTags(tagsArray, 9, 92);
        const titleLength = String(item.nome || '').length;
        const titleSize = titleLength <= 22 ? 42 : titleLength <= 40 ? 35 : 31;
        const sinopseLines = (titleLength > 40 || tagChars > 68) ? 4
            : (titleLength > 22 || tagChars > 48) ? 5 : 6;
        return `
        <div class="template-container manga-card" style="width:980px;height:600px;position:relative;overflow:hidden;background:transparent;color:#2b2118;font-family:Inter,Arial,sans-serif;">
          <img src="${backgroundUrl}" alt="" crossorigin="anonymous" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:1;">
          <div style="position:absolute;left:42px;top:34px;width:414px;height:532px;z-index:2;background-image:radial-gradient(rgba(70,45,25,.13) 1.1px,transparent 1.2px);background-size:11px 11px;opacity:.55;"></div>

          <!-- Página esquerda: capa como quadro de quadrinhos colado -->
          <section style="position:absolute;left:66px;top:54px;width:372px;z-index:3;">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:13px;">
              <span style="font-size:11px;font-weight:900;letter-spacing:.16em;text-transform:uppercase;color:#8a5a2b;white-space:nowrap;line-height:1.2;">List-IT Comics</span>
              <span style="padding:5px 10px;border:2px solid #2b2118;border-radius:999px;background:#ffd166;font-size:11px;font-weight:900;white-space:nowrap;line-height:1;flex:none;transform:rotate(2deg);box-shadow:2px 2px 0 #2b2118;">${escapeHtml(item.conteudo || 'Manga')}</span>
            </div>
            <div style="position:relative;width:268px;margin-left:8px;transform:rotate(-1.4deg);background:#fff;padding:8px 8px 42px;border:4px solid #1d1712;box-shadow:9px 11px 0 rgba(43,33,24,.18);">
              <img src="${escapeHtml(coverUrl)}" alt="Capa" crossorigin="anonymous" style="width:100%;height:338px;object-fit:cover;border:2px solid #1d1712;">
              <div style="position:absolute;left:14px;right:14px;bottom:10px;display:flex;justify-content:space-between;align-items:center;gap:8px;font-weight:900;font-size:11.5px;line-height:1;white-space:nowrap;letter-spacing:.04em;">
                <span>${escapeHtml(episodeLabel.toUpperCase())} ${escapeHtml(item.episodio ?? '—')}</span>
                <span style="color:#b42318;">★ ${escapeHtml(item.opiniao || '—')}</span>
              </div>
              <div style="position:absolute;right:-92px;top:28px;width:112px;padding:12px 13px;background:#fff;border:3px solid #1d1712;border-radius:48% 52% 46% 54%/58% 55% 45% 42%;box-shadow:4px 5px 0 rgba(43,33,24,.16);font-family:'Comic Sans MS','Segoe Print',cursive;font-size:15px;font-weight:800;line-height:1.15;text-align:center;transform:rotate(3deg);">
                ${escapeHtml(item.opiniao || 'Leitura')}<span style="display:block;color:#b42318;font-size:19px;">!</span>
                <span style="position:absolute;left:-17px;bottom:18px;width:24px;height:24px;background:#fff;border-left:3px solid #1d1712;border-bottom:3px solid #1d1712;transform:rotate(38deg) skew(-18deg);"></span>
              </div>
            </div>
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-top:24px;width:360px;">
              <div class="manga-stamp"><small>Status</small><strong>${escapeHtml(item.status || '—')}</strong></div>
              <div class="manga-stamp"><small>${escapeHtml(episodeLabel)}</small><strong>${escapeHtml(item.episodio ?? '—')}</strong></div>
            </div>
          </section>

          <!-- Página direita: capítulo impresso -->
          <section style="position:absolute;left:532px;top:58px;width:382px;height:500px;z-index:3;display:flex;flex-direction:column;">
            <div style="display:flex;align-items:center;gap:12px;color:#9a6a35;font-size:11px;font-weight:900;letter-spacing:.16em;text-transform:uppercase;white-space:nowrap;line-height:1.2;">
              <span style="white-space:nowrap;">Capítulo especial</span><span style="height:1px;flex:1;background:#c9a876;"></span><span>✦</span>
            </div>
            <h1 style="margin:15px 0 0;font-family:Cinzel,Georgia,serif;font-size:${titleSize}px;line-height:1.14;padding-bottom:5px;letter-spacing:-.02em;color:#241a12;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;">${escapeHtml(item.nome || 'Sem título')}</h1>
            ${sinonimo ? `<p style="margin:9px 0 0;color:#7b6750;line-height:1.3;font-family:Georgia,serif;font-size:16px;font-style:italic;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${escapeHtml(sinonimo)}</p>` : ''}
            <div style="display:flex;align-items:center;gap:10px;margin:16px 0 14px;color:#b42318;"><span style="height:2px;width:54px;background:#b42318;"></span><span>◆</span><span style="height:1px;flex:1;background:#d8c3a5;"></span></div>
            <p style="margin:0;color:#443528;font-family:Georgia,serif;font-size:16.5px;line-height:1.58;text-align:justify;display:-webkit-box;-webkit-line-clamp:${sinopseLines};-webkit-box-orient:vertical;overflow:hidden;">${escapeHtml(sinopse || 'Sinopse ainda não cadastrada.')}</p>
            <div style="margin-top:auto;">
              <div style="font-size:11px;font-weight:900;letter-spacing:.14em;text-transform:uppercase;color:#8a5a2b;margin-bottom:9px;white-space:nowrap;line-height:1.2;">Marcadores da leitura</div>
              <div style="display:flex;flex-wrap:wrap;gap:7px;">
                ${tags.map((t,i)=>`<span class="manga-tag" style="transform:rotate(${i%2? .7 : -.7}deg);">${escapeHtml(t)}</span>`).join('')}
                ${extraTags?`<span class="manga-tag">+${extraTags}</span>`:''}
              </div>
              <div style="display:flex;align-items:flex-end;justify-content:space-between;margin-top:24px;padding-top:14px;border-top:1px solid #d8c3a5;color:#8a7358;">
                <span style="font-family:Georgia,serif;font-style:italic;">página ${escapeHtml(item.episodio ?? '—')}</span>
                <span style="display:flex;align-items:center;gap:10px;"><span class="manga-barcode"></span><strong style="font-size:11px;letter-spacing:.14em;">LIST-IT</strong></span>
              </div>
            </div>
          </section>
          <style>
            .template-container *{box-sizing:border-box} img{display:block}
            .manga-stamp{white-space:nowrap;line-height:1.2;padding:10px 13px;border:2px solid rgba(43,33,24,.72);border-radius:4px;background:rgba(255,255,255,.48);box-shadow:3px 3px 0 rgba(43,33,24,.12)}
            .manga-stamp small{display:block;font-size:10px;font-weight:900;letter-spacing:.14em;text-transform:uppercase;color:#8a5a2b;margin-bottom:3px}
            .manga-stamp strong{font-size:16px;color:#2b2118}
            .manga-tag{white-space:nowrap;line-height:1;flex:none;padding:7px 11px;border:1.5px solid #6f5136;border-radius:999px;background:rgba(255,255,255,.58);color:#4a3522;font-size:12px;font-weight:800;box-shadow:2px 2px 0 rgba(111,81,54,.16)}
            .manga-barcode{width:54px;height:24px;background:repeating-linear-gradient(90deg,#2b2118 0 2px,transparent 2px 5px,#2b2118 5px 6px,transparent 6px 10px)}
          </style>
        </div>`;
    }

}

async function inlineExportImages(container) {
    const images = Array.from(container.querySelectorAll('img'));
    await Promise.all(images.map(async img => {
        const src = img.getAttribute('src') || '';
        if (!src || src.startsWith('data:')) return;
        try {
            const response = await fetch(src, { cache: 'no-store', credentials: 'same-origin' });
            if (!response.ok) return;
            const blob = await response.blob();
            const dataUrl = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result);
                reader.onerror = reject;
                reader.readAsDataURL(blob);
            });
            img.src = dataUrl;
            await img.decode?.().catch(() => {});
        } catch (error) {
            console.warn('Não foi possível embutir imagem da exportação:', src, error);
        }
    }));
}

// ---------------------------- EXPORTAÇÃO ----------------------------
let exportingImage=false;
async function exportItemAsImage(rawItem, forcedType = null) {
    const item = snapshotItem(rawItem);
    if (exportingImage) return false;
    exportingImage=true;
    const loader = document.getElementById('imageCreatorLoader');
    let exportCard = null;
    if (loader) loader.style.display = 'flex';

    try {
        // Remove o card auxiliar de detalhes, sem interferir em outras exportações.
        document.querySelectorAll('#export-card,[data-listit-export-node]').forEach(node => node.remove());

        // Determinar tamanho baseado no tipo
        const exportType = forcedType ?? getExportType(item);
        const exportSizes = {
            'anime': { width: 960, height: 540 },
            'manga': { width: 980, height: 600 }
        };
        const { width: exportWidth, height: exportHeight } = exportSizes[exportType] || { width: 960, height: 540 };
        // Criar novo elemento sempre
        exportCard = document.createElement('div');
        exportCard.dataset.listitExportNode = String(item.id ?? '');
        document.body.appendChild(exportCard);

        exportCard.style.position = 'fixed';
        exportCard.style.left = '0';
        exportCard.style.top = '0';
        exportCard.style.width = exportWidth + 'px';
        exportCard.style.height = exportHeight + 'px';
        exportCard.style.zIndex = '99999';
        exportCard.style.transform = 'translateX(-200vw) translateY(0)';
        exportCard.style.opacity = '1';
        exportCard.style.visibility = 'visible';
        exportCard.style.background = 'transparent';
        exportCard.style.pointerEvents = '';

        exportCard.innerHTML = generateTemplateHTML(item, forcedType);

        await waitForImages(exportCard, 8000);
        await inlineExportImages(exportCard);
        await waitForImages(exportCard, 8000);

        await document.fonts?.ready;

        if (typeof htmlToImage === 'undefined') {
            throw new Error('Biblioteca html-to-image não carregada');
        }

        const dataUrl = await htmlToImage.toPng(exportCard, {
            width: exportWidth,
            height: exportHeight,
            style: { transform: 'none', margin: '0', padding: '0' },
            quality: 1.0,
            pixelRatio: 2,
            skipAutoScale: false,
            backgroundColor: 'transparent',
            cacheBust: true,
            imageTimeout: 60000,
            allowTaint: true,
            useCORS: true,
            filter: (node) => {
                if (node.classList && node.classList.contains('template-preview-modal')) return false;
                return true;
            }
        });

        const link = document.createElement('a');
        link.href = dataUrl;

        const suffix = (forcedType ?? getExportType(item)) === 'anime' ? '_anime' : '_manga';
        link.download = `${String(item.nome||'item').replace(/[\\/:*?"<>|]+/g,'-').replace(/\s+/g,'_').slice(0,120)}${suffix}_card.png`;

        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);

        bindSinopseButton(item);
        return true;

    } catch (error) {
        console.error('Erro na exportação com html-to-image:', error);
        alert('Erro ao exportar imagem: ' + error.message);
        return false;
    } finally {
        exportingImage=false;
        if (exportCard) {
            exportCard.remove();
        }
        if (loader) loader.style.display = 'none';
    }
}

// ---------------------------- PREVIEW (com seletor) ----------------------------
let currentPreviewModal = null;

function showTemplatePreview(rawItem) {
    const item = snapshotItem(rawItem);
    document.querySelectorAll('.template-preview-modal').forEach(node => node.remove());
    currentPreviewModal = null;

    const autoType = getExportType(item);

    const previewModal = document.createElement('div');
    previewModal.id = 'template-preview-modal';
    previewModal.className = 'template-preview-modal';

    previewModal.innerHTML = `
    <div class="preview-overlay">
      <div class="preview-container">
        <div class="preview-header">
          <div style="display:flex;flex-direction:column;gap:10px;">
            <h3 style="margin:0;color:white;font-size:1.4rem;font-weight:600;">Preview: ${escapeHtml(item.nome)}</h3>

            <!-- seletor -->
            <div class="template-switch">
              <label><input type="radio" name="exportTemplateMode" value="auto" checked> Automático (${autoType})</label>
              <label><input type="radio" name="exportTemplateMode" value="anime"> Anime</label>
              <label><input type="radio" name="exportTemplateMode" value="manga"> Manga</label>
            </div>
          </div>

          <button class="close-btn" id="closePreviewBtn">&times;</button>
        </div>

        <div class="preview-body">
          <div id="preview-content" data-template="auto" style="width:${autoType === 'anime' ? 960 : 980}px;height:${autoType === 'anime' ? 540 : 600}px;">
            ${generateTemplateHTML(item, null)}
          </div>
        </div>

        <div class="preview-footer">
          <button class="export-btn" id="exportFromPreviewBtn">
            <i class="fas fa-download"></i> Exportar Agora
          </button>
        </div>
      </div>
    </div>

    <style>
      .template-preview-modal { position:fixed; top:0; left:0; width:100%; height:100%; z-index:10000; }
      .preview-overlay {
        position:absolute; inset:0;
        background: rgba(0,0,0,0.85);
        display:flex; justify-content:center; align-items:center;
        padding: 20px; box-sizing:border-box;
      }
      .preview-container {
        background:#1a1a1a;
        border-radius: 12px;
        box-shadow: 0 10px 40px rgba(0,0,0,0.5);
        max-width: 1100px;
        width: 100%;
        max-height: 95vh;
        display:flex; flex-direction:column;
        overflow:hidden;
        border: 1px solid #333;
      }
      .preview-header {
        display:flex; justify-content:space-between; align-items:flex-start;
        padding: 18px 22px;
        background:#2d2d2d;
        border-bottom: 1px solid #444;
        gap: 16px;
      }
      .template-switch{
        display:flex; gap:14px; flex-wrap:wrap;
        font-size: 0.95rem; color: #ddd;
      }
      .template-switch label{
        display:flex; align-items:center; gap:8px;
        padding: 6px 10px;
        background: rgba(255,255,255,0.06);
        border: 1px solid rgba(255,255,255,0.10);
        border-radius: 999px;
        cursor: pointer;
        user-select:none;
      }
      .template-switch input{ accent-color: #ff6a2c; }

      .close-btn {
        background:none; border:none;
        color:#999; font-size:2rem;
        cursor:pointer;
        width:40px; height:40px;
        display:flex; align-items:center; justify-content:center;
        border-radius:50%;
        transition: all 0.2s ease;
        flex: 0 0 auto;
      }
      .close-btn:hover { background: rgba(255,255,255,0.1); color:white; }

      .preview-body {
        flex:1;
        padding: 26px;
        display:flex; justify-content:center; align-items:center;
        background:#1a1a1a; overflow:auto;
      }

      .preview-footer {
        padding: 16px 22px;
        background:#2d2d2d;
        border-top:1px solid #444;
        text-align:center;
      }
      .export-btn {
        background: linear-gradient(135deg, #007bff, #0056b3);
        color:white; border:none;
        padding: 12px 30px;
        border-radius: 8px;
        cursor:pointer;
        font-size:1rem;
        font-weight:600;
        transition: all 0.3s ease;
        display:inline-flex; align-items:center; gap:8px;
      }
      .export-btn:hover {
        background: linear-gradient(135deg, #0056b3, #004494);
        transform: translateY(-2px);
        box-shadow: 0 5px 15px rgba(0,123,255,0.3);
      }
    </style>
  `;

    document.body.appendChild(previewModal);
    currentPreviewModal = previewModal;

    const closePreviewBtn = previewModal.querySelector('#closePreviewBtn');
    const closeModal = () => {
        document.removeEventListener('keydown', handleEscape);
        previewModal.remove();
        if (currentPreviewModal === previewModal) currentPreviewModal = null;
    };
    const handleEscape = e => { if (e.key === 'Escape') closeModal(); };

    closePreviewBtn.addEventListener('click', closeModal);

    const previewContent = previewModal.querySelector('#preview-content');
    const radios = Array.from(previewModal.querySelectorAll('input[name="exportTemplateMode"]'));

    const getForced = () => {
        const mode = radios.find(r => r.checked)?.value || 'auto';
        if (mode === 'auto') return null;
        return mode; // 'anime' | 'manga'
    };

    // Definir larguras diferentes por template
    const templateWidths = {
        'auto': autoType === 'anime' ? '960px' : '980px',
        'anime': '960px',
        'manga': '980px'
    };

    const updatePreviewWidth = (mode) => {
        const width = templateWidths[mode] || '960px';
        previewContent.style.width = width;
        previewContent.style.height = (mode === 'anime' || (mode === 'auto' && autoType === 'anime')) ? '540px' : '600px';
        previewContent.setAttribute('data-template', mode);
    };

    const rerender = () => {
        const forced = getForced();
        const mode = radios.find(r => r.checked)?.value || 'auto';
        updatePreviewWidth(mode);
        previewContent.innerHTML = generateTemplateHTML(item, forced);
    };

    radios.forEach(r => r.addEventListener('change', rerender));

    previewModal.querySelector('#exportFromPreviewBtn').addEventListener('click', async e => {
        const btn=e.currentTarget; if(btn.disabled)return; btn.disabled=true; closePreviewBtn.disabled=true;
        const ok=await exportItemAsImage(snapshotItem(item), getForced());
        btn.disabled=false; closePreviewBtn.disabled=false;
        if(ok && currentPreviewModal === previewModal) closeModal();
    });

    previewModal.addEventListener('click', (e) => {
        if (e.target === previewModal || e.target.classList.contains('preview-overlay')) {
            closeModal();
        }
    });

document.addEventListener('keydown', handleEscape);
}

export { exportItemAsImage, generateTemplateHTML, showTemplatePreview };
