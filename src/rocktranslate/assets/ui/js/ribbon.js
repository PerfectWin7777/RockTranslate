/**
 * RockTranslate — Title bar + ribbon (2.09)
 * Path: src/rocktranslate/assets/ui/js/ribbon.js
 *
 * One row replaces the system title bar: logo, ribbon tabs, command search
 * (Ctrl+K, also asks the document), active model and, on Windows, the
 * minimize / maximize / close buttons (core/api/window_api.py). Under it,
 * the ribbon of the active tab: groups of commands, big and small buttons.
 *
 * The ribbon is data: RT_RIBBON below. Each item:
 *   { id, icon, k (i18n label key), big, doc (needs an open document),
 *     run(c), on(c) (checked state), off(c) (disabled), menu(c) (dropdown
 *     entries {label, run, on}), hide(c) (not shown, e.g. Windows-only) }
 * `c` is the Alpine component (menubarController + ribbon state).
 *
 * License: MIT License
 */
(function () {
    'use strict';

    const ev = (name, detail) => () => window.dispatchEvent(new CustomEvent(name, detail === undefined ? undefined : { detail }));
    const cmd = (id) => () => { const c = RT.commands().find((x) => x.id === id); if (c) c.run(); };
    const sel = (act) => () => RT.runOnSelection(act);
    const layout = (mode) => ev('trigger-layout-change', { mode });
    const store = (name) => Alpine.store(name);
    const V = () => RT.viewer;
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const struct = (kind) => () => api() && api().export_structure(kind);
    const panel = (tab) => () => store('reader').togglePanel(tab);
    // Keyboard shortcuts shown in each button's tooltip (the old menus showed them).
    // They are handled in index.html (global keys) and js/reader.js (reader keys).
    const KB = {
        open: 'Ctrl+O', paste: 'Ctrl+V', export_browser: 'Ctrl+S', props: 'Ctrl+D', close: 'Ctrl+W',
        tr_all: 'Ctrl+Enter', tr_range: 'Ctrl+Shift+Enter',
        zoom_in: 'Ctrl+=', zoom_out: 'Ctrl+-', actual: 'Ctrl+0',
        v_pdf: 'Ctrl+1', v_trans: 'Ctrl+2', v_both: 'Ctrl+3',
        side: 'Ctrl+B', progress: 'Ctrl+Q', fullscreen: 'F11', night: 'Ctrl+Shift+N',
        palette: 'Ctrl+K', search: 'Ctrl+F', ask: 'Ctrl+J', snapshot: 'Ctrl+Shift+S', prefs: 'Ctrl+,',
        translate_sel: 'Ctrl+T', explain: 'Ctrl+E', discuss: 'Ctrl+L', highlight: 'Ctrl+H',
        // Off: the original still shows while Ctrl is held
        hover: (c) => (c.hoverOriginal ? '' : c.t('ctrl_hover')),
    };
    const ask = (q) => {
        const r = store('reader');
        r.panelOpen = false; r.togglePanel('ask');
        if (q) setTimeout(() => window.dispatchEvent(new CustomEvent('reader-ask-question', { detail: { q } })), 60);
        else setTimeout(() => window.dispatchEvent(new CustomEvent('reader-focus-ask')), 80);
    };
    const openAsk = () => { const r = store('reader'); r.panelOpen = false; r.togglePanel('ask'); };
    const search = () => {
        const r = store('reader');
        r.panelOpen = false; r.togglePanel('search');
        setTimeout(() => window.dispatchEvent(new CustomEvent('reader-focus-search')), 80);
    };
    const running = () => store('trans').running;
    const lay = () => store('reader').layout || 'both';

    const LANGS = [['Français', 'French'], ['English', 'English'], ['Español', 'Spanish'], ['Deutsch', 'German'],
        ['Português', 'Portuguese'], ['Italiano', 'Italian'], ['العربية', 'Arabic'], ['中文', 'Chinese (Simplified)'],
        ['日本語', 'Japanese'], ['Русский', 'Russian']];
    // Name of a target language in its own script (home screen, Translate tab)
    window.RT_LANG_LABEL = (code) => { const l = LANGS.find(([, c]) => c === code); return l ? l[0] : code; };
    const APP_LANGS = [['English', 'en'], ['Français', 'fr'], ['Español', 'es'], ['Deutsch', 'de']];
    const PEN_COLORS = [['#e5383b', 'rb_c_red'], ['#1d1d1f', 'rb_c_black'], ['#0a66e8', 'rb_c_blue'],
        ['#1e9e57', 'rb_c_green'], ['#ff9f0a', 'rb_c_orange'], ['#8e44ad', 'rb_c_purple']];

    // Items shared by several tabs
    const I = {
        open: { id: 'open', icon: 'folder-open', k: 'rb_open', run: ev('trigger-file-picker') },
        exportPdf: { id: 'export_pdf', icon: 'file-down', k: 'rb_translated_pdf', doc: 1, run: (c) => c.triggerAction('export-pdf-direct') },
        sbs: { id: 'sbs', icon: 'columns-2', k: 'rb_sbs', doc: 1, run: () => api().export_side_by_side() },
        notesMd: { id: 'notes_md', icon: 'notebook-pen', k: 'rb_notes_md', doc: 1, run: ev('reader-export-notes') },
        tmx: { id: 'tmx', icon: 'file-output', k: 'rb_tmx', doc: 1, run: () => api().export_tmx() },
        marksPdf: { id: 'marks_pdf', icon: 'highlighter', k: 'rb_marks_pdf', doc: 1, run: () => api().export_highlights_pdf() },
        jsonMd: { id: 'json_md', icon: 'file-braces', k: 'rb_json_md', doc: 1, run: struct('json_md') },
        tables: { id: 'tables', icon: 'table', k: 'rb_tables', doc: 1, run: struct('tables') },
        figures: { id: 'figures', icon: 'images', k: 'rb_figures', doc: 1, run: struct('figures') },
        chunks: { id: 'chunks', icon: 'blocks', k: 'rb_chunks', doc: 1, run: struct('chunks') },
        print: { id: 'print', icon: 'printer', k: 'rb_print', doc: 1, run: () => V().print() },
        snapshot: { id: 'snapshot', icon: 'scan', k: 'rb_snapshot', doc: 1, run: () => RT.startSnapshot('original') },
        pageImg: { id: 'page_img', icon: 'image', k: 'rb_page_image', doc: 1, run: () => RT.copyOriginalPage() },
        tpageImg: { id: 'tpage_img', icon: 'image-plus', k: 'rb_tpage_image', doc: 1, run: () => RT.copyTranslatedPage() },
        vPdf: { id: 'v_pdf', icon: 'file', k: 'rb_view_original', doc: 1, run: layout('pdf_only'), on: () => lay() === 'pdf_only' },
        vBoth: { id: 'v_both', icon: 'columns-2', k: 'rb_view_both', doc: 1, run: layout('both'), on: () => lay() === 'both' },
        vTrans: { id: 'v_trans', icon: 'languages', k: 'rb_view_translation', doc: 1, run: layout('trans_only'), on: () => lay() === 'trans_only' },
        trAll: { id: 'tr_all', icon: 'languages', k: 'rb_translate_all', doc: 1, run: (c) => c.triggerAction('toggle-translation'),
                 on: running, label: (c) => c.t(running() ? 'rb_stop' : 'rb_translate_all') },
        trPage: { id: 'tr_page', icon: 'file-text', k: 'rb_translate_page', doc: 1, run: () => RT.translatePages([store('reader').currentPage - 1], true) },
        trRange: { id: 'tr_range', icon: 'files', k: 'rb_pages_choice', doc: 1, run: (c) => c.triggerAction('toggle-translation-range') },
        continuous: { id: 'continuous', icon: 'repeat', k: 'rb_continuous', doc: 1, run: () => RT.setContinuous(!store('reader').continuous), on: () => store('reader').continuous },
        askDoc: { id: 'ask', icon: 'message-circle-question', k: 'rb_ask', doc: 1, run: () => ask() },
        summary: { id: 'summary', icon: 'scroll-text', k: 'rb_summarize', doc: 1, run: (c) => ask(c.t('rb_summary_question')) },
        hover: { id: 'hover', icon: 'mouse-pointer-2', k: 'rb_hover_original', tip: 'prefs_hover_original_hint', run: (c) => c.toggleHoverOriginal(), on: (c) => c.hoverOriginal },
        glossary: { id: 'glossary', icon: 'book-a', k: 'rb_glossary', doc: 1, run: panel('glossary'), on: () => store('reader').panelOpen && store('reader').panelTab === 'glossary' },
        shortcuts: { id: 'shortcuts', icon: 'keyboard', k: 'rb_shortcuts', run: cmd('shortcuts') },
        rotL: { id: 'rot_l', icon: 'rotate-ccw', k: 'rb_rotate_left', doc: 1, run: () => RT.rotate(-90) },
        rotR: { id: 'rot_r', icon: 'rotate-cw', k: 'rb_rotate_right', doc: 1, run: () => RT.rotate(90) },
        saveAnnot: { id: 'save_annot', icon: 'save', k: 'rb_save_annotated', doc: 1, run: () => V().saveAnnotated() },
        night: { id: 'night', icon: 'moon', k: 'rb_night', doc: 1, run: () => RT.setNight(!store('reader').night), on: () => store('reader').night },
    };

    const RT_RIBBON = [
        { id: 'file', k: 'rb_tab_file', groups: [
            { k: 'rb_g_open', items: [{ ...I.open, big: 1 },
                { id: 'open_link', icon: 'link', k: 'rb_open_link', run: cmd('open-link') },
                { id: 'paste', icon: 'clipboard-paste', k: 'rb_paste_open', run: () => RT.openClipboard() },
                { id: 'recent', icon: 'history', k: 'rb_recent', menu: (c) => c.recentMenu() }] },
            { k: 'rb_g_document', items: [
                { id: 'props', icon: 'info', k: 'rb_properties', doc: 1, run: (c) => c.triggerAction('show-properties') },
                I.saveAnnot,
                { id: 'close', icon: 'circle-x', k: 'rb_close', doc: 1, run: (c) => c.triggerAction('close-doc') }] },
            { k: 'rb_g_export', items: [{ ...I.exportPdf, big: 1 },
                { id: 'export_browser', icon: 'globe', k: 'rb_export_browser', doc: 1, run: (c) => c.triggerAction('export-pdf') },
                I.sbs, I.notesMd, I.tmx, I.marksPdf] },
            { k: 'rb_g_print', items: [{ ...I.print, big: 1 }] },
            { k: 'rb_g_system', items: [
                { id: 'default_reader', icon: 'app-window', k: 'rb_default_reader', run: (c) => c.makeDefaultReader(),
                  on: (c) => c.isDefaultReader, label: (c) => c.t(c.isDefaultReader ? 'rb_default_reader_on' : 'rb_default_reader'),
                  hide: (c) => c.win.platform !== 'windows' },
                { id: 'quit', icon: 'log-out', k: 'rb_quit', run: (c) => c.quitApplication() }] },
        ] },
        { id: 'home', k: 'rb_tab_home', groups: [
            { k: 'rb_g_tools', items: [
                { id: 'hand', icon: 'hand', k: 'rb_hand', doc: 1, run: () => V().setCursor('hand'), on: () => store('viewer').cursor === 'hand' },
                { id: 'select', icon: 'text-cursor', k: 'rb_select', doc: 1, run: () => V().setCursor('select'), on: () => store('viewer').cursor === 'select' },
                I.snapshot] },
            { k: 'rb_g_navigate', items: [
                { id: 'prev', icon: 'chevron-left', k: 'rb_prev', doc: 1, run: () => V().go('prev') },
                { id: 'next', icon: 'chevron-right', k: 'rb_next', doc: 1, run: () => V().go('next') },
                { id: 'goto', icon: 'hash', k: 'rb_goto', doc: 1, run: () => V().gotoPage() }] },
            { k: 'rb_g_zoom', items: [
                { id: 'zoom_in', icon: 'zoom-in', k: 'rb_zoom_in', doc: 1, run: ev('trigger-zoom-in') },
                { id: 'zoom_out', icon: 'zoom-out', k: 'rb_zoom_out', doc: 1, run: ev('trigger-zoom-out') },
                { id: 'actual', icon: 'ratio', k: 'rb_actual_size', doc: 1, run: () => V().zoomPreset('page-actual') },
                { id: 'fit_width', icon: 'move-horizontal', k: 'rb_fit_width', doc: 1, run: () => V().zoomPreset('page-width') },
                { id: 'fit_page', icon: 'maximize', k: 'rb_fit_page', doc: 1, run: () => V().zoomPreset('page-fit') }] },
            { k: 'rb_g_view', items: [I.vPdf, I.vBoth, I.vTrans] },
            { k: 'rb_g_rotate', items: [I.rotL, I.rotR] },
            { k: 'rb_g_translation', items: [{ ...I.trPage, big: 1 }, I.trAll, I.continuous, I.trRange] },
            { k: 'rb_g_assistant', items: [{ ...I.askDoc, big: 1 }, I.summary] },
        ] },
        { id: 'translate', k: 'rb_tab_translate', groups: [
            { k: 'rb_g_run', items: [{ ...I.trAll, big: 1 }, I.trPage, I.trRange, I.continuous] },
            { k: 'rb_g_language', items: [
                { id: 'lang', icon: 'globe', k: 'rb_target_lang', menu: (c) => c.langMenu(), label: (c) => c.langLabel() },
                { id: 'refs', icon: 'book-open', k: 'rb_translate_refs', run: () => RT.toggleReferences(), on: () => store('reader').translateRefs },
                I.hover] },
            { k: 'rb_g_engine', items: [
                { id: 'engine', icon: 'sliders-horizontal', k: 'rb_engine', run: (c) => c.triggerAction('show-trans-settings') },
                { id: 'keys', icon: 'key-round', k: 'rb_api_keys', run: (c) => c.triggerAction('show-api-config') },
                { id: 'ollama', icon: 'cpu', k: 'rb_local_model', run: (c) => c.triggerAction('show-api-config') }] },
            { k: 'rb_g_glossary', items: [I.glossary, I.tmx] },
            { k: 'rb_g_export', items: [I.exportPdf, I.sbs] },
            { k: 'rb_g_cache', items: [
                { id: 'retranslate', icon: 'refresh-cw', k: 'rb_retranslate', doc: 1, run: (c) => c.retranslatePage(), off: running },
                { id: 'clear_cache', icon: 'eraser', k: 'rb_clear_cache', run: (c) => c.triggerAction('clear-cache') },
                { id: 'sys_settings', icon: 'monitor-cog', k: 'rb_system_cache', run: (c) => c.triggerAction('show-system-settings') }] },
        ] },
        { id: 'annotate', k: 'rb_tab_annotate', groups: [
            { k: 'rb_g_text', items: [
                { id: 'highlight', icon: 'highlighter', k: 'rb_highlight', big: 1, doc: 1, run: sel('highlight') },
                { id: 'underline', icon: 'underline', k: 'rb_underline', doc: 1, run: sel('underline') },
                { id: 'strike', icon: 'strikethrough', k: 'rb_strike', doc: 1, run: sel('strike') },
                { id: 'note', icon: 'sticky-note', k: 'rb_notes', doc: 1, run: panel('notes'), on: () => store('reader').panelOpen && store('reader').panelTab === 'notes' }] },
            { k: 'rb_g_draw', items: [
                { id: 'freetext', icon: 'type', k: 'rb_textbox', doc: 1, run: () => V().setEditor('freetext'), on: () => store('viewer').editor === 'freetext' },
                { id: 'ink', icon: 'pen-line', k: 'rb_pen', doc: 1, run: () => V().setEditor('ink'), on: () => store('viewer').editor === 'ink' },
                { id: 'shapes', icon: 'shapes', k: 'rb_shapes', doc: 1, menu: (c) => c.shapeMenu(), on: () => store('viewer').shape !== 'none' },
                { id: 'stamp', icon: 'stamp', k: 'rb_image', doc: 1, run: () => V().setEditor('stamp'), on: () => store('viewer').editor === 'stamp' },
                { id: 'color', icon: 'pencil', k: 'rb_color', doc: 1, menu: (c) => c.colorMenu(), swatch: () => store('viewer').color }] },
            { k: 'rb_g_sign', items: [
                { id: 'signature', icon: 'signature', k: 'rb_signature', big: 1, doc: 1, run: () => V().setEditor('signature'), on: () => store('viewer').editor === 'signature' },
                { id: 'form', icon: 'clipboard-list', k: 'rb_fill_form', doc: 1, run: (c) => window.showToast(c.t('rb_form_hint'), 'info', 6000) }] },
            { k: 'rb_g_save', items: [{ ...I.saveAnnot, big: 1 },
                { id: 'undo', icon: 'undo-2', k: 'rb_undo', doc: 1, run: () => V().undo() }] },
            { k: 'rb_g_copy', items: [
                { id: 'clean_copy', icon: 'copy', k: 'rb_clean_copy', doc: 1, run: sel('copy') },
                { id: 'cite', icon: 'quote', k: 'rb_cite', doc: 1, run: sel('cite') },
                I.pageImg] },
            { k: 'rb_g_export', items: [I.marksPdf, I.notesMd] },
        ] },
        { id: 'view', k: 'rb_tab_view', groups: [
            { k: 'rb_g_layout', items: [
                { id: 'single', icon: 'file', k: 'rb_single_page', doc: 1, run: () => { V().setSpread('none'); V().setScroll('page'); },
                  on: () => store('viewer').scroll === 'page' && store('viewer').spread === 'none' },
                { id: 'scroll', icon: 'gallery-vertical', k: 'rb_continuous_scroll', doc: 1, run: () => { V().setSpread('none'); V().setScroll('vertical'); },
                  on: () => store('viewer').scroll === 'vertical' && store('viewer').spread === 'none' },
                { id: 'two', icon: 'book-open', k: 'rb_two_pages', doc: 1, run: () => { V().setScroll('vertical'); V().setSpread('odd'); },
                  on: () => store('viewer').spread !== 'none' }] },
            { k: 'rb_g_views', items: [I.vPdf, I.vBoth, I.vTrans] },
            { k: 'rb_g_reading', items: [I.night,
                { id: 'fullscreen', icon: 'expand', k: 'rb_fullscreen', run: (c) => c.toggleFullscreen(), on: (c) => c.isFullscreen },
                I.hover] },
            { k: 'rb_g_panels', items: [
                { id: 'thumbs', icon: 'layout-grid', k: 'rb_thumbnails', doc: 1, run: () => V().toggleThumbnails(), on: () => store('viewer').thumbs },
                { id: 'toc', icon: 'list-tree', k: 'rb_toc', doc: 1, run: panel('toc'), on: () => store('reader').panelOpen && store('reader').panelTab === 'toc' },
                { id: 'side', icon: 'panel-right', k: 'rb_ai_panel', doc: 1, run: () => store('reader').togglePanel(), on: () => store('reader').panelOpen },
                { id: 'progress', icon: 'activity', k: 'rb_progress', run: (c) => c.toggleProgressPanel(), on: (c) => c.showProgressPanel }] },
            { k: 'rb_g_theme', items: [
                { id: 'light', icon: 'sun', k: 'rb_light', run: () => store('theme').set('light'), on: () => store('theme').mode === 'light' },
                { id: 'dark', icon: 'moon', k: 'rb_dark', run: () => store('theme').set('dark'), on: () => store('theme').mode === 'dark' },
                { id: 'system', icon: 'monitor', k: 'rb_system', run: () => store('theme').set('system'), on: () => store('theme').mode === 'system' }] },
        ] },
        { id: 'ai', k: 'rb_tab_ai', groups: [
            { k: 'rb_g_document', items: [{ ...I.askDoc, big: 1 }, I.summary,
                { id: 'doc_glossary', icon: 'book-a', k: 'rb_doc_glossary', doc: 1, run: panel('glossary') }] },
            { k: 'rb_g_passage', items: [
                { id: 'explain', icon: 'lightbulb', k: 'rb_explain', doc: 1, run: sel('explain') },
                { id: 'discuss', icon: 'messages-square', k: 'rb_discuss', doc: 1, run: sel('chat') },
                { id: 'translate_sel', icon: 'languages', k: 'rb_translate_sel', doc: 1, run: sel('translate') }] },
            { k: 'rb_g_voice', items: [
                { id: 'read_aloud', icon: 'volume-2', k: 'rb_read_aloud', doc: 1, run: (c) => c.readAloud(), on: (c) => c.speaking },
                { id: 'dictate', icon: 'mic', k: 'rb_dictate', doc: 1, run: (c) => c.dictate(), on: (c) => c.recording,
                  label: (c) => c.t(c.recording ? 'rb_dictate_stop' : (c.transcribing ? 'rd_transcribing' : 'rb_dictate')) }] },
            { k: 'rb_g_several', items: [
                { id: 'multi', icon: 'library', k: 'rb_multi_docs', big: 1, doc: 1, run: (c) => c.askSeveral() },
                { id: 'compare', icon: 'git-compare', k: 'rb_compare', doc: 1, run: (c) => c.severalTask('compare') },
                { id: 'synthesis', icon: 'pen-tool', k: 'rb_synthesis', doc: 1, run: (c) => c.severalTask('synthesis') }] },
        ] },
        { id: 'tools', k: 'rb_tab_tools', groups: [
            { k: 'rb_g_search', items: [
                { id: 'search', icon: 'search', k: 'rb_search', big: 1, doc: 1, run: search }] },
            { k: 'rb_g_capture', items: [I.snapshot, I.pageImg, I.tpageImg] },
            { k: 'rb_g_extract', items: [I.jsonMd, I.tables, I.figures, I.chunks] },
            { k: 'rb_g_pages', items: [
                { id: 'extract_pages', icon: 'scissors', k: 'rb_extract_pages', doc: 1, run: (c) => c.extractPages() },
                { id: 'merge', icon: 'combine', k: 'rb_merge', run: (c) => c.mergePdfs() },
                I.rotR] },
            { k: 'rb_g_scans', items: [
                { id: 'ocr', icon: 'scan-text', k: 'rb_ocr', big: 1, doc: 1, run: () => window.RT_OCR && RT_OCR.readCurrent() },
                { id: 'ocr_engine', icon: 'sliders-horizontal', k: 'rb_ocr_engine', doc: 1, run: () => window.RT_OCR && RT_OCR.openEngines() }] },
            { k: 'rb_g_settings', items: [
                { id: 'prefs', icon: 'settings', k: 'rb_preferences', run: ev('open-preferences', {}) },
                { id: 'app_lang', icon: 'languages', k: 'rb_app_lang', menu: (c) => c.appLangMenu() },
                { id: 'classic', icon: 'app-window', k: 'rb_classic_titlebar', run: (c) => c.toggleClassicTitlebar(),
                  on: (c) => c.win.classic, hide: (c) => c.win.platform !== 'windows' },
                { id: 'reset_all', icon: 'rotate-ccw', k: 'rb_reset_all', run: (c) => c.triggerAction('reset-settings') }] },
        ] },
        { id: 'help', k: 'rb_tab_help', groups: [
            { k: 'rb_g_learn', items: [I.shortcuts,
                { id: 'palette', icon: 'command', k: 'rb_all_commands', run: () => RT.palette.open() },
                { id: 'docs', icon: 'book', k: 'rb_documentation', run: () => api().open_external_link('https://perfectwin7777.github.io/RockTranslate/') },
                { id: 'tour', icon: 'graduation-cap', k: 'rb_tour', run: (c) => c.startTour() }] },
            { k: 'rb_g_community', items: [
                { id: 'issues', icon: 'bug', k: 'rb_report_issue', run: () => api().open_external_link('https://github.com/PerfectWin7777/RockTranslate/issues') },
                { id: 'source', icon: 'git-branch', k: 'rb_source', run: () => api().open_external_link('https://github.com/PerfectWin7777/RockTranslate') },
                { id: 'website', icon: 'globe', k: 'rb_website', run: () => api().open_external_link('https://perfectwin7777.github.io/RockTranslate/') }] },
            { k: 'rb_g_about', items: [
                { id: 'about', icon: 'info', k: 'rb_about', big: 1, run: (c) => c.triggerAction('show-about') },
                { id: 'updates', icon: 'rocket', k: 'rb_updates', run: (c) => c.checkUpdates() }] },
        ] },
    ];
    window.RT_RIBBON = RT_RIBBON;

    // Colour family of each ribbon icon, by what the command does (css/ribbon.css)
    const TINTS = {
        blue: ['folder-open', 'link', 'clipboard-paste', 'history', 'file', 'info', 'hand', 'text-cursor', 'chevron-left',
            'chevron-right', 'hash', 'book-open', 'gallery-vertical', 'layout-grid', 'list-tree', 'panel-right', 'book',
            'app-window', 'monitor', 'library', 'columns-2', 'globe'],
        violet: ['languages', 'file-text', 'files', 'repeat', 'refresh-cw', 'book-a', 'chevrons-right', 'list-checks'],
        green: ['file-down', 'save', 'file-output', 'file-braces', 'table', 'images', 'blocks', 'printer', 'combine',
            'copy', 'quote', 'notebook-pen', 'git-branch'],
        amber: ['highlighter', 'underline', 'strikethrough', 'sticky-note', 'type', 'pen-line', 'shapes', 'stamp',
            'pencil', 'signature', 'clipboard-list', 'scissors', 'lightbulb', 'sun'],
        teal: ['message-circle-question', 'scroll-text', 'messages-square', 'volume-2', 'mic', 'git-compare', 'pen-tool',
            'search', 'scan-text', 'scan', 'image', 'image-plus', 'mouse-pointer-2'],
        sky: ['zoom-in', 'zoom-out', 'ratio', 'move-horizontal', 'maximize', 'expand', 'rotate-ccw', 'rotate-cw', 'moon'],
        red: ['circle-x', 'log-out', 'eraser', 'bug', 'undo-2'],
        indigo: ['sliders-horizontal', 'key-round', 'cpu', 'settings', 'keyboard', 'command', 'monitor-cog', 'activity',
            'graduation-cap', 'rocket'],
    };
    const TINT_OF = {};
    Object.entries(TINTS).forEach(([tint, icons]) => icons.forEach((icon) => { TINT_OF[icon] = tint; }));
    window.RT_TINT = (icon) => TINT_OF[icon] || 'blue';

    /** Every runnable ribbon command, for the command palette (deduplicated). */
    window.RT_RIBBON_COMMANDS = function (c) {
        const seen = new Set(), out = [];
        RT_RIBBON.forEach((tab) => tab.groups.forEach((g) => g.items.forEach((it) => {
            if (seen.has(it.id) || !it.run || (it.hide && it.hide(c))) return;
            seen.add(it.id);
            out.push({ id: 'rb-' + it.id, label: c.itemLabel(it), tab: c.t(tab.k), doc: !!it.doc, run: () => c.run(it) });
        })));
        return out;
    };

    // ── Alpine component: the menubar controller plus ribbon & window state ──
    window.ribbonController = function () {
        const c = menubarController();
        const baseInit = c.init;
        const pref = (k, d) => { try { const v = localStorage.getItem('rt-ribbon-' + k); return v === null ? d : v; } catch (e) { return d; } };
        const setPref = (k, v) => { try { localStorage.setItem('rt-ribbon-' + k, v); } catch (e) { } };

        return Object.assign(c, {
            tabs: RT_RIBBON,
            // No document at start: the File tab is the home screen (components/dashboard.html)
            tab: 'file',
            collapsed: pref('collapsed', '0') === '1',
            peek: false,                 // collapsed ribbon shown over the page after a tab click
            openMenu: null,              // id of the open dropdown item
            menuPos: { left: 0, top: 0 },
            speaking: false,
            recording: false,            // ribbon dictation (AI tab)
            transcribing: false,
            isDefaultReader: false,      // Windows: RockTranslate opens .pdf files
            win: { custom: false, maximized: false, platform: '', classic: false },

            init() {
                baseInit.call(this);
                window.RT_EXTRA_COMMANDS = () => RT_RIBBON_COMMANDS(this).filter((x) => !x.doc || this.docOpen());
                window.addEventListener('rt-window-state', (e) => { if (e.detail) Object.assign(this.win, e.detail); this.syncHeight(); });
                rtBridge.whenReady(async () => {
                    try {
                        const st = await api().get_window_state();
                        if (st) Object.assign(this.win, st);
                    } catch (e) { }
                    this.syncHeight();
                    this.refreshDefaultReader();
                });
                // Back from Windows' Default apps page: show the new state
                window.addEventListener('focus', () => this.refreshDefaultReader());
                window.addEventListener('trigger-close-all-menus', () => { this.openMenu = null; this.peek = false; });
                window.addEventListener('rt-select-tab', (e) => { if (e.detail && e.detail.id) this.selectTab(e.detail.id); });
                // A document opens: leave the home screen for the reader's tabs; the last one closes: back home
                let wasOpen = this.docOpen();
                Alpine.effect(() => {
                    const open = !!(Alpine.store('reader') && Alpine.store('reader').activePath);
                    if (open === wasOpen) return;
                    wasOpen = open;
                    setTimeout(() => this.onDocChange(open), 0);
                });
                window.addEventListener('keydown', (e) => {
                    if (e.key === 'Escape') { this.openMenu = null; this.peek = false; }
                    // Ctrl+P prints the original, Ctrl+F1 folds the ribbon (Office habit)
                    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'p') {
                        e.preventDefault(); if (RT.docOpen()) RT.viewer.print();
                    }
                    if ((e.ctrlKey || e.metaKey) && e.key === 'F1') { e.preventDefault(); this.toggleCollapsed(); }
                });
                this.syncHeight();
            },

            t(key, vars) { return Alpine.store('i18n').translate(key, vars || {}); },
            docOpen() { return !!(Alpine.store('reader') && Alpine.store('reader').activePath); },

            // ── tabs ──
            selectTab(id) {
                this.openMenu = null;
                if (this.collapsed) { this.peek = !(this.peek && this.tab === id); }
                const wasHome = this.backstage();
                this.tab = id;
                if (this.docOpen()) setPref('tab', id);
                if (this.backstage() !== wasHome) this.syncHeight();
            },
            // File tab with no document: the home screen stands in for the ribbon (Office backstage)
            backstage() { return this.tab === 'file' && !this.docOpen(); },
            onDocChange(open) {
                this.openMenu = null; this.peek = false;
                if (open) {
                    const want = window.RT_TAB_AFTER_OPEN, saved = pref('tab', 'home');
                    window.RT_TAB_AFTER_OPEN = null;
                    if (want) this.tab = want;
                    else if (this.tab === 'file') this.tab = saved === 'file' ? 'home' : saved;
                } else {
                    this.tab = 'file';
                    window.dispatchEvent(new CustomEvent('rt-home-shown'));
                }
                this.syncHeight();
            },
            toggleCollapsed() {
                this.collapsed = !this.collapsed; this.peek = false; this.openMenu = null;
                setPref('collapsed', this.collapsed ? '1' : '0');
                this.syncHeight();
            },
            ribbonVisible() { return (!this.collapsed || this.peek) && !this.backstage(); },
            currentGroups() { const t = this.tabs.find((x) => x.id === this.tab) || this.tabs[1]; return t.groups; },
            // The layout height under the bar (the peeked ribbon floats over the page)
            syncHeight() {
                const css = getComputedStyle(document.documentElement);
                const bar = parseFloat(css.getPropertyValue('--rt-titlebar-h')) || 32;
                const ribbon = parseFloat(css.getPropertyValue('--rt-ribbon-h')) || 92;
                const h = bar + (this.collapsed || this.backstage() ? 0 : ribbon);
                document.documentElement.style.setProperty('--rt-menubar-h', h + 'px');
                document.documentElement.classList.toggle('rt-custom-titlebar', !!this.win.custom);
                setTimeout(() => { try { RT.pdfFrame().contentWindow.dispatchEvent(new Event('resize')); } catch (e) { } }, 220);
            },

            // ── items ──
            itemLabel(it) { return it.label ? it.label(this) : this.t(it.k); },
            itemTitle(it) {
                const kb = KB[it.id], key = typeof kb === 'function' ? kb(this) : kb;
                let base = this.itemLabel(it) + (key ? ' (' + key + ')' : '');
                if (it.tip) base += ' · ' + this.t(it.tip);
                if (it.doc && !this.docOpen()) return base + ' · ' + this.t('rb_open_first');
                return base;
            },
            isOn(it) { try { return !!(it.on && it.on(this)); } catch (e) { return false; } },
            isOff(it) {
                if (it.doc && !this.docOpen()) return true;
                try { return !!(it.off && it.off(this)); } catch (e) { return false; }
            },
            isHidden(it) { try { return !!(it.hide && it.hide(this)); } catch (e) { return false; } },
            run(it, evt) {
                if (this.isOff(it)) return;
                if (it.menu) { this.toggleMenu2(it, evt); return; }
                this.openMenu = null; this.peek = false;
                try { it.run(this); } catch (e) { console.error('[Ribbon]', it.id, e); }
            },
            toggleMenu2(it, evt) {
                if (this.openMenu === it.id) { this.openMenu = null; return; }
                const b = evt && evt.currentTarget ? evt.currentTarget.getBoundingClientRect() : { left: 100, bottom: 120 };
                this.menuPos = { left: Math.min(b.left, window.innerWidth - 240), top: b.bottom + 4 };
                this.openMenu = it.id;
            },
            menuEntries() {
                let found = null;
                this.tabs.forEach((t) => t.groups.forEach((g) => g.items.forEach((it) => { if (it.id === this.openMenu) found = it; })));
                return found && found.menu ? found.menu(this) : [];
            },
            runEntry(entry) { this.openMenu = null; this.peek = false; if (entry && entry.run) entry.run(); },

            recentMenu() {
                const list = (this.recentFiles || []).slice(0, 12).map((f) => ({ label: f.name, title: f.path, run: () => this.loadRecentFile(f.path) }));
                if (!list.length) return [{ label: this.t('item_no_recent'), disabled: true }];
                return list.concat([{ divider: true }, { label: this.t('item_clear_history'), run: () => this.clearHistory() }]);
            },
            langMenu() { return LANGS.map(([name, code]) => ({ label: name, on: this.targetLang === code, run: () => this.setTargetLanguage(code) })); },
            langLabel() { return window.RT_LANG_LABEL(this.targetLang); },
            appLangMenu() { return APP_LANGS.map(([name, code]) => ({ label: name, on: Alpine.store('i18n').locale === code, run: () => this.setAppLanguage(code) })); },
            shapeMenu() {
                const v = Alpine.store('viewer'), S = RT.shapes;
                const kinds = [['rect', 'rb_shape_rect'], ['ellipse', 'rb_shape_ellipse'], ['line', 'rb_shape_line'], ['arrow', 'rb_shape_arrow']]
                    .map(([kind, k]) => ({ label: this.t(k), on: v.shape === kind, run: () => {
                        const first = v.shape === 'none';
                        S.setTool(kind);
                        if (first && v.shape !== 'none' && !this._shapesHinted) { this._shapesHinted = true; window.showToast(this.t('rb_shapes_hint'), 'info', 7000); }
                    } }));
                const widths = [[1, 'rb_shape_w1'], [2, 'rb_shape_w2'], [4, 'rb_shape_w4']]
                    .map(([w, k]) => ({ label: this.t(k), on: v.shapeWidth === w, run: () => S.setWidth(w) }));
                const fills = [['none', 'rb_shape_fill_none'], ['tint', 'rb_shape_fill_tint'], ['solid', 'rb_shape_fill_solid']]
                    .map(([f, k]) => ({ label: this.t(k), on: v.shapeFill === f, run: () => S.setFill(f) }));
                const end = [{ label: this.t('rb_shape_delete'), disabled: !S.hasSelection(), run: () => S.removeSelected() }];
                if (v.shape !== 'none') end.push({ label: this.t('rb_shape_done'), run: () => S.stop() });
                return kinds.concat([{ divider: true }], widths, [{ divider: true }], fills, [{ divider: true }], end);
            },
            colorMenu() {
                return PEN_COLORS.map(([col, k]) => ({ label: this.t(k), color: col, on: Alpine.store('viewer').color === col, run: () => RT.viewer.setColor(col) }));
            },

            // ── voice ──
            async readAloud() {
                if (!window.speechSynthesis) { window.showToast(this.t('rd_speak_unavailable'), 'error'); return; }
                if (this.speaking) { window.speechSynthesis.cancel(); this.speaking = false; return; }
                let text = '';
                [RT.pdfFrame(), RT.htmlFrame()].some((f) => {
                    try { text = String(f.contentWindow.getSelection() || '').trim(); } catch (e) { }
                    return !!text;
                });
                if (!text) { window.showToast(this.t('rd_select_first'), 'info'); return; }
                const u = new SpeechSynthesisUtterance(text.slice(0, 6000));
                u.onend = u.onerror = () => { this.speaking = false; };
                this.speaking = true;
                window.speechSynthesis.speak(u);
            },

            // ── default PDF reader (Windows) ──
            async refreshDefaultReader() {
                if (this.win.platform !== 'windows' || !api() || !api().default_reader_status) return;
                try { const st = await api().default_reader_status(); this.isDefaultReader = !!(st && st.is_default); } catch (e) { }
            },
            // Windows lets only the user pick the default app: this opens that page on RockTranslate
            async makeDefaultReader() { if (api()) await api().make_default_reader(); },

            // ── translation ──
            async retranslatePage() {
                const p = store('reader').currentPage;
                if (!p || !api()) return;
                await api().reset_translation_range(String(p), true);   // forgets the saved translation too
                RT.translatePages([p - 1], true);
            },

            // ── dictation: a spoken question for the document ──
            async dictate() {
                if (this._rec && this._rec.state === 'recording') { this._rec.stop(); return; }
                if (this.transcribing) return;
                if (!navigator.mediaDevices || !window.MediaRecorder) { window.showToast(this.t('rd_mic_unavailable'), 'error', 6000); return; }
                let stream;
                try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
                catch (e) { window.showToast(this.t('rd_mic_unavailable'), 'error', 7000); return; }
                const type = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']
                    .find((x) => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(x)) || '';
                const chunks = [];
                const rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
                this._rec = rec;
                rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
                rec.onstop = async () => {
                    clearTimeout(this._recTimer);
                    stream.getTracks().forEach((x) => x.stop());
                    this.recording = false; this.transcribing = true;
                    const blob = new Blob(chunks, { type: rec.mimeType || type || 'audio/webm' });
                    const b64 = await new Promise((resolve) => {
                        const fr = new FileReader();
                        fr.onload = () => resolve(String(fr.result).split(',')[1] || '');
                        fr.readAsDataURL(blob);
                    });
                    let res;
                    try { res = await api().transcribe_audio(b64, blob.type); } catch (e) { res = { ok: false, error: String(e) }; }
                    this.transcribing = false;
                    if (!res || !res.ok) {
                        const key = { no_transcription_provider: 'rd_mic_no_provider', too_short: 'rd_mic_too_short' }[res && res.error];
                        window.showToast(key ? this.t(key) : this.t('rd_error', { error: (res && res.error) || '?' }), 'error', 7000);
                        return;
                    }
                    openAsk();
                    setTimeout(() => window.dispatchEvent(new CustomEvent('reader-ask-dictated', { detail: { text: res.text } })), 90);
                };
                rec.start();
                this.recording = true;
                window.showToast(this.t('rb_dictate_hint'), 'info', 4000);
                this._recTimer = setTimeout(() => { if (rec.state === 'recording') rec.stop(); }, 60000);
            },

            // ── several documents ──
            async askSeveral() {
                window.showToast(this.t('rb_multi_pick'), 'info', 5000);
                const res = await api().pick_pdfs();
                if (!res || !res.files || !res.files.length) return;
                openAsk();
                setTimeout(() => window.dispatchEvent(new CustomEvent('reader-set-corpus', { detail: { files: res.files } })), 90);
            },
            async severalTask(task) {
                window.showToast(this.t(task === 'compare' ? 'rb_compare_pick' : 'rb_synthesis_pick'), 'info', 5000);
                const res = await api().pick_pdfs();
                if (!res || !res.files || !res.files.length) return;
                openAsk();
                setTimeout(() => window.dispatchEvent(new CustomEvent('reader-assist-task', { detail: { task, files: res.files } })), 90);
            },

            // ── pages ──
            async extractPages() {
                const d = store('dialogs');
                const app = RT.app && RT.app();
                const msg = this.t('rb_extract_prompt', { n: (app && app.pagesCount) || '?' });
                const raw = d && d.prompt ? await d.prompt(msg, this.t('rb_extract_pages')) : window.prompt(msg, String(store('reader').currentPage || 1));
                if (raw == null || !String(raw).trim()) return;
                await api().extract_pages(String(raw).trim());
            },
            async mergePdfs() {
                window.showToast(this.t('rb_merge_pick'), 'info', 5000);
                const res = await api().pick_pdfs();
                if (!res || !res.files || !res.files.length) return;
                const active = this.docOpen() ? store('reader').activePath : null;
                const names = (active ? [String(active).split(/[\\/]/).pop()] : []).concat(res.files.map((f) => f.name));
                if (names.length < 2) { window.showToast(this.t('rb_merge_need_two'), 'warning', 5000); return; }
                const ok = await store('dialogs').confirm(this.t('rb_merge_confirm', { list: names.map((n, i) => (i + 1) + '. ' + n).join(' · ') }), this.t('rb_merge'));
                if (!ok) return;
                await api().merge_pdfs(res.files.map((f) => f.path), !!active);
            },

            // ── updates ──
            async checkUpdates() {
                window.showToast(this.t('rb_update_checking'), 'info', 2500);
                let r = null;
                try { r = await api().check_for_updates(); } catch (e) { r = null; }
                if (!r || r.status === 'error') { window.showToast(this.t('rb_update_error'), 'error', 6000); return; }
                if (r.status === 'latest') { window.showToast(this.t('rb_update_latest', { v: r.current }), 'success', 5000); return; }
                const ok = await store('dialogs').confirm(this.t('rb_update_available', { v: r.latest, cur: r.current }), this.t('rb_updates'));
                if (ok) api().open_external_link(r.url);
            },

            // ── guided tour ──
            startTour() {
                const steps = [
                    { sel: '.rt-tb-tabs', k: 'rb_tour_1' },
                    { sel: '.rt-tb-search', k: 'rb_tour_2' },
                    { tab: 'home', sel: '[data-rb="tr_page"]', k: 'rb_tour_3' },
                    { tab: 'annotate', sel: '[data-rb="highlight"]', k: 'rb_tour_4' },
                    { tab: 'ai', sel: '[data-rb="ask"]', k: 'rb_tour_5' },
                    { tab: 'ai', sel: '[data-rb="multi"]', k: 'rb_tour_6' },
                    { tab: 'tools', sel: '[data-rb="merge"]', k: 'rb_tour_7' },
                    { sel: '.rt-tb-fold', k: 'rb_tour_8' },
                ];
                this.endTour();
                const wasCollapsed = this.collapsed, startTab = this.tab;
                if (wasCollapsed) this.toggleCollapsed();
                const hole = document.createElement('div'); hole.className = 'rt-tour-hole';
                const pop = document.createElement('div'); pop.className = 'rt-tour-pop'; pop.setAttribute('role', 'dialog');
                document.body.append(hole, pop);
                let i = 0;
                const esc = (x) => String(x).replace(/[&<>"]/g, (m) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[m]));
                const target = () => document.querySelector('#menubar-container ' + steps[i].sel);
                const place = () => {
                    const el = target(); if (!el) return;
                    const r = el.getBoundingClientRect(), pad = 4;
                    Object.assign(hole.style, { left: (r.left - pad) + 'px', top: (r.top - pad) + 'px', width: (r.width + 2 * pad) + 'px', height: (r.height + 2 * pad) + 'px' });
                    const w = pop.offsetWidth || 320;
                    pop.style.left = Math.max(12, Math.min(r.left, window.innerWidth - w - 12)) + 'px';
                    pop.style.top = (r.bottom + 14) + 'px';
                };
                const show = () => {
                    const st = steps[i];
                    if (st.tab) { this.tab = st.tab; }
                    this.$nextTick(() => {
                        const last = i === steps.length - 1;
                        pop.innerHTML = '<h4>' + esc(this.t(st.k + '_t')) + '</h4><p>' + esc(this.t(st.k)) + '</p>' +
                            '<div class="rt-tour-foot"><span class="rt-tour-n">' + (i + 1) + ' / ' + steps.length + '</span>' +
                            '<button type="button" data-tour="skip">' + esc(this.t('rb_tour_skip')) + '</button>' +
                            (i ? '<button type="button" data-tour="prev">' + esc(this.t('rb_tour_prev')) + '</button>' : '') +
                            '<button type="button" class="primary" data-tour="next">' + esc(this.t(last ? 'rb_tour_done' : 'rb_tour_next')) + '</button></div>';
                        place();
                        const nextBtn = pop.querySelector('[data-tour="next"]'); if (nextBtn) nextBtn.focus();
                    });
                };
                const finish = () => {
                    this.endTour();
                    this.tab = startTab;
                    if (wasCollapsed && !this.collapsed) this.toggleCollapsed();
                };
                pop.addEventListener('click', (e) => {
                    const b = e.target.closest('[data-tour]'); if (!b) return;
                    if (b.dataset.tour === 'skip') return finish();
                    if (b.dataset.tour === 'prev') { i = Math.max(0, i - 1); return show(); }
                    if (i >= steps.length - 1) return finish();
                    i += 1; show();
                });
                const onKey = (e) => {
                    if (e.key === 'Escape') { e.stopPropagation(); finish(); }
                    else if (e.key === 'ArrowRight') { e.preventDefault(); e.stopPropagation(); pop.querySelector('[data-tour="next"]').click(); }
                    else if (e.key === 'ArrowLeft') { e.preventDefault(); e.stopPropagation(); if (i) { i -= 1; show(); } }
                };
                window.addEventListener('keydown', onKey, true);
                window.addEventListener('resize', place);
                this._tour = { hole, pop, onKey, place };
                show();
            },
            endTour() {
                const t = this._tour; if (!t) return;
                window.removeEventListener('keydown', t.onKey, true);
                window.removeEventListener('resize', t.place);
                t.hole.remove(); t.pop.remove();
                this._tour = null;
            },

            // ── search box (title bar) ──
            openSearch() { RT.palette.open(); },

            // ── window (Windows custom title bar) ──
            winMinimize() { api() && api().window_minimize(); },
            async winToggleMax() {
                if (!api()) return;
                const st = await api().window_toggle_maximize();
                if (st) Object.assign(this.win, st);
            },
            winClose() { api() && api().window_close(); },
            // The system move loop swallows the mouse-up, so the browser may never see a
            // dblclick: two mouse-downs close in time and place count as one.
            _lastDown: { t: 0, x: 0, y: 0 },
            _lastToggle: 0,
            _onBar(e) { return !e.target.closest('button, input, a, .rt-tb-search, .rt-tb-tab, .rt-tb-model, .rt-winctl'); },
            dragStart(e) {
                if (!this.win.custom || e.button !== 0 || !this._onBar(e)) return;
                const now = Date.now(), d = this._lastDown;
                const second = now - d.t < 450 && Math.abs(e.screenX - d.x) < 6 && Math.abs(e.screenY - d.y) < 6;
                this._lastDown = { t: second ? 0 : now, x: e.screenX, y: e.screenY };
                if (second || e.detail >= 2) { this._lastToggle = now; this.winToggleMax(); return; }
                api() && api().window_start_drag();
            },
            dragDouble(e) {
                if (!this.win.custom || !this._onBar(e)) return;
                if (Date.now() - this._lastToggle < 600) return;   // already handled on mouse-down
                this._lastToggle = Date.now();
                this.winToggleMax();
            },
            resizeStart(edge, e) {
                if (!this.win.custom || this.win.maximized || e.button !== 0) return;
                e.preventDefault();
                api() && api().window_start_resize(edge);
            },
            async toggleClassicTitlebar() {
                const want = !this.win.classic;
                const st = await api().set_classic_titlebar(want);
                if (!st) return;
                Object.assign(this.win, st);
                this.syncHeight();
                // The switch normally applies at once; if not, it applies at the next start
                if (st.custom === want) window.showToast(this.t('rb_classic_restart'), 'info', 6000);
            },
        });
    };
})();
