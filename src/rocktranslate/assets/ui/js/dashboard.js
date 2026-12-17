/**
 * RockTranslate — Home screen controller (2.09)
 * Path: src/rocktranslate/assets/ui/js/dashboard.js
 *
 * The File tab when no document is open (components/dashboard.html):
 * open a source, three ways to start, recent files with their progress,
 * default PDF reader (Windows), translation engine and shortcuts.
 *
 * License: MIT License
 */

function dashboardController() {
    const api = () => (window.pywebview && window.pywebview.api) || null;
    const DISMISS_KEY = 'rt-home-default-later';

    return {
        view: 'home',            // 'home' | 'recent'
        isDragging: false,
        recentFiles: [],         // [{ name, path, pages?, done?, opened? }]
        apiState: { active: false, provider: 'Google Gemini', model: 'gemini-3.5-flash-lite' },
        targetLang: 'French',
        platform: '',
        isDefaultReader: true,   // hides the card until Windows says otherwise
        defaultLater: false,
        pdfUrl: '',

        init() {
            try { this.defaultLater = localStorage.getItem(DISMISS_KEY) === '1'; } catch (e) { }
            const load = () => this.loadDashboardData();
            rtBridge.whenReady(load);
            window.addEventListener('python-api-ready', load);
            window.addEventListener('refresh-menu-data', load);
            // Back from Windows' Default apps page
            window.addEventListener('focus', () => this.refreshDefaultReader());
            // Back on the home screen: start from its first view
            window.addEventListener('rt-home-shown', () => { this.view = 'home'; load(); });
        },

        t(key, vars) { return Alpine.store('i18n').translate(key, vars || {}); },

        async loadDashboardData() {
            const a = api();
            if (!a) return;
            try {
                const files = await a.get_recent_files();
                this.recentFiles = files || [];
                const status = await a.get_api_status();
                if (status) this.apiState = status;
                if (a.get_target_language) {
                    const lang = await a.get_target_language();
                    if (lang) this.targetLang = lang;
                }
                if (!this.platform && a.get_window_state) {
                    const st = await a.get_window_state();
                    this.platform = (st && st.platform) || '';
                }
            } catch (error) {
                console.error('[Home] Error syncing with backend:', error);
            }
            this.refreshDefaultReader();
        },

        // ── engine panel ──
        keyText() {
            if (this.apiState.provider === 'Ollama (Local)') return this.t('home_key_local');
            return this.t(this.apiState.active ? 'home_key_ok' : 'home_key_missing');
        },
        langLabel() { return window.RT_LANG_LABEL ? RT_LANG_LABEL(this.targetLang) : this.targetLang; },
        openApiConfig() { window.dispatchEvent(new CustomEvent('trigger-show-api-config')); },
        openSettings() { window.dispatchEvent(new CustomEvent('open-preferences', { detail: {} })); },
        openHelp() { window.dispatchEvent(new CustomEvent('rt-select-tab', { detail: { id: 'help' } })); },

        // ── default PDF reader (Windows only) ──
        showDefaultCard() { return this.platform === 'windows' && !this.isDefaultReader && !this.defaultLater; },
        async refreshDefaultReader() {
            const a = api();
            if (this.platform !== 'windows' || !a || !a.default_reader_status) return;
            try { const st = await a.default_reader_status(); this.isDefaultReader = !!(st && st.is_default); } catch (e) { }
        },
        // Windows lets only the user pick the default app: this opens that page on RockTranslate
        async makeDefault() { const a = api(); if (a && a.make_default_reader) await a.make_default_reader(); },
        dismissDefault() {
            this.defaultLater = true;
            try { localStorage.setItem(DISMISS_KEY, '1'); } catch (e) { }
        },

        // ── recent files ──
        filePct(f) {
            if (!(f.pages > 0)) return 0;
            return Math.max(0, Math.min(100, Math.round(100 * (f.done || 0) / f.pages)));
        },
        fileWhen(ts) {
            if (!ts) return '';
            const d = new Date(ts * 1000), now = new Date();
            const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
            const diff = Math.round((day(now) - day(d)) / 86400000);
            const loc = Alpine.store('i18n').locale || 'en';
            try {
                if (diff >= 0 && diff <= 1) return new Intl.RelativeTimeFormat(loc, { numeric: 'auto' }).format(-diff, 'day');
                if (diff > 1 && diff < 7) return new Intl.DateTimeFormat(loc, { weekday: 'long' }).format(d);
                return new Intl.DateTimeFormat(loc, { day: 'numeric', month: 'short' }).format(d);
            } catch (e) { return d.toLocaleDateString(); }
        },
        fileMeta(f, long) {
            const parts = [];
            if (f.pages > 0) {
                parts.push(f.pages === 1 ? this.t('home_page_one') : this.t('home_pages', { n: f.pages }));
                parts.push(f.done > 0 ? this.t('home_translated', { done: f.done, total: f.pages }) : this.t('home_not_translated'));
            }
            const when = this.fileWhen(f.opened);
            if (when) parts.push(when);
            if (!parts.length && !long) {
                // Opened before 2.09: no details yet, show the folder name
                const dirs = String(f.path || '').split(/[\\/]/).filter(Boolean);
                return dirs.length > 1 ? dirs[dirs.length - 2] : '';
            }
            return parts.join(' · ');
        },
        loadRecentFile(filePath) { const a = api(); if (a) a.extract_pdf(filePath); },
        async clearHistory() {
            const ok = await Alpine.store('dialogs').confirm(this.t('clear_history_confirm_msg'));
            if (!ok) return;
            const a = api();
            if (a && a.clear_recent_history) await a.clear_recent_history();
            this.loadDashboardData();
        },

        // ── opening ──
        async openUrl() {
            const text = (this.pdfUrl || '').trim();
            if (!text) return;
            if (await RT.openSource(text)) this.pdfUrl = '';
        },
        openFilePicker() { window.dispatchEvent(new CustomEvent('trigger-file-picker')); },
        // A card: choose the file, then show the ribbon tab that does that job
        startWith(tab) {
            window.RT_TAB_AFTER_OPEN = tab;
            this.openFilePicker();
        },
        handleFileDrop() {
            // The Python side (web_gui.py) opens the dropped file
            this.isDragging = false;
        },
    };
}
