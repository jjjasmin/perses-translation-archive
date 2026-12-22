/* ==========================================================================
   menu.js - 共通メニュー用スクリプト（自動生成＋検索ボタン表示制御）
   ========================================================================== */
(function () {
    // ▼ 共通メニュー項目（ここを編集すると全ページに反映されます）
    const MAIN_ITEMS = [
        { action: 'search', label: 'SEARCH', icon: '🔍' },
        { href: 'index.html', label: 'HOME', icon: '🏠' },
        { href: 'videos_list.html', label: 'VIDEOS LIST', icon: '🎥' },
        { href: 'episodes.html', label: 'EPISODES LIST', icon: '📋' },
        { href: 'links.html', label: 'X TAG LIST', icon: '🏷️' },
        { href: 'tpop-spots-map.html', label: 'T-POP Spots Map ', icon: '🗺' },
        { href: 'sns.html', label: 'SNS translation', icon: '🌐' },
        { href: 'https://lit.link/ming_pieces', label: 'SITE MAP', icon: '🔗' },
    ];

    // サブメニュー項目（PCアコーディオン ＆ スマホボトムシート）
    const SUB_ITEMS = [
        { href: 'tv.html', label: 'TV', icon: '📺' },
        { href: 'firetv.html', label: 'FIRETV', icon: '📺' },
        { href: 'admin.html', label: 'ADMIN', icon: '⚙' },
        { href: 'admin_viewer.html', label: 'VIEWER', icon: '👁' },
        { href: 'study.html', label: 'STUDY', icon: '📖' },
    ];

    // ▼ SEARCHボタンを表示しないページ（ファイル名で指定）
    const NO_SEARCH_PAGES = [
        'study.html',
        'links.html',
        'sitemap.html',
        'tv.html',
        'admin.html',
        'admin_viewer.html',
    ];

    // 現在のページ名を取得
    function getCurrentPage() {
        return location.pathname.split('/').pop() || 'index.html';
    }

    // ▼ 共通の検索ボタン処理
    function handleSearchClick() {
        if (typeof window.onMenuSearch === 'function') {
            window.onMenuSearch();
        } else if (typeof window.scrollToSearch === 'function') {
            window.scrollToSearch();
        } else if (typeof window.toggleHeader === 'function') {
            window.toggleHeader();
        } else {
            window.scrollTo({ top: 0, behavior: 'smooth' });
        }
    }

    function renderCommonMenu() {
        // すでに手動で置かれている場合は二重生成しない
        if (document.getElementById('spFooter') || document.querySelector('.pc-sidebar-menu')) {
            return;
        }

        const currentPage = getCurrentPage();
        const showSearch = !NO_SEARCH_PAGES.includes(currentPage);

        // PC用メインメニュー（showSearch が false のときは search を除外）
        const pcMainHtml = MAIN_ITEMS
            .filter(item => showSearch || item.action !== 'search')
            .map(item => {
                if (item.action === 'search') {
                    return `
                        <li class="menu-item">
                            <button type="button" class="menu-link js-menu-search">
                                <span class="menu-icon">${item.icon}</span>
                                <span class="menu-label">${item.label}</span>
                            </button>
                        </li>
                    `;
                }
                return `
                    <li class="menu-item">
                        <a href="${item.href}" class="menu-link">
                            <span class="menu-icon">${item.icon}</span>
                            <span class="menu-label">${item.label}</span>
                        </a>
                    </li>
                `;
            }).join('');

        const pcSubHtml = SUB_ITEMS.map(item => `
            <li class="menu-item">
                <a href="${item.href}" class="menu-link">
                    <span class="menu-icon">${item.icon}</span>
                    <span class="menu-label">${item.label}</span>
                </a>
            </li>
        `).join('');

        // スマホのボトムシートからは search（フッターにあるため）を除外
        const sheetHtml = [...MAIN_ITEMS, ...SUB_ITEMS]
            .filter(item => item.action !== 'search')
            .map(item => `
                <li class="menu-item">
                    <a href="${item.href}" class="menu-link">
                        <span class="menu-icon">${item.icon}</span>
                        <span class="menu-label">${item.label}</span>
                    </a>
                </li>
            `).join('');

        // スマホ用フッターの SEARCH ボタン（showSearch が true のときだけ出す）
        const spSearchHtml = showSearch ? `
            <li class="sp-nav-item">
                <button type="button" class="sp-nav-btn js-menu-search" id="spSearchBtn">
                    <span class="sp-nav-icon">🔍</span>
                    <span class="sp-nav-label">SEARCH</span>
                </button>
            </li>
        ` : '';

        const wrapper = document.createElement('div');
        wrapper.innerHTML = `
            <nav class="pc-sidebar-menu" aria-label="メインメニュー">
                <ul class="menu-list">
                    ${pcMainHtml}
                    <li class="menu-item">
                        <button type="button" class="submenu-toggle" id="pcSubmenuBtn">
                            <span class="menu-icon">📂</span>
                            <span class="menu-label">SUBCONTENTS</span>
                            <span class="arrow">▼</span>
                        </button>
                        <ul class="submenu-list" id="pcSubmenu">
                            ${pcSubHtml}
                        </ul>
                    </li>
                </ul>
            </nav>

            <footer class="sp-floating-footer" id="spFooter">
                <ul class="sp-nav-list">
                    ${spSearchHtml}
                    <li class="sp-nav-item">
                        <a href="index.html" class="sp-nav-link">
                            <span class="sp-nav-icon">🏠</span>
                            <span class="sp-nav-label">HOME</span>
                        </a>
                    </li>
                    <li class="sp-nav-item">
                        <button type="button" class="sp-nav-btn" id="spSubBtn">
                            <span class="sp-nav-icon">☰</span>
                            <span class="sp-nav-label">SUB</span>
                        </button>
                    </li>
                </ul>
            </footer>

            <div class="sheet-overlay" id="menuOverlay"></div>
            <div class="sp-bottom-sheet" id="spBottomSheet">
                <ul class="menu-list">
                    ${sheetHtml}
                </ul>
            </div>
        `;

        document.body.prepend(wrapper);
    }

    document.addEventListener('DOMContentLoaded', () => {
        // 共通メニューを自動挿入
        renderCommonMenu();

        // 要素の取得（元の menu.js と同じID）
        const pcSubmenuBtn = document.getElementById('pcSubmenuBtn');
        const pcSubmenu = document.getElementById('pcSubmenu');

        const spSubBtn = document.getElementById('spSubBtn');
        const spBottomSheet = document.getElementById('spBottomSheet');
        const menuOverlay = document.getElementById('menuOverlay');

        const spFooter = document.getElementById('spFooter');

        // --- 1. PCサブメニュー（アコーディオン）の制御 ---
        if (pcSubmenuBtn && pcSubmenu) {
            pcSubmenuBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                pcSubmenu.classList.toggle('open');
            });
        }

        // --- 2. スマホ用ボトムシートの制御 ---
        if (spSubBtn && spBottomSheet && menuOverlay) {
            spSubBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                spBottomSheet.classList.add('open');
                menuOverlay.classList.add('active');
            });
        }

        // オーバーレイまたはボトムシート内のリンククリックで閉じる
        if (menuOverlay) {
            menuOverlay.addEventListener('click', closeAllMenus);
        }

        if (spBottomSheet) {
            const sheetLinks = spBottomSheet.querySelectorAll('a');
            sheetLinks.forEach(link => {
                link.addEventListener('click', closeAllMenus);
            });
        }

        function closeAllMenus() {
            if (spBottomSheet) spBottomSheet.classList.remove('open');
            if (menuOverlay) menuOverlay.classList.remove('active');
        }

        // --- 2.5 検索ボタン（PC・スマホ一括登録） ---
        document.querySelectorAll('.js-menu-search').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                handleSearchClick();
            });
        });

        // --- 3. スマホ用：上下スクロール連動非表示制御 ---
        let lastScrollY = window.scrollY;

        if (spFooter) {
            window.addEventListener('scroll', () => {
                const currentScrollY = window.scrollY;

                if (currentScrollY > lastScrollY && currentScrollY > 60) {
                    spFooter.classList.add('hide');
                } else {
                    spFooter.classList.remove('hide');
                }

                lastScrollY = currentScrollY;
            });
        }
    });
})();