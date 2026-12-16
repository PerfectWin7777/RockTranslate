/**
 * RockTranslate — Original-pane viewer commands (PDF.js 6)
 * Path: src/rocktranslate/assets/ui/js/pdfviewer.js
 *
 * The left pane is the stock PDF.js viewer (same origin, in #pdf-iframe).
 * This module:
 *   - sets the viewer options BEFORE it runs (no scripting, no history,
 *     no model download, no sample document), through the
 *     `webviewerloaded` event PDF.js dispatches on the parent document;
 *   - hides the PDF.js toolbar (the ribbon replaces it) while keeping its
 *     floating panels usable (thumbnails, find bar, editor dialogs);
 *   - exposes RT.viewer: print, thumbnails, editors (free text, pen,
 *     signature, image), cursor tools, scroll/spread modes, zoom presets,
 *     page navigation and "save the annotated PDF".
 *
 * License: MIT License
 */
(function () {
    'use strict';

    // PDF.js 6 enums (pdf.mjs: AnnotationEditorType / AnnotationEditorParamsType)
    const ED = { NONE: 0, FREETEXT: 3, HIGHLIGHT: 9, STAMP: 13, INK: 15, SIGNATURE: 101 };
    const PARAM = { FREETEXT_SIZE: 11, FREETEXT_COLOR: 12, INK_COLOR: 21, INK_THICKNESS: 22, HIGHLIGHT_COLOR: 31 };
    const CURSOR = { select: 0, hand: 1 };
    const SCROLL = { vertical: 0, horizontal: 1, wrapped: 2, page: 3 };
    const SPREAD = { none: 0, odd: 1, even: 2 };
    const SIDEBAR = { none: 0, thumbs: 1, outline: 2 };

    const frame = () => document.getElementById('pdf-iframe');
    function app() {
        try { const f = frame(); return (f && f.contentWindow && f.contentWindow.PDFViewerApplication) || null; } catch (e) { return null; }
    }
    function ready() { const a = app(); return !!(a && a.pdfDocument && a.eventBus); }
    function bus(name, data) {
        const a = app(); if (!a || !a.eventBus) return false;
        a.eventBus.dispatch(name, Object.assign({ source: window }, data || {}));
        return true;
    }
    const t = (k, v) => (window.Alpine ? Alpine.store('i18n').translate(k, v || {}) : k);
    const toast = (k, type, v) => window.showToast && window.showToast(t(k, v), type || 'info');

    // ── 1. Options, before the viewer runs ───────────────────────────────────
    // CVE-2024-4367 is fixed in the PDF.js code itself (>= 4.2.67); these are
    // defence in depth and keep the viewer offline and quiet.
    document.addEventListener('webviewerloaded', (e) => {
        const src = e.detail && e.detail.source;
        const f = frame();
        if (!f || !src || src !== f.contentWindow) return;
        const o = src.PDFViewerApplicationOptions;
        if (!o || typeof o.set !== 'function') return;
        const set = (k, v) => { try { o.set(k, v); } catch (err) { /* option absent in this build */ } };
        set('disablePreferences', true);        // no localStorage prefs overriding ours
        set('enableScripting', false);          // no PDF JavaScript
        set('defaultUrl', '');                  // never fall back to the sample PDF
        set('disableHistory', true);            // RT keeps the reading position itself
        set('historyUpdateUrl', false);
        set('enableAltText', false);            // no alt-text model download
        set('enableGuessAltText', false);
        set('enableAltTextModelDownload', false);
        set('enableNewAltTextWhenAddingImage', false);
        set('enableSignatureEditor', true);     // typed / drawn / image signature
        set('enableHighlightFloatingButton', false);   // RT has its own selection toolbar
        set('enablePermissions', true);         // respect the document's no-print / no-copy flags
        set('sidebarViewOnLoad', SIDEBAR.none);
        set('externalLinkTarget', 2);           // _blank: links are intercepted by the workspace
        set('pdfBugEnabled', false);
    });

    // ── 2. Chrome: the PDF.js toolbar is replaced by the ribbon ──────────────
    // The toolbar row collapses to zero height and becomes invisible; the
    // floating panels anchored in it (thumbnails, find bar, editor colour
    // pickers) stay visible when they open.
    const VIEWER_CSS = `
        :root, html[data-toolbar-density] { --toolbar-height: 0px !important; }
        .toolbar { height: 0 !important; overflow: visible !important; }
        #toolbarContainer {
            visibility: hidden !important; height: 0 !important; min-height: 0 !important;
            padding: 0 !important; border: 0 !important; box-shadow: none !important; background: none !important;
        }
        #viewsManager, #findbar:not(.hidden), .editorParamsToolbar:not(.hidden),
        #editorSignatureParamsToolbar:not(.hidden), .doorHanger:not(.hidden), .doorHangerRight:not(.hidden) {
            visibility: visible !important;
        }
        #findbar { margin-top: 8px; }
        #loadingBar { top: 0 !important; }
    `;
    function injectChrome() {
        try {
            const doc = frame().contentDocument;
            if (!doc || doc.getElementById('rt-viewer-chrome')) return;
            const s = doc.createElement('style');
            s.id = 'rt-viewer-chrome';
            s.textContent = VIEWER_CSS;
            (doc.head || doc.documentElement).appendChild(s);
        } catch (e) { /* frame not ready */ }
    }
    // As early as possible on each load (before the first paint of the toolbar)
    document.addEventListener('webviewerloaded', (e) => {
        const f = frame();
        if (f && e.detail && e.detail.source === f.contentWindow) injectChrome();
    });

    // ── 3. Viewer state mirrored for the ribbon ──────────────────────────────
    document.addEventListener('alpine:init', () => {
        Alpine.store('viewer', {
            editor: 'none',        // none | freetext | ink | stamp | signature
            cursor: 'select',      // select | hand
            scroll: 'vertical',    // vertical | page | wrapped | horizontal
            spread: 'none',        // none | odd | even
            thumbs: false,
            color: '#e5383b',      // pen / text colour
            dirty: false,          // unsaved PDF.js annotations
            shape: 'none',         // none | rect | ellipse | line | arrow (js/shapes.js)
            shapeWidth: 2,         // points
            shapeFill: 'none',     // none | tint | solid
        });
    });
    const vstore = () => (window.Alpine ? Alpine.store('viewer') : null);

    // Python knows about unsaved changes: the window's close button and the
    // documents opened from outside (dialog, drop, Explorer) ask first.
    let pushedDirty = null;
    function pushDirty() {
        const s = vstore(); if (!s) return;
        const d = !!s.dirty;
        const api = window.pywebview && window.pywebview.api;
        if (d === pushedDirty || !api || !api.set_unsaved_changes) return;
        pushedDirty = d;
        try { api.set_unsaved_changes(d); } catch (e) { pushedDirty = null; }
    }
    document.addEventListener('alpine:initialized', () => { Alpine.effect(() => { void Alpine.store('viewer').dirty; pushDirty(); }); });
    window.addEventListener('python-api-ready', () => { pushedDirty = null; pushDirty(); });
    setInterval(pushDirty, 2000);      // the bridge may come after the first change

    let attached = null;
    function attach() {
        const a = app();
        if (!a || !a.eventBus || !a.pdfDocument || attached === a.pdfDocument) return;
        attached = a.pdfDocument;
        injectChrome();
        const s = vstore(); if (!s) return;
        Object.assign(s, { editor: 'none', cursor: 'select', scroll: 'vertical', spread: 'none', thumbs: false, dirty: false, shape: 'none' });
        const names = Object.fromEntries(Object.entries(ED).map(([k, v]) => [v, k.toLowerCase()]));
        a.eventBus.on('annotationeditormodechanged', (ev) => { s.editor = names[ev.mode] || 'none'; });
        a.eventBus.on('switchcursortool', (ev) => { s.cursor = ev.tool === CURSOR.hand ? 'hand' : 'select'; });
        a.eventBus.on('scrollmodechanged', (ev) => { s.scroll = Object.keys(SCROLL).find((k) => SCROLL[k] === ev.mode) || 'vertical'; });
        a.eventBus.on('spreadmodechanged', (ev) => { s.spread = Object.keys(SPREAD).find((k) => SPREAD[k] === ev.mode) || 'none'; });
        a.eventBus.on('annotationeditorstateschanged', (ev) => {
            const d = ev && ev.details;
            if (d && typeof d.hasSomethingToUndo === 'boolean') s.dirty = s.dirty || d.hasSomethingToUndo;
        });
        a.eventBus.on('sidebarviewchanged', (ev) => { s.thumbs = ev.view === SIDEBAR.thumbs; });
        // Form fields typed in, editors added or moved: the document has changes to save
        const storage = a.pdfDocument.annotationStorage;
        if (storage) {
            const prev = storage.onSetModified;
            storage.onSetModified = function () { if (prev) prev.apply(this, arguments); s.dirty = true; };
        }
    }
    setInterval(attach, 400);

    // ── 4. Commands ──────────────────────────────────────────────────────────
    function need() {
        if (ready()) return app();
        toast('rb_open_first', 'info');
        return null;
    }

    const viewer = {
        ED, ready, app,

        print() {
            const a = need(); if (!a) return;
            if (a.supportsPrinting === false) { toast('rb_print_unavailable', 'warning'); return; }
            try { a.triggerPrinting(); } catch (e) { bus('print'); }
        },

        /** Floating page thumbnails panel of PDF.js. */
        toggleThumbnails() {
            const a = need(); if (!a) return;
            const vm = a.viewsManager || a.pdfSidebar;
            if (!vm) { toast('rb_unavailable', 'warning'); return; }
            const open = vm.isOpen && vm.visibleView === SIDEBAR.thumbs;
            try {
                if (open) vm.close(); else vm.switchView(SIDEBAR.thumbs, true);
            } catch (e) { try { vm.toggle(); } catch (e2) { } }
            const s = vstore(); if (s) s.thumbs = !open;
        },

        /** PDF.js annotation editors; the same mode again switches back to "none". */
        setEditor(kind) {
            const a = need(); if (!a) return;
            const mode = ED[String(kind || 'none').toUpperCase()];
            if (mode === undefined) return;
            const s = vstore();
            const next = (s && s.editor === kind) ? ED.NONE : mode;
            if (next !== ED.NONE && window.RT.shapes) RT.shapes.stop();   // one tool at a time
            bus('switchannotationeditormode', { mode: next });
            if (s) s.editor = next === ED.NONE ? 'none' : kind;
            if (next === ED.INK) viewer.setColor(s ? s.color : null, 'ink');
            if (next === ED.FREETEXT) viewer.setColor(s ? s.color : null, 'freetext');
        },

        setColor(color, which) {
            const s = vstore();
            if (color && s) s.color = color;
            const c = (s && s.color) || color; if (!c) return;
            if (color && window.RT.shapes) RT.shapes.onColor(c);
            const ed = which || (s && s.editor);
            if (ed === 'ink') bus('switchannotationeditorparams', { type: PARAM.INK_COLOR, value: c });
            else if (ed === 'freetext') bus('switchannotationeditorparams', { type: PARAM.FREETEXT_COLOR, value: c });
        },

        setCursor(tool) {
            if (!need()) return;
            bus('switchcursortool', { tool: CURSOR[tool] || 0 });
            const s = vstore(); if (s) s.cursor = tool === 'hand' ? 'hand' : 'select';
        },

        setScroll(mode) {
            if (!need()) return;
            bus('switchscrollmode', { mode: SCROLL[mode] || 0 });
            const s = vstore(); if (s) s.scroll = mode;
        },

        setSpread(mode) {
            if (!need()) return;
            bus('switchspreadmode', { mode: SPREAD[mode] || 0 });
            const s = vstore(); if (s) s.spread = mode;
        },

        /** Fit presets: PDF.js computes the scale, both panes then follow it. */
        zoomPreset(preset) {
            const a = need(); if (!a) return;
            try {
                a.pdfViewer.currentScaleValue = preset;      // page-width | page-fit | page-actual
                const pct = Math.round((a.pdfViewer.currentScale || 1) * 100);
                window.dispatchEvent(new CustomEvent('trigger-zoom-set', { detail: { percent: pct } }));
            } catch (e) { }
        },

        go(where) {
            const a = need(); if (!a) return;
            if (where === 'first') a.page = 1;
            else if (where === 'last') a.page = a.pagesCount;
            else if (where === 'next') a.pdfViewer.nextPage();
            else if (where === 'prev') a.pdfViewer.previousPage();
        },

        async gotoPage() {
            const a = need(); if (!a) return;
            const dialogs = Alpine.store('dialogs');
            const msg = t('rb_goto_prompt', { n: a.pagesCount });
            const raw = dialogs && dialogs.prompt ? await dialogs.prompt(msg, t('rb_goto')) : window.prompt(msg, String(a.page));
            const n = parseInt(raw, 10);
            if (n >= 1 && n <= a.pagesCount) a.page = n;
        },

        undo() {
            const a = need(); if (!a) return;
            // Shapes first while their tool is on, or when PDF.js has nothing to undo
            if (window.RT.shapes && RT.shapes.undoFirst() && RT.shapes.undo()) return;
            bus('editingaction', { name: 'undo' });
        },

        /**
         * PDF bytes with the PDF.js annotations (text boxes, pen, signatures,
         * images, filled form fields), handed to Python which merges the
         * reader's highlights and the shapes and writes the copy through a
         * save dialog.
         */
        async saveAnnotated() {
            const a = need(); if (!a) return;
            const api = window.pywebview && window.pywebview.api;
            if (!api || !api.save_annotated_pdf) { toast('rb_unavailable', 'warning'); return; }
            let bytes;
            try {
                // No edits in the viewer: the original bytes (the reader's marks are added in Python)
                const storage = a.pdfDocument.annotationStorage;
                bytes = storage && storage.size > 0 ? await a.pdfDocument.saveDocument() : await a.pdfDocument.getData();
            } catch (e) {
                console.warn('[viewer] saveDocument', e);
                bytes = await a.pdfDocument.getData();
            }
            if (!bytes || !bytes.length) { toast('rb_save_failed', 'error'); return; }
            if (bytes.length > 300 * 1024 * 1024) { toast('rb_save_too_big', 'warning'); return; }
            const b64 = toBase64(bytes);
            // Rectangles, ellipses, lines and arrows become PDF annotations in Python
            const shapes = window.RT.shapes ? RT.shapes.exportList() : [];
            const res = await api.save_annotated_pdf(b64, JSON.stringify(shapes));
            if (res && res.status === 'success') markSaved();
            return (res && res.status) || 'error';
        },

        /** Unsaved annotations in the open document (shapes, pen, text boxes, forms…). */
        unsaved() { const s = vstore(); return !!(s && s.dirty && ready()); },

        /** Forget the unsaved annotations: the document is about to be left. */
        discard() {
            const a = app();
            try { if (a && a.pdfDocument && a.pdfDocument.annotationStorage.resetModified) a.pdfDocument.annotationStorage.resetModified(); } catch (e) { }
            if (window.RT.shapes) RT.shapes.discard();
            const s = vstore(); if (s) s.dirty = false;
        },

        /**
         * "Save changes?" before the document is left: true when it may be
         * left (saved or discarded), false to stay.
         */
        async confirmLeave() {
            if (!viewer.unsaved()) return true;
            if (leaving) return leaving;
            leaving = (async () => {
                const dialogs = Alpine.store('dialogs');
                const name = (window.RT.store && (RT.store().tabs.find((x) => x.path === RT.store().activePath) || {}).name) || '';
                const pick = await dialogs.choose(t('rb_unsaved_msg', { name }), t('rb_unsaved_title'), [
                    { id: 'cancel', label: t('cancel_btn') },
                    { id: 'discard', label: t('rb_unsaved_discard') },
                    { id: 'save', label: t('rb_unsaved_save'), primary: true },
                ]);
                if (pick === 'discard') { viewer.discard(); return true; }
                if (pick === 'save') return (await viewer.saveAnnotated()) === 'success';
                return false;
            })();
            try { return await leaving; } finally { leaving = null; }
        },
    };

    let leaving = null;

    function markSaved() {
        const a = app();
        // PDF.js would otherwise still hold the page on reload ("leave the page?")
        try { if (a && a.pdfDocument && a.pdfDocument.annotationStorage.resetModified) a.pdfDocument.annotationStorage.resetModified(); } catch (e) { }
        const s = vstore(); if (s) s.dirty = false;
    }

    // Python asks (a document opened from outside, the window closing)
    window.addEventListener('confirm-leave', async (e) => {
        const d = e.detail || {};
        const api = window.pywebview && window.pywebview.api;
        if (!(await viewer.confirmLeave()) || !api) return;
        if (d.action === 'open' && d.path) api.extract_pdf(d.path, true);
        else if (d.action === 'quit') api.window_force_close();
    });

    function toBase64(u8) {
        let out = '';
        const CH = 0x8000;
        for (let i = 0; i < u8.length; i += CH) out += String.fromCharCode.apply(null, u8.subarray(i, i + CH));
        return btoa(out);
    }

    window.RT = window.RT || {};
    window.RT.viewer = viewer;
    window.RT.unsaved = () => viewer.unsaved();
    window.RT.confirmLeave = () => viewer.confirmLeave();
})();
