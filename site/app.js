const PRESET_PAGE_SIZES = new Set([25, 50, 75, 100]);
const MIN_PAGE_SIZE = 1;
const MAX_PAGE_SIZE = 500;
const DEFAULT_PAGE_SIZE = 25;
const DEFAULT_SORT = 'newest';
const DEFAULT_LETTER = 'all';
const LETTERS = [DEFAULT_LETTER, ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'];
const FALLBACK_PREVIEW_IMAGE = './fallback-image.avif';

const state = {
  portfolios: [],
  filtered: [],
  query: '',
  letter: DEFAULT_LETTER,
  sort: DEFAULT_SORT,
  perPage: DEFAULT_PAGE_SIZE,
  page: 1,
};

const els = {
  form: document.getElementById('controls-form'),
  searchInput: document.getElementById('search-input'),
  searchShortcut: document.getElementById('search-shortcut'),
  clearSearch: document.getElementById('clear-search'),
  sortOrder: document.getElementById('sort-order'),
  perPageSelect: document.getElementById('per-page'),
  customPerPageWrap: document.getElementById('custom-per-page-wrap'),
  customPerPageInput: document.getElementById('custom-per-page'),
  customPerPageError: document.getElementById('custom-per-page-error'),
  letterFilter: document.getElementById('letter-filter'),
  totalCount: document.getElementById('total-count'),
  generatedMeta: document.getElementById('generated-meta'),
  resultsSummary: document.getElementById('results-summary'),
  pageIndicator: document.getElementById('page-indicator'),
  liveStatus: document.getElementById('live-status'),
  resetAll: document.getElementById('reset-all'),
  loadingState: document.getElementById('loading-state'),
  errorBanner: document.getElementById('error-banner'),
  errorMessage: document.getElementById('error-message'),
  retryLoad: document.getElementById('retry-load'),
  list: document.getElementById('portfolio-list'),
  emptyState: document.getElementById('empty-state'),
  emptyMessage: document.getElementById('empty-message'),
  emptyReset: document.getElementById('empty-reset'),
  paginationNav: document.getElementById('pagination-nav'),
  prevPage: document.getElementById('prev-page'),
  nextPage: document.getElementById('next-page'),
  pageNumbers: document.getElementById('page-numbers'),
};

const dateFormatter = new Intl.DateTimeFormat(undefined, {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
});

let liveAnnounceTimer = 0;

function sanitizeExternalUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

function formatHostname(rawUrl) {
  try {
    return new URL(rawUrl).hostname.replace(/^www\./, '');
  } catch {
    return rawUrl;
  }
}

function formatDate(isoString) {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  return dateFormatter.format(date);
}

function clampPageSize(value) {
  const num = Number.parseInt(value, 10);
  if (Number.isNaN(num)) {
    return DEFAULT_PAGE_SIZE;
  }
  return Math.min(MAX_PAGE_SIZE, Math.max(MIN_PAGE_SIZE, num));
}

function getInitialLetter(name) {
  const first = name.trim().charAt(0);
  if (!first) {
    return '';
  }
  return first.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase();
}

function renderLetterButtons() {
  const buttons = LETTERS.map((letter) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'letter-btn';
    btn.dataset.letter = letter;
    btn.textContent = letter === DEFAULT_LETTER ? 'All' : letter;
    btn.setAttribute(
      'aria-label',
      letter === DEFAULT_LETTER ? 'Show all letters' : `Filter by letter ${letter}`,
    );
    btn.setAttribute('aria-pressed', String(state.letter === letter));
    return btn;
  });
  els.letterFilter.replaceChildren(...buttons);
}

function syncLetterButtons() {
  for (const btn of els.letterFilter.querySelectorAll('.letter-btn')) {
    btn.setAttribute('aria-pressed', String(btn.dataset.letter === state.letter));
  }
}

function readStateFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const query = params.get('q') ?? '';
  const letterParam = (params.get('letter') ?? DEFAULT_LETTER).toUpperCase();
  const letter = /^[A-Z]$/.test(letterParam) ? letterParam : DEFAULT_LETTER;
  const sortParam = params.get('sort') ?? DEFAULT_SORT;
  const sort = ['newest', 'oldest', 'az', 'za'].includes(sortParam) ? sortParam : DEFAULT_SORT;
  const perPageParam = params.get('perPage');
  const perPage = perPageParam ? clampPageSize(perPageParam) : DEFAULT_PAGE_SIZE;
  const pageParam = Number.parseInt(params.get('page') ?? '1', 10);
  const page = Number.isNaN(pageParam) || pageParam < 1 ? 1 : pageParam;

  state.query = query;
  state.letter = letter;
  state.sort = sort;
  state.perPage = perPage;
  state.page = page;
}

function updateShortcutVisibility() {
  const hasText = els.searchInput.value.length > 0;
  const isFocused = document.activeElement === els.searchInput;
  els.searchShortcut.hidden = hasText || isFocused;
}

function clearCustomPageError() {
  els.customPerPageInput.removeAttribute('aria-invalid');
  els.customPerPageInput.setAttribute('aria-describedby', 'custom-per-page-hint');
  els.customPerPageError.hidden = true;
}

function showCustomPageError() {
  els.customPerPageInput.setAttribute('aria-invalid', 'true');
  els.customPerPageInput.setAttribute(
    'aria-describedby',
    'custom-per-page-hint custom-per-page-error',
  );
  els.customPerPageError.hidden = false;
}

function syncControlsToState() {
  els.searchInput.value = state.query;
  els.clearSearch.hidden = state.query.trim().length === 0;
  updateShortcutVisibility();
  els.sortOrder.value = state.sort;
  syncLetterButtons();
  clearCustomPageError();

  if (PRESET_PAGE_SIZES.has(state.perPage)) {
    els.perPageSelect.value = String(state.perPage);
    els.customPerPageWrap.hidden = true;
  } else {
    els.perPageSelect.value = 'custom';
    els.customPerPageWrap.hidden = false;
    els.customPerPageInput.value = String(state.perPage);
  }
}

function syncUrlToState() {
  const url = new URL(window.location.href);
  const params = url.searchParams;

  if (state.query.trim()) {
    params.set('q', state.query.trim());
  } else {
    params.delete('q');
  }

  if (state.letter !== DEFAULT_LETTER) {
    params.set('letter', state.letter);
  } else {
    params.delete('letter');
  }

  if (state.sort !== DEFAULT_SORT) {
    params.set('sort', state.sort);
  } else {
    params.delete('sort');
  }

  if (state.perPage !== DEFAULT_PAGE_SIZE) {
    params.set('perPage', String(state.perPage));
  } else {
    params.delete('perPage');
  }

  if (state.page > 1) {
    params.set('page', String(state.page));
  } else {
    params.delete('page');
  }

  window.history.replaceState(null, '', url);
}

function compareEntries(a, b, sortMode) {
  if (sortMode === 'newest') {
    if (a.addedAtMs !== b.addedAtMs) {
      return b.addedAtMs - a.addedAtMs;
    }
    return b.addedOrder - a.addedOrder;
  }

  if (sortMode === 'oldest') {
    if (a.addedAtMs !== b.addedAtMs) {
      return a.addedAtMs - b.addedAtMs;
    }
    return a.addedOrder - b.addedOrder;
  }

  if (sortMode === 'za') {
    return b.name.localeCompare(a.name, undefined, { sensitivity: 'base' });
  }

  return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
}

function applyFilterAndSort() {
  const terms = state.query.trim().toLowerCase().split(/\s+/).filter(Boolean);

  const matching = state.portfolios.filter((item) => {
    if (state.letter !== DEFAULT_LETTER && item.initial !== state.letter) {
      return false;
    }
    if (terms.length > 0 && !terms.every((term) => item.searchText.includes(term))) {
      return false;
    }
    return true;
  });

  state.filtered = matching.toSorted((a, b) => compareEntries(a, b, state.sort));

  const totalPages = Math.max(1, Math.ceil(state.filtered.length / state.perPage));
  if (state.page > totalPages) {
    state.page = totalPages;
  }
}

function buildPortfolioCard(entry) {
  const li = document.createElement('li');
  li.className = 'portfolio-card';

  const safeOgUrl = entry.ogImage ? sanitizeExternalUrl(entry.ogImage) : null;
  const preview = document.createElement('div');
  preview.className = 'card-preview';

  const img = document.createElement('img');
  img.className = 'card-preview-img';
  img.alt = '';
  img.loading = 'lazy';
  img.decoding = 'async';
  img.width = 1200;
  img.height = 630;
  img.addEventListener('error', () => {
    if (img.dataset.fallbackApplied) {
      preview.remove();
      return;
    }
    img.dataset.fallbackApplied = 'true';
    img.removeAttribute('referrerpolicy');
    img.src = FALLBACK_PREVIEW_IMAGE;
  });

  if (safeOgUrl) {
    img.referrerPolicy = 'no-referrer';
    img.src = safeOgUrl;
  } else {
    img.dataset.fallbackApplied = 'true';
    img.src = FALLBACK_PREVIEW_IMAGE;
  }

  preview.append(img);
  li.append(preview);

  const body = document.createElement('div');
  body.className = 'card-body';

  const top = document.createElement('div');
  const head = document.createElement('div');
  head.className = 'card-head';

  const title = document.createElement('h2');
  title.className = 'card-title';

  const safeHref = sanitizeExternalUrl(entry.url);
  if (safeHref) {
    const link = document.createElement('a');
    link.className = 'card-link';
    link.href = safeHref;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = entry.name;
    title.append(link);
  } else {
    const span = document.createElement('span');
    span.className = 'card-link';
    span.textContent = entry.name;
    title.append(span);
  }

  head.append(title);

  const formattedDate = formatDate(entry.addedAt);
  if (formattedDate) {
    const timeEl = document.createElement('time');
    timeEl.className = 'card-date';
    timeEl.dateTime = entry.addedAt;
    timeEl.textContent = formattedDate;
    head.append(timeEl);
  }

  const domain = document.createElement('p');
  domain.className = 'card-domain';
  domain.textContent = formatHostname(entry.url);

  top.append(head, domain);
  body.append(top);

  if (entry.tagline) {
    const tagline = document.createElement('p');
    tagline.className = 'card-tagline';
    tagline.textContent = entry.tagline;
    body.append(tagline);
  }

  li.append(body);
  return li;
}

function getVisiblePageTokens(currentPage, totalPages) {
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, idx) => idx + 1);
  }

  const pages = new Set([1, totalPages, currentPage - 1, currentPage, currentPage + 1]);
  const sorted = [...pages].filter((p) => p >= 1 && p <= totalPages).toSorted((a, b) => a - b);

  const tokens = [];
  let prev = 0;
  for (const page of sorted) {
    if (page - prev > 1) {
      tokens.push('ellipsis');
    }
    tokens.push(page);
    prev = page;
  }
  return tokens;
}

function renderPagination(totalPages) {
  if (state.filtered.length === 0 || totalPages <= 1) {
    els.paginationNav.hidden = true;
    els.pageNumbers.replaceChildren();
    return;
  }

  els.paginationNav.hidden = false;
  els.prevPage.disabled = state.page <= 1;
  els.nextPage.disabled = state.page >= totalPages;

  const tokens = getVisiblePageTokens(state.page, totalPages);
  const nodes = tokens.map((token) => {
    if (token === 'ellipsis') {
      const span = document.createElement('span');
      span.className = 'page-ellipsis';
      span.setAttribute('aria-hidden', 'true');
      span.textContent = '…';
      return span;
    }

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn-secondary page-btn';
    btn.textContent = String(token);
    btn.dataset.page = String(token);
    btn.setAttribute('aria-label', `Page ${token}`);
    if (token === state.page) {
      btn.setAttribute('aria-current', 'page');
    }
    return btn;
  });

  els.pageNumbers.replaceChildren(...nodes);
}

function announceLiveStatus(message) {
  window.clearTimeout(liveAnnounceTimer);
  liveAnnounceTimer = window.setTimeout(() => {
    els.liveStatus.textContent = message;
  }, 250);
}

function render({ announce = false } = {}) {
  const totalMatches = state.filtered.length;
  const totalPages = Math.max(1, Math.ceil(totalMatches / state.perPage));
  const startIdx = (state.page - 1) * state.perPage;
  const endIdx = Math.min(startIdx + state.perPage, totalMatches);
  const pageItems = state.filtered.slice(startIdx, endIdx);
  const trimmedQuery = state.query.trim();

  els.clearSearch.hidden = trimmedQuery.length === 0;
  updateShortcutVisibility();

  const hasNonDefaultFilters =
    trimmedQuery.length > 0 ||
    state.letter !== DEFAULT_LETTER ||
    state.sort !== DEFAULT_SORT ||
    state.perPage !== DEFAULT_PAGE_SIZE;
  els.resetAll.hidden = !hasNonDefaultFilters;

  if (totalMatches === 0) {
    els.list.replaceChildren();
    els.emptyState.hidden = false;
    els.pageIndicator.hidden = true;
    if (state.letter !== DEFAULT_LETTER && trimmedQuery) {
      els.emptyMessage.textContent =
        `No portfolios starting with "${state.letter}" match "${trimmedQuery}"`;
    } else if (state.letter !== DEFAULT_LETTER) {
      els.emptyMessage.textContent = `No portfolios starting with "${state.letter}"`;
    } else if (trimmedQuery) {
      els.emptyMessage.textContent = `No portfolios match "${trimmedQuery}"`;
    } else {
      els.emptyMessage.textContent = 'No portfolios match the active filters';
    }
    const summaryText = '0 matching portfolios';
    els.resultsSummary.textContent = summaryText;
    if (announce) {
      announceLiveStatus(summaryText);
    }
  } else {
    els.emptyState.hidden = true;
    const cards = pageItems.map(buildPortfolioCard);
    els.list.replaceChildren(...cards);

    const summaryText =
      `Showing ${startIdx + 1}–${endIdx} of ${totalMatches.toLocaleString()}`;
    els.resultsSummary.textContent = summaryText;
    els.pageIndicator.textContent = `Page ${state.page} of ${totalPages}`;
    els.pageIndicator.hidden = false;
    if (announce) {
      announceLiveStatus(`${summaryText}, Page ${state.page} of ${totalPages}`);
    }
  }

  renderPagination(totalPages);
  syncUrlToState();
}

function resetFilters() {
  state.query = '';
  state.letter = DEFAULT_LETTER;
  state.sort = DEFAULT_SORT;
  state.perPage = DEFAULT_PAGE_SIZE;
  state.page = 1;
  syncControlsToState();
  applyFilterAndSort();
  render({ announce: true });
}

function goToPage(nextPage, { scroll = true } = {}) {
  const totalPages = Math.max(1, Math.ceil(state.filtered.length / state.perPage));
  const clamped = Math.min(totalPages, Math.max(1, nextPage));
  if (clamped === state.page) {
    return;
  }
  state.page = clamped;
  render({ announce: true });
  if (scroll) {
    els.resultsSummary.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }
}

function isEditableElement(target) {
  if (!(target instanceof Element)) {
    return false;
  }
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
}

function wireEvents() {
  els.form.addEventListener('submit', (event) => {
    event.preventDefault();
  });

  document.addEventListener('keydown', (event) => {
    if (
      event.key === '/' &&
      !event.metaKey &&
      !event.ctrlKey &&
      !event.altKey &&
      !isEditableElement(event.target)
    ) {
      event.preventDefault();
      els.searchInput.focus();
      els.searchInput.select();
    }
  });

  els.searchInput.addEventListener('focus', updateShortcutVisibility);
  els.searchInput.addEventListener('blur', updateShortcutVisibility);

  els.searchInput.addEventListener('input', () => {
    state.query = els.searchInput.value;
    state.page = 1;
    applyFilterAndSort();
    render({ announce: true });
  });

  els.searchInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
    }
    if (event.key === 'Escape' && els.searchInput.value) {
      state.query = '';
      state.page = 1;
      els.searchInput.value = '';
      applyFilterAndSort();
      render({ announce: true });
    }
  });

  els.clearSearch.addEventListener('click', () => {
    state.query = '';
    state.page = 1;
    els.searchInput.value = '';
    applyFilterAndSort();
    render({ announce: true });
    els.searchInput.focus();
  });

  els.sortOrder.addEventListener('change', () => {
    state.sort = els.sortOrder.value;
    state.page = 1;
    applyFilterAndSort();
    render({ announce: true });
  });

  els.letterFilter.addEventListener('click', (event) => {
    const target = event.target.closest('button[data-letter]');
    if (!target) {
      return;
    }
    const nextLetter = target.dataset.letter;
    if (!nextLetter || nextLetter === state.letter) {
      return;
    }
    state.letter = nextLetter;
    state.page = 1;
    syncLetterButtons();
    applyFilterAndSort();
    render({ announce: true });
  });

  els.perPageSelect.addEventListener('change', () => {
    const val = els.perPageSelect.value;
    if (val === 'custom') {
      els.customPerPageWrap.hidden = false;
      clearCustomPageError();
      els.customPerPageInput.value = String(state.perPage);
      els.customPerPageInput.focus();
      els.customPerPageInput.select();
      return;
    }

    els.customPerPageWrap.hidden = true;
    clearCustomPageError();
    state.perPage = clampPageSize(val);
    state.page = 1;
    applyFilterAndSort();
    render({ announce: true });
  });

  els.customPerPageInput.addEventListener('input', () => {
    const raw = els.customPerPageInput.value.trim();
    const num = Number.parseInt(raw, 10);
    if (!raw || Number.isNaN(num) || num < MIN_PAGE_SIZE || num > MAX_PAGE_SIZE) {
      showCustomPageError();
      return;
    }

    clearCustomPageError();
    state.perPage = num;
    state.page = 1;
    applyFilterAndSort();
    render({ announce: true });
  });

  els.customPerPageInput.addEventListener('blur', () => {
    const clamped = clampPageSize(els.customPerPageInput.value);
    els.customPerPageInput.value = String(clamped);
    clearCustomPageError();
    if (clamped !== state.perPage) {
      state.perPage = clamped;
      state.page = 1;
      applyFilterAndSort();
      render({ announce: true });
    }
  });

  els.resetAll.addEventListener('click', resetFilters);
  els.emptyReset.addEventListener('click', resetFilters);
  els.retryLoad.addEventListener('click', loadPortfolios);

  els.prevPage.addEventListener('click', () => goToPage(state.page - 1));
  els.nextPage.addEventListener('click', () => goToPage(state.page + 1));

  els.pageNumbers.addEventListener('click', (event) => {
    const target = event.target.closest('button[data-page]');
    if (!target) {
      return;
    }
    const targetPage = Number.parseInt(target.dataset.page, 10);
    if (!Number.isNaN(targetPage)) {
      goToPage(targetPage);
    }
  });
}

async function loadPortfolios() {
  els.errorBanner.hidden = true;
  els.emptyState.hidden = true;
  els.paginationNav.hidden = true;
  els.loadingState.hidden = false;
  els.loadingState.setAttribute('aria-busy', 'true');
  els.resultsSummary.textContent = 'Loading directory…';

  try {
    const response = await fetch('./data.json', { cache: 'no-cache' });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const payload = await response.json();
    const rawItems = Array.isArray(payload.portfolios) ? payload.portfolios : [];

    state.portfolios = rawItems.map((entry, idx) => {
      const parsedMs = Date.parse(entry.addedAt);
      const searchText = [entry.name, entry.tagline ?? '', entry.url]
        .join(' ')
        .toLowerCase();
      return {
        name: entry.name,
        url: entry.url,
        tagline: entry.tagline ?? '',
        ogImage: entry.ogImage ?? null,
        initial: getInitialLetter(entry.name),
        addedAt: entry.addedAt ?? '',
        addedAtMs: Number.isNaN(parsedMs) ? 0 : parsedMs,
        addedOrder: typeof entry.addedOrder === 'number' ? entry.addedOrder : idx,
        searchText,
      };
    });

    els.totalCount.textContent = state.portfolios.length.toLocaleString();
    if (payload.generatedAt) {
      const updated = formatDate(payload.generatedAt);
      if (updated) {
        els.generatedMeta.textContent = updated;
      }
    }

    els.loadingState.hidden = true;
    els.loadingState.setAttribute('aria-busy', 'false');
    applyFilterAndSort();
    render();
  } catch (err) {
    els.loadingState.hidden = true;
    els.loadingState.setAttribute('aria-busy', 'false');
    els.resultsSummary.textContent = 'Unable to load directory';
    els.pageIndicator.hidden = true;
    els.errorBanner.hidden = false;
    els.errorMessage.textContent =
      `Failed to load data.json (${err.message}). If opening from disk, start a local server with python -m http.server --directory site.`;
  }
}

function init() {
  readStateFromUrl();
  renderLetterButtons();
  syncControlsToState();
  wireEvents();
  loadPortfolios();
}

init();
