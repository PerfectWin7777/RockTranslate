/**
 * RockTranslate — High-Fidelity Scientific Translation Engine
 * Path: docs/app.js
 * 
 * Interactive Engine:
 * - Theme Switcher (Blanc Cassé / Dark Obsidian)
 * - Interactive Comparison Showcase (Dynamic tab switching + image switcher)
 * - Lightbox modal zoom for paper comparisons
 * - Testimonial category filters
 * - Dynamic CLI typewriter & interactive tabs
 * - Copy-to-clipboard with toast feedback
 * - FAQ accordion toggling
 */

document.addEventListener('DOMContentLoaded', () => {

    // ── 1. THEME SWITCHER (Blanc Cassé / Dark Obsidian) ──
    const themeToggleBtn = document.getElementById('theme-toggle-btn');
    const themeIcon = document.getElementById('theme-icon');
    
    // Check saved theme or default to light (Blanc Cassé)
    const savedTheme = localStorage.getItem('rocktranslate_theme') || 'light';
    setTheme(savedTheme);

    if (themeToggleBtn) {
        themeToggleBtn.addEventListener('click', () => {
            const currentTheme = document.documentElement.getAttribute('data-theme') || 'light';
            const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
            setTheme(newTheme);
        });
    }

    function setTheme(theme) {
        document.documentElement.setAttribute('data-theme', theme);
        localStorage.setItem('rocktranslate_theme', theme);
        if (themeIcon) {
            if (theme === 'dark') {
                // Moon / Sun icon toggle
                themeIcon.innerHTML = `<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z" />`;
                themeToggleBtn.setAttribute('title', 'Switch to light mode (Alabaster)');
            } else {
                themeIcon.innerHTML = `<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />`;
                themeToggleBtn.setAttribute('title', 'Switch to dark mode (Obsidian)');
            }
        }
    }

    // ── 2. NAVBAR SCROLL ELEVATION ──
    const navbar = document.querySelector('.navbar');
    if (navbar) {
        window.addEventListener('scroll', () => {
            if (window.scrollY > 25) {
                navbar.classList.add('scrolled');
            } else {
                navbar.classList.remove('scrolled');
            }
        }, { passive: true });
    }

    // ── 3. INTERACTIVE SHOWCASE COMPARISON TABS ──
    const showcaseTabs = document.querySelectorAll('.showcase-tab-btn');
    const showcaseImg = document.getElementById('showcase-main-img');
    const showcaseAvif = document.getElementById('showcase-src-avif');
    const showcaseTitle = document.getElementById('showcase-meta-title');
    const showcaseDesc = document.getElementById('showcase-meta-desc');
    const showcaseCredits = document.querySelectorAll('.showcase-credit[data-credit]');
    const badgeLang = document.getElementById('badge-lang');
    const badgeFormat = document.getElementById('badge-format');
    const badgeExpansion = document.getElementById('badge-expansion');

    // Each demo comes in 800 and 1600 px wide, as AVIF and WebP, plus a
    // 2800 px WebP for the zoom. h is the height of the 1600 px image.
    const showcaseData = {
        fr: {
            title: "English to French — Attention Is All You Need (arXiv), Title & Abstract",
            desc: "Title, author block, abstract and footnotes translated in place, with every equation, symbol and footnote marker kept where it was.",
            h: 1070,
            lang: "English → French",
            format: "arXiv Paper",
            expansion: "Equations Kept Intact"
        },
        spa: {
            title: "English to Spanish — Elsevier Complex Layout & Headers",
            desc: "Zero-drift reconstruction of publisher mastheads, author affiliations, and nested subheadings under high character count variance.",
            h: 1102,
            lang: "English → Spanish",
            format: "Elsevier Standard",
            expansion: "+18% Word Expansion Managed"
        },
        jn: {
            title: "English to Japanese — Attention Is All You Need (arXiv)",
            desc: "Flawless rendering of multi-head attention equations, CJK typography proportions, and vertical/horizontal glyph alignment.",
            h: 1070,
            lang: "English → Japanese (CJK)",
            format: "arXiv Two-Column AI Paper",
            expansion: "Double-Byte Glyphs Scaled"
        },
        ge: {
            title: "English to German — Elsevier Mechanics Tables & Vectors",
            desc: "Handling high-density German compound nouns (+30% expansion) while keeping mathematical equations and tabular borders completely intact.",
            h: 1132,
            lang: "English → German",
            format: "Elsevier Tabular Layout",
            expansion: "+29% Word Expansion Managed"
        },
        geo: {
            title: "English to French — Geological Magazine: Equations, Matrix & Table",
            desc: "A dense two-column geology page: numbered equations, a pairwise comparison matrix, inline math and a shaded table, all kept in place while the prose and the table are translated.",
            h: 1162,
            lang: "English → French",
            format: "Cambridge Two-Column",
            expansion: "Matrix & Table Kept",
            credit: true
        },
        geotab: {
            title: "English to German — Geological Journal: Rotated Data Table",
            desc: "A table printed sideways on a portrait page, translated cell by cell in its rotated frame, with two-line cells kept whole and every value in its column.",
            h: 1085,
            lang: "English → German",
            format: "Rotated Wiley Table",
            expansion: "Rotation & Columns Kept",
            credit: true
        }
    };

    const showcaseSizes = '(max-width: 1260px) 100vw, 1220px';
    const showcaseSrcset = (key, ext) =>
        `assets/web/comparison_${key}-800.${ext} 800w, assets/web/comparison_${key}.${ext} 1600w`;
    // The format the browser picked for the first demo is the one to fetch for the others.
    const showcaseExt = () => /\.avif$/.test(showcaseImg.currentSrc || '') ? 'avif' : 'webp';
    const showcaseLoaded = {};

    // Fetch and decode one demo without showing it; resolves once it can be painted at once.
    const loadShowcase = (key) => {
        if (!showcaseLoaded[key]) {
            const probe = new Image();
            probe.sizes = showcaseSizes;
            probe.srcset = showcaseSrcset(key, showcaseExt());
            showcaseLoaded[key] = probe.decode().catch(() => {});
        }
        return showcaseLoaded[key];
    };

    if (showcaseImg && showcaseTabs.length > 0) {
        // Once the first demo is on screen, fetch the others in the background,
        // so a tab shows its page at once instead of waiting for the network.
        const prefetchOthers = () => {
            const run = () => Object.keys(showcaseData).forEach(loadShowcase);
            if ('requestIdleCallback' in window) requestIdleCallback(run, { timeout: 2000 }); else setTimeout(run, 300);
        };
        const whenFirstShown = () => {
            if (showcaseImg.complete && showcaseImg.naturalWidth) prefetchOthers();
            else showcaseImg.addEventListener('load', prefetchOthers, { once: true });
        };
        if ('IntersectionObserver' in window) {
            const io = new IntersectionObserver((entries) => {
                if (entries.some(e => e.isIntersecting)) { io.disconnect(); whenFirstShown(); }
            }, { rootMargin: '400px 0px' });
            io.observe(showcaseImg);
        } else {
            whenFirstShown();
        }

        let showcaseWanted = null;
        showcaseTabs.forEach(btn => {
            // A pointer over a tab is a strong hint: start that demo now.
            btn.addEventListener('pointerenter', () => loadShowcase(btn.getAttribute('data-showcase')));
            btn.addEventListener('click', () => {
                const targetKey = btn.getAttribute('data-showcase');
                const data = showcaseData[targetKey];
                if (!data) return;

                showcaseTabs.forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                showcaseTitle.textContent = data.title;
                showcaseDesc.textContent = data.desc;
                showcaseCredits.forEach(c => { c.hidden = !(data.credit && c.dataset.credit === targetKey); });
                badgeLang.textContent = data.lang;
                badgeFormat.textContent = data.format;
                badgeExpansion.textContent = data.expansion;

                showcaseWanted = targetKey;
                showcaseImg.style.opacity = '0.3';
                // Swap only once the new page is decoded, so it never paints half loaded.
                loadShowcase(targetKey).then(() => {
                    if (showcaseWanted !== targetKey) return;  // another tab was clicked meanwhile
                    if (showcaseAvif) showcaseAvif.srcset = showcaseSrcset(targetKey, 'avif');
                    showcaseImg.srcset = showcaseSrcset(targetKey, 'webp');
                    showcaseImg.src = `assets/web/comparison_${targetKey}.webp`;
                    showcaseImg.height = data.h;
                    showcaseImg.dataset.full = `assets/web/comparison_${targetKey}-zoom.webp`;
                    showcaseImg.alt = data.title;
                    showcaseImg.style.opacity = '1';
                });
            });
        });
    }

    // ── 4. LIGHTBOX IMAGE ZOOM INSPECTOR ──
    const lightbox = document.getElementById('image-lightbox');
    const lightboxImg = document.getElementById('lightbox-img');
    const lightboxClose = document.getElementById('lightbox-close');
    const showcaseViewer = document.getElementById('showcase-viewer');

    if (showcaseViewer && lightbox && lightboxImg) {
        showcaseViewer.addEventListener('pointerenter', () => {
            const currentImg = document.getElementById('showcase-main-img');
            if (currentImg && currentImg.dataset.full) new Image().src = currentImg.dataset.full;
        });
        showcaseViewer.addEventListener('click', () => {
            const currentImg = document.getElementById('showcase-main-img');
            if (currentImg) {
                // Show the page already on screen at once, then the sharper zoom once decoded.
                const full = currentImg.dataset.full || currentImg.currentSrc || currentImg.src;
                lightboxImg.src = currentImg.currentSrc || currentImg.src;
                lightboxImg.dataset.want = full;
                const sharp = new Image();
                sharp.src = full;
                sharp.decode().then(() => {
                    if (lightboxImg.dataset.want === full) lightboxImg.src = full;
                }).catch(() => {});
                lightbox.classList.add('active');
                document.body.style.overflow = 'hidden';
            }
        });

        const closeLightbox = () => {
            lightbox.classList.remove('active');
            document.body.style.overflow = '';
        };

        if (lightboxClose) lightboxClose.addEventListener('click', closeLightbox);
        lightbox.addEventListener('click', (e) => {
            if (e.target === lightbox) closeLightbox();
        });

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && lightbox.classList.contains('active')) {
                closeLightbox();
            }
        });
    }

    // ── 5. TESTIMONIALS CATEGORY FILTERING ──
    const filterChips = document.querySelectorAll('.filter-chip');
    const testimonialCards = document.querySelectorAll('.testimonial-card');

    if (filterChips.length > 0) {
        filterChips.forEach(chip => {
            chip.addEventListener('click', () => {
                const category = chip.getAttribute('data-filter');

                filterChips.forEach(c => c.classList.remove('active'));
                chip.classList.add('active');

                testimonialCards.forEach(card => {
                    const cardCat = card.getAttribute('data-category');
                    if (category === 'all' || cardCat === category) {
                        card.style.display = 'flex';
                        card.style.opacity = '0';
                        card.style.transform = 'translateY(12px)';
                        setTimeout(() => {
                            card.style.opacity = '1';
                            card.style.transform = 'translateY(0)';
                        }, 50);
                    } else {
                        card.style.display = 'none';
                    }
                });
            });
        });
    }

    // ── 6. DEVELOPER TERMINAL INTERACTIVE PLAYGROUND ──
    const terminalTabBtns = document.querySelectorAll('.terminal-tab-btn');
    const terminalBodies = document.querySelectorAll('.terminal-tab-content');
    const terminalCliBody = document.getElementById('terminal-cli-content');
    const copyCommandBtn = document.getElementById('btn-copy-terminal');

    const cliCommands = [
        { type: 'input', text: 'pip install rocktranslate' },
        { type: 'output', text: 'Collecting rocktranslate...' },
        { type: 'output', text: 'Installing pdf2htmlEX-windows, beautifulsoup4, litellm...' },
        { type: 'success', text: 'Successfully installed rocktranslate-2.0.8.1' },
        { type: 'input', text: 'rocktranslate article_geology.pdf --target-lang French --model gemini/gemini-3.8-flash' },
        { type: 'output', text: '[INFO] Initializing lazy geometric parser...' },
        { type: 'output', text: '[INFO] DOM extracted (42 pages, 18 tables, 62 equations)' },
        { type: 'output', text: '[INFO] Translating with context-aware font scaling...' },
        { type: 'output', text: '[INFO] Generating high-DPI vector print via headless browser...' },
        { type: 'success', text: '[SUCCESS] Pixel-perfect PDF created: "article_geology_fr.pdf"' }
    ];

    let cliSimulationRan = false;

    async function runTypewriterSimulation() {
        if (!terminalCliBody || cliSimulationRan) return;
        cliSimulationRan = true;
        terminalCliBody.innerHTML = '';

        for (let item of cliCommands) {
            const line = document.createElement('div');
            line.className = 'code-line';
            terminalCliBody.appendChild(line);

            if (item.type === 'input') {
                const prompt = document.createElement('span');
                prompt.className = 'code-prompt';
                prompt.textContent = '$ ';
                line.appendChild(prompt);

                const textSpan = document.createElement('span');
                line.appendChild(textSpan);

                const cursor = document.createElement('span');
                cursor.className = 'blink-cursor';
                line.appendChild(cursor);

                for (let i = 0; i < item.text.length; i++) {
                    textSpan.textContent += item.text[i];
                    await new Promise(r => setTimeout(r, 20 + Math.random() * 20));
                }

                cursor.remove();
                await new Promise(r => setTimeout(r, 350));
            } else {
                const outSpan = document.createElement('span');
                if (item.type === 'success') {
                    outSpan.className = 'code-string';
                    outSpan.style.fontWeight = 'bold';
                } else {
                    outSpan.className = 'code-comment';
                }
                outSpan.textContent = item.text;
                line.appendChild(outSpan);
                await new Promise(r => setTimeout(r, 180));
            }
        }

        // Final active prompt cursor
        const endLine = document.createElement('div');
        endLine.className = 'code-line';
        endLine.innerHTML = '<span class="code-prompt">$ </span><span class="blink-cursor"></span>';
        terminalCliBody.appendChild(endLine);
    }

    // Trigger CLI typewriter when scrolled into view
    const terminalEl = document.querySelector('.code-terminal');
    if (terminalEl && 'IntersectionObserver' in window) {
        const terminalObserver = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (entry.isIntersecting && !cliSimulationRan) {
                    runTypewriterSimulation();
                    terminalObserver.unobserve(terminalEl);
                }
            });
        }, { threshold: 0.25 });
        terminalObserver.observe(terminalEl);
    }

    // Tab switcher between CLI, Python API, and Ollama
    if (terminalTabBtns.length > 0) {
        terminalTabBtns.forEach(btn => {
            btn.addEventListener('click', () => {
                const targetTab = btn.getAttribute('data-tab');

                terminalTabBtns.forEach(b => b.classList.remove('active'));
                btn.classList.add('active');

                terminalBodies.forEach(body => {
                    if (body.id === `terminal-${targetTab}-content`) {
                        body.style.display = 'block';
                    } else {
                        body.style.display = 'none';
                    }
                });

                if (targetTab === 'cli' && !cliSimulationRan) {
                    runTypewriterSimulation();
                }
            });
        });
    }

    // Copy to clipboard button in terminal
    if (copyCommandBtn) {
        copyCommandBtn.addEventListener('click', () => {
            const activeTab = document.querySelector('.terminal-tab-btn.active');
            let textToCopy = 'pip install rocktranslate';

            if (activeTab) {
                const tabKey = activeTab.getAttribute('data-tab');
                if (tabKey === 'python') {
                    textToCopy = `from rocktranslate import RockTranslator\n\ntranslator = RockTranslator(model="gemini/gemini-3.8-flash", target_lang="French")\ntranslator.translate("paper.pdf", "paper_fr.pdf")`;
                } else if (tabKey === 'ollama') {
                    textToCopy = `ollama run llama4\nrocktranslate paper.pdf --model ollama/llama4 --target-lang Spanish`;
                }
            }

            navigator.clipboard.writeText(textToCopy).then(() => {
                showToast("Code copied to clipboard!");
            }).catch(() => {
                showToast("Failed to copy to clipboard.");
            });
        });
    }

    // ── 7. FAQ ACCORDION TOGGLING ──
    const faqItems = document.querySelectorAll('.faq-item');
    if (faqItems.length > 0) {
        faqItems.forEach(item => {
            const questionBtn = item.querySelector('.faq-question');
            if (questionBtn) {
                questionBtn.addEventListener('click', () => {
                    const isOpen = item.classList.contains('open');
                    // Close others
                    faqItems.forEach(other => other.classList.remove('open'));
                    // Toggle current
                    if (!isOpen) {
                        item.classList.add('open');
                    }
                });
            }
        });
    }

    // ── 8. ONE-CLICK INSTALL COMMAND COPY PILL ──
    const pipPills = document.querySelectorAll('.cta-package-pill');
    pipPills.forEach(pill => {
        pill.addEventListener('click', () => {
            navigator.clipboard.writeText('pip install rocktranslate').then(() => {
                showToast("Command 'pip install rocktranslate' copied!");
            });
        });
    });

    // ── 9. TOAST NOTIFICATION UTILITY ──
    function showToast(message) {
        let toast = document.querySelector('.toast-notice');
        if (!toast) {
            toast = document.createElement('div');
            toast.className = 'toast-notice';
            document.body.appendChild(toast);
        }

        toast.textContent = message;
        toast.classList.add('show');

        setTimeout(() => {
            toast.classList.remove('show');
        }, 2600);
    }

});
/* ── Extraction showcase: Markdown / JSON tabs ── */
document.querySelectorAll('.extract-output').forEach((box) => {
    const tabs = box.querySelectorAll('.extract-tab');
    tabs.forEach((tab) => {
        tab.addEventListener('click', () => {
            tabs.forEach((t) => {
                const on = t === tab;
                t.classList.toggle('active', on);
                const panel = box.querySelector('#' + t.dataset.target);
                if (panel) panel.hidden = !on;
            });
        });
    });
});

/* ── Copy buttons of the command bubbles ── */
document.querySelectorAll('.cmd-copy').forEach((btn) => {
    btn.addEventListener('click', () => {
        const text = btn.dataset.copy || '';
        const done = () => { btn.textContent = 'Copied'; setTimeout(() => { btn.textContent = 'Copy'; }, 1500); };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(done).catch(() => {
                const code = btn.parentElement.querySelector('code');
                if (code) window.getSelection().selectAllChildren(code);
            });
        } else {
            const code = btn.parentElement.querySelector('code');
            if (code) window.getSelection().selectAllChildren(code);
        }
    });
});

// ── HERO DEMO VIDEO: replaces the 7.9 MB GIF ──
// Muted autoplay is allowed almost everywhere; this nudges browsers that
// skipped it (power saving, some headless/embedded views). Errors are ignored:
// the poster image stays visible in that case.
(function () {
    const demo = document.querySelector('.window-body video');
    if (!demo) return;
    const start = () => { if (demo.paused) demo.play().catch(() => {}); };
    if (demo.readyState >= 2) start(); else demo.addEventListener('canplay', start, { once: true });
})();
