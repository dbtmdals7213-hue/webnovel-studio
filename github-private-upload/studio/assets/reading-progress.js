(() => {
    'use strict';
    const prefix = 'studio.reading.';
    const validId = (value) => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
    function read(book) {
        try {
            return JSON.parse(localStorage.getItem(prefix + book));
        } catch {
            return null;
        }
    }
    for (const shelf of document.querySelectorAll('[data-reading-book]')) {
        const saved = read(shelf.dataset.readingBook);
        if (!saved || !validId(saved.episode) || !Number.isInteger(saved.number) || saved.number < 1) continue;
        const link = document.createElement('a');
        link.className = 'button secondary';
        link.href = '/novel-read?id=' + saved.episode + '&resume=1';
        link.textContent = saved.number + '화 이어 읽기';
        shelf.append(link);
    }

    const page = document.querySelector('[data-reading-episode]');
    if (!page) return;
    const fontKey = 'studio.reading-font-size';
    const controls = page.querySelector('.reading-font');
    const manuscript = page.querySelector('.reading-text');
    const minFont = 14;
    const maxFont = 30;
    const defaultFont = 18;
    let font = defaultFont;
    try {
        const stored = Number(localStorage.getItem(fontKey));
        if (Number.isInteger(stored) && stored >= minFont && stored <= maxFont) font = stored;
    } catch {
        // Controls still work for this page if browser storage is unavailable.
    }
    const buttons = Array.from(controls.querySelectorAll('[data-font-step]'));
    function applyFont() {
        manuscript.style.fontSize = font + 'px';
        controls.querySelector('output').textContent = font + 'px';
        for (const button of buttons) {
            button.disabled = Number(button.dataset.fontStep) < 0 ? font === minFont : font === maxFont;
        }
    }
    function changeFont(next) {
        font = Math.min(maxFont, Math.max(minFont, next));
        applyFont();
        try { localStorage.setItem(fontKey, String(font)); } catch { /* optional persistence */ }
    }
    applyFont();
    for (const button of buttons) {
        button.addEventListener('click', () => changeFont(font + Number(button.dataset.fontStep) * 2));
    }
    controls.querySelector('[data-font-reset]').addEventListener('click', () => changeFont(defaultFont));
    controls.hidden = false;
    const {readingNovel: book, readingEpisode: episode, readingVersion: version, readingNumber: number} = page.dataset;
    const chapters = Array.from(page.querySelectorAll('.reading-text span'));
    if (!chapters.length) return;
    let ready = false;
    function save() {
        if (!ready) return;
        let index = chapters.findIndex((paragraph) => paragraph.getBoundingClientRect().bottom > 90);
        if (index < 0) index = chapters.length - 1;
        const above = Math.max(0, 90 - chapters[index].getBoundingClientRect().top);
        try {
            localStorage.setItem(prefix + book, JSON.stringify({episode, version, number: Number(number), index, above}));
        } catch {
            // Reading remains available if browser storage is unavailable.
        }
    }
    requestAnimationFrame(() => {
        const saved = read(book);
        if (new URLSearchParams(location.search).get('resume') === '1' && saved &&
            saved.episode === episode && saved.version === version && Number.isInteger(saved.index) &&
            chapters[saved.index] && Number.isFinite(saved.above) && saved.above >= 0) {
            const rect = chapters[saved.index].getBoundingClientRect();
            window.scrollBy(0, rect.top - 90 + Math.min(saved.above, rect.height));
        }
        ready = true;
        save();
    });
    let timer;
    window.addEventListener('scroll', () => {
        clearTimeout(timer);
        timer = setTimeout(save, 200);
    }, {passive: true});
    window.addEventListener('pagehide', save);
})();
