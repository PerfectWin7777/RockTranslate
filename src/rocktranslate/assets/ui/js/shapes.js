/**
 * RockTranslate — Shapes on the original pane (rectangle, ellipse, line, arrow)
 * Path: src/rocktranslate/assets/ui/js/shapes.js
 *
 * A small vector layer drawn over each PDF.js page (one <svg> per page):
 *   - draw: drag on the page (Shift: square / circle / 45° steps);
 *   - select: click a shape; move it by dragging, resize it by its handles;
 *   - Delete / Backspace removes it, Escape deselects then leaves the tool,
 *     Ctrl+Z undoes, the colour / thickness / fill apply to the selection.
 * Shapes are kept per document, as fractions of the page as PDF.js shows it
 * without the reader's rotation (same convention as the highlights), and are
 * written as real PDF annotations (/Square, /Circle, /Line) when the annotated
 * PDF is saved (core/annotate.py: write_shapes).
 *
 * License: MIT License
 */
(function () {
    'use strict';

    const KINDS = ['rect', 'ellipse', 'line', 'arrow'];
    const WIDTHS = [1, 2, 4];                 // points
    const FILLS = ['none', 'tint', 'solid'];  // tint = 25 % of the colour
    const TINT = 0.25;
    const NS = 'http://www.w3.org/2000/svg';
    const HISTORY_MAX = 100;

    const frame = () => document.getElementById('pdf-iframe');
    const app = () => { try { return frame().contentWindow.PDFViewerApplication || null; } catch (e) { return null; } };
    const vstore = () => (window.Alpine ? Alpine.store('viewer') : null);
    const turn = () => { const a = app(); return a && a.pdfViewer ? (a.pdfViewer.pagesRotation || 0) : 0; };

    // ── Model: per document ──────────────────────────────────────────────────
    const docs = new Map();                   // key -> { shapes: [], history: [] }
    let selected = null;                      // id of the selected shape
    let seq = 0;

    function docKey() {
        const a = app();
        const d = a && a.pdfDocument;
        if (!d) return null;
        return (d.fingerprints && d.fingerprints[0]) || (window.RT && RT.store && RT.store().activePath) || 'doc';
    }
    function model() {
        const k = docKey(); if (!k) return null;
        if (!docs.has(k)) docs.set(k, { shapes: [], history: [] });
        return docs.get(k);
    }
    const shapes = () => { const m = model(); return m ? m.shapes : []; };
    const find = (id) => shapes().find((s) => s.id === id) || null;

    function snapshot() {
        const m = model(); if (!m) return;
        m.history.push(JSON.stringify(m.shapes));
        if (m.history.length > HISTORY_MAX) m.history.shift();
        const s = vstore(); if (s) s.dirty = true;
    }
    function undo() {
        const m = model(); if (!m || !m.history.length) return false;
        m.shapes = JSON.parse(m.history.pop());
        if (selected && !find(selected)) selected = null;
        const st = vstore(); if (st) st.dirty = true;
        renderAll();
        return true;
    }

    // Point of the page as shown (fractions, origin top-left) after a clockwise turn
    function rot([x, y], deg) {
        const d = ((deg % 360) + 360) % 360;
        if (d === 90) return [1 - y, x];
        if (d === 180) return [1 - x, 1 - y];
        if (d === 270) return [y, 1 - x];
        return [x, y];
    }
    const clamp01 = (v) => Math.min(1, Math.max(0, v));

    // ── Layer per page ───────────────────────────────────────────────────────
    function pageView(n) {
        const a = app();
        try { return a.pdfViewer.getPageView(n - 1); } catch (e) { return null; }
    }
    /** Size of the page as shown, in PDF points (the viewBox of its layer). */
    function pageSize(n) {
        const pv = pageView(n);
        const vp = pv && pv.viewport;
        if (!vp || !vp.scale) return null;
        return { w: vp.width / vp.scale, h: vp.height / vp.scale };
    }

    function layer(n, create) {
        let doc;
        try { doc = frame().contentDocument; } catch (e) { return null; }
        const pageEl = doc && doc.querySelector(`.page[data-page-number="${n}"]`);
        if (!pageEl) return null;
        let svg = pageEl.querySelector(':scope > svg.rt-shapes');
        if (!svg && create) {
            svg = doc.createElementNS(NS, 'svg');
            svg.setAttribute('class', 'rt-shapes');
            svg.dataset.page = String(n);
            svg.setAttribute('preserveAspectRatio', 'none');
            Object.assign(svg.style, { position: 'absolute', inset: '0', width: '100%', height: '100%', overflow: 'visible' });
            svg.addEventListener('pointerdown', onDown);
            pageEl.appendChild(svg);
        }
        return svg;
    }

    function el(doc, name, attrs) {
        const e = doc.createElementNS(NS, name);
        Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, String(v)));
        return e;
    }

    /** Arrow head: two strokes back from the tip, shared with core/annotate.py. */
    function arrowHead(x1, y1, x2, y2, w) {
        const len = 4 + 3 * w, ang = Math.PI / 7;
        const a = Math.atan2(y1 - y2, x1 - x2);
        return [[x2 + len * Math.cos(a + ang), y2 + len * Math.sin(a + ang)],
                [x2 + len * Math.cos(a - ang), y2 + len * Math.sin(a - ang)]];
    }

    function render(n) {
        const list = shapes().filter((s) => s.page === n);
        let svg = layer(n, list.length > 0 || active());
        if (!svg) return;
        const size = pageSize(n); if (!size) return;
        const doc = svg.ownerDocument;
        svg.setAttribute('viewBox', `0 0 ${size.w} ${size.h}`);
        const on = active();
        Object.assign(svg.style, { pointerEvents: on ? 'auto' : 'none', zIndex: on ? '30' : '3', cursor: on ? 'crosshair' : 'default' });
        while (svg.firstChild) svg.removeChild(svg.firstChild);
        const t = turn();
        const P = (p) => { const [x, y] = rot(p, t); return [x * size.w, y * size.h]; };
        list.forEach((s) => {
            const [ax, ay] = P(s.a), [bx, by] = P(s.b);
            const g = el(doc, 'g', { 'data-id': s.id, 'class': 'rt-shape' });
            const paint = {
                stroke: s.color, 'stroke-width': s.width, 'stroke-linecap': 'round', 'stroke-linejoin': 'round',
                fill: s.fill === 'none' || s.kind === 'line' || s.kind === 'arrow' ? 'none' : s.color,
                'fill-opacity': s.fill === 'tint' ? TINT : 1,
            };
            let shape;
            if (s.kind === 'rect') {
                shape = el(doc, 'rect', Object.assign({ x: Math.min(ax, bx), y: Math.min(ay, by), width: Math.abs(bx - ax), height: Math.abs(by - ay) }, paint));
            } else if (s.kind === 'ellipse') {
                shape = el(doc, 'ellipse', Object.assign({ cx: (ax + bx) / 2, cy: (ay + by) / 2, rx: Math.abs(bx - ax) / 2, ry: Math.abs(by - ay) / 2 }, paint));
            } else {
                let d = `M${ax} ${ay}L${bx} ${by}`;
                if (s.kind === 'arrow') {
                    const [[hx1, hy1], [hx2, hy2]] = arrowHead(ax, ay, bx, by, s.width);
                    d += `M${hx1} ${hy1}L${bx} ${by}L${hx2} ${hy2}`;
                }
                shape = el(doc, 'path', Object.assign({ d }, paint));
            }
            // Wide invisible stroke: easy to grab a thin line
            const hit = shape.cloneNode();
            Object.entries({ stroke: 'transparent', 'stroke-width': Math.max(8, s.width + 6), fill: paint.fill === 'none' ? 'none' : 'transparent' })
                .forEach(([k, v]) => hit.setAttribute(k, v));
            hit.setAttribute('pointer-events', on ? (paint.fill === 'none' ? 'stroke' : 'all') : 'none');
            shape.setAttribute('pointer-events', 'none');
            g.appendChild(shape); g.appendChild(hit);
            if (on && s.id === selected) {
                const r = 5;
                const pts = (s.kind === 'line' || s.kind === 'arrow')
                    ? [['a', ax, ay], ['b', bx, by]]
                    : [['a', ax, ay], ['ab', bx, ay], ['b', bx, by], ['ba', ax, by]];
                if (s.kind === 'rect' || s.kind === 'ellipse') {
                    g.appendChild(el(doc, 'rect', { x: Math.min(ax, bx), y: Math.min(ay, by), width: Math.abs(bx - ax), height: Math.abs(by - ay),
                        fill: 'none', stroke: '#0a66e8', 'stroke-width': 0.75, 'stroke-dasharray': '3 2', 'pointer-events': 'none' }));
                }
                pts.forEach(([h, x, y]) => g.appendChild(el(doc, 'rect', {
                    x: x - r / 2, y: y - r / 2, width: r, height: r, fill: '#fff', stroke: '#0a66e8', 'stroke-width': 1,
                    'data-handle': h, style: 'cursor:' + (h.length === 2 ? 'nesw-resize' : 'nwse-resize'),
                })));
            }
            svg.appendChild(g);
        });
    }
    function renderAll() {
        const a = app(); const count = (a && a.pagesCount) || 0;
        const on = active();
        for (let n = 1; n <= count; n++) {
            if (on || shapes().some((s) => s.page === n) || layer(n, false)) render(n);
        }
    }

    // ── Pointer: draw, select, move, resize ──────────────────────────────────
    let drag = null;
    const active = () => { const s = vstore(); return !!(s && s.shape && s.shape !== 'none'); };

    /** Pointer -> page fraction without the reader's rotation. */
    function toPage(svg, e) {
        const r = svg.getBoundingClientRect();
        const f = [clamp01((e.clientX - r.left) / r.width), clamp01((e.clientY - r.top) / r.height)];
        return rot(f, -turn());
    }

    function onDown(e) {
        if (!active() || e.button !== 0) return;
        const svg = e.currentTarget;
        const n = Number(svg.dataset.page);
        e.preventDefault(); e.stopPropagation();
        const handle = e.target.getAttribute && e.target.getAttribute('data-handle');
        const g = e.target.closest && e.target.closest('g.rt-shape');
        const p = toPage(svg, e);
        try { svg.setPointerCapture(e.pointerId); } catch (err) { }
        if (handle && selected) {
            const s = find(selected); if (!s) return;
            snapshot();
            drag = { mode: 'resize', svg, id: s.id, handle, moved: false };
        } else if (g) {
            selected = g.getAttribute('data-id');
            const s = find(selected);
            snapshot();
            drag = { mode: 'move', svg, id: selected, start: p, a: s.a.slice(), b: s.b.slice(), moved: false };
            render(n);
        } else {
            const st = vstore();
            const s = { id: 's' + Date.now().toString(36) + (++seq), page: n, kind: st.shape, a: p, b: p,
                        color: st.color || '#e5383b', width: st.shapeWidth || 2,
                        fill: st.shape === 'line' || st.shape === 'arrow' ? 'none' : (st.shapeFill || 'none') };
            snapshot();
            model().shapes.push(s);
            selected = s.id;
            drag = { mode: 'draw', svg, id: s.id, start: p, moved: false };
            render(n);
        }
        svg.addEventListener('pointermove', onMove);
        svg.addEventListener('pointerup', onUp);
        svg.addEventListener('pointercancel', onUp);
    }

    function constrain(s, a, b, shift) {
        if (!shift) return b;
        const size = pageSize(s.page) || { w: 1, h: 1 };
        let dx = (b[0] - a[0]) * size.w, dy = (b[1] - a[1]) * size.h;
        if (s.kind === 'line' || s.kind === 'arrow') {
            const ang = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4), len = Math.hypot(dx, dy);
            dx = len * Math.cos(ang); dy = len * Math.sin(ang);
        } else {
            const m = Math.max(Math.abs(dx), Math.abs(dy));
            dx = Math.sign(dx || 1) * m; dy = Math.sign(dy || 1) * m;
        }
        return [clamp01(a[0] + dx / size.w), clamp01(a[1] + dy / size.h)];
    }

    function onMove(e) {
        if (!drag) return;
        const s = find(drag.id); if (!s) return;
        const p = toPage(drag.svg, e);
        drag.moved = true;
        if (drag.mode === 'draw') {
            s.b = constrain(s, s.a, p, e.shiftKey);
        } else if (drag.mode === 'move') {
            let dx = p[0] - drag.start[0], dy = p[1] - drag.start[1];
            // Whole shape stays on the page
            const xs = [drag.a[0], drag.b[0]], ys = [drag.a[1], drag.b[1]];
            dx = Math.min(1 - Math.max(...xs), Math.max(-Math.min(...xs), dx));
            dy = Math.min(1 - Math.max(...ys), Math.max(-Math.min(...ys), dy));
            s.a = [drag.a[0] + dx, drag.a[1] + dy];
            s.b = [drag.b[0] + dx, drag.b[1] + dy];
        } else if (drag.mode === 'resize') {
            // Handles are drawn on the page as shown: work in that frame
            const t = turn();
            const A = rot(s.a, t), B = rot(s.b, t), P = rot(p, t);
            if (drag.handle === 'a') { A[0] = P[0]; A[1] = P[1]; }
            else if (drag.handle === 'b') { B[0] = P[0]; B[1] = P[1]; }
            else if (drag.handle === 'ab') { B[0] = P[0]; A[1] = P[1]; }
            else if (drag.handle === 'ba') { A[0] = P[0]; B[1] = P[1]; }
            s.a = rot(A, -t); s.b = rot(B, -t);
        }
        render(s.page);
    }

    function onUp(e) {
        const d = drag; drag = null;
        if (!d) return;
        d.svg.removeEventListener('pointermove', onMove);
        d.svg.removeEventListener('pointerup', onUp);
        d.svg.removeEventListener('pointercancel', onUp);
        try { d.svg.releasePointerCapture(e.pointerId); } catch (err) { }
        const m = model(); const s = find(d.id);
        if (!m || !s) return;
        if (d.mode === 'draw' && tooSmall(s)) {
            // A click without a drag: nothing drawn, nothing to undo
            m.shapes = m.shapes.filter((x) => x.id !== s.id);
            m.history.pop();
            selected = null;
        } else if (!d.moved && d.mode !== 'draw') {
            m.history.pop();                   // a plain click only selects
        }
        render(s.page);
    }

    function tooSmall(s) {
        const size = pageSize(s.page) || { w: 600, h: 800 };
        const dx = Math.abs(s.b[0] - s.a[0]) * size.w, dy = Math.abs(s.b[1] - s.a[1]) * size.h;
        return (s.kind === 'line' || s.kind === 'arrow') ? Math.hypot(dx, dy) < 4 : (dx < 4 || dy < 4);
    }

    // ── Commands ─────────────────────────────────────────────────────────────
    function setTool(kind) {
        const st = vstore(); if (!st) return;
        if (!(window.RT && RT.viewer && RT.viewer.ready())) {
            window.showToast && window.showToast(Alpine.store('i18n').translate('rb_open_first'), 'info');
            return;
        }
        const next = !KINDS.includes(kind) || st.shape === kind ? 'none' : kind;
        if (next !== 'none' && st.editor !== 'none') RT.viewer.setEditor(st.editor);   // one tool at a time
        st.shape = next;
        selected = null;                       // the settings now go to the next shape
        renderAll();
    }
    function stop() { const st = vstore(); if (st && st.shape !== 'none') { st.shape = 'none'; selected = null; renderAll(); } }

    function update(patch) {
        const s = selected && find(selected);
        if (!s) return false;
        snapshot();
        Object.assign(s, patch);
        render(s.page);
        return true;
    }
    function setWidth(w) { const st = vstore(); if (st) st.shapeWidth = w; update({ width: w }); }
    function setFill(f) {
        const st = vstore(); if (st) st.shapeFill = f;
        const s = selected && find(selected);
        if (s && s.kind !== 'line' && s.kind !== 'arrow') update({ fill: f });
    }
    function onColor(c) { if (active()) update({ color: c }); }

    function removeSelected() {
        const m = model(); if (!m || !selected) return false;
        const s = find(selected); if (!s) return false;
        snapshot();
        m.shapes = m.shapes.filter((x) => x.id !== s.id);
        selected = null;
        render(s.page);
        return true;
    }

    /** The document is left without saving: its shapes go. */
    function discard() {
        const k = docKey(); if (k) docs.delete(k);
        selected = null; drag = null;
        renderAll();
    }

    /** What save_annotated_pdf receives: the shapes, page-fraction coordinates. */
    function exportList() {
        return shapes().filter((s) => !tooSmall(s)).map((s) => ({
            page: s.page, kind: s.kind, a: s.a, b: s.b, color: s.color, width: s.width, fill: s.fill,
        }));
    }

    // ── Keyboard (inside the viewer) ─────────────────────────────────────────
    function onKey(e) {
        const tgt = e.target;
        if (tgt && tgt.closest && tgt.closest('input, textarea, select, [contenteditable]')) return;
        const ctrl = e.ctrlKey || e.metaKey;
        const k = (e.key || '').toLowerCase();
        let done = false;
        if (ctrl && !e.shiftKey && !e.altKey && k === 'z') {
            // In the tool, or when PDF.js has nothing to undo: the shapes' history
            const m = model();
            if (m && m.history.length && (active() || !pdfjsCanUndo)) done = undo();
        } else if (active() && (k === 'delete' || k === 'backspace')) {
            done = removeSelected();
        } else if (active() && k === 'escape') {
            if (selected) { selected = null; renderAll(); } else stop();
            done = true;
        }
        if (done) { e.preventDefault(); e.stopImmediatePropagation(); }
    }

    // ── Attach to each loaded document ───────────────────────────────────────
    let attachedDoc = null, attachedWin = null, pdfjsCanUndo = false;
    function attach() {
        const a = app();
        if (!a || !a.eventBus || !a.pdfDocument) return;
        const win = frame().contentWindow;
        if (win !== attachedWin) {
            attachedWin = win;
            win.addEventListener('keydown', onKey, true);
        }
        if (attachedDoc === a.pdfDocument) return;
        attachedDoc = a.pdfDocument;
        selected = null; drag = null;
        const st = vstore(); if (st) st.shape = 'none';
        // PDF.js empties the page on each render: draw the layer again
        a.eventBus.on('pagerendered', (ev) => render(ev.pageNumber));
        a.eventBus.on('textlayerrendered', (ev) => render(ev.pageNumber));
        a.eventBus.on('rotationchanging', () => setTimeout(renderAll, 50));
        a.eventBus.on('annotationeditorstateschanged', (ev) => {
            const d = ev && ev.details;
            if (d && typeof d.hasSomethingToUndo === 'boolean') pdfjsCanUndo = d.hasSomethingToUndo;
        });
        a.eventBus.on('annotationeditormodechanged', (ev) => { if (ev.mode && ev.mode !== 0) stop(); });
        renderAll();
    }
    setInterval(() => { try { attach(); } catch (e) { } }, 400);

    window.RT = window.RT || {};
    window.RT.shapes = {
        KINDS, WIDTHS, FILLS,
        setTool, stop, setWidth, setFill, onColor, undo, removeSelected, discard,
        hasSelection: () => !!(selected && find(selected)),
        canUndo: () => { const m = model(); return !!(m && m.history.length); },
        undoFirst: () => active() || !pdfjsCanUndo,
        count: () => shapes().length,
        exportList, renderAll,
        // tests
        _all: () => shapes(), _select: (id) => { selected = id; renderAll(); },
    };
})();
