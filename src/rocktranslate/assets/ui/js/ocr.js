/**
 * RockTranslate — Scanned pages made readable (OCR)
 * Path: src/rocktranslate/assets/ui/js/ocr.js
 *
 * A page whose text is only a picture (a scan) can be neither selected,
 * searched nor translated. When the page shown in the original pane is one,
 * a banner offers to read it:
 *   1. the page is rendered by PDF.js to a canvas (about 2000 px high);
 *   2. the image is read by the engine the user chose: their own AI provider
 *      (a vision model, core/ocr_llm.py) or an offline PP-OCRv6 model they
 *      downloaded from the engine panel (core/ocr_local.py); both return each
 *      printed line and its box;
 *   3. each box is fitted to the ink of the line on that same canvas
 *      (model boxes are only roughly placed);
 *   4. once the pages are read, a copy of the PDF is saved with an
 *      invisible text layer (core/ocr.py) and opened: the copy can be
 *      searched and translated like any PDF. The source is never modified.
 *
 * License: MIT License
 */
(function () {
    'use strict';

    const MIN_CHARS = 20;        // fewer letters than this: no real text layer
    const RENDER_SIDE = 2000;    // longest side of the page image sent to the model
    const IMAGE_OPS = [83, 85, 86, 88, 89];  // paint image / mask (PDF.js OPS)

    const frame = () => document.getElementById('pdf-iframe');
    const app = () => { try { return frame().contentWindow.PDFViewerApplication || null; } catch (e) { return null; } };
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const t = (k, v) => (window.RT ? RT.t(k, v) : k);
    const toast = (m, type, ms) => window.RT && RT.toast(m, type, ms);

    // ── State of the open document ──────────────────────────────────────────
    const state = {
        key: null,              // document fingerprint
        scanned: new Map(),     // page index -> true / false (checked once)
        read: new Map(),        // page index -> lines read
        dismissed: false,       // banner closed for this document
        busy: false, stop: false,
        lines: 0, cost: 0,
    };

    function docKey() {
        const a = app(), d = a && a.pdfDocument;
        return d ? ((d.fingerprints && d.fingerprints[0]) || 'doc') : null;
    }
    function syncDocument() {
        const k = docKey();
        if (k === state.key) return;
        Object.assign(state, { key: k, dismissed: false, busy: false, stop: false, lines: 0, cost: 0 });
        state.scanned = new Map(); state.read = new Map();
    }

    // ── Which pages are pictures ────────────────────────────────────────────
    async function isScanned(index) {
        if (state.scanned.has(index)) return state.scanned.get(index);
        const a = app(); if (!a || !a.pdfDocument) return false;
        let result = false;
        try {
            const page = await a.pdfDocument.getPage(index + 1);
            const content = await page.getTextContent();
            const chars = content.items.map((i) => i.str || '').join('').replace(/\s+/g, '').length;
            if (chars < MIN_CHARS) {
                const lib = frame().contentWindow.pdfjsLib;
                const ops = lib && lib.OPS
                    ? [lib.OPS.paintImageXObject, lib.OPS.paintInlineImageXObject, lib.OPS.paintImageMaskXObject,
                       lib.OPS.paintImageXObjectRepeat, lib.OPS.paintImageMaskXObjectRepeat]
                    : IMAGE_OPS;
                const list = await page.getOperatorList();
                result = list.fnArray.some((fn) => ops.includes(fn));
            }
        } catch (e) { console.warn('[OCR] page check', e); }
        state.scanned.set(index, result);
        return result;
    }
    async function scannedPages() {
        const a = app(); const out = [];
        const n = (a && a.pagesCount) || 0;
        for (let i = 0; i < n; i++) if (await isScanned(i)) out.push(i);
        return out;
    }

    // ── The page as an image ────────────────────────────────────────────────
    async function renderPage(index) {
        const page = await app().pdfDocument.getPage(index + 1);
        const base = page.getViewport({ scale: 1 });
        const scale = Math.min(4, Math.max(1, RENDER_SIDE / Math.max(base.width, base.height)));
        const viewport = page.getViewport({ scale });
        const canvas = frame().contentWindow.document.createElement('canvas');
        canvas.width = Math.round(viewport.width); canvas.height = Math.round(viewport.height);
        const ctx = canvas.getContext('2d', { willReadFrequently: true });
        ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, canvas.width, canvas.height);
        await page.render({ canvasContext: ctx, viewport, annotationMode: 0 }).promise;
        return canvas;
    }

    // Dark pixels of the page (threshold between paper and ink, Otsu)
    function inkMap(canvas) {
        const w = canvas.width, h = canvas.height;
        const px = canvas.getContext('2d').getImageData(0, 0, w, h).data;
        const gray = new Uint8Array(w * h), hist = new Array(256).fill(0);
        for (let i = 0, j = 0; i < gray.length; i++, j += 4) {
            const g = (px[j] * 299 + px[j + 1] * 587 + px[j + 2] * 114) / 1000 | 0;
            gray[i] = g; hist[g]++;
        }
        let sum = 0; for (let g = 0; g < 256; g++) sum += g * hist[g];
        let sumB = 0, wB = 0, best = 0, thr = 128;
        for (let g = 0; g < 256; g++) {
            wB += hist[g]; if (!wB) continue;
            const wF = gray.length - wB; if (!wF) break;
            sumB += g * hist[g];
            const between = wB * wF * Math.pow(sumB / wB - (sum - sumB) / wF, 2);
            if (between > best) { best = between; thr = g; }
        }
        const ink = new Uint8Array(w * h);
        for (let i = 0; i < gray.length; i++) ink[i] = gray[i] <= thr ? 1 : 0;
        return { ink, w, h };
    }

    /**
     * Fits a model's box to the ink of its line: the rows of letters around
     * the box's middle, then the letters on those rows next to the box. A
     * fit that looks wrong (two lines merged, nothing found) keeps the box.
     */
    function snap(box, map) {
        const { ink, w, h } = map;
        const x0 = Math.max(0, Math.floor(box[0] * w)), x1 = Math.min(w, Math.ceil((box[0] + box[2]) * w));
        const y0 = Math.max(0, Math.floor(box[1] * h)), y1 = Math.min(h, Math.ceil((box[1] + box[3]) * h));
        const bh = Math.max(4, y1 - y0);
        if (x1 - x0 < 2) return box;
        const rowInk = (y, a, b) => { let n = 0; const o = y * w; for (let x = a; x < b; x++) n += ink[o + x]; return n; };
        const colInk = (x, a, b) => { let n = 0; for (let y = a; y < b; y++) n += ink[y * w + x]; return n; };
        const minRow = Math.max(1, Math.round((x1 - x0) * 0.004));
        const yLo = Math.max(0, Math.floor(y0 - 0.35 * bh)), yHi = Math.min(h - 1, Math.ceil(y1 + 0.35 * bh));
        // bands of rows with ink (a gap of one row allowed); the line is the
        // band that overlaps the box most (a loose box can touch two lines)
        const bands = [];
        let cur = null, gap = 0;
        for (let y = yLo; y <= yHi; y++) {
            if (rowInk(y, x0, x1) >= minRow) {
                if (cur && gap <= 1) cur[1] = y; else bands.push(cur = [y, y]);
                gap = 0;
            } else gap++;
        }
        let top = -1, bottom = -1, best = 0;
        const mid = (y0 + y1) / 2;
        bands.forEach(([a, b]) => {
            const overlap = Math.min(b + 1, y1) - Math.max(a, y0);
            const near = -Math.abs((a + b) / 2 - mid) / bh;      // tie: the band nearer the middle
            const score = overlap + 0.01 * near;
            if (overlap > 0 && score > best) { best = score; top = a; bottom = b; }
        });
        if (top < 0) return box;
        const lh = bottom - top + 1;
        if (lh < 0.4 * bh || lh > 1.8 * bh) return box;
        // letters on those rows: from the box's own ink outwards, small gaps allowed
        let first = -1, last = -1;
        for (let x = x0; x < x1; x++) if (colInk(x, top, bottom + 1)) { if (first < 0) first = x; last = x; }
        if (first < 0) return box;
        const maxGap = Math.round(0.6 * lh), reach = Math.round(1.5 * lh);
        const extend = (x, step) => {
            let gap = 0, edge = x;
            for (let c = x + step, k = 0; c >= 0 && c < w && k < reach + maxGap; c += step, k++) {
                if (colInk(c, top, bottom + 1)) { edge = c; gap = 0; } else if (++gap > maxGap) break;
            }
            return edge;
        };
        first = extend(first, -1); last = extend(last, 1);
        return [first / w, top / h, (last - first + 1) / w, lh / h];
    }

    function toBase64(canvas) {
        return canvas.toDataURL('image/png').split(',')[1];
    }

    function money(v) {
        try { return new Intl.NumberFormat(locale(), { style: 'currency', currency: 'USD', maximumFractionDigits: 3 }).format(v || 0); }
        catch (e) { return '$' + (v || 0).toFixed(3); }
    }

    // ── Banner over the original pane ───────────────────────────────────────
    function banner() {
        let el = document.getElementById('rt-ocr-banner');
        const pane = document.getElementById('left-pane');
        if (!pane) return null;
        if (!el || el.parentNode !== pane) {
            if (el) el.remove();
            el = document.createElement('div'); el.id = 'rt-ocr-banner'; el.setAttribute('role', 'status');
            pane.appendChild(el);
        }
        return el;
    }
    function hideBanner() { const el = document.getElementById('rt-ocr-banner'); if (el) el.remove(); }
    const icon = (name) => (window.RT_ICON ? RT_ICON(name) : '');
    const esc = (s) => (window.RT ? RT.esc(s) : String(s));

    function showOffer(allCount) {
        const el = banner(); if (!el) return;
        el.innerHTML =
            '<span class="rt-ocr-icon">' + icon('scan-text') + '</span>' +
            '<span class="rt-ocr-msg">' + esc(t('rd_ocr_banner')) + '</span>' +
            '<button class="rt-ocr-main" data-act="page">' + esc(t('rd_ocr_read_page')) + '</button>' +
            (allCount > 1 ? '<button data-act="all">' + esc(t('rd_ocr_read_all', { n: allCount })) + '</button>' : '') +
            '<button class="rt-ocr-engine" data-act="engines" title="' + esc(t('rd_ocr_engines_title')) + '">' +
                esc(t('rd_ocr_engine', { name: engineLabel(engineChoice) })) + icon('chevron-down') + '</button>' +
            '<button class="rt-ocr-x" data-act="close" title="' + esc(t('rd_ocr_hide')) + '">' + icon('x') + '</button>';
        bind(el);
    }
    function showProgress(page, i, n) {
        const el = banner(); if (!el) return;
        el.innerHTML =
            '<span class="rt-ocr-icon rt-ocr-spin">' + icon('loader-circle') + '</span>' +
            '<span class="rt-ocr-msg">' + esc(t('rd_ocr_reading', { page, i, n })) + '</span>' +
            '<button data-act="stop">' + esc(t('rd_ocr_stop')) + '</button>';
        bind(el);
    }
    function showSave() {
        const el = banner(); if (!el) return;
        el.innerHTML =
            '<span class="rt-ocr-icon">' + icon('scan-text') + '</span>' +
            '<span class="rt-ocr-msg">' + esc(t('rd_ocr_ready', { pages: state.read.size, lines: state.lines,
                cost: state.cost > 0 ? money(state.cost) : t('rd_ocr_free') })) + '</span>' +
            '<button class="rt-ocr-main" data-act="save">' + esc(t('rd_ocr_save')) + '</button>' +
            '<button class="rt-ocr-x" data-act="close" title="' + esc(t('rd_ocr_hide')) + '">' + icon('x') + '</button>';
        bind(el);
    }
    function bind(el) {
        el.querySelectorAll('button[data-act]').forEach((b) => b.addEventListener('click', () => act(b.dataset.act)));
    }

    async function act(what) {
        if (what === 'close') { state.dismissed = true; hideBanner(); hidePanel(); return; }
        if (what === 'engines') { togglePanel(); return; }
        if (what === 'stop') { state.stop = true; return; }
        if (what === 'save') { save(); return; }
        if (what === 'page') { const p = (app().page || 1) - 1; readPages([p]); return; }
        if (what === 'all') { readPages(await scannedPages()); }
    }

    // ── Engines: the user's AI key, or an offline model ────────────────────
    const SIZES = ['tiny', 'small', 'medium'];
    const ENGINE_KEY = 'rt-ocr-engine';
    let engines = null;           // last answer of ocr_engines()
    let engineChoice = null;      // 'ai' | 'tiny' | 'small' | 'medium' | null
    let pending = null;           // pages to read once an engine is chosen
    const dl = { size: null, step: null, plan: null, done: 0, total: 0 };  // download in the panel

    function installed(size) {
        const local = engines && engines.local;
        return !!(local && local.runtime && (local.models || []).some((m) => m.size === size && m.installed));
    }
    function pickEngine() {
        let stored = null;
        try { stored = localStorage.getItem(ENGINE_KEY); } catch (e) { /* storage off */ }
        if (stored === 'ai' && engines && engines.ai) return 'ai';
        if (SIZES.includes(stored) && installed(stored)) return stored;
        if (engines && engines.ai) return 'ai';
        return ['small', 'medium', 'tiny'].find(installed) || null;
    }
    async function loadEngines() {
        const bridge = api(); if (!bridge) return null;
        try { engines = await bridge.ocr_engines(); } catch (e) { engines = null; }
        engineChoice = pickEngine();
        return engines;
    }
    function useEngine(choice) {
        engineChoice = choice;
        try { localStorage.setItem(ENGINE_KEY, choice); } catch (e) { /* storage off */ }
    }
    function engineLabel(choice) {
        if (choice === 'ai') return t('rd_ocr_engine_ai');
        if (SIZES.includes(choice)) return t('rd_ocr_model_' + choice);
        return t('rd_ocr_engine_none');
    }
    function locale() {
        try { return (window.Alpine && Alpine.store('i18n') && Alpine.store('i18n').locale) || undefined; } catch (e) { return undefined; }
    }
    function megabytes(bytes) {
        let n;
        try { n = new Intl.NumberFormat(locale(), { maximumFractionDigits: 1, minimumFractionDigits: 1 }).format((bytes || 0) / 1e6); }
        catch (e) { n = ((bytes || 0) / 1e6).toFixed(1); }
        return t('rd_ocr_mb', { n });
    }

    // ── Engine panel (under the banner) ─────────────────────────────────────
    function panel() {
        const pane = document.getElementById('left-pane');
        if (!pane) return null;
        let el = document.getElementById('rt-ocr-panel');
        if (!el || el.parentNode !== pane) {
            if (el) el.remove();
            el = document.createElement('div'); el.id = 'rt-ocr-panel'; el.setAttribute('role', 'dialog');
            el.setAttribute('aria-label', t('rd_ocr_engines_title'));
            el.addEventListener('click', (ev) => {
                const b = ev.target.closest('button[data-pact]');
                if (b) panelAct(b.dataset.pact, b.dataset.size);
            });
            pane.appendChild(el);
        }
        return el;
    }
    function hidePanel() { const el = document.getElementById('rt-ocr-panel'); if (el) el.remove(); }
    async function togglePanel(force) {
        if (document.getElementById('rt-ocr-panel') && !force) { hidePanel(); return; }
        await loadEngines();
        renderPanel();
    }
    function modelRow(size) {
        const info = ((engines && engines.local && engines.local.models) || []).find((m) => m.size === size) || {};
        const has = installed(size);
        const busy = dl.size === size;
        const other = dl.size && dl.size !== size;
        let actions = '';
        if (busy && dl.step === 'plan') {
            actions = '<span class="rt-ocr-note">' + esc(t('rd_ocr_sizing')) + '</span>';
        } else if (busy && dl.step === 'confirm') {
            const p = dl.plan;
            const parts = [t('rd_ocr_part_model', { size: megabytes(p.model_bytes) })];
            if (p.runtime_bytes) parts.push(t('rd_ocr_part_runtime', { size: megabytes(p.runtime_bytes) }));
            actions = '<span class="rt-ocr-note">' + esc(t('rd_ocr_confirm_dl', { total: megabytes(p.bytes), parts: parts.join(' + ') })) + '</span>' +
                '<button class="rt-ocr-main" data-pact="go" data-size="' + size + '">' + esc(t('rd_ocr_confirm')) + '</button>' +
                '<button data-pact="cancel" data-size="' + size + '">' + esc(t('rd_ocr_cancel')) + '</button>';
        } else if (busy && dl.step === 'progress') {
            const pct = dl.total ? Math.min(100, Math.round(100 * dl.done / dl.total)) : 0;
            actions = '<span class="rt-ocr-bar"><span style="width:' + pct + '%"></span></span>' +
                '<span class="rt-ocr-note">' + esc(t('rd_ocr_downloading', { done: megabytes(dl.done), total: megabytes(dl.total) })) + '</span>' +
                '<button data-pact="stop-dl" data-size="' + size + '">' + esc(t('rd_ocr_stop')) + '</button>';
        } else if (has) {
            actions = (engineChoice === size
                    ? '<span class="rt-ocr-inuse">' + esc(t('rd_ocr_in_use')) + '</span>'
                    : '<button class="rt-ocr-main" data-pact="use" data-size="' + size + '">' + esc(t('rd_ocr_use')) + '</button>') +
                '<button class="rt-ocr-x" data-pact="delete" data-size="' + size + '" title="' + esc(t('rd_ocr_delete')) + '">' + icon('trash-2') + '</button>';
        } else {
            const approx = (info.bytes || 0) + ((engines && engines.local && engines.local.runtime_bytes) || 0);
            actions = '<button data-pact="download" data-size="' + size + '"' + (other ? ' disabled' : '') + '>' +
                icon('download') + esc(t('rd_ocr_download', { size: '≈ ' + megabytes(approx) })) + '</button>';
        }
        return '<div class="rt-ocr-row' + (engineChoice === size ? ' rt-ocr-chosen' : '') + '">' +
            '<div class="rt-ocr-name"><b>' + esc(t('rd_ocr_model_' + size)) + '</b>' +
            '<span>' + esc(t('rd_ocr_model_detail_' + size)) + ' · <i class="rt-ocr-size">' + esc(megabytes(info.bytes)) + '</i></span></div>' +
            '<div class="rt-ocr-actions">' + actions + '</div></div>';
    }
    function renderPanel() {
        const el = panel(); if (!el) return;
        const ai = engines && engines.ai;
        const aiActions = ai
            ? (engineChoice === 'ai' ? '<span class="rt-ocr-inuse">' + esc(t('rd_ocr_in_use')) + '</span>'
                : '<button class="rt-ocr-main" data-pact="use" data-size="ai">' + esc(t('rd_ocr_use')) + '</button>')
            : '<button data-pact="add-key">' + esc(t('rd_ocr_add_key')) + '</button>';
        el.innerHTML =
            '<div class="rt-ocr-head"><b>' + esc(t('rd_ocr_engines_title')) + '</b>' +
            '<button class="rt-ocr-x" data-pact="close" title="' + esc(t('rd_ocr_hide')) + '">' + icon('x') + '</button></div>' +
            (pending && !engineChoice ? '<p class="rt-ocr-ask">' + esc(t('rd_ocr_no_engine')) + '</p>' : '') +
            '<div class="rt-ocr-row' + (engineChoice === 'ai' ? ' rt-ocr-chosen' : '') + '">' +
                '<div class="rt-ocr-name"><b>' + esc(t('rd_ocr_engine_ai')) + '</b><span>' +
                esc(ai ? t('rd_ocr_engine_ai_detail', { provider: ai.provider, model: ai.model }) : t('rd_ocr_engine_ai_none')) +
                '</span></div><div class="rt-ocr-actions">' + aiActions + '</div></div>' +
            '<div class="rt-ocr-sub">' + esc(t('rd_ocr_offline_note')) + '</div>' +
            SIZES.map(modelRow).join('');
        const b = document.getElementById('rt-ocr-banner');
        el.style.top = b ? (b.offsetTop + b.offsetHeight + 8) + 'px' : '';
    }

    async function panelAct(what, size) {
        const bridge = api(); if (!bridge) return;
        if (what === 'close') { hidePanel(); return; }
        if (what === 'add-key') {
            hidePanel();
            if (window.Alpine && Alpine.store('modals')) Alpine.store('modals').open('api_config');
            return;
        }
        if (what === 'use') { useEngine(size); afterChoice(); return; }
        if (what === 'download') {
            if (dl.size) return;
            Object.assign(dl, { size, step: 'plan', plan: null, done: 0, total: 0 }); renderPanel();
            let res = null;
            try { res = await bridge.ocr_download_plan(size); } catch (e) { res = { error: String(e) }; }
            if (!res || res.status !== 'success') {
                Object.assign(dl, { size: null, step: null });
                toast(t('rd_ocr_plan_failed', { error: (res && res.error) || '?' }), 'error', 9000);
            } else if (!res.bytes) {
                Object.assign(dl, { size: null, step: null }); await loadEngines();
            } else {
                Object.assign(dl, { step: 'confirm', plan: res });
            }
            renderPanel(); return;
        }
        if (what === 'cancel') { Object.assign(dl, { size: null, step: null, plan: null }); renderPanel(); return; }
        if (what === 'go') {
            Object.assign(dl, { step: 'progress', done: 0, total: (dl.plan && dl.plan.bytes) || 0 }); renderPanel();
            const res = await bridge.ocr_download_model(size);
            if (!res || res.status !== 'started') {
                Object.assign(dl, { size: null, step: null });
                toast(t('rd_ocr_dl_failed', { error: (res && res.error) || '?' }), 'error', 9000); renderPanel();
            }
            return;
        }
        if (what === 'stop-dl') { bridge.ocr_cancel_download(); return; }
        if (what === 'delete') {
            const res = await bridge.ocr_delete_model(size);
            if (res && res.status !== 'success') toast(t('rd_ocr_dl_failed', { error: res.error || '?' }), 'error', 6000);
            await loadEngines(); renderPanel(); later();
        }
    }
    function afterChoice() {
        if (pending && engineChoice) { const todo = pending; pending = null; hidePanel(); readPages(todo); return; }
        renderPanel(); later();
    }

    window.addEventListener('ocr-download', async (ev) => {
        const d = ev.detail || {};
        if (d.state === 'progress') {
            if (dl.size !== d.size) Object.assign(dl, { size: d.size, step: 'progress' });
            dl.done = d.done || 0; dl.total = d.total || dl.total;
            if (document.getElementById('rt-ocr-panel')) renderPanel();
            return;
        }
        Object.assign(dl, { size: null, step: null, plan: null, done: 0, total: 0 });
        if (d.state === 'done') {
            await loadEngines();
            if (!engineChoice || engineChoice !== 'ai' || pending) useEngine(d.size);
            toast(t('rd_ocr_dl_done', { name: t('rd_ocr_model_' + d.size) }), 'success', 6000);
            afterChoice();
        } else {
            if (d.state === 'cancelled') toast(t('rd_ocr_dl_cancelled'), 'info', 4000);
            else toast(t('rd_ocr_dl_failed', { error: d.error || '?' }), 'error', 9000);
            await loadEngines();
            if (document.getElementById('rt-ocr-panel')) renderPanel();
        }
    });

    // ── Reading ─────────────────────────────────────────────────────────────
    function grayBase64(canvas) {
        const w = canvas.width, h = canvas.height;
        const rgba = canvas.getContext('2d').getImageData(0, 0, w, h).data;
        const gray = new Uint8Array(w * h);
        for (let i = 0, j = 0; j < gray.length; i += 4, j++) {
            gray[j] = (rgba[i] * 299 + rgba[i + 1] * 587 + rgba[i + 2] * 114) / 1000;
        }
        let bin = '';
        for (let k = 0; k < gray.length; k += 0x8000) bin += String.fromCharCode.apply(null, gray.subarray(k, k + 0x8000));
        return btoa(bin);
    }
    function readError(res) {
        const e = res && res.error;
        if (e === 'no_vision_key') return t('rd_ocr_no_key');
        if (e === 'model_missing') return t('rd_ocr_model_missing');
        return e || '?';
    }

    async function readPages(indices) {
        const bridge = api(); if (!bridge || state.busy || !indices.length) return;
        await loadEngines();
        const engine = engineChoice;
        if (!engine) { pending = indices; togglePanel(true); return; }
        hidePanel();
        state.busy = true; state.stop = false;
        const todo = indices.filter((i) => !state.read.has(i));
        try {
            for (let k = 0; k < todo.length && !state.stop; k++) {
                const index = todo[k];
                showProgress(index + 1, k + 1, todo.length);
                const canvas = await renderPage(index);
                const res = engine === 'ai'
                    ? await bridge.ocr_read_page(index, toBase64(canvas), 'image/png')
                    : await bridge.ocr_read_page_local(index, grayBase64(canvas), canvas.width, canvas.height, engine);
                if (!res || res.status !== 'success') {
                    toast(t('rd_ocr_failed', { page: index + 1, error: readError(res) }), 'error', 9000);
                    if (res && res.error === 'no_vision_key' && window.Alpine && Alpine.store('modals')) Alpine.store('modals').open('api_config');
                    break;
                }
                state.cost += res.cost || 0;
                const map = inkMap(canvas);
                const lines = (res.lines || []).map((l) => ({ text: l.text, box: snap(l.box, map) }));
                canvas.width = canvas.height = 0;
                if (lines.length) { state.read.set(index, lines); state.lines += lines.length; }
            }
        } catch (e) {
            console.warn('[OCR]', e);
            toast(t('rd_ocr_failed', { page: '?', error: String(e && e.message || e) }), 'error', 9000);
        } finally {
            state.busy = false;
        }
        if (state.read.size) { showSave(); save(); }
        else { toast(t('rd_ocr_empty'), 'warning', 6000); refresh(); }
    }

    async function save() {
        const bridge = api(); if (!bridge || !state.read.size) return;
        const pages = {};
        state.read.forEach((lines, index) => { pages[index] = lines; });
        const res = await bridge.ocr_save(pages);
        if (res && res.status === 'success') {
            toast(t('rd_ocr_saved', { lines: res.lines, path: res.path }), 'success', 7000);
            state.read = new Map(); state.lines = 0; state.cost = 0; state.dismissed = true;
            hideBanner();
        } else if (res && res.error === 'no_text') {
            toast(t('rd_ocr_empty'), 'warning', 6000);
        }
        // cancelled: the pages stay read, the banner offers to save again
    }

    // ── When to show the banner ─────────────────────────────────────────────
    let timer = null;
    async function refresh() {
        syncDocument();
        const a = app();
        if (!a || !a.pdfDocument || state.dismissed) { if (!state.busy) hideBanner(); return; }
        if (state.busy) return;
        if (state.read.size) { showSave(); return; }
        const index = (a.page || 1) - 1;
        const key = state.key;
        if (!(await isScanned(index)) || key !== state.key || state.busy) { hideBanner(); return; }
        // how many other pages are pictures (checked in the background, first 400 pages)
        let count = 0;
        const n = Math.min(a.pagesCount || 0, 400);
        for (let i = 0; i < n; i++) { if (await isScanned(i)) count++; if (key !== state.key) return; }
        if (!engines) await loadEngines();
        if ((app().page || 1) - 1 === index && !state.busy && !state.dismissed) showOffer(count);
    }
    function later() { clearTimeout(timer); timer = setTimeout(refresh, 400); }

    window.addEventListener('reader-document-ready', later);
    window.addEventListener('document-ready', () => { hideBanner(); hidePanel(); later(); });
    window.addEventListener('trigger-close-document', () => { hideBanner(); hidePanel(); });
    // the page shown changes: PDF.js event bus (attached once per viewer)
    setInterval(() => {
        const a = app();
        if (a && a.eventBus && !a.__rtOcrBound) {
            a.__rtOcrBound = true;
            a.eventBus.on('pagechanging', later);
            a.eventBus.on('documentloaded', later);
        }
    }, 1000);

    // the engine panel can be opened without a scanned page (ribbon, settings)
    const openEngines = () => togglePanel(true);
    window.RT_OCR = { refresh, readPages, scannedPages, snap, inkMap, state, openEngines,
        readCurrent: async () => {
            const a = app(); if (!a || !a.pdfDocument) return;
            syncDocument();
            const index = (a.page || 1) - 1;
            if (!(await isScanned(index))) { toast(t('rd_ocr_has_text'), 'info', 5000); return; }
            state.dismissed = false;
            readPages([index]);
        } };
})();
