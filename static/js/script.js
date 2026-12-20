// DOM Element Selectors
const logo = document.getElementById('logo');
const notificationBar = document.getElementById('notificationBar');

const modalBackground = document.getElementById('modalBackground'); //This is also container for the modal
const modalText = document.getElementById('modalText');
let modalCancelBtn = document.getElementById('modalCancelBtn');
let modalConfirmBtn = document.getElementById('modalConfirmBtn');

const searchBar = document.getElementById('searchBar');
const searchModalBg = document.getElementById('searchModalBackground');
const modalSearchBar = document.getElementById('modalSearchBar');
const searchResultContainer = document.getElementById('searchResultContainer');

const logoutBtn = document.getElementById('sidebarLogout');

const deleteNoteBtns = document.getElementsByClassName('delete-note-btn');
const moveToBinBtns = document.getElementsByClassName('move-to-bin');
const restoreBtns = document.getElementsByClassName('restore-btn');

const chatInput = document.getElementById('user-input');
const userInputContainer = document.getElementById('userInputContainer');
const chatLoading = document.getElementById('chatLoading');
const readNoteContent = document.getElementById('read-note-content');

let currentSessionId = null;
let aiRetryCountdownTimer = null;
let rateLimitUntil = 0;
let isAiRequestInFlight = false;

function clearAiRetryCountdown() {
    if (aiRetryCountdownTimer) {
        clearInterval(aiRetryCountdownTimer);
        aiRetryCountdownTimer = null;
    }
}

function getActiveFailureBubble() {
    return document.getElementById('activeAiFailureBubble');
}

function clearTransientFailures({ keepRateLimit = false } = {}) {
    document
        .querySelectorAll('#activeAiFailureBubble, [data-transient-failure="true"]')
        .forEach((el) => {
            if (keepRateLimit && el.dataset.messageKind === 'rate-limit') {
                return;
            }
            el.remove();
        });
}

function getRemainingRateLimitSeconds() {
    if (!rateLimitUntil || Date.now() >= rateLimitUntil) return 0;
    return Math.max(1, Math.ceil((rateLimitUntil - Date.now()) / 1000));
}

function syncRateLimitUi() {
    const remaining = getRemainingRateLimitSeconds();
    const sendBtn =
        document.getElementById('sendAiBtn') ||
        userInputContainer?.querySelector('button[type="submit"], .send-btn');

    if (sendBtn) {
        if (!sendBtn.dataset.originalLabel) {
            sendBtn.dataset.originalLabel = sendBtn.textContent || 'Send';
        }
        if (remaining > 0) {
            sendBtn.disabled = true;
            sendBtn.textContent = `Wait ${remaining}s`;
        } else {
            sendBtn.disabled = false;
            sendBtn.textContent = sendBtn.dataset.originalLabel;
        }
    }

    const activeBubble = getActiveFailureBubble();
    if (activeBubble && activeBubble.dataset.messageKind === 'rate-limit') {
        const p = activeBubble.querySelector('p');
        const retryBtn = activeBubble.querySelector('#retryAiBtn');
        if (remaining > 0) {
            if (p) {
                p.textContent = `You're sending requests too quickly. Please wait ${remaining} seconds and try again.`;
            }
            if (retryBtn) {
                retryBtn.disabled = true;
                retryBtn.textContent = `Retry in ${remaining}s`;
            }
        } else {
            if (p) {
                p.textContent = 'Cooldown finished. You can retry your message now.';
            }
            if (retryBtn) {
                retryBtn.disabled = false;
                retryBtn.textContent = 'Retry';
            }
        }
    }

    if (remaining <= 0) {
        rateLimitUntil = 0;
        clearAiRetryCountdown();
    }
}

function startRateLimitCooldown(retryAfterSeconds) {
    const secs = Math.max(1, Math.ceil(Number(retryAfterSeconds) || 1));
    rateLimitUntil = Date.now() + secs * 1000;
    clearAiRetryCountdown();
    aiRetryCountdownTimer = setInterval(syncRateLimitUi, 1000);
    syncRateLimitUi();
}

const sidebarChatHistory = document.getElementById('sidebarChatHistory');
const chatHistoryModal = document.getElementById('chatHistoryModal');
const chatHistoryList = document.getElementById('chatHistoryList');
const closeChatHistoryBtn = document.getElementById('closeChatHistoryBtn');
const newChatBtn = document.getElementById('newChatBtn');
const WELCOME_MESSAGE = document.querySelector('.welcome-msg')?.textContent || 'What would you like to study?';

const notes = document.getElementsByClassName('note');
const noteContainer = document.getElementsByClassName('note-container')[0];

const flashcards = document.getElementsByClassName('flashcard');
const nextBtn = document.getElementById('nextButton');
const previousBtn = document.getElementById('previousButton');
const saveFlashcardsBtn = document.getElementById('saveFlashcardsBtn');
const innerFlashcardContainer = document.querySelector('.inner-flashcard-container');
const deleteFlashcardsBtn = document.getElementsByClassName('delete-flashcard-btn');
const needsReviewBtn = document.getElementById('needsReviewBtn');
const gotItBtn = document.getElementById('gotItBtn');
let incorrectAttempts = 0;
const flashcardsIndices = [];
const saveFlashcardsAttemptsBtn = document.getElementById('saveFlashcardsAttemptsBtn');

const flashcardsTab = document.getElementById('flashcardsTab');
const quizzesTab = document.getElementById('quizzesTab');
const flashcardsContent = document.getElementById('flashcardsContent');
const quizzesContent = document.getElementById('quizzesContent');
const tabcontainer = document.getElementsByClassName('tab-container')[0];
const backBtn = document.getElementById('backBtn');
const deleteQuizBtns = document.getElementsByClassName('delete-quiz-btn');

const quizPreviousAttemptsBtns = document.getElementsByClassName('quizPreviousAttemptsBtn');
const previousAttemptsModalBackground = document.getElementById('previousAttemptsModalBackground');
const modalClosePreviousAttemptsBtn = document.getElementById('closePreviousAttemptsModal');
const avgScoreElement = document.getElementById('avgScore');
const avgCorrectElement = document.getElementById('avgCorrect');
const avgIncorrectElement = document.getElementById('avgIncorrect');
const avgUnansweredElement = document.getElementById('avgUnanswered');
const previousAttemptsList = document.getElementById('previousAttemptsList');
const analyticsSection = document.getElementById('analytics-section');

const noteViewOptionsBtn = document.getElementById('note-view-options-btn');
const noteViewOptions = document.getElementById('view-options-menu');
const sortBtn = document.getElementById('sort-notes');
const sortMenu = document.getElementById('sort-menu');
const sortOptions = document.querySelectorAll('#sort-menu li');
const filterBtn = document.getElementById('filter-notes');
const filterMenu = document.getElementById('filter-menu');
const filterTagOptions = document.querySelectorAll('.filter-tag-option');
const moreFilterTags = document.getElementById('more-filter-tags');

const addNoteDropdownBtn = document.getElementById('addNoteDropdownBtn');
const addNoteDropdownMenu = document.getElementById('addNoteDropdownMenu');
const optionEditor = document.getElementById('optionUseEditor');
const optionUpload = document.getElementById('optionUploadFile');
const optionCamera = document.getElementById('optionCamera');
const noteFileInput = document.getElementById('noteFileInput');

function safeUiErrorMessage(raw, fallback = 'Request failed. Please check your connection and try again.') {
    if (typeof raw !== 'string') return fallback;
    const trimmed = raw.trim();
    if (!trimmed || trimmed.length > 240 || /[\r\n]/.test(trimmed)) return fallback;
    if (
        /(Traceback|ImportError|ModuleNotFoundError|TypeError|ValueError|KeyError|RuntimeError|AttributeError|SQLAlchemyError|OperationalError|Exception:|File\s+"|<html|<body|Unexpected token|Failed to fetch)/i.test(trimmed) ||
        /[A-Za-z]:\\/.test(trimmed) ||
        /\/(?:Users|home|var|app|usr|opt)\//.test(trimmed)
    ) {
        return fallback;
    }
    return trimmed;
}

const CLIENT_TIMEOUT_GRACE_MS = 5000;

function createAiRequestId() {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
        return crypto.randomUUID();
    }
    return `${Date.now().toString(16)}-${Math.random().toString(16).slice(2, 10)}`;
}

function sendAiCancel(requestId) {
    if (!requestId) return;
    fetch('/ai/cancel', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ request_id: requestId }),
        keepalive: true,
    }).catch(() => {});
}

async function readNdjsonStream(response, onEvent) {
    if (!response.body || typeof response.body.getReader !== 'function') {
        const text = await response.text();
        for (const line of text.split(/\r?\n/)) {
            const trimmed = line.trim();
            if (!trimmed) continue;
            try {
                onEvent(JSON.parse(trimmed));
            } catch (e) {
                // ignore malformed line
            }
        }
        return;
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split(/\r?\n/);
        buffer = lines.pop() || '';
        for (const line of lines) {
            const trimmed = line.trim();
            if (!trimmed) continue;
            try {
                onEvent(JSON.parse(trimmed));
            } catch (e) {
                // ignore malformed line
            }
        }
    }
    const tail = (buffer + decoder.decode()).trim();
    if (tail) {
        try {
            onEvent(JSON.parse(tail));
        } catch (e) {
            // ignore malformed trailing line
        }
    }
}

/**
 * Creates and displays a dynamic floating notification alert.
 * Auto-dismisses after 3 seconds or on close button click.
 * @param {string} text - Message text to display.
 * @param {string} category - Alert category ('success', 'error', 'info').
 */
async function flash(text = '', category = 'success') {
    const displayText =
        category === 'error'
            ? safeUiErrorMessage(text, 'Something went wrong. Please try again.')
            : text;
    const flashAlert = document.createElement('div');
    flashAlert.classList.add('alert', `alert-${category}`);
    const flashMsg = document.createElement('span');
    flashMsg.innerText = displayText;
    const flashCloseBtn = document.createElement('button');
    flashCloseBtn.classList.add('flashCloseBtn');
    flashCloseBtn.innerText = 'X';
    flashCloseBtn.addEventListener('click', () => {
        flashAlert.remove();
    })
    notificationBar.appendChild(flashAlert);
    flashAlert.appendChild(flashMsg);
    flashAlert.appendChild(flashCloseBtn);
    setTimeout(() => flashAlert.remove(), 3000);
}

// Wrap window.fetch to read X-Flash-Messages headers without reloading the page
(function installFetchFlashInterceptor() {
    if (typeof window === 'undefined' || typeof window.fetch !== 'function') return;
    const origFetch = window.fetch.bind(window);
    window.fetch = async function wrappedFetch(input, init) {
        const opts = init ? Object.assign({}, init) : {};
        const reqUrl = typeof input === 'string' ? input : (input && input.url) || '';
        const isSameOrigin =
            reqUrl.startsWith('/') ||
            reqUrl.startsWith(window.location.origin);

        if (isSameOrigin) {
            const headers = new Headers(opts.headers || (input instanceof Request ? input.headers : undefined));
            if (!headers.has('X-Requested-With')) {
                headers.set('X-Requested-With', 'fetch');
            }
            opts.headers = headers;
        }

        const response = await origFetch(input, opts);
        try {
            const rawFlashes = response.headers && response.headers.get('X-Flash-Messages');
            if (rawFlashes) {
                const items = JSON.parse(rawFlashes);
                if (Array.isArray(items)) {
                    items.forEach((pair) => {
                        if (Array.isArray(pair) && pair.length >= 2) {
                            flash(pair[1], pair[0]);
                        }
                    });
                }
            }
        } catch (err) {
            // Ignore malformed flash header cleanly
        }
        return response;
    };
})();

// ── Chat session management ───────────────────────────────────

async function loadSessionList() {
    try {
        const res = await fetch('/api/chat/sessions');
        if (!res.ok) {
            flash('Could not load chat history.', 'error');
            return;
        }
        const sessions = await res.json();
        renderSessionList(sessions);
    } catch (err) {
        console.error('[chat] loadSessionList error:', err);
        flash('Could not load chat history.', 'error');
    }
}

function renderSessionList(sessions) {
    if (!chatHistoryList) return;
    chatHistoryList.innerHTML = '';

    if (!sessions || sessions.length === 0) {
        chatHistoryList.innerHTML = '<p class="empty-msg">No saved chats yet.</p>';
        return;
    }

    sessions.forEach(session => {
        const card = document.createElement('div');
        card.className = 'chat-history-card';

        const body = document.createElement('div');
        body.className = 'chat-history-card-body';

        const title = document.createElement('div');
        title.className = 'chat-history-title';
        title.textContent = session.title || 'Untitled';

        const meta = document.createElement('div');
        meta.className = 'chat-history-meta';
        const count = session.message_count;
        meta.textContent = `${count} message${count === 1 ? '' : 's'} · ${formatRelativeDate(session.updated_at)}`;

        body.appendChild(title);
        body.appendChild(meta);

        const menuBtn = document.createElement('button');
        menuBtn.type = 'button';
        menuBtn.className = 'chat-history-menu-btn';
        menuBtn.setAttribute('aria-label', 'Chat options');
        menuBtn.textContent = '⋯';
        menuBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            openChatMenu(session.id, menuBtn);
        });

        card.appendChild(body);
        card.appendChild(menuBtn);

        card.addEventListener('click', () => {
            loadSession(session.id);
        });

        chatHistoryList.appendChild(card);
    });
}

function formatRelativeDate(isoString) {
    const date = new Date(isoString);
    const now = new Date();
    const diffMs = now - date;
    const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24));

    if (diffDays === 0) return 'Today';
    if (diffDays === 1) return 'Yesterday';
    if (diffDays < 7) return `${diffDays} days ago`;

    return date.toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric'
    });
}

function typesetMath(container) {
    if (!container || !window.MathJax) return;
    const run = () => {
        if (typeof window.MathJax.typesetPromise === 'function') {
            window.MathJax.typesetPromise([container]).catch(() => { });
        }
    };
    if (window.MathJax.startup && window.MathJax.startup.promise) {
        window.MathJax.startup.promise.then(run).catch(() => { });
    } else {
        run();
    }
}

function renderMarkdown(rawText) {
    if (!rawText) return '';

    const sanitize = (html) => (
        window.DOMPurify ? window.DOMPurify.sanitize(html) : html
    );

    if (/^\s*<(p|div|h[1-6]|ul|ol|pre|table|blockquote)\b/i.test(rawText)) {
        return sanitize(rawText);
    }

    const mathBlocks = [];
    const protectedText = rawText.replace(
        /(```[\s\S]*?```|`[^`\n]+`|\[\[MERMAID_START\]\][\s\S]*?\[\[MERMAID_END\]\]|\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\s)(?:\\.|[^$\n\\])+?(?<!\s)\$)/g,
        (match) => {
            if (match.startsWith('`')) return match;
            const idx = mathBlocks.length;
            mathBlocks.push(match);
            return `MATHPLACEHOLDER${idx}END`;
        }
    );

    let html = window.marked
        ? window.marked.parse(protectedText, { breaks: true, gfm: true })
        : protectedText;
    html = sanitize(html);

    mathBlocks.forEach((mathStr, idx) => {
        const safeMath = mathStr
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;');
        html = html.replace(`MATHPLACEHOLDER${idx}END`, safeMath);
    });

    return html;
}

async function loadSession(sessionId) {
    try {
        const res = await fetch(`/api/chat/sessions/${sessionId}`);
        if (!res.ok) {
            flash('Could not load this chat.', 'error');
            return;
        }
        const data = await res.json();

        currentSessionId = sessionId;
        clearTransientFailures();

        document.querySelectorAll('.welcome-msg, .user-bubble, .ai-bubble').forEach(el => el.remove());

        // Render messages inline, before the input container
        data.messages.forEach(msg => {
            const bubble = document.createElement('div');
            bubble.className = msg.role === 'user' ? 'user-bubble' : 'ai-bubble markdown-body';

            if (msg.role === 'user') {
                // User messages are plain text — use textContent to avoid XSS
                bubble.textContent = msg.content;
            } else {
                bubble.innerHTML = renderMarkdown(msg.content);
            }

            userInputContainer.insertAdjacentElement('beforebegin', bubble);
        });

        typesetMath(document.body);

        chatHistoryModal.style.display = 'none';
    } catch (err) {
        console.error('[chat] loadSession error:', err);
        flash('Could not load this chat.', 'error');
    }
}

function startNewChat() {
    // Guard: only run on the /ai-chat page
    const contentWrapper = document.getElementById('contentWrapper');
    const userInputContainer = document.getElementById('userInputContainer');
    if (!contentWrapper || !userInputContainer) return;

    currentSessionId = null;
    clearTransientFailures();
    document.querySelectorAll('.welcome-msg, .user-bubble, .ai-bubble').forEach(el => el.remove());

    const h1 = document.createElement('h1');
    h1.className = 'welcome-msg';
    h1.textContent = WELCOME_MESSAGE;

    // Insert at the TOP of the content area, matching the initial
    // server-rendered position — not beforebegin the input container
    contentWrapper.insertBefore(h1, contentWrapper.firstChild);

    chatHistoryModal.style.display = 'none';
}


function confirmDeleteSession(sessionId) {
    openModal(
        'Delete this chat? This cannot be undone.',
        document.getElementById('modalBackground'),
        'delete-chat-session',
        sessionId,
        null
    );
}

function openChatMenu(sessionId, anchorEl) {
    document.querySelectorAll('.chat-menu-dropdown').forEach(el => el.remove());

    const card = anchorEl.closest('.chat-history-card');
    const rect = anchorEl.getBoundingClientRect();

    const dropdown = document.createElement('div');
    dropdown.className = 'chat-menu-dropdown';
    dropdown.style.top = `${rect.bottom + 4}px`;
    dropdown.style.right = `${Math.max(8, window.innerWidth - rect.right)}px`;

    const renameBtn = document.createElement('button');
    renameBtn.type = 'button';
    renameBtn.className = 'chat-menu-item';
    renameBtn.textContent = 'Rename';
    renameBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        dropdown.remove();
        startRenaming(sessionId, card);
    });

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'chat-menu-item danger';
    deleteBtn.textContent = 'Delete';
    deleteBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        dropdown.remove();
        confirmDeleteSession(sessionId);
    });

    dropdown.appendChild(renameBtn);
    dropdown.appendChild(deleteBtn);
    document.body.appendChild(dropdown);

    const closeOnOutsideClick = (e) => {
        if (!dropdown.contains(e.target)) {
            dropdown.remove();
            document.removeEventListener('click', closeOnOutsideClick);
        }
    };
    setTimeout(() => document.addEventListener('click', closeOnOutsideClick), 0);
}

function startRenaming(sessionId, card) {
    const titleEl = card?.querySelector('.chat-history-title');
    if (!titleEl) return;

    const originalTitle = titleEl.textContent;
    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'chat-history-title-input';
    input.maxLength = 200;
    input.value = originalTitle;

    titleEl.replaceWith(input);
    input.focus();
    input.select();

    let finished = false;
    const restore = (text) => {
        const restored = document.createElement('div');
        restored.className = 'chat-history-title';
        restored.textContent = text;
        input.replaceWith(restored);
    };

    const commit = async () => {
        if (finished) return;
        finished = true;
        const newTitle = input.value.trim();
        if (!newTitle || newTitle === originalTitle) {
            restore(originalTitle);
            return;
        }
        try {
            const res = await fetch(`/api/chat/sessions/${sessionId}/rename`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ title: newTitle }),
            });
            if (!res.ok) {
                restore(originalTitle);
                flash('Could not rename chat.', 'error');
                return;
            }
            const data = await res.json();
            restore(data.title || newTitle);
        } catch (err) {
            console.error('[chat] rename error:', err);
            restore(originalTitle);
            flash('Could not rename chat.', 'error');
        }
    };

    input.addEventListener('click', (e) => e.stopPropagation());
    input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            commit();
        } else if (e.key === 'Escape') {
            e.preventDefault();
            finished = true;
            restore(originalTitle);
        }
    });
    input.addEventListener('blur', commit);
}

/**
 * Focus Trap Accessibility Listener:
 * Intercepts Tab and Shift+Tab key presses when a modal is active to lock keyboard focus inside the modal dialog.
 */
window.addEventListener('keydown', (e) => {
    let activeModal = null;
    if (modalBackground && modalBackground.style.display === 'flex') {
        activeModal = modalBackground;
    } else if (searchModalBg && searchModalBg.style.display === 'flex') {
        activeModal = searchModalBg;
    }

    if (!activeModal) return;

    if (e.key === 'Tab') {
        const focusableSelectors = 'a[href], area[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled]), iframe, object, embed, [tabindex="0"], [contenteditable]';
        const focusableElements = activeModal.querySelectorAll(focusableSelectors);

        if (focusableElements.length === 0) return;

        const firstEl = focusableElements[0];
        const lastEl = focusableElements[focusableElements.length - 1];

        if (e.shiftKey) { // Shift + Tab: Move focus to last element if currently on first
            if (document.activeElement === firstEl) {
                lastEl.focus();
                e.preventDefault();
            }
        } else { // Tab: Move focus to first element if currently on last
            if (document.activeElement === lastEl) {
                firstEl.focus();
                e.preventDefault();
            }
        }
    }
});

if (notes !== null) {
    for (const note of notes) {
        const id = note.dataset.id;
        if (id !== '_') {
            note.addEventListener('click', (e) => {
                if (e.target.closest('.action-buttons')) {
                    return;
                };
                window.location.href = `/edit/${id}`
            });
        } else {
            continue
        };
    };
};

function toggleSidebar() {
    document.getElementById("sidebar").classList.toggle("close");
    document.getElementById('contentWrapper').classList.toggle("sidebar-open");
}

/**
 * Opens a modal popup with confirmation handlers.
 * Swaps in fresh clones each call to strip stale listeners, then rebinds
 * a new handler for the current action/id. The module-level refs are
 * updated to the live clones so subsequent calls always operate on
 * nodes that are actually attached to the DOM.
 */
function openModal(text, modal, action = null, id = null, triggerBtn = null) {
    const targetModal = modal || modalBackground;

    targetModal.style.display = 'flex';

    if (text !== null && modalText) {
        modalText.innerText = text;
    }

    if (modalConfirmBtn && modalCancelBtn) {
        // Clone buttons to strip all previous event listeners
        const newConfirmBtn = modalConfirmBtn.cloneNode(true);
        const newCancelBtn = modalCancelBtn.cloneNode(true);
        modalConfirmBtn.replaceWith(newConfirmBtn);
        modalCancelBtn.replaceWith(newCancelBtn);

        modalConfirmBtn = newConfirmBtn;
        modalCancelBtn = newCancelBtn;

        modalCancelBtn.addEventListener('click', () => {
            targetModal.style.display = 'none';
        });
    }

    if (action) {
        modalConfirmBtn.addEventListener('click', async function () {
            if (action === 'delete-note') {
                const response = await fetch(`/delete/${id}`, {
                    method: 'POST'
                });
                const response_json = await response.json();
                targetModal.style.display = 'none';
                flash(response_json[0], response_json[1]);

                if (response_json[1] === 'success' && triggerBtn) {
                    triggerBtn.closest('.note').remove();
                }
            } else if (action === 'logout') {
                const response = await fetch('/logout', {
                    method: 'POST'
                });
                const response_json = await response.json();
                if (response_json[1] === 'success') {
                    window.location.href = '/';
                }
            } else if (action === 'delete-flashcards') {
                const response = await fetch(`/delete-flashcards/${id}`, {
                    method: 'POST'
                });
                const response_json = await response.json();
                targetModal.style.display = 'none';
                flash(response_json[0], response_json[1]);
                if (response_json[1] === 'success' && triggerBtn) {
                    triggerBtn.closest('.flashcard-set').remove();
                }
            } else if (action === 'delete-quiz') {
                const response = await fetch(`/delete-quiz/${id}`, {
                    method: 'POST'
                });
                const response_json = await response.json();
                if (response_json[1] === 'success' && triggerBtn) {
                    triggerBtn.closest('.quiz-card').remove();
                }
                targetModal.style.display = 'none';
                flash(response_json[0], response_json[1]);
            }
            else if (action === 'delete-chat-session') {
                const response = await fetch(`/api/chat/sessions/${id}`, {
                    method: 'DELETE'
                });
                targetModal.style.display = 'none';
                if (response.ok) {
                    flash('Chat deleted.', 'success');
                    if (currentSessionId === id) {
                        startNewChat();
                    }
                    loadSessionList();
                } else {
                    flash('Could not delete chat.', 'error');
                }
            }
        }, { once: true }); // self-destroys after one click, no stacking
    }
};

/**
 * Live Search API Client:
 * Fetches matching note titles from /search/<query> and populates searchResultContainer.
 * @param {string} query - User search query text.
 */
async function fetchSearchResults(query) {
    try {
        if (!searchResultContainer) return;
        if (!query) {
            searchResultContainer.innerHTML = '';
            return;
        }
        const response = await fetch(`/search/${encodeURIComponent(query)}`);
        const results = await response.json();
        searchResultContainer.innerHTML = '';
        let htmlContent = '';
        if (results && results.results) {
            for (const result of results.results) {
                htmlContent += `<a href="/edit/${result.id}" class="search-result">${result.title}</a>`;
            }
        }
        searchResultContainer.innerHTML = htmlContent;
    } catch (error) {
        return;
    }
};

searchBar?.addEventListener('click', () => {
    openModal(null, searchModalBg);
    modalSearchBar?.classList.add('active');
    modalSearchBar?.focus();
    searchBar?.classList.add('hidden');
});

searchModalBg?.addEventListener('click', (e) => {
    if (e.target === searchModalBg) {
        searchModalBg.style.display = 'none';
        modalSearchBar?.classList.remove('active');
        searchBar?.classList.remove('hidden');
        if (searchBar) searchBar.value = '';
        if (modalSearchBar) modalSearchBar.value = '';
    }
});

modalSearchBar?.addEventListener('input', (e) => {
    const query = e.target.value.trim();
    if (query.length > 0 && searchBar) {
        searchBar.value = query;
    }
    fetchSearchResults(query);
});

logo?.addEventListener('click', toggleSidebar);

/**
 * 3D Flashcard Deck Controller:
 * Manages active card index, updates translateX transform offset (-index * 100%), and toggles next/prev buttons.
 */
if (flashcards && flashcards.length > 0) {
    let currentCardIndex = 0;
    const initialCurrentIndex = Array.from(flashcards).findIndex(card => card.classList.contains('current'));
    if (initialCurrentIndex !== -1) {
        currentCardIndex = initialCurrentIndex;
    }

    if (needsReviewBtn) {
        needsReviewBtn.addEventListener('click', () => {
            for (const card of flashcards) {
                if (card.classList.contains('current')) {
                    let cardIndex = Array.from(flashcards).findIndex(card => card.classList.contains('current'));
                    flashcardsIndices.push(cardIndex);
                    incorrectAttempts++;
                    needsReviewBtn?.classList.add('hidden');
                    gotItBtn?.classList.add('hidden');
                }
            }
        })
    }

    if (gotItBtn) {
        gotItBtn.addEventListener('click', () => {
            gotItBtn?.classList.add('hidden');
            needsReviewBtn?.classList.add('hidden');
            let cardIndex = Array.from(flashcards).findIndex(card => card.classList.contains('current'));
            flashcardsIndices.push(cardIndex);
        })
    };

    function updateFlashcardPosition() {
        gotItBtn?.classList.add('hidden');
        needsReviewBtn?.classList.add('hidden');
        if (currentCardIndex < 0) currentCardIndex = 0;
        if (currentCardIndex >= flashcards.length) currentCardIndex = flashcards.length - 1;

        Array.from(flashcards).forEach((card, idx) => {
            card.classList.remove('flipped');
            if (idx === currentCardIndex) {
                card.classList.add('current');
            } else {
                card.classList.remove('current');
            }
        });

        // Slide flashcard container track horizontally
        if (innerFlashcardContainer) {
            innerFlashcardContainer.style.transform = `translateX(-${currentCardIndex * 100}%)`;
            typesetMath(innerFlashcardContainer);
        }

        if (previousBtn) {
            previousBtn.disabled = (currentCardIndex === 0);
        }
        if (nextBtn) {
            nextBtn.disabled = (currentCardIndex >= flashcards.length - 1);
        }
        if (currentCardIndex === flashcards.length - 1) {
            saveFlashcardsAttemptsBtn?.classList.remove('hidden');
        }
    };

    if (saveFlashcardsAttemptsBtn) {
        saveFlashcardsAttemptsBtn.addEventListener('click', async function () {
            const response = await fetch(`/save-flashcards/${saveFlashcardsAttemptsBtn.dataset.id}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ 'incorrect_attempts': incorrectAttempts })
            });
            const responseJSON = await response.json();
            if (responseJSON.status === 'updated' || responseJSON.status === 'saved') {
                saveFlashcardsAttemptsBtn.disabled = true;
                flash('Saved flashcard attempts', 'success');
            } else {
                flash('Unable to save attempts', 'error');
            }
        });
    }

    updateFlashcardPosition();

    // Toggle 3D card flip on click
    Array.from(flashcards).forEach(flashcard => {
        flashcard.addEventListener('click', () => {
            flashcard.classList.toggle('flipped');
            let cardIndex = Array.from(flashcards).findIndex(card => card.classList.contains('current'));
            if (flashcard.classList.contains('flipped') && !flashcardsIndices.includes(cardIndex)) {
                needsReviewBtn?.classList.remove('hidden');
                gotItBtn?.classList.remove('hidden');
            };
        });
    });

    if (nextBtn) {
        nextBtn.addEventListener('click', () => {
            if (currentCardIndex < flashcards.length - 1) {
                currentCardIndex++;
                updateFlashcardPosition();
            }
        });
    }

    if (previousBtn) {
        previousBtn.addEventListener('click', () => {
            if (currentCardIndex > 0) {
                currentCardIndex--;
                updateFlashcardPosition();
            }
        });
    }
}

if (backBtn) {
    backBtn.addEventListener('click', () => {
        tabcontainer.classList.remove('hidden');
        flashcardsContent?.classList.add('hidden');
        quizzesContent?.classList.add('hidden');
        backBtn.classList.add('hidden');
        analyticsSection?.classList.remove('hidden');
    });
}

function togglePassword(btn) {
    const input = btn.previousElementSibling;
    const eye = btn.querySelector('.icon-eye');
    const eyeOff = btn.querySelector('.icon-eye-off');

    if (input.type === 'password') {
        input.type = 'text';
        eye.style.display = 'none';
        eyeOff.style.display = 'block';
        btn.setAttribute('aria-label', 'Hide password');
    } else {
        input.type = 'password';
        eye.style.display = 'block';
        eyeOff.style.display = 'none';
        btn.setAttribute('aria-label', 'Show password');
    }
}

document.querySelectorAll('.password-toggle-btn').forEach(btn => {
    btn.addEventListener('click', function () {
        togglePassword(this);
    });
});

let currentModalAttempts = [];

function renderModalAttempts(mode) {
    if (!previousAttemptsList) return;
    previousAttemptsList.innerHTML = '';

    if (!currentModalAttempts || currentModalAttempts.length === 0) {
        if (avgScoreElement) avgScoreElement.textContent = '0.00%';
        if (avgCorrectElement) avgCorrectElement.textContent = '0.00';
        if (avgIncorrectElement) avgIncorrectElement.textContent = '0.00';
        if (avgUnansweredElement) avgUnansweredElement.textContent = '0.00';
        previousAttemptsList.innerHTML = '<p class="empty-msg">No attempts yet.</p>';
        return;
    }

    const attemptsToDisplay = mode === 'recent' ? currentModalAttempts.slice(0, 5) : currentModalAttempts;
    const count = attemptsToDisplay.length;

    const sumCorrect = attemptsToDisplay.reduce((acc, a) => acc + a.correct_answers, 0);
    const sumIncorrect = attemptsToDisplay.reduce((acc, a) => acc + a.incorrect_answers, 0);
    const sumUnanswered = attemptsToDisplay.reduce((acc, a) => acc + a.unanswered, 0);

    if (avgCorrectElement) avgCorrectElement.textContent = (sumCorrect / count).toFixed(2);
    if (avgIncorrectElement) avgIncorrectElement.textContent = (sumIncorrect / count).toFixed(2);
    if (avgUnansweredElement) avgUnansweredElement.textContent = (sumUnanswered / count).toFixed(2);

    const fields = [
        {
            type: 'correct',
            label: 'Correct',
            value: (a) => {
                const total = a.total_questions || (a.correct_answers + a.incorrect_answers + a.unanswered);
                const pct = total > 0 ? Math.round((a.correct_answers * 100) / total) : 0;
                return `${a.correct_answers}/${total} (${pct}%)`;
            }
        },
        {
            type: 'incorrect',
            label: 'Wrong',
            value: (a) => {
                const total = a.total_questions || (a.correct_answers + a.incorrect_answers + a.unanswered);
                const pct = total > 0 ? Math.round((a.incorrect_answers * 100) / total) : 0;
                return `${a.incorrect_answers}/${total} (${pct}%)`;
            }
        },
        {
            type: 'unanswered',
            label: 'Unanswered',
            value: (a) => {
                const total = a.total_questions || (a.correct_answers + a.incorrect_answers + a.unanswered);
                const pct = total > 0 ? Math.round((a.unanswered * 100) / total) : 0;
                return `${a.unanswered}/${total} (${pct}%)`;
            }
        }
    ];

    for (const attempt of attemptsToDisplay) {
        const statsHtml = fields.map(field => `
          <div class="stat-item ${field.type}">
            <span class="stat-value">${field.value(attempt)}</span>
            <span class="stat-label">${field.label}</span>
          </div>
        `).join('');

        const attemptBar = document.createElement('div');
        attemptBar.className = 'previous-attempt';
        attemptBar.innerHTML = statsHtml;
        previousAttemptsList.appendChild(attemptBar);
    }
}

const modalSegmentedToggle = document.getElementById('modalSegmentedToggle');
if (modalSegmentedToggle) {
    const btns = modalSegmentedToggle.querySelectorAll('.segmented-btn');
    btns.forEach(btn => {
        btn.addEventListener('click', () => {
            btns.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            renderModalAttempts(btn.dataset.mode);
        });
    });
}

function startInlineRename({ card, titleSelector, inputClass, endpoint, errorMessage, logPrefix }) {
    const titleEl = card?.querySelector(titleSelector);
    if (!titleEl) return;

    const originalTitle = titleEl.textContent;
    const restoredTag = titleEl.tagName.toLowerCase();
    const restoredClass = titleEl.className;

    const input = document.createElement('input');
    input.type = 'text';
    input.className = inputClass;
    input.maxLength = 200;
    input.value = originalTitle;

    titleEl.replaceWith(input);
    input.focus();
    input.select();

    let finished = false;
    const restore = (text) => {
        const restored = document.createElement(restoredTag);
        if (restoredClass) {
            restored.className = restoredClass;
        }
        restored.title = text;
        restored.textContent = text;
        input.replaceWith(restored);
    };

    const commit = async () => {
        if (finished) return;
        finished = true;
        const newTitle = input.value.trim();
        if (!newTitle || newTitle === originalTitle) {
            restore(originalTitle);
            return;
        }
        try {
            const res = await fetch(endpoint, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ title: newTitle }),
            });
            if (!res.ok) {
                restore(originalTitle);
                flash(errorMessage, 'error');
                return;
            }
            const data = await res.json();
            restore(data.title || newTitle);
        } catch (err) {
            console.error(`${logPrefix} rename error:`, err);
            restore(originalTitle);
            flash(errorMessage, 'error');
        }
    };

    input.addEventListener('click', (e) => e.stopPropagation());
    input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            commit();
        } else if (e.key === 'Escape') {
            e.preventDefault();
            finished = true;
            restore(originalTitle);
        }
    });
    input.addEventListener('blur', commit);
}

function bindInlineRenameButtons({ btnSelector, cardSelector, idDatasetKey, titleSelector, inputClass, buildEndpoint, errorMessage, logPrefix }) {
    document.querySelectorAll(btnSelector).forEach((btn) => {
        btn.addEventListener('click', (e) => {
            e.stopPropagation();
            const itemId = btn.dataset[idDatasetKey];
            const card = btn.closest(cardSelector);
            if (itemId && card) {
                startInlineRename({
                    card,
                    titleSelector,
                    inputClass,
                    endpoint: buildEndpoint(itemId),
                    errorMessage,
                    logPrefix,
                });
            }
        });
    });
}

bindInlineRenameButtons({
    btnSelector: '.edit-quiz-title-btn',
    cardSelector: '.quiz-card',
    idDatasetKey: 'quizId',
    titleSelector: '.quiz-title',
    inputClass: 'quiz-title-input',
    buildEndpoint: (quizId) => `/rename-quiz/${quizId}`,
    errorMessage: 'Could not rename quiz.',
    logPrefix: '[quiz]',
});

bindInlineRenameButtons({
    btnSelector: '.edit-flashcard-title-btn',
    cardSelector: '.flashcard-set',
    idDatasetKey: 'flashcardId',
    titleSelector: '.flashcard-title',
    inputClass: 'flashcard-title-input',
    buildEndpoint: (flashcardId) => `/rename-flashcards/${flashcardId}`,
    errorMessage: 'Could not rename flashcard set.',
    logPrefix: '[flashcard]',
});

if (quizPreviousAttemptsBtns && quizPreviousAttemptsBtns.length > 0) {
    Array.from(quizPreviousAttemptsBtns).forEach(btn => {
        btn.addEventListener('click', async () => {
            previousAttemptsModalBackground.style.display = 'flex';

            // Reset toggle to all-time
            if (modalSegmentedToggle) {
                const btns = modalSegmentedToggle.querySelectorAll('.segmented-btn');
                btns.forEach(b => b.classList.remove('active'));
                if (btns[0]) btns[0].classList.add('active');
            }

            const quizId = btn.dataset.quizId;
            const response = await fetch(`/quiz-attempts/${quizId}`);
            const response_json = await response.json();

            if (response_json.attempts) {
                currentModalAttempts = response_json.attempts;
                renderModalAttempts('all');
            } else if (response_json.error) {
                flash(response_json.error, 'error');
                currentModalAttempts = [];
                renderModalAttempts('all');
            } else {
                currentModalAttempts = [];
                renderModalAttempts('all');
            }
        });
    });
}


if (modalClosePreviousAttemptsBtn) {
    modalClosePreviousAttemptsBtn.addEventListener('click', () => {
        previousAttemptsModalBackground.style.display = 'none';
    });
}

logoutBtn?.addEventListener('click', (e) => {
    e.preventDefault();
    openModal('Are you sure you want to logout?', modalBackground, 'logout');
});

sidebarChatHistory?.addEventListener('click', (e) => {
    e.preventDefault();
    loadSessionList();
    chatHistoryModal.style.display = 'flex';
});

closeChatHistoryBtn?.addEventListener('click', () => {
    document.querySelectorAll('.chat-menu-dropdown').forEach(el => el.remove());
    chatHistoryModal.style.display = 'none';
});

chatHistoryModal?.addEventListener('click', (e) => {
    document.querySelectorAll('.chat-menu-dropdown').forEach(el => el.remove());
    if (e.target === chatHistoryModal) {
        chatHistoryModal.style.display = 'none';
    }
});

newChatBtn?.addEventListener('click', startNewChat);

if (deleteQuizBtns !== null) {
    for (const btn of deleteQuizBtns) {
        btn?.addEventListener('click', (e) => {
            e.preventDefault();
            openModal(
                'Are you sure you want to permanently delete this quiz?',
                modalBackground,
                'delete-quiz',
                btn.dataset.quizId,
                btn
            );
        });
    }
}

if (deleteNoteBtns !== null) {
    for (const btn of deleteNoteBtns) {
        btn?.addEventListener('click', (e) => {
            e.preventDefault();
            openModal(
                'Are you sure you want to permanently delete this note?',
                modalBackground,
                'delete-note',
                btn.dataset.noteId,
                btn
            );
        });
    }
}

if (deleteFlashcardsBtn !== null) {
    for (const btn of deleteFlashcardsBtn) {
        btn?.addEventListener('click', (e) => {
            e.preventDefault();
            openModal(
                'Are you sure you want to permanently delete this flashcard set?',
                modalBackground,
                'delete-flashcards',
                btn.dataset.flashcardId,
                btn
            );
        });
    }
};

if (flashcardsTab) {
    flashcardsTab.addEventListener('click', () => {
        tabcontainer.classList.add('hidden');
        flashcardsContent.classList.remove('hidden');
        backBtn.classList.remove('hidden');
        analyticsSection?.classList.add('hidden');
    });
}

if (quizzesTab) {
    quizzesTab.addEventListener('click', () => {
        tabcontainer.classList.add('hidden');
        quizzesContent?.classList.remove('hidden');
        backBtn.classList.remove('hidden');
        analyticsSection?.classList.add('hidden');
    });
}

if (saveFlashcardsBtn) {
    saveFlashcardsBtn.addEventListener('click', async function () {
        const response = await fetch(`/save-flashcards/${saveFlashcardsBtn.dataset.id}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                incorrect_attempts: incorrectAttempts,
            })
        });
        const responseJSON = await response.json();
        if (responseJSON.status == 'saved') {
            saveFlashcardsBtn.disabled = true;
            flash('Saved flashcards', 'success');
        } else {
            flash('Unable to save', 'error')
        };
    });
};

if (moveToBinBtns) {
    for (const btn of moveToBinBtns) {
        btn?.addEventListener('click', async function (e) {
            e.preventDefault();
            const response = await fetch(`/move_to_bin/${btn.dataset.noteId}`, {
                method: 'POST'
            });
            const response_json = await response.json();
            flash(response_json[0], response_json[1]);
            btn.closest('.note').remove();
            const remainingNotes = document.querySelectorAll('.note[data-id]:not([data-id="_"])').length;
            if (remainingNotes <= 1) {
                const viewOptionsWrapper = noteViewOptionsBtn?.closest('.dropdown-wrapper');
                if (viewOptionsWrapper) viewOptionsWrapper.classList.add('hidden');
                noteViewOptions?.classList.add('hidden');
                sortMenu?.classList.add('hidden');
                filterMenu?.classList.add('hidden');
            }
        })
    }
}

if (noteViewOptionsBtn) {
    noteViewOptionsBtn.addEventListener('click', () => {
        noteViewOptions.classList.toggle('hidden');
    });
}

if (sortBtn) {
    sortBtn.addEventListener('click', () => {
        noteViewOptions.classList.toggle('hidden')
        sortMenu.classList.toggle('hidden')
    })
}

if (filterBtn) {
    filterBtn.addEventListener('click', () => {
        noteViewOptions.classList.add('hidden');
        filterMenu.classList.toggle('hidden');
    });
}

function applyNoteTagFilter() {
    const selectedTags = Array.from(filterMenu?.querySelectorAll('input[type="checkbox"]:checked') || [])
        .map(input => input.value.toLowerCase());

    for (const note of notes) {
        if (note.dataset.id === '_') continue;
        let noteTags = [];
        try {
            noteTags = JSON.parse(note.dataset.tags || '[]');
        } catch (error) {
            noteTags = [];
        }
        const normalizedTags = noteTags.map(tag => String(tag).toLowerCase());
        const matches = selectedTags.length === 0 || selectedTags.some(tag => normalizedTags.includes(tag));
        note.classList.toggle('filtered-note', !matches);
    }
}

filterTagOptions.forEach(option => {
    option.querySelector('input')?.addEventListener('change', applyNoteTagFilter);
});

moreFilterTags?.addEventListener('click', (e) => {
    e.stopPropagation();
    filterMenu.querySelectorAll('.extra-filter-tag').forEach(option => option.classList.remove('hidden'));
    filterMenu.classList.add('expanded');
    moreFilterTags.remove();
});

/**
 * Note Sorting Algorithm:
 * Sorts DOM note elements in-place by title (A-Z, Z-A) or timestamp (last opened / least recently opened).
 */
if (sortOptions) {
    for (const option of sortOptions) {
        option.addEventListener('click', async function () {
            const sortType = option.dataset.sort;
            if (sortType === 'az') {
                const sortedNotes = Array.from(notes).sort((a, b) => a.querySelector(".note-title").textContent.localeCompare(b.querySelector(".note-title").textContent));
                for (const note of sortedNotes) {
                    noteContainer.appendChild(note);
                }
            } else if (sortType === 'za') {
                const sortedNotes = Array.from(notes).sort((a, b) => b.querySelector(".note-title").textContent.localeCompare(a.querySelector(".note-title").textContent));
                for (const note of sortedNotes) {
                    noteContainer.appendChild(note);
                }
            } else if (sortType === 'last-opened') {
                const sortedNotes = Array.from(notes).sort((a, b) => {
                    const lastOpenedA = new Date(a.dataset.lastOpened);
                    const lastOpenedB = new Date(b.dataset.lastOpened);
                    return lastOpenedB - lastOpenedA;
                });
                for (const note of sortedNotes) {
                    noteContainer.appendChild(note);
                }
            } else if (sortType === 'least-recently-opened') {
                const sortedNotes = Array.from(notes).sort((a, b) => {
                    const lastOpenedA = new Date(a.dataset.lastOpened);
                    const lastOpenedB = new Date(b.dataset.lastOpened);
                    return lastOpenedA - lastOpenedB;
                });
                for (const note of sortedNotes) {
                    noteContainer.appendChild(note);
                }
            }
        })
    }
}

document.addEventListener('click', (e) => {
    const path = e.composedPath ? e.composedPath() : [];
    if (sortMenu && !path.includes(sortMenu) && !sortMenu.contains(e.target) && e.target !== sortBtn) {
        sortMenu.classList.add('hidden');
    }
    if (filterMenu && !path.includes(filterMenu) && !filterMenu.contains(e.target) && e.target !== filterBtn) {
        filterMenu.classList.add('hidden');
    }
});

if (addNoteDropdownBtn && addNoteDropdownMenu) {
    // Toggle dropdown on button click
    addNoteDropdownBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        addNoteDropdownMenu.classList.toggle('hidden');
    });

    // Close dropdown when clicking anywhere else on the page
    document.addEventListener('click', () => {
        addNoteDropdownMenu.classList.add('hidden');
    });
}

// Option 1: Use Editor
if (optionEditor) {
    optionEditor.addEventListener('click', () => {
        window.location.href = "/add_note";
    });
}
// Option 2: Upload File 
if (optionUpload && noteFileInput) {
    optionUpload.addEventListener('click', () => {
        noteFileInput.click();
    });

    noteFileInput.addEventListener('change', async (e) => {
        const file = e.target.files[0];
        if (!file) return;

        const formData = new FormData();
        formData.append('file', file);

        // Display formatted upload and processing notification
        if (typeof flash === 'function') {
            flash('File uploaded successfully. Please wait while your note is being created and do not close the page.', 'info');
        }

        const aiTimeoutSeconds = Number(window.NVLEARN_AI_TIMEOUT_SECONDS) || 180;
        const requestId = createAiRequestId();
        const controller = new AbortController();
        let timeoutId = null;
        const resetTimer = () => {
            if (timeoutId) clearTimeout(timeoutId);
            timeoutId = setTimeout(
                () => controller.abort(),
                (aiTimeoutSeconds * 1000) + CLIENT_TIMEOUT_GRACE_MS
            );
        };
        resetTimer();

        try {
            const response = await fetch('/upload_note_file', {
                method: 'POST',
                headers: {
                    Accept: 'application/x-ndjson',
                    'X-AI-Request-Id': requestId,
                },
                body: formData,
                signal: controller.signal,
            });

            let data = {};
            let streamError = null;
            const contentType = (response.headers.get('content-type') || '').toLowerCase();
            if (contentType.includes('application/x-ndjson')) {
                await readNdjsonStream(response, (evt) => {
                    if (evt.type === 'action_start') {
                        resetTimer();
                    } else if (evt.type === 'result') {
                        data = evt.payload || {};
                    } else if (evt.type === 'error') {
                        streamError = evt;
                    }
                });
            } else {
                data = await response.json().catch(() => ({}));
            }
            clearTimeout(timeoutId);

            if (streamError) {
                if (typeof flash === 'function') {
                    flash(
                        safeUiErrorMessage(
                            streamError.message,
                            'Failed to create note.'
                        ),
                        'error'
                    );
                }
                return;
            }

            if (response.ok && data.status === 'success') {
                const mdContent = data.md_content || '';
                const diagramRegex = /\/diagram_image\/(\d+)\.png/g;
                const matches = Array.from(mdContent.matchAll(diagramRegex));

                // Check if diagram URLs exist and extract unique IDs
                if (matches.length > 0) {
                    const diagramIds = [...new Set(matches.map(m => m[1]))];

                    // Loop through each extracted diagram ID
                    for (const diagramId of diagramIds) {
                        try {
                            // Fetch raw base64 diagram data
                            const diagRes = await fetch(`/diagram_data/${diagramId}`);
                            const diagJson = await diagRes.json();

                            // Inside your file upload loop in script.js:
                            if (diagJson.status === 'success' && diagJson.diagram_data) {
                                const rawData = diagJson.diagram_data.replace(/\s+/g, '').trim();

                                // Replace the semicolon in the data URI header with %3B so mxGraph style parser doesn't split it
                                const safeDataUri = rawData.replace(';base64', '%3Bbase64');

                                // Wrap into a proper Draw.io XML structure with the safe image URI
                                const drawIoXml = `<mxfile host="nvlearn"><diagram name="Page-1"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/><mxCell id="2" value="" style="shape=image;image=${safeDataUri};verticalLabelPosition=bottom;verticalAlign=top;aspect=fixed;" vertex="1" parent="1"><mxGeometry x="0" y="0" width="800" height="500" as="geometry"/></mxCell></root></mxGraphModel></diagram></mxfile>`;

                                const convertedData = await new Promise((resolve, reject) => {
                                    const iframe = document.getElementById('drawioFrame');
                                    if (!iframe) {
                                        reject(new Error('Draw.io iframe not found'));
                                        return;
                                    }

                                    const baseUrl = window.NVLEARN_DRAWIO_BASE_URL || 'https://embed.diagrams.net/';
                                    const expectedOrigin = new URL(baseUrl, window.location.origin).origin;
                                    const diagramTimeoutMs = (Number(window.NVLEARN_AI_TIMEOUT_SECONDS) || 180) * 1000;

                                    const timeoutId = setTimeout(() => {
                                        window.removeEventListener('message', handleMessage);
                                        reject(new Error('Timeout'));
                                    }, diagramTimeoutMs);

                                    function handleMessage(event) {
                                        if (event.origin !== expectedOrigin) return;
                                        try {
                                            const msg = JSON.parse(event.data);
                                            if (msg.event === 'init') {
                                                iframe.contentWindow.postMessage(JSON.stringify({
                                                    action: 'load',
                                                    xml: drawIoXml
                                                }), '*');

                                                iframe.contentWindow.postMessage(JSON.stringify({
                                                    action: 'export',
                                                    format: 'xmlpng'
                                                }), '*');
                                            } else if (msg.event === 'export') {
                                                clearTimeout(timeoutId);
                                                window.removeEventListener('message', handleMessage);
                                                const resData = msg.data || ('data:image/svg+xml;charset=utf-8,' + encodeURIComponent(msg.xml));
                                                resolve(resData);
                                            }
                                        } catch (err) {
                                            clearTimeout(timeoutId);
                                            window.removeEventListener('message', handleMessage);
                                            reject(err);
                                        }
                                    }

                                    window.addEventListener('message', handleMessage);
                                    const offlineParam = window.NVLEARN_DRAWIO_IS_LOCAL ? '&offline=1' : '';
                                    iframe.src = `${baseUrl}?embed=1${offlineParam}&proto=json&spin=1&stealth=1&local=1&gapi=0&od=0&ms365=0&gh=0&gl=0&db=0&tr=0&picker=0`;
                                });

                                // Save the converted xmlpng diagram back to the backend
                                await fetch('/save_diagram', {
                                    method: 'POST',
                                    headers: { 'Content-Type': 'application/json' },
                                    body: JSON.stringify({ id: diagramId, img_data: convertedData })
                                });
                            }
                        } catch (convErr) {
                            console.error(`Error converting diagram ${diagramId}:`, convErr);
                        }
                    }
                }

                // Flash success message and redirect user to edit page after conversion
                if (typeof flash === 'function') {
                    flash('Note created successfully. You will be redirected in a few seconds.', 'success');
                }

                setTimeout(() => {
                    window.location.href = `/edit/${data.note_id}`;
                }, 2000);
            } else {
                if (typeof flash === 'function') {
                    const retryAfter = data.retry_after || response.headers.get('Retry-After');
                    const fallback =
                        response.status === 429 && retryAfter
                            ? `You're sending requests too quickly. Please wait ${retryAfter} seconds and try again.`
                            : 'Failed to create note.';
                    flash(
                        safeUiErrorMessage(data.error || data.message, fallback),
                        'error'
                    );
                }
            }
        } catch (err) {
            clearTimeout(timeoutId);
            if (err && err.name === 'AbortError') {
                sendAiCancel(requestId);
                if (typeof flash === 'function') {
                    flash(
                        `Upload timed out (over ${aiTimeoutSeconds}s). No note was created — please try again or increase AI Response Timeout in Settings.`,
                        'error'
                    );
                }
            } else {
                console.error('File upload error:', err);
                if (typeof flash === 'function') {
                    flash('An error occurred while uploading the file.', 'error');
                }
            }
        } finally {
            noteFileInput.value = '';
        }
    });
}

// Option 3: Camera (multi-photo)
(function initCameraModal() {
    const modal = document.getElementById('cameraModal');
    if (!modal) return;

    const video = document.getElementById('cameraPreview');
    const shutterBtn = document.getElementById('cameraShutterBtn');
    const thumbstrip = document.getElementById('cameraThumbstrip');
    const cancelBtn = document.getElementById('cameraCancelBtn');
    const doneBtn = document.getElementById('cameraDoneBtn');
    const optionCamera = document.getElementById('optionCamera');

    const MAX_CAMERA_BYTES = 45 * 1024 * 1024;
    const MAX_WIDTH = 2000;

    let stream = null;
    let capturedPhotos = [];

    function getTotalCapturedBytes() {
        return capturedPhotos.reduce((sum, p) => sum + (p.blob ? p.blob.size : 0), 0);
    }

    function renderThumbs() {
        thumbstrip.innerHTML = '';
        capturedPhotos.forEach((photo, idx) => {
            const thumb = document.createElement('div');
            thumb.className = 'camera-thumb';

            const img = document.createElement('img');
            img.src = photo.url;
            img.alt = `Photo ${idx + 1}`;

            const num = document.createElement('span');
            num.className = 'camera-thumb-num';
            num.textContent = idx + 1;

            const del = document.createElement('button');
            del.type = 'button';
            del.className = 'camera-thumb-delete';
            del.setAttribute('aria-label', `Delete photo ${idx + 1}`);
            del.textContent = '✕';
            del.addEventListener('click', () => {
                URL.revokeObjectURL(capturedPhotos[idx].url);
                capturedPhotos.splice(idx, 1);
                renderThumbs();
                updateDoneBtn();
            });

            thumb.appendChild(img);
            thumb.appendChild(num);
            thumb.appendChild(del);
            thumbstrip.appendChild(thumb);
        });
    }

    function updateDoneBtn() {
        doneBtn.textContent = `Done (${capturedPhotos.length})`;
        doneBtn.disabled = capturedPhotos.length === 0;
        shutterBtn.disabled = getTotalCapturedBytes() >= MAX_CAMERA_BYTES;
    }

    function resetState() {
        capturedPhotos.forEach(p => URL.revokeObjectURL(p.url));
        capturedPhotos = [];
        renderThumbs();
        updateDoneBtn();
    }

    function stopStream() {
        if (stream) {
            stream.getTracks().forEach(t => t.stop());
            stream = null;
        }
        video.srcObject = null;
    }

    function closeModal() {
        stopStream();
        resetState();
        modal.classList.add('hidden');
    }

    async function openCameraCapture() {
        stream = null;
        for (const mode of ['environment', 'user']) {
            try {
                stream = await navigator.mediaDevices.getUserMedia({
                    video: { facingMode: mode },
                    audio: false
                });
                break;
            } catch (err) {
                console.warn(`Camera mode "${mode}" failed:`, err);
            }
        }

        if (!stream) {
            flash(
                'Camera not detected. Please check that a camera exists and permission is granted.',
                'error'
            );
            return;
        }

        resetState();
        video.srcObject = stream;
        modal.classList.remove('hidden');
    }

    shutterBtn.addEventListener('click', async () => {
        if (getTotalCapturedBytes() >= MAX_CAMERA_BYTES) {
            flash('Maximum upload size budget reached (45 MB).', 'info');
            return;
        }

        let canvas = document.createElement('canvas');
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        canvas.getContext('2d').drawImage(video, 0, 0);

        if (canvas.width > MAX_WIDTH) {
            const scale = MAX_WIDTH / canvas.width;
            const small = document.createElement('canvas');
            small.width = MAX_WIDTH;
            small.height = Math.round(canvas.height * scale);
            small.getContext('2d').drawImage(canvas, 0, 0, small.width, small.height);
            canvas = small;
        }

        const blob = await new Promise(res =>
            canvas.toBlob(res, 'image/jpeg', 0.92)
        );
        if (!blob) return;

        if (getTotalCapturedBytes() + blob.size > MAX_CAMERA_BYTES) {
            flash('Maximum upload size budget reached (45 MB).', 'info');
            return;
        }

        capturedPhotos.push({
            blob,
            url: URL.createObjectURL(blob)
        });
        renderThumbs();
        updateDoneBtn();
    });

    cancelBtn.addEventListener('click', closeModal);

    doneBtn.addEventListener('click', async () => {
        if (capturedPhotos.length === 0) return;

        const photos = capturedPhotos.slice();
        closeModal();

        flash(
            `Uploading ${photos.length} photo(s) — please wait, don't close the page.`,
            'info'
        );

        const formData = new FormData();
        photos.forEach((p, i) => {
            formData.append(
                'files',
                new File([p.blob], `camera-${Date.now()}-${i}.jpg`,
                    { type: 'image/jpeg' })
            );
        });

        const aiTimeoutSeconds = Number(window.NVLEARN_AI_TIMEOUT_SECONDS) || 180;
        const requestId = createAiRequestId();
        const controller = new AbortController();
        let timeoutId = null;
        const resetTimer = () => {
            if (timeoutId) clearTimeout(timeoutId);
            timeoutId = setTimeout(
                () => controller.abort(),
                (aiTimeoutSeconds * 1000) + CLIENT_TIMEOUT_GRACE_MS
            );
        };
        resetTimer();

        try {
            const response = await fetch('/upload_note_file', {
                method: 'POST',
                headers: {
                    Accept: 'application/x-ndjson',
                    'X-AI-Request-Id': requestId,
                },
                body: formData,
                signal: controller.signal
            });

            let data = {};
            let streamError = null;
            const contentType = (response.headers.get('content-type') || '').toLowerCase();
            if (contentType.includes('application/x-ndjson')) {
                await readNdjsonStream(response, (evt) => {
                    if (evt.type === 'action_start') {
                        resetTimer();
                    } else if (evt.type === 'result') {
                        data = evt.payload || {};
                    } else if (evt.type === 'error') {
                        streamError = evt;
                    }
                });
            } else {
                data = await response.json().catch(() => ({}));
            }
            clearTimeout(timeoutId);

            if (streamError) {
                flash(
                    safeUiErrorMessage(streamError.message, 'Failed to create note.'),
                    'error'
                );
                return;
            }

            if (response.ok && data.status === 'success') {
                flash('Note created. Redirecting…', 'success');
                setTimeout(() => {
                    window.location.href = `/edit/${data.note_id}`;
                }, 1500);
            } else {
                const retryAfter = data.retry_after || response.headers.get('Retry-After');
                const fallback =
                    response.status === 429 && retryAfter
                        ? `You're sending requests too quickly. Please wait ${retryAfter} seconds and try again.`
                        : 'Failed to create note.';
                flash(
                    safeUiErrorMessage(data.error || data.message, fallback),
                    'error'
                );
            }
        } catch (err) {
            clearTimeout(timeoutId);
            if (err.name === 'AbortError') {
                sendAiCancel(requestId);
                flash(
                    `Upload timed out (over ${aiTimeoutSeconds}s). No note was created — please try again or increase AI Response Timeout in Settings.`,
                    'error'
                );
            } else {
                console.error('Camera upload failed:', err);
                flash('An error occurred while uploading the photos.', 'error');
            }
        } finally {
            photos.forEach(p => URL.revokeObjectURL(p.url));
        }
    });

    if (optionCamera) {
        optionCamera.addEventListener('click', openCameraCapture);
    }

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !modal.classList.contains('hidden')) {
            closeModal();
        }
    });
})();


if (restoreBtns) {
    for (const btn of restoreBtns) {
        btn?.addEventListener('click', async function () {
            const response = await fetch(`/restore/${btn.dataset.noteId}`, {
                method: 'POST'
            });
            const response_json = await response.json();
            flash(response_json[0], response_json[1]);
            btn.closest('.note').remove();
            const remainingNotes = document.querySelectorAll('.note[data-id]:not([data-id="_"])').length;
            if (remainingNotes <= 1) {
                const viewOptionsWrapper = noteViewOptionsBtn?.closest('.dropdown-wrapper');
                if (viewOptionsWrapper) viewOptionsWrapper.classList.add('hidden');
                noteViewOptions?.classList.add('hidden');
                sortMenu?.classList.add('hidden');
                filterMenu?.classList.add('hidden');
            }
        })
    }
}



modalSearchBar?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
        const query = e.target.value.trim();
        if (query) {
            window.location.href = `/search-results/${encodeURIComponent(query)}`;
        }
    }
});

chatInput?.addEventListener('input', function () {
    this.style.height = 'auto';
    this.style.height = (this.scrollHeight) + 'px';
});

/**
 * AI Chat Submission Handler.
 * Sends only the new user message + session_id to /ai-response.
 * The backend loads the session history, trims it to a token budget,
 * and prepends it before routing — the frontend no longer needs to
 * know about history, trimming, or context windows.
 */
async function submitAiChatMessage() {
    if (!chatInput || chatInput.disabled || isAiRequestInFlight) return;
    const inputText = chatInput.value.trim();
    if (inputText.length === 0) return;

    const remainingCooldown = getRemainingRateLimitSeconds();
    if (remainingCooldown > 0) {
        if (typeof flash === 'function') {
            flash(
                `Too many requests. Please wait ${remainingCooldown} seconds and try again.`,
                'error'
            );
        }
        return;
    }

    isAiRequestInFlight = true;

    const welcomeMsgTag = document.getElementsByClassName('welcome-msg');
    if (welcomeMsgTag[0]) {
        welcomeMsgTag[0].remove();
    }

    const existingFailureBubble = getActiveFailureBubble();
    const prevBubbleBeforeFailure = existingFailureBubble?.previousElementSibling;
    const isSameFailedPrompt =
        existingFailureBubble &&
        prevBubbleBeforeFailure &&
        prevBubbleBeforeFailure.classList.contains('user-bubble') &&
        prevBubbleBeforeFailure.textContent.trim() === inputText;

    let pendingUserBubble = null;
    if (!isSameFailedPrompt) {
        const userBubble = document.createElement('div');
        const userBubbleText = document.createElement('p');
        userBubble.classList.add('user-bubble');
        userBubbleText.textContent = inputText;
        userBubble.appendChild(userBubbleText);
        userInputContainer.insertAdjacentElement('beforebegin', userBubble);
        pendingUserBubble = userBubble;
    }

    chatInput.value = '';
    chatInput.style.height = 'auto';
    chatInput.disabled = true;
    chatInput.setAttribute('aria-busy', 'true');
    chatLoading?.classList.remove('hidden');
    if (chatLoading) {
        userInputContainer.insertAdjacentElement('beforebegin', chatLoading);
    }

    const aiTimeoutSeconds = Number(window.NVLEARN_AI_TIMEOUT_SECONDS) || 180;
    const requestId = createAiRequestId();
    const controller = new AbortController();
    let timeoutId = null;
    let timedOutAction = 'AI request';
    let completedActions = [];
    const loadingTextEl = chatLoading?.querySelector('span:last-child');
    if (loadingTextEl) loadingTextEl.textContent = 'Working';

    const resetTimer = () => {
        if (timeoutId) clearTimeout(timeoutId);
        timeoutId = setTimeout(
            () => controller.abort(),
            (aiTimeoutSeconds * 1000) + CLIENT_TIMEOUT_GRACE_MS
        );
    };
    resetTimer();

    const appendPartialLinks = (container, createdIds) => {
        if (!createdIds || typeof createdIds !== 'object') return;
        const actionsRow = document.createElement('div');
        actionsRow.className = 'ai-bubble-actions';
        if (Array.isArray(createdIds.note_ids)) {
            createdIds.note_ids.forEach((nId) => {
                const link = document.createElement('a');
                link.className = 'button';
                link.href = `/edit/${nId}`;
                link.textContent = 'View Note';
                link.target = '_blank';
                actionsRow.appendChild(link);
            });
        }
        if (Array.isArray(createdIds.edited_note_ids)) {
            createdIds.edited_note_ids.forEach((nId) => {
                const link = document.createElement('a');
                link.className = 'button';
                link.href = `/edit/${nId}`;
                link.textContent = 'View Updated Note';
                link.target = '_blank';
                actionsRow.appendChild(link);
            });
        }
        if (createdIds.flashcard_id) {
            const link = document.createElement('a');
            link.className = 'button';
            link.href = `/flashcards/${createdIds.flashcard_id}`;
            link.textContent = 'View Flashcards';
            link.target = '_blank';
            actionsRow.appendChild(link);
        }
        if (createdIds.quiz_id) {
            const link = document.createElement('a');
            link.className = 'button';
            link.href = `/quiz/${createdIds.quiz_id}`;
            link.textContent = 'View Quiz';
            link.target = '_blank';
            actionsRow.appendChild(link);
        }
        if (actionsRow.children.length > 0) {
            container.appendChild(actionsRow);
        }
    };

    const renderFailureBubble = ({
        kind,
        message,
        retryAfter = 0,
        createdIds = null,
        allowRetry = true,
        settingsRedirect = null,
        headerFlashed = false,
    }) => {
        const priorFailure = getActiveFailureBubble();
        const isRepeatFailure = Boolean(priorFailure);

        // Remove any stray duplicate transient failure nodes
        document
            .querySelectorAll('[data-transient-failure="true"]')
            .forEach((el) => {
                if (el !== priorFailure) el.remove();
            });

        if ((kind === 'rate-limit' || isRepeatFailure) && pendingUserBubble) {
            pendingUserBubble.remove();
            pendingUserBubble = null;
        }
        if (!chatInput.value.trim()) {
            chatInput.value = inputText;
        }

        const targetBubble = priorFailure || document.createElement('div');
        if (!priorFailure) {
            targetBubble.id = 'activeAiFailureBubble';
            targetBubble.classList.add('ai-bubble');
        }
        targetBubble.dataset.transientFailure = 'true';
        targetBubble.dataset.messageKind = kind;

        targetBubble.innerHTML = '';
        const p = document.createElement('p');
        p.textContent = message;
        targetBubble.appendChild(p);
        appendPartialLinks(targetBubble, createdIds);

        if (kind === 'rate-limit') {
            const retryBtn = document.createElement('button');
            retryBtn.type = 'button';
            retryBtn.className = 'button';
            retryBtn.id = 'retryAiBtn';
            retryBtn.addEventListener('click', () => {
                if (retryBtn.disabled) return;
                if (!chatInput.value.trim()) {
                    chatInput.value = inputText;
                }
                submitAiChatMessage();
            });
            targetBubble.appendChild(retryBtn);
            if (!priorFailure) {
                userInputContainer.insertAdjacentElement('beforebegin', targetBubble);
            }
            startRateLimitCooldown(retryAfter);
        } else if (settingsRedirect) {
            clearAiRetryCountdown();
            const settingsLink = document.createElement('a');
            settingsLink.className = 'button';
            settingsLink.href = settingsRedirect;
            settingsLink.textContent = 'Go to Settings →';
            targetBubble.appendChild(settingsLink);
            if (!priorFailure) {
                userInputContainer.insertAdjacentElement('beforebegin', targetBubble);
            }
        } else {
            clearAiRetryCountdown();
            if (allowRetry) {
                const retryBtn = document.createElement('button');
                retryBtn.type = 'button';
                retryBtn.className = 'button';
                retryBtn.id = 'retryAiBtn';
                retryBtn.textContent = 'Retry';
                retryBtn.addEventListener('click', () => {
                    chatInput.value = inputText;
                    submitAiChatMessage();
                });
                targetBubble.appendChild(retryBtn);
            }
            if (!priorFailure) {
                userInputContainer.insertAdjacentElement('beforebegin', targetBubble);
            }
        }

        if (isRepeatFailure && !headerFlashed && typeof flash === 'function') {
            flash(message, 'error');
        }
    };

    try {
        const response = await fetch('/ai-response', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                Accept: 'application/x-ndjson',
                'X-AI-Request-Id': requestId,
            },
            body: JSON.stringify({
                request_id: requestId,
                session_id: currentSessionId,
                contents: [{ role: 'user', contents: inputText }]
            }),
            signal: controller.signal
        });

        const headerFlashed = Boolean(
            response.headers && response.headers.get('X-Flash-Messages')
        );

        let aiResponse = {};
        let streamError = null;
        const contentType = (response.headers.get('content-type') || '').toLowerCase();
        if (contentType.includes('application/x-ndjson')) {
            await readNdjsonStream(response, (evt) => {
                if (evt.type === 'action_start') {
                    timedOutAction = evt.label ? evt.label.replace(/\.\.\.$/, '') : (evt.action || 'AI request');
                    if (loadingTextEl && evt.label) {
                        loadingTextEl.textContent = evt.label;
                    }
                    resetTimer();
                } else if (evt.type === 'action_done') {
                    if (evt.action) completedActions.push(evt.action);
                } else if (evt.type === 'result') {
                    aiResponse = evt.payload || {};
                } else if (evt.type === 'error') {
                    streamError = evt;
                }
            });
        } else {
            aiResponse = await response.json().catch(() => ({}));
        }
        clearTimeout(timeoutId);

        if (streamError) {
            const priorSaved = Array.isArray(streamError.completed_actions) && streamError.completed_actions.length > 0;
            const msg = safeUiErrorMessage(
                streamError.message,
                'The timed-out action was not saved. Please try again.'
            );
            renderFailureBubble({
                kind: 'error',
                message: msg,
                createdIds: streamError.created_ids,
                allowRetry: !priorSaved && !streamError.redirect,
                settingsRedirect: streamError.redirect || null,
                headerFlashed,
            });
            return;
        }

        if (!response.ok) {
            if (response.status === 429) {
                const retryAfter = Number(
                    aiResponse.retry_after || response.headers.get('Retry-After') || 1
                );
                const fallback = `You're sending requests too quickly. Please wait ${retryAfter} seconds and try again.`;
                const msg = safeUiErrorMessage(
                    aiResponse.error || aiResponse.message || aiResponse.msg,
                    fallback
                );
                renderFailureBubble({
                    kind: 'rate-limit',
                    message: msg,
                    retryAfter,
                    allowRetry: false,
                    headerFlashed,
                });
                return;
            }
            const isAuthOrConfigErr =
                response.status === 401 ||
                response.status === 403 ||
                Boolean(aiResponse.redirect);
            const errMsg = safeUiErrorMessage(
                aiResponse.message || aiResponse.error || aiResponse.msg,
                'Request failed. Please check your connection and try again.'
            );
            renderFailureBubble({
                kind: 'error',
                message: errMsg,
                allowRetry: !isAuthOrConfigErr,
                settingsRedirect: aiResponse.redirect || (isAuthOrConfigErr ? '/settings#ai' : null),
                headerFlashed,
            });
            return;
        }

        rateLimitUntil = 0;
        clearAiRetryCountdown();
        clearTransientFailures();

        if (aiResponse.session_id !== undefined && aiResponse.session_id !== null) {
            currentSessionId = aiResponse.session_id;
        }

        if (Array.isArray(aiResponse.mermaid_notes) && aiResponse.mermaid_notes.length > 0 && typeof window.convertPendingMermaidNotes === 'function') {
            window.convertPendingMermaidNotes(aiResponse.mermaid_notes).catch(err => {
                console.error('[chat] background mermaid conversion failed:', err);
            });
        }

        const aiBubble = document.createElement('div');
        aiBubble.classList.add('ai-bubble', 'markdown-body');
        const parts = [aiResponse.chat, aiResponse.note_action, aiResponse.notes]
            .filter(part => typeof part === 'string' && part.trim().length > 0);
        aiBubble.innerHTML = parts.map(part => renderMarkdown(part)).join('');

        if (aiResponse.flashcard_id || aiResponse.quiz_id) {
            const actionsRow = document.createElement('div');
            actionsRow.className = 'ai-bubble-actions';
            if (aiResponse.flashcard_id) {
                const flashcardLink = document.createElement('a');
                flashcardLink.className = 'button';
                flashcardLink.href = `/flashcards/${aiResponse.flashcard_id}`;
                flashcardLink.textContent = 'View Flashcards';
                flashcardLink.target = '_blank';
                actionsRow.appendChild(flashcardLink);
            }
            if (aiResponse.quiz_id) {
                const quizLink = document.createElement('a');
                quizLink.className = 'button';
                quizLink.href = `/quiz/${aiResponse.quiz_id}`;
                quizLink.textContent = 'View Quiz';
                quizLink.target = '_blank';
                actionsRow.appendChild(quizLink);
            }
            aiBubble.appendChild(actionsRow);
        }

        userInputContainer.insertAdjacentElement('beforebegin', aiBubble);
        typesetMath(aiBubble);

    } catch (error) {
        clearTimeout(timeoutId);
        if (error.name === 'AbortError') {
            sendAiCancel(requestId);
            const msg = `${timedOutAction} timed out (over ${aiTimeoutSeconds}s). Nothing was saved — please try again or increase AI Response Timeout in Settings.`;
            renderFailureBubble({
                kind: 'error',
                message: msg,
                allowRetry: completedActions.length === 0,
                headerFlashed: false,
            });
        } else {
            console.error('AI chat request failed:', error);
            renderFailureBubble({
                kind: 'error',
                message: 'Sorry, I could not complete that request. Please try again.',
                allowRetry: true,
                headerFlashed: false,
            });
        }
    } finally {
        isAiRequestInFlight = false;
        if (loadingTextEl) loadingTextEl.textContent = 'Working';
        chatLoading?.classList.add('hidden');
        chatInput.disabled = false;
        chatInput.removeAttribute('aria-busy');
        chatInput.focus();
    }
}

chatInput?.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        submitAiChatMessage();
    }
});

(function bindAiSendButton() {
    const sendBtn =
        document.getElementById('sendAiBtn') ||
        userInputContainer?.querySelector('button[type="submit"], .send-btn');
    sendBtn?.addEventListener('click', (e) => {
        e.preventDefault();
        submitAiChatMessage();
    });
})();
/**
 * Dark Mode & Theme Switcher Controller
 * Supports 'light', 'dark', and 'system' options with localStorage persistence and OS media query listener.
 */
const themeIcons = {
    light: `<svg class="theme-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"></circle><line x1="12" y1="1" x2="12" y2="3"></line><line x1="12" y1="21" x2="12" y2="23"></line><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"></line><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"></line><line x1="1" y1="12" x2="3" y2="12"></line><line x1="21" y1="12" x2="23" y2="12"></line><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"></line><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"></line></svg>`,
    dark: `<svg class="theme-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"></path></svg>`,
    system: `<svg class="theme-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="14" rx="2" ry="2"></rect><line x1="8" y1="21" x2="16" y2="21"></line><line x1="12" y1="17" x2="12" y2="21"></line></svg>`
};

const themeLabels = {
    light: 'Light',
    dark: 'Dark',
    system: 'System'
};

function applyTheme(theme) {
    const root = document.documentElement;
    const systemPrefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;

    let isDark = false;
    if (theme === 'dark') {
        isDark = true;
    } else if (theme === 'light') {
        isDark = false;
    } else {
        isDark = systemPrefersDark;
    }

    if (isDark) {
        root.classList.add('dark');
    } else {
        root.classList.remove('dark');
    }

    const themeBtnIcon = document.getElementById('themeBtnIcon');
    const themeBtnText = document.getElementById('themeBtnText');
    const themeOptionsList = document.querySelectorAll('.theme-option');

    if (themeBtnIcon) themeBtnIcon.innerHTML = themeIcons[theme] || themeIcons.system;
    if (themeBtnText) themeBtnText.textContent = themeLabels[theme] || 'System';

    themeOptionsList.forEach(opt => {
        if (opt.dataset.theme === theme) {
            opt.classList.add('active');
        } else {
            opt.classList.remove('active');
        }
    });
}

function initTheme() {
    const savedTheme = localStorage.getItem('theme') || 'system';
    applyTheme(savedTheme);

    const themeDropdownWrapper = document.getElementById('themeDropdownWrapper');
    const themeDropdownBtn = document.getElementById('themeDropdownBtn');
    const themeDropdownMenu = document.getElementById('themeDropdownMenu');
    const themeOptionsList = document.querySelectorAll('.theme-option');

    if (themeDropdownBtn && themeDropdownMenu) {
        themeDropdownBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            const isHidden = themeDropdownMenu.classList.contains('hidden');
            if (isHidden) {
                themeDropdownMenu.classList.remove('hidden');
                themeDropdownWrapper?.classList.add('open');
            } else {
                themeDropdownMenu.classList.add('hidden');
                themeDropdownWrapper?.classList.remove('open');
            }
        });

        themeOptionsList.forEach(opt => {
            opt.addEventListener('click', (e) => {
                e.stopPropagation();
                const selectedTheme = opt.dataset.theme;
                localStorage.setItem('theme', selectedTheme);
                applyTheme(selectedTheme);
                themeDropdownMenu.classList.add('hidden');
                themeDropdownWrapper?.classList.remove('open');
            });
        });

        document.addEventListener('click', (e) => {
            if (themeDropdownWrapper && !themeDropdownWrapper.contains(e.target)) {
                themeDropdownMenu.classList.add('hidden');
                themeDropdownWrapper.classList.remove('open');
            }
        });
    }

    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
        const currentTheme = localStorage.getItem('theme') || 'system';
        if (currentTheme === 'system') {
            applyTheme('system');
        }
    });
}

document.addEventListener('DOMContentLoaded', () => {
    initTheme();
    if (readNoteContent) {
        typesetMath(readNoteContent);
    }
});


// ==========================================================================
// Settings Page & Profile Tab
// ==========================================================================
(function initSettingsPage() {
    const settingsContainer = document.querySelector('.settings-container');
    if (!settingsContainer) return;

    const tabBtns = settingsContainer.querySelectorAll('.settings-tab-btn');
    const panels = settingsContainer.querySelectorAll('.settings-panel');

    function activateTab(tabName, updateHash = true) {
        const targetPanel = document.getElementById(`tab-${tabName}`);
        if (!targetPanel) return;

        tabBtns.forEach(btn => {
            const isActive = btn.dataset.tab === tabName;
            btn.classList.toggle('active', isActive);
            btn.setAttribute('aria-selected', String(isActive));
        });
        panels.forEach(panel => {
            panel.classList.toggle('hidden', panel.id !== `tab-${tabName}`);
        });

        if (updateHash && window.location.hash !== `#${tabName}`) {
            history.replaceState(null, '', `#${tabName}`);
        }
    }

    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => activateTab(btn.dataset.tab, true));
    });

    const initialHash = window.location.hash.replace('#', '');
    if (initialHash && document.getElementById(`tab-${initialHash}`)) {
        activateTab(initialHash, false);
    }

    // Profile tab elements
    const usernameInput = document.getElementById('settingsUsername');
    const emailInput = document.getElementById('settingsEmail');
    const emailVerifyBox = document.getElementById('emailVerifyBox');
    const emailOtpInput = document.getElementById('emailOtpInput');
    const verifyEmailOtpBtn = document.getElementById('verifyEmailOtpBtn');
    const cancelEmailOtpBtn = document.getElementById('cancelEmailOtpBtn');

    const showChangePasswordBtn = document.getElementById('showChangePasswordBtn');
    const changePasswordFields = document.getElementById('changePasswordFields');
    const currentPasswordInput = document.getElementById('settingsCurrentPassword');
    const newPasswordInput = document.getElementById('settingsNewPassword');
    const confirmPasswordInput = document.getElementById('settingsConfirmPassword');
    const cancelPasswordChangeBtn = document.getElementById('cancelPasswordChangeBtn');
    const saveProfileSettingsBtn = document.getElementById('saveProfileSettingsBtn');

    if (!usernameInput || !emailInput || !saveProfileSettingsBtn) return;

    let initialUsername = usernameInput.value.trim();
    let initialEmail = emailInput.value.trim().toLowerCase();

    function isPasswordSectionOpen() {
        return changePasswordFields && !changePasswordFields.classList.contains('hidden');
    }

    function updateSaveBtnState() {
        const usernameChanged = usernameInput.value.trim() !== initialUsername;
        const emailChanged = emailInput.value.trim().toLowerCase() !== initialEmail;
        const passwordOpen = isPasswordSectionOpen();
        saveProfileSettingsBtn.disabled = !(usernameChanged || emailChanged || passwordOpen);
    }

    usernameInput.addEventListener('input', updateSaveBtnState);
    emailInput.addEventListener('input', updateSaveBtnState);

    showChangePasswordBtn?.addEventListener('click', () => {
        showChangePasswordBtn.classList.add('hidden');
        changePasswordFields?.classList.remove('hidden');
        cancelPasswordChangeBtn?.classList.remove('hidden');
        updateSaveBtnState();
        currentPasswordInput?.focus();
    });

    function closePasswordSection() {
        if (currentPasswordInput) currentPasswordInput.value = '';
        if (newPasswordInput) newPasswordInput.value = '';
        if (confirmPasswordInput) confirmPasswordInput.value = '';
        changePasswordFields?.classList.add('hidden');
        cancelPasswordChangeBtn?.classList.add('hidden');
        showChangePasswordBtn?.classList.remove('hidden');
        updateSaveBtnState();
    }

    cancelPasswordChangeBtn?.addEventListener('click', closePasswordSection);

    saveProfileSettingsBtn.addEventListener('click', async () => {
        const newUsername = usernameInput.value.trim();
        const newEmail = emailInput.value.trim().toLowerCase();
        const usernameChanged = newUsername !== initialUsername;
        const emailChanged = newEmail !== initialEmail;
        const passwordOpen = isPasswordSectionOpen();

        if (!usernameChanged && !emailChanged && !passwordOpen) return;

        saveProfileSettingsBtn.disabled = true;

        try {
            if (usernameChanged) {
                const res = await fetch('/settings/update-username', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ username: newUsername }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.status !== 'success') {
                    flash(data.message || 'Could not update username.', 'error');
                } else {
                    initialUsername = data.username || newUsername;
                    usernameInput.value = initialUsername;
                    flash(data.message || 'Username updated.', 'success');
                }
            }

            if (emailChanged) {
                const emailRegex = /^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*\.[a-zA-Z]{2,}$/;
                if (!emailRegex.test(newEmail) || newEmail.includes('..') || newEmail.startsWith('.') || newEmail.includes('.@')) {
                    flash('Please enter a valid email address.', 'error');
                } else {
                    const res = await fetch('/settings/request-email-change', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ email: newEmail }),
                    });
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok || data.status !== 'success') {
                        flash(data.message || 'Could not request email change.', 'error');
                    } else if (data.requires_verification === false) {
                        initialEmail = (data.email || newEmail).trim().toLowerCase();
                        emailInput.value = initialEmail;
                        emailVerifyBox?.classList.add('hidden');
                        flash(data.message || 'Email updated.', 'success');
                    } else {
                        emailVerifyBox?.classList.remove('hidden');
                        emailOtpInput?.focus();
                        flash(data.message || 'Verification code sent to your new email.', 'info');
                    }
                }
            }

            if (passwordOpen) {
                const res = await fetch('/settings/change-password', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        current_password: currentPasswordInput?.value || '',
                        new_password: newPasswordInput?.value || '',
                        confirm_password: confirmPasswordInput?.value || '',
                    }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.status !== 'success') {
                    flash(data.message || 'Could not update password.', 'error');
                } else {
                    closePasswordSection();
                    flash(data.message || 'Password updated successfully.', 'success');
                }
            }
        } catch (err) {
            console.error('[settings] save error:', err);
            flash('An unexpected error occurred while saving settings.', 'error');
        } finally {
            updateSaveBtnState();
        }
    });

    verifyEmailOtpBtn?.addEventListener('click', async () => {
        const code = (emailOtpInput?.value || '').trim();
        if (!code) {
            flash('Please enter the 6-digit verification code.', 'error');
            return;
        }
        try {
            const res = await fetch('/settings/verify-email-change', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ code }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.status !== 'success') {
                flash(data.message || 'Invalid verification code.', 'error');
                return;
            }
            initialEmail = (data.email || emailInput.value).trim().toLowerCase();
            emailInput.value = initialEmail;
            if (emailOtpInput) emailOtpInput.value = '';
            emailVerifyBox?.classList.add('hidden');
            updateSaveBtnState();
            flash(data.message || 'Email updated successfully.', 'success');
        } catch (err) {
            console.error('[settings] verify email error:', err);
            flash('Could not verify email change.', 'error');
        }
    });

    cancelEmailOtpBtn?.addEventListener('click', async () => {
        try {
            await fetch('/settings/cancel-email-change', { method: 'POST' });
        } catch (err) {
            console.error('[settings] cancel email error:', err);
        }
        emailInput.value = initialEmail;
        if (emailOtpInput) emailOtpInput.value = '';
        emailVerifyBox?.classList.add('hidden');
        updateSaveBtnState();
    });
})();


// ==========================================================================
// Settings AI & API Key Tab
// ==========================================================================
(function initSettingsAiTab() {
    const tabAi = document.getElementById('tab-ai');
    if (!tabAi) return;

    function wireRoleCard(role) {
        const prefix = role === 'router' ? 'router' : 'note';
        const capPrefix = role === 'router' ? 'Router' : 'Note';

        const subcard = tabAi.querySelector(`.settings-subcard[data-role="${role}"]`);
        const providerSelect = document.getElementById(`${prefix}ProviderSelect`);
        const geminiFields = document.getElementById(`${prefix}GeminiFields`);
        const cloudflareFields = document.getElementById(`${prefix}CloudflareFields`);
        const openAiFields = document.getElementById(`${prefix}OpenAiFields`);

        const geminiInput = document.getElementById(`${prefix}GeminiKeyInput`);
        const geminiModelSelect = document.getElementById(`${prefix}GeminiModelSelect`);
        const geminiFetchBtn = document.getElementById(`${prefix}GeminiFetchModelsBtn`);
        const geminiCustomInput = document.getElementById(`${prefix}GeminiCustomModelInput`);

        const cfAccountInput = document.getElementById(`${prefix}CfAccountIdInput`);
        const cfTokenInput = document.getElementById(`${prefix}CfApiTokenInput`);
        const cfModelSelect = document.getElementById(`${prefix}CfModelSelect`);
        const cfCustomInput = document.getElementById(`${prefix}CfCustomModelInput`);

        const oaiUrlInput = document.getElementById(`${prefix}OaiBaseUrlInput`);
        const oaiKeyInput = document.getElementById(`${prefix}OaiApiKeyInput`);
        const oaiModelSelect = document.getElementById(`${prefix}OaiModelSelect`);
        const oaiFetchBtn = document.getElementById(`${prefix}OaiFetchModelsBtn`);
        const oaiCustomInput = document.getElementById(`${prefix}OaiCustomModelInput`);

        const statusBadge = document.getElementById(`${prefix}StatusBadge`);
        const saveBtn = document.getElementById(`save${capPrefix}AiBtn`);
        const testBtn = document.getElementById(`test${capPrefix}AiBtn`);
        const removeBtn = document.getElementById(`remove${capPrefix}AiBtn`);

        if (!providerSelect) return;

        function wireCustomModelToggle(selectEl, customEl) {
            if (!selectEl || !customEl) return;
            const sync = () => {
                const isCustom = selectEl.value === '__custom__';
                customEl.classList.toggle('hidden', !isCustom);
            };
            selectEl.addEventListener('change', sync);
            sync();
        }

        wireCustomModelToggle(geminiModelSelect, geminiCustomInput);
        wireCustomModelToggle(cfModelSelect, cfCustomInput);
        wireCustomModelToggle(oaiModelSelect, oaiCustomInput);

        function getSelectedModel(provider) {
            if (provider === 'gemini') {
                if (geminiModelSelect?.value === '__custom__') {
                    return (geminiCustomInput?.value || '').trim();
                }
                return (geminiModelSelect?.value || 'auto').trim() || 'auto';
            }
            if (provider === 'cloudflare') {
                if (cfModelSelect?.value === '__custom__') {
                    return (cfCustomInput?.value || '').trim();
                }
                return (cfModelSelect?.value || '').trim();
            }
            if (oaiModelSelect?.value === '__custom__') {
                return (oaiCustomInput?.value || '').trim();
            }
            return (oaiModelSelect?.value || '').trim();
        }

        function ensureModelOption(selectEl, customEl, modelId) {
            if (!selectEl || !modelId) return;
            const existing = Array.from(selectEl.options).find(opt => opt.value === modelId);
            if (!existing) {
                const opt = document.createElement('option');
                opt.value = modelId;
                opt.textContent = modelId;
                const customOpt = selectEl.querySelector('option[value="__custom__"]');
                if (customOpt) {
                    selectEl.insertBefore(opt, customOpt);
                } else {
                    selectEl.appendChild(opt);
                }
            }
            selectEl.value = modelId;
            if (customEl) {
                customEl.value = '';
                customEl.classList.add('hidden');
            }
        }

        function syncProviderFields() {
            const p = providerSelect.value;
            geminiFields?.classList.toggle('hidden', p !== 'gemini');
            cloudflareFields?.classList.toggle('hidden', p !== 'cloudflare');
            openAiFields?.classList.toggle('hidden', p !== 'openai_compatible');
        }

        providerSelect.addEventListener('change', syncProviderFields);
        syncProviderFields();

        // Preset pills for OpenAI-Compatible Base URL
        subcard?.querySelectorAll('.oai-preset-pill').forEach(pill => {
            pill.addEventListener('click', () => {
                const url = pill.dataset.url || '';
                if (oaiUrlInput) oaiUrlInput.value = url;
                subcard.querySelectorAll('.oai-preset-pill').forEach(p => {
                    p.classList.toggle('active', p === pill);
                });
            });
        });

        async function handleFetchModels(provider, btnEl, selectEl, customEl) {
            if (!btnEl || !selectEl) return;
            const originalText = btnEl.textContent;
            btnEl.disabled = true;
            btnEl.textContent = 'Fetching...';
            const prevValue = getSelectedModel(provider);

            try {
                const payload = { role, provider };
                if (provider === 'gemini') {
                    payload.api_key = (geminiInput?.value || '').trim();
                } else {
                    payload.base_url = (oaiUrlInput?.value || '').trim();
                    payload.api_key = (oaiKeyInput?.value || '').trim();
                }
                const res = await fetch('/settings/fetch-role-models', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || !data.ok) {
                    flash(data.error || data.message || 'Could not fetch models.', 'error');
                    return;
                }
                const models = Array.isArray(data.models) ? data.models : [];
                selectEl.innerHTML = '';

                if (provider === 'gemini') {
                    const autoOpt = document.createElement('option');
                    autoOpt.value = 'auto';
                    autoOpt.textContent = 'Auto (Best Available / Quota-Aware)';
                    selectEl.appendChild(autoOpt);
                }

                models.forEach(item => {
                    const opt = document.createElement('option');
                    opt.value = item.id;
                    opt.textContent = item.label || item.id;
                    selectEl.appendChild(opt);
                });

                const customOpt = document.createElement('option');
                customOpt.value = '__custom__';
                customOpt.textContent = 'Enter custom model ID...';
                selectEl.appendChild(customOpt);

                if (prevValue && prevValue !== '__custom__') {
                    ensureModelOption(selectEl, customEl, prevValue);
                } else if (provider === 'gemini') {
                    selectEl.value = 'auto';
                } else if (models.length > 0) {
                    selectEl.value = models[0].id;
                }
                customEl?.classList.toggle('hidden', selectEl.value !== '__custom__');
                flash(`Loaded ${models.length} model${models.length === 1 ? '' : 's'}.`, 'success');
            } catch (err) {
                console.error(`[settings/ai] fetch models ${role}/${provider} error:`, err);
                flash('Could not fetch models.', 'error');
            } finally {
                btnEl.disabled = false;
                btnEl.textContent = originalText;
            }
        }

        geminiFetchBtn?.addEventListener('click', () =>
            handleFetchModels('gemini', geminiFetchBtn, geminiModelSelect, geminiCustomInput)
        );
        oaiFetchBtn?.addEventListener('click', () =>
            handleFetchModels('openai_compatible', oaiFetchBtn, oaiModelSelect, oaiCustomInput)
        );

        function buildRolePayload() {
            const provider = providerSelect.value;
            return {
                role,
                provider,
                model: getSelectedModel(provider),
                gemini_api_key: (geminiInput?.value || '').trim(),
                cf_account_id: (cfAccountInput?.value || '').trim(),
                cf_api_token: (cfTokenInput?.value || '').trim(),
                oai_base_url: (oaiUrlInput?.value || '').trim(),
                oai_api_key: (oaiKeyInput?.value || '').trim(),
            };
        }

        saveBtn?.addEventListener('click', async () => {
            const payload = buildRolePayload();
            const provider = payload.provider;
            try {
                const res = await fetch('/settings/save-ai-role', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.status !== 'success') {
                    flash(data.message || 'Could not save AI settings.', 'error');
                    return;
                }
                if (provider === 'gemini') {
                    if (geminiInput) {
                        geminiInput.value = '';
                        if (data.mask) geminiInput.placeholder = data.mask;
                    }
                    if (data.model) ensureModelOption(geminiModelSelect, geminiCustomInput, data.model);
                } else if (provider === 'cloudflare') {
                    if (cfAccountInput) {
                        cfAccountInput.value = '';
                        if (data.mask) cfAccountInput.placeholder = data.mask;
                    }
                    if (cfTokenInput) {
                        cfTokenInput.value = '';
                        cfTokenInput.placeholder = '••••••••••••';
                    }
                    if (data.model) ensureModelOption(cfModelSelect, cfCustomInput, data.model);
                } else if (provider === 'openai_compatible') {
                    if (oaiKeyInput) {
                        oaiKeyInput.value = '';
                        if (data.mask) oaiKeyInput.placeholder = data.mask;
                    }
                    if (data.model) ensureModelOption(oaiModelSelect, oaiCustomInput, data.model);
                }

                if (statusBadge) {
                    if (provider === 'cloudflare') {
                        statusBadge.textContent = 'Cloudflare configured';
                    } else if (provider === 'openai_compatible') {
                        statusBadge.textContent = 'OpenAI-Compatible configured';
                    } else {
                        statusBadge.textContent = 'Gemini configured';
                    }
                    statusBadge.classList.add('active-key');
                }
                removeBtn?.classList.remove('hidden');
                flash(data.message || 'AI settings saved.', 'success');
            } catch (err) {
                console.error(`[settings/ai] save ${role} error:`, err);
                flash('Could not save AI settings.', 'error');
            }
        });

        testBtn?.addEventListener('click', async () => {
            const originalText = testBtn.textContent;
            testBtn.disabled = true;
            testBtn.textContent = 'Testing...';
            try {
                const res = await fetch('/settings/test-ai-role', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(buildRolePayload()),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.status !== 'success') {
                    flash(data.message || 'Verification failed.', 'error');
                } else {
                    flash(data.message || 'Verified successfully.', 'success');
                }
            } catch (err) {
                console.error(`[settings/ai] test ${role} error:`, err);
                flash('Verification failed.', 'error');
            } finally {
                testBtn.disabled = false;
                testBtn.textContent = originalText;
            }
        });

        removeBtn?.addEventListener('click', async () => {
            try {
                const res = await fetch('/settings/remove-ai-role', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ role }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.status !== 'success') {
                    flash(data.message || 'Could not remove AI credentials.', 'error');
                    return;
                }
                if (geminiInput) {
                    geminiInput.value = '';
                    geminiInput.placeholder = 'AIzaSy...';
                }
                if (geminiModelSelect) geminiModelSelect.value = 'auto';
                if (geminiCustomInput) {
                    geminiCustomInput.value = '';
                    geminiCustomInput.classList.add('hidden');
                }
                if (cfAccountInput) {
                    cfAccountInput.value = '';
                    cfAccountInput.placeholder = '32-character Cloudflare Account ID';
                }
                if (cfTokenInput) {
                    cfTokenInput.value = '';
                    cfTokenInput.placeholder = 'Cloudflare API Token';
                }
                if (cfModelSelect) {
                    cfModelSelect.value = role === 'router'
                        ? '@cf/zai-org/glm-4.7-flash'
                        : '@cf/meta/llama-3.3-70b-instruct-fp8-fast';
                }
                if (cfCustomInput) {
                    cfCustomInput.value = '';
                    cfCustomInput.classList.add('hidden');
                }
                if (oaiUrlInput) oaiUrlInput.value = '';
                if (oaiKeyInput) {
                    oaiKeyInput.value = '';
                    oaiKeyInput.placeholder = 'Leave blank for local Ollama / LM Studio';
                }
                if (oaiModelSelect) {
                    oaiModelSelect.innerHTML =
                        '<option value="">-- Fetch or enter custom model --</option>' +
                        '<option value="__custom__">Enter custom model ID...</option>';
                }
                if (oaiCustomInput) {
                    oaiCustomInput.value = '';
                    oaiCustomInput.classList.add('hidden');
                }
                subcard?.querySelectorAll('.oai-preset-pill').forEach(p => p.classList.remove('active'));
                if (statusBadge) {
                    statusBadge.textContent = 'Not configured';
                    statusBadge.classList.remove('active-key');
                }
                removeBtn.classList.add('hidden');
                flash(data.message || 'AI credentials removed.', 'success');
            } catch (err) {
                console.error(`[settings/ai] remove ${role} error:`, err);
                flash('Could not remove AI credentials.', 'error');
            }
        });
    }

    document.addEventListener('DOMContentLoaded', () => {
        wireRoleCard('note');
        wireRoleCard('router');
    });

    // Preferences elements
    const autoMetadataToggle = document.getElementById('autoMetadataToggle');
    const practiceCountControl = document.getElementById('practiceCountControl');
    const aiRequestTimeoutInput = document.getElementById('ai-request-timeout');
    const aiContextWindowInput = document.getElementById('ai-context-window');
    const contextWindowPresets = document.getElementById('contextWindowPresets');
    const customInstructions = document.getElementById('customAiInstructions');
    const customInstructionsCount = document.getElementById('customInstructionsCount');
    const saveAiPrefsBtn = document.getElementById('saveAiPrefsBtn');

    practiceCountControl?.querySelectorAll('.segmented-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            practiceCountControl.querySelectorAll('.segmented-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
        });
    });

    function syncContextWindowPresetActive() {
        if (!contextWindowPresets || !aiContextWindowInput) return;
        const currentVal = parseInt(aiContextWindowInput.value, 10);
        contextWindowPresets.querySelectorAll('.oai-preset-pill').forEach(btn => {
            btn.classList.toggle('active', parseInt(btn.dataset.tokens, 10) === currentVal);
        });
    }

    contextWindowPresets?.querySelectorAll('.oai-preset-pill').forEach(btn => {
        btn.addEventListener('click', () => {
            if (aiContextWindowInput) {
                aiContextWindowInput.value = btn.dataset.tokens || '6000';
                syncContextWindowPresetActive();
            }
        });
    });

    aiContextWindowInput?.addEventListener('input', syncContextWindowPresetActive);

    customInstructions?.addEventListener('input', () => {
        if (customInstructionsCount) {
            customInstructionsCount.textContent = `${customInstructions.value.length}/500`;
        }
    });

    saveAiPrefsBtn?.addEventListener('click', async () => {
        const activeCountBtn = practiceCountControl?.querySelector('.segmented-btn.active');
        const practiceCount = activeCountBtn ? parseInt(activeCountBtn.dataset.count, 10) : 10;
        const parsedTimeout = aiRequestTimeoutInput ? parseInt(aiRequestTimeoutInput.value, 10) : 180;
        const timeoutPayload = Number.isNaN(parsedTimeout) ? 180 : parsedTimeout;
        const parsedContextWindow = aiContextWindowInput ? parseInt(aiContextWindowInput.value, 10) : 6000;
        const contextWindowPayload = Number.isNaN(parsedContextWindow) ? 6000 : parsedContextWindow;
        try {
            const res = await fetch('/settings/save-ai-preferences', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    auto_metadata_enabled: Boolean(autoMetadataToggle?.checked),
                    custom_ai_instructions: customInstructions?.value || '',
                    default_practice_count: practiceCount,
                    ai_request_timeout: timeoutPayload,
                    ai_context_window: contextWindowPayload,
                }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || data.status !== 'success') {
                flash(data.message || 'Could not save AI preferences.', 'error');
                return;
            }
            if (typeof data.ai_request_timeout === 'number') {
                if (aiRequestTimeoutInput) aiRequestTimeoutInput.value = data.ai_request_timeout;
                window.NVLEARN_AI_TIMEOUT_SECONDS = data.ai_request_timeout;
            }
            if (aiContextWindowInput && typeof data.ai_context_window === 'number') {
                aiContextWindowInput.value = data.ai_context_window;
                syncContextWindowPresetActive();
            }
            flash(data.message || 'AI preferences saved.', 'success');
        } catch (err) {
            console.error('[settings/ai] save preferences error:', err);
            flash('Could not save AI preferences.', 'error');
        }
    });
})();


// ==========================================================================
// First-Run Setup & Admin Instance Auth Controls
// ==========================================================================
(function initSetupAndInstanceAuth() {
    // First-run /setup page
    const setupForm = document.getElementById('setupForm');
    if (setupForm) {
        const allowSeparate = document.getElementById('setupAllowSeparate');
        const localSection = document.getElementById('setupLocalSection');
        const multiSection = document.getElementById('setupMultiSection');
        const requireEmail = document.getElementById('setupRequireEmailConfirm');
        const smtpBox = document.getElementById('setupSmtpBox');
        const testSmtpBtn = document.getElementById('setupTestSmtpBtn');
        const smtpEmailInput = document.getElementById('setupSmtpEmail');
        const smtpPasswordInput = document.getElementById('setupSmtpPassword');

        function syncSetupVisibility() {
            const isMulti = Boolean(allowSeparate?.checked);
            localSection?.classList.toggle('hidden', isMulti);
            multiSection?.classList.toggle('hidden', !isMulti);
            smtpBox?.classList.toggle('hidden', !(isMulti && requireEmail?.checked));
        }

        allowSeparate?.addEventListener('change', syncSetupVisibility);
        requireEmail?.addEventListener('change', syncSetupVisibility);
        syncSetupVisibility();

        testSmtpBtn?.addEventListener('click', async () => {
            const orig = testSmtpBtn.textContent;
            testSmtpBtn.disabled = true;
            testSmtpBtn.textContent = 'Testing...';
            try {
                const res = await fetch('/setup/test-smtp', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        smtp_email: (smtpEmailInput?.value || '').trim(),
                        smtp_app_password: (smtpPasswordInput?.value || '').trim(),
                    }),
                });
                const data = await res.json().catch(() => ({}));
                flash(data.message || (res.ok ? 'SMTP connection verified.' : 'SMTP test failed.'), res.ok && data.status === 'success' ? 'success' : 'error');
            } catch (err) {
                console.error('[setup] test SMTP error:', err);
                flash('SMTP test failed.', 'error');
            } finally {
                testSmtpBtn.disabled = false;
                testSmtpBtn.textContent = orig;
            }
        });
    }

    // Settings Instance & Account Mode card (admin only)
    const instanceCard = document.getElementById('instanceAuthCard');
    if (instanceCard) {
        const allowSeparate = document.getElementById('instanceAllowSeparate');
        const requireEmailRow = document.getElementById('instanceRequireEmailRow');
        const requireEmail = document.getElementById('instanceRequireEmail');
        const smtpBox = document.getElementById('instanceSmtpBox');
        const adminPassBox = document.getElementById('instanceAdminPasswordBox');
        const adminEmailInput = document.getElementById('instanceAdminEmail');
        const adminPassInput = document.getElementById('instanceAdminPassword');
        const adminConfirmInput = document.getElementById('instanceAdminConfirmPassword');
        const smtpEmailInput = document.getElementById('instanceSmtpEmail');
        const smtpPasswordInput = document.getElementById('instanceSmtpPassword');
        const testSmtpBtn = document.getElementById('instanceTestSmtpBtn');
        const saveBtn = document.getElementById('saveInstanceAuthBtn');
        const wasSingle = instanceCard.dataset.wasSingle === 'true';

        function syncInstanceVisibility() {
            const isMulti = Boolean(allowSeparate?.checked);
            requireEmailRow?.classList.toggle('hidden', !isMulti);
            smtpBox?.classList.toggle('hidden', !(isMulti && requireEmail?.checked));
            adminPassBox?.classList.toggle('hidden', !(wasSingle && isMulti));
        }

        allowSeparate?.addEventListener('change', syncInstanceVisibility);
        requireEmail?.addEventListener('change', syncInstanceVisibility);
        syncInstanceVisibility();

        testSmtpBtn?.addEventListener('click', async () => {
            const orig = testSmtpBtn.textContent;
            testSmtpBtn.disabled = true;
            testSmtpBtn.textContent = 'Testing...';
            try {
                const res = await fetch('/setup/test-smtp', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        smtp_email: (smtpEmailInput?.value || '').trim(),
                        smtp_app_password: (smtpPasswordInput?.value || '').trim(),
                    }),
                });
                const data = await res.json().catch(() => ({}));
                flash(data.message || (res.ok ? 'SMTP connection verified.' : 'SMTP test failed.'), res.ok && data.status === 'success' ? 'success' : 'error');
            } catch (err) {
                console.error('[settings] test SMTP error:', err);
                flash('SMTP test failed.', 'error');
            } finally {
                testSmtpBtn.disabled = false;
                testSmtpBtn.textContent = orig;
            }
        });

        saveBtn?.addEventListener('click', async () => {
            try {
                const res = await fetch('/settings/update-instance-auth', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        allow_separate_accounts: Boolean(allowSeparate?.checked),
                        require_email_confirmation: Boolean(requireEmail?.checked),
                        smtp_email: (smtpEmailInput?.value || '').trim(),
                        smtp_app_password: (smtpPasswordInput?.value || '').trim(),
                        admin_email: (adminEmailInput?.value || '').trim(),
                        admin_password: adminPassInput?.value || '',
                        confirm_admin_password: adminConfirmInput?.value || '',
                    }),
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok || data.status !== 'success') {
                    flash(data.message || 'Could not save instance settings.', 'error');
                    return;
                }
                flash(data.message || 'Instance authentication settings saved.', 'success');
                setTimeout(() => window.location.reload(), 600);
            } catch (err) {
                console.error('[settings] save instance auth error:', err);
                flash('Could not save instance settings.', 'error');
            }
        });
    }
})();

// =========================================================
// Break Reminders: Global Overlay, Timer Engine & Settings
// =========================================================
(function initBreakReminderSystem() {
    const BREAK_PROMPTS = [
        // Eyes
        'Look 20 feet away for 20 seconds to relax your eyes.',
        'Take a sip of water and blink slowly to refresh your eyes.',
        'Close your eyes for 20 seconds and let your face muscles relax.',
        'Look out a window or across the room to give your eyes a break from the screen.',

        // Neck, Shoulders & Back
        'Roll your shoulders back and gently stretch your neck side to side.',
        'Stand up, uncross your legs, and reach your arms overhead.',
        'Sit up tall, pull your shoulder blades together, and hold for five seconds.',
        'Unclench your jaw, drop your shoulders away from your ears, and exhale slowly.',
        'Stand up and twist your torso gently from left to right.',
        'Place your hands on your lower back and lean back gently to stretch your spine.',
        'Check your posture—feet flat on the floor and shoulders relaxed.',

        // Hands, Wrists & Legs
        'Shake out your hands and roll your wrists in slow circles.',
        'Stretch your fingers wide apart for five seconds, then relax them.',
        'Stand up and walk around the room for a minute to wake up your legs.',
        'Do a few slow calf raises by lifting your heels off the floor.',

        // Breathing & Reset
        'Take three slow, deep breaths and let your shoulders drop.',
        'Breathe in slowly for four seconds, hold for four, and exhale for six.',
        'Grab a glass of water or refill your bottle before your next study block.',
        'Stand up and touch your toes—or reach as low as feels comfortable.',
        'Step away from your desk for a moment and stretch your whole body.',
    ];
    let audioCtx = null;
    function playBreakChime(kind, soundEnabled) {
        if (!soundEnabled) return;
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        try {
            if (!audioCtx) {
                audioCtx = new AudioCtx();
            }
            if (audioCtx.state === 'suspended') {
                audioCtx.resume().catch(() => { });
            }
            const now = audioCtx.currentTime;
            const notes = kind === 'end' ? [392.0, 523.25] : [523.25, 392.0];
            notes.forEach((freq, idx) => {
                const osc = audioCtx.createOscillator();
                const gain = audioCtx.createGain();
                osc.type = 'sine';
                osc.frequency.setValueAtTime(freq, now + idx * 0.16);
                gain.gain.setValueAtTime(0.0001, now + idx * 0.16);
                gain.gain.linearRampToValueAtTime(0.075, now + idx * 0.16 + 0.03);
                gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.16 + 0.45);
                osc.connect(gain);
                gain.connect(audioCtx.destination);
                osc.start(now + idx * 0.16);
                osc.stop(now + idx * 0.16 + 0.48);
            });
        } catch (err) {
            // Audio playback is best-effort and never blocks break flow.
        }
    }

    function formatCountdown(ms) {
        const totalSecs = Math.max(0, Math.ceil(ms / 1000));
        const mins = String(Math.floor(totalSecs / 60)).padStart(2, '0');
        const secs = String(totalSecs % 60).padStart(2, '0');
        return `${mins}:${secs}`;
    }

    function createBreakController() {
        const overlay = document.getElementById('nvlearn-break-overlay');
        if (!overlay || !window.NVLEARN_BREAK_CONFIG) return null;

        let cfg = {
            userId: window.NVLEARN_BREAK_CONFIG.userId,
            enabled: Boolean(window.NVLEARN_BREAK_CONFIG.enabled),
            intervalMinutes: Math.max(5, Math.min(180, Number(window.NVLEARN_BREAK_CONFIG.intervalMinutes) || 25)),
            durationMinutes: Math.max(1, Math.min(30, Number(window.NVLEARN_BREAK_CONFIG.durationMinutes) || 1)),
            soundEnabled: Boolean(window.NVLEARN_BREAK_CONFIG.soundEnabled),
            settingsUrl: window.NVLEARN_BREAK_CONFIG.settingsUrl || '/settings/#breaks',
        };

        const storageKey = `nvlearn_break_state_${cfg.userId}`;
        const msgEl = document.getElementById('nvlearn-break-message');
        const countdownEl = document.getElementById('nvlearn-break-countdown');
        const skipBtn = document.getElementById('nvlearn-break-skip');
        const footerLink = overlay.querySelector('.break-modal-footer-note a');

        let previousFocus = null;
        let hiddenAt = null;
        let isOverlayVisible = false;

        function getConfigSig(c) {
            return `${c.enabled ? 1 : 0}:${c.intervalMinutes}:${c.durationMinutes}:${c.soundEnabled ? 1 : 0}`;
        }

        function pickNextPromptIndex(excludeIdx) {
            if (BREAK_PROMPTS.length <= 1) return 0;
            let next = Math.floor(Math.random() * BREAK_PROMPTS.length);
            if (next === excludeIdx) {
                next = (next + 1) % BREAK_PROMPTS.length;
            }
            return next;
        }

        function freshStudyingState() {
            return {
                mode: 'studying',
                remainingStudyMs: cfg.intervalMinutes * 60000,
                breakEndsAt: 0,
                promptIndex: pickNextPromptIndex(-1),
                configSig: getConfigSig(cfg),
                lastTickAt: Date.now(),
            };
        }

        function loadState() {
            try {
                const raw = localStorage.getItem(storageKey);
                if (!raw) return freshStudyingState();
                const parsed = JSON.parse(raw);
                if (!parsed || typeof parsed !== 'object') return freshStudyingState();
                if (parsed.configSig !== getConfigSig(cfg)) {
                    return freshStudyingState();
                }
                return parsed;
            } catch (err) {
                return freshStudyingState();
            }
        }

        function saveState(state) {
            try {
                localStorage.setItem(storageKey, JSON.stringify(state));
            } catch (err) {
                // Ignore storage quota / private mode errors.
            }
        }

        function showOverlay(state) {
            if (msgEl) {
                const idx = Math.abs(Number(state.promptIndex) || 0) % BREAK_PROMPTS.length;
                msgEl.textContent = BREAK_PROMPTS[idx];
            }
            if (countdownEl) {
                countdownEl.textContent = formatCountdown(Math.max(0, (state.breakEndsAt || 0) - Date.now()));
            }
            if (!isOverlayVisible) {
                previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
                overlay.removeAttribute('hidden');
                overlay.classList.remove('hidden');
                isOverlayVisible = true;
                if (skipBtn) {
                    setTimeout(() => skipBtn.focus(), 0);
                }
            }
        }

        function hideOverlay() {
            if (!isOverlayVisible) return;
            overlay.classList.add('hidden');
            overlay.setAttribute('hidden', '');
            isOverlayVisible = false;
            if (previousFocus && typeof previousFocus.focus === 'function' && document.contains(previousFocus)) {
                try {
                    previousFocus.focus();
                } catch (err) { }
            }
            previousFocus = null;
        }

        function endBreakAndResume(state, withSound) {
            const nextState = {
                mode: 'studying',
                remainingStudyMs: cfg.intervalMinutes * 60000,
                breakEndsAt: 0,
                promptIndex: Number(state && state.promptIndex) || 0,
                configSig: getConfigSig(cfg),
                lastTickAt: Date.now(),
            };
            saveState(nextState);
            hideOverlay();
            if (withSound) {
                playBreakChime('end', cfg.soundEnabled);
            }
        }

        function syncFromState() {
            if (!cfg.enabled) {
                hideOverlay();
                return;
            }
            const state = loadState();
            const now = Date.now();
            if (state.mode === 'breaking') {
                if (now >= (state.breakEndsAt || 0)) {
                    endBreakAndResume(state, false);
                } else {
                    showOverlay(state);
                }
            } else {
                hideOverlay();
            }
        }

        function tick() {
            if (!cfg.enabled) {
                hideOverlay();
                return;
            }
            const state = loadState();
            const now = Date.now();

            if (state.mode === 'breaking') {
                const remaining = (state.breakEndsAt || 0) - now;
                if (remaining <= 0) {
                    endBreakAndResume(state, true);
                } else {
                    showOverlay(state);
                }
                return;
            }

            if (document.hidden) {
                return;
            }

            const lastTick = Number(state.lastTickAt) || now;
            const delta = Math.min(2500, Math.max(0, now - lastTick));
            const baseRemaining = Number.isFinite(Number(state.remainingStudyMs))
                ? Number(state.remainingStudyMs)
                : cfg.intervalMinutes * 60000;
            state.remainingStudyMs = Math.max(0, baseRemaining - delta);
            state.lastTickAt = now;

            if (state.remainingStudyMs <= 0) {
                state.mode = 'breaking';
                state.breakEndsAt = now + cfg.durationMinutes * 60000;
                state.promptIndex = pickNextPromptIndex(Number(state.promptIndex));
                saveState(state);
                showOverlay(state);
                playBreakChime('start', cfg.soundEnabled);
            } else {
                saveState(state);
            }
        }

        if (skipBtn) {
            skipBtn.addEventListener('click', () => {
                const state = loadState();
                endBreakAndResume(state, false);
            });
        }

        if (footerLink) {
            const handleFooterLink = () => {
                const state = loadState();
                endBreakAndResume(state, false);
            };
            footerLink.addEventListener('click', handleFooterLink);
            footerLink.addEventListener('auxclick', (e) => {
                if (e.button === 1) {
                    handleFooterLink();
                }
            });
        }

        document.addEventListener(
            'keydown',
            (e) => {
                if (!isOverlayVisible) return;
                if (e.key === 'Escape') {
                    e.preventDefault();
                    e.stopPropagation();
                    return;
                }
                if (e.key === 'Tab') {
                    const focusables = [skipBtn, footerLink].filter(Boolean);
                    if (focusables.length === 0) return;
                    const first = focusables[0];
                    const last = focusables[focusables.length - 1];
                    if (e.shiftKey && document.activeElement === first) {
                        e.preventDefault();
                        last.focus();
                    } else if (!e.shiftKey && document.activeElement === last) {
                        e.preventDefault();
                        first.focus();
                    } else if (!overlay.contains(document.activeElement)) {
                        e.preventDefault();
                        first.focus();
                    }
                    return;
                }
                if (!overlay.contains(e.target)) {
                    e.preventDefault();
                    e.stopPropagation();
                }
            },
            true
        );

        document.addEventListener('visibilitychange', () => {
            if (!cfg.enabled) return;
            const state = loadState();
            const now = Date.now();
            if (document.hidden) {
                hiddenAt = now;
                if (state.mode === 'studying') {
                    state.lastTickAt = now;
                    saveState(state);
                }
                return;
            }

            if (state.mode === 'breaking') {
                if (now >= (state.breakEndsAt || 0)) {
                    endBreakAndResume(state, false);
                } else {
                    showOverlay(state);
                }
                hiddenAt = null;
                return;
            }

            if (hiddenAt) {
                const awayMs = now - hiddenAt;
                if (awayMs >= cfg.durationMinutes * 60000) {
                    state.remainingStudyMs = cfg.intervalMinutes * 60000;
                }
            }
            state.lastTickAt = now;
            hiddenAt = null;
            saveState(state);
        });

        window.addEventListener('storage', (evt) => {
            if (evt.key === storageKey) {
                syncFromState();
            }
        });

        // Initialize state cleanly on load
        saveState(loadState());
        syncFromState();
        setInterval(tick, 1000);

        return {
            applyNewConfig(next) {
                if (!next) return;
                cfg.enabled = Boolean(next.enabled);
                cfg.intervalMinutes = Math.max(5, Math.min(180, Number(next.intervalMinutes) || 25));
                cfg.durationMinutes = Math.max(1, Math.min(30, Number(next.durationMinutes) || 1));
                cfg.soundEnabled = Boolean(next.soundEnabled);
                window.NVLEARN_BREAK_CONFIG = Object.assign({}, window.NVLEARN_BREAK_CONFIG, cfg);
                const fresh = freshStudyingState();
                saveState(fresh);
                hideOverlay();
            },
        };
    }

    const controller = createBreakController();
    if (controller) {
        window.NVLearnBreakTimer = controller;
    }

    // Wire Settings -> Breaks save handler
    const saveBreakBtn = document.getElementById('saveBreakPrefsBtn');
    if (saveBreakBtn) {
        const enabledEl = document.getElementById('breakEnabledToggle');
        const intervalEl = document.getElementById('breakIntervalInput');
        const durationEl = document.getElementById('breakDurationInput');
        const soundEl = document.getElementById('breakSoundToggle');
        const statusEl = document.getElementById('breakPrefsStatus');

        function setBreakStatus(message, kind) {
            if (!statusEl) return;
            statusEl.textContent = message || '';
            statusEl.classList.remove('is-success', 'is-error');
            if (kind === 'success') statusEl.classList.add('is-success');
            if (kind === 'error') statusEl.classList.add('is-error');
        }

        saveBreakBtn.addEventListener('click', async () => {
            const intervalVal = Number(intervalEl ? intervalEl.value : 25);
            const durationVal = Number(durationEl ? durationEl.value : 1);

            if (!Number.isInteger(intervalVal) || intervalVal < 5 || intervalVal > 180) {
                const msg = 'Study interval must be between 5 and 180 minutes.';
                setBreakStatus(msg, 'error');
                flash(msg, 'error');
                return;
            }
            if (!Number.isInteger(durationVal) || durationVal < 1 || durationVal > 30) {
                const msg = 'Break duration must be between 1 and 30 minutes.';
                setBreakStatus(msg, 'error');
                flash(msg, 'error');
                return;
            }

            saveBreakBtn.disabled = true;
            setBreakStatus('Saving...', '');
            try {
                const res = await fetch('/settings/save-break-preferences', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        break_enabled: enabledEl ? enabledEl.checked : true,
                        break_interval_minutes: intervalVal,
                        break_duration_minutes: durationVal,
                        break_sound_enabled: soundEl ? soundEl.checked : true,
                    }),
                });
                const data = await res.json().catch(() => null);
                if (!res.ok || !data || !data.ok) {
                    const msg = safeUiErrorMessage(
                        data && data.error,
                        'Could not save break settings right now. Please try again.'
                    );
                    setBreakStatus(msg, 'error');
                    flash(msg, 'error');
                    return;
                }
                if (window.NVLearnBreakTimer && data.breaks) {
                    window.NVLearnBreakTimer.applyNewConfig(data.breaks);
                }
                setBreakStatus('Break settings saved.', 'success');
                flash('Break settings saved.', 'success');
            } catch (err) {
                const msg = 'Could not save break settings right now. Please try again.';
                setBreakStatus(msg, 'error');
                flash(msg, 'error');
            } finally {
                saveBreakBtn.disabled = false;
            }
        });
    }
})();
