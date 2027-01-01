(() => {
  "use strict";

  const MAX_TWEET_LENGTH = 280;
  const X_URL_WEIGHT = 23;
  const URL_REGEX = /https?:\/\/\S+/gi;

  const state = {
    entries: [],
    categories: [],
    itemsById: new Map(),
    activeCategory: "ALL",
    searchQuery: "",
    selectedId: null,
    loading: false,
  };

  const els = {
    refreshBtn: document.getElementById("refresh-btn"),
    refreshLabel: document.getElementById("refresh-label"),
    metaDivider: document.getElementById("meta-divider"),
    lastUpdated: document.getElementById("last-updated"),
    statusBanner: document.getElementById("status-banner"),
    searchInput: document.getElementById("search-input"),
    categoryFilters: document.getElementById("category-filters"),
    resultsCount: document.getElementById("results-count"),
    cacheBadge: document.getElementById("cache-badge"),
    feedLoading: document.getElementById("feed-loading"),
    feedEmpty: document.getElementById("feed-empty"),
    feedList: document.getElementById("feed-list"),
    clearFiltersBtn: document.getElementById("clear-filters-btn"),
    composerPlaceholder: document.getElementById("composer-placeholder"),
    composerForm: document.getElementById("composer-form"),
    selectedCategory: document.getElementById("selected-category"),
    selectedDate: document.getElementById("selected-date"),
    tweetTextarea: document.getElementById("tweet-textarea"),
    includeLink: document.getElementById("include-link"),
    selectedLinkPreview: document.getElementById("selected-link-preview"),
    meterFill: document.getElementById("meter-fill"),
    charCount: document.getElementById("char-count"),
    tweetBtn: document.getElementById("tweet-btn"),
    copyBtn: document.getElementById("copy-btn"),
    resetDraftBtn: document.getElementById("reset-draft-btn"),
  };

  let bannerTimer = null;

  function showBanner(message, type = "info", autoHideMs = 0) {
    if (bannerTimer) {
      clearTimeout(bannerTimer);
      bannerTimer = null;
    }
    els.statusBanner.className = `banner banner-${type}`;
    els.statusBanner.textContent = message;
    els.statusBanner.hidden = false;
    if (autoHideMs > 0) {
      bannerTimer = setTimeout(() => {
        els.statusBanner.hidden = true;
      }, autoHideMs);
    }
  }

  function hideBanner() {
    if (bannerTimer) {
      clearTimeout(bannerTimer);
      bannerTimer = null;
    }
    els.statusBanner.hidden = true;
  }

  function setLoading(isLoading) {
    state.loading = isLoading;
    els.refreshBtn.disabled = isLoading;
    els.refreshBtn.classList.toggle("is-loading", isLoading);
    els.refreshLabel.textContent = isLoading ? "Refreshing…" : "Refresh";
    els.feedList.setAttribute("aria-busy", String(isLoading));
  }

  function categoryBadgeClass(category) {
    const slug = (category || "update").toLowerCase().replace(/[^a-z0-9]+/g, "-");
    return `badge badge-${slug}`;
  }

  function formatTimestamp(isoString) {
    if (!isoString) return "";
    const parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return isoString;
    return parsed.toLocaleString(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
  }

  function countTweetLength(text, url, includeLink) {
    let weighted = text.replace(URL_REGEX, "x".repeat(X_URL_WEIGHT)).length;
    if (includeLink && url && !text.includes(url)) {
      const separator = text.trim().length > 0 ? 1 : 0;
      weighted += separator + X_URL_WEIGHT;
    }
    return weighted;
  }

  function renderCategoryFilters() {
    const total = state.categories.reduce((acc, c) => acc + c.count, 0);
    els.categoryFilters.textContent = "";

    const makeChip = (label, value, count) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip" + (state.activeCategory === value ? " is-active" : "");
      btn.dataset.category = value;
      btn.setAttribute("aria-pressed", String(state.activeCategory === value));

      const nameSpan = document.createElement("span");
      nameSpan.textContent = label;
      btn.appendChild(nameSpan);

      const countSpan = document.createElement("span");
      countSpan.className = "chip-count";
      countSpan.textContent = String(count);
      btn.appendChild(countSpan);

      btn.addEventListener("click", () => {
        state.activeCategory = value;
        renderCategoryFilters();
        renderFeed();
      });
      return btn;
    };

    els.categoryFilters.appendChild(makeChip("All", "ALL", total));
    for (const cat of state.categories) {
      els.categoryFilters.appendChild(makeChip(cat.name, cat.name, cat.count));
    }
  }

  function getFilteredEntries() {
    const q = state.searchQuery.trim().toLowerCase();
    const filtered = [];

    for (const entry of state.entries) {
      const items = entry.items.filter((item) => {
        if (state.activeCategory !== "ALL" && item.category !== state.activeCategory) {
          return false;
        }
        if (q) {
          const haystack = `${item.date} ${item.category} ${item.summary}`.toLowerCase();
          if (!haystack.includes(q)) return false;
        }
        return true;
      });
      if (items.length > 0) {
        filtered.push({ ...entry, items });
      }
    }
    return filtered;
  }

  function renderFeed() {
    const filteredEntries = getFilteredEntries();
    const visibleUpdates = filteredEntries.reduce((sum, entry) => sum + entry.items.length, 0);
    const totalUpdates = state.itemsById.size;

    els.feedList.textContent = "";

    if (totalUpdates > 0 && visibleUpdates === 0) {
      els.feedEmpty.hidden = false;
      els.resultsCount.textContent = `Showing 0 of ${totalUpdates} updates`;
      return;
    }

    els.feedEmpty.hidden = true;
    els.resultsCount.textContent =
      visibleUpdates === totalUpdates
        ? `${totalUpdates} update${totalUpdates === 1 ? "" : "s"} across ${filteredEntries.length} day${filteredEntries.length === 1 ? "" : "s"}`
        : `Showing ${visibleUpdates} of ${totalUpdates} updates`;

    const fragment = document.createDocumentFragment();

    for (const entry of filteredEntries) {
      const section = document.createElement("section");
      section.className = "date-group";

      const header = document.createElement("div");
      header.className = "date-group-header";

      const heading = document.createElement("h2");
      heading.textContent = entry.date;
      header.appendChild(heading);

      if (entry.url) {
        const docsLink = document.createElement("a");
        docsLink.className = "date-group-link";
        docsLink.href = entry.url;
        docsLink.target = "_blank";
        docsLink.rel = "noopener noreferrer";
        docsLink.textContent = "Release notes ↗";
        header.appendChild(docsLink);
      }
      section.appendChild(header);

      const itemsWrap = document.createElement("div");
      itemsWrap.className = "day-items";

      for (const item of entry.items) {
        const isSelected = state.selectedId === item.id;

        const card = document.createElement("article");
        card.className = "update-card" + (isSelected ? " is-selected" : "");
        card.tabIndex = 0;
        card.dataset.itemId = item.id;
        card.setAttribute("role", "button");
        card.setAttribute("aria-pressed", String(isSelected));
        card.setAttribute("aria-label", `Select ${item.category} update from ${item.date}`);

        const top = document.createElement("div");
        top.className = "card-top";

        const topLeft = document.createElement("div");
        topLeft.className = "card-top-left";

        const dot = document.createElement("span");
        dot.className = "select-indicator";
        dot.setAttribute("aria-hidden", "true");
        topLeft.appendChild(dot);

        const badge = document.createElement("span");
        badge.className = categoryBadgeClass(item.category);
        badge.textContent = item.category;
        topLeft.appendChild(badge);
        top.appendChild(topLeft);

        const tweetTrigger = document.createElement("button");
        tweetTrigger.type = "button";
        tweetTrigger.className = "card-tweet-trigger";
        tweetTrigger.textContent = isSelected ? "Selected to tweet" : "Select to tweet";
        tweetTrigger.addEventListener("click", (event) => {
          event.stopPropagation();
          selectUpdate(item.id, true);
        });
        top.appendChild(tweetTrigger);

        card.appendChild(top);

        const body = document.createElement("div");
        body.className = "card-body";
        // Server sanitizes HTML with a strict allowlist before returning JSON.
        body.innerHTML = item.html;
        card.appendChild(body);

        card.addEventListener("click", (event) => {
          if (event.target.closest("a")) return;
          selectUpdate(item.id, false);
        });

        card.addEventListener("keydown", (event) => {
          if (event.key === "Enter" || event.key === " ") {
            if (event.target.closest("a")) return;
            event.preventDefault();
            selectUpdate(item.id, false);
          }
        });

        itemsWrap.appendChild(card);
      }

      section.appendChild(itemsWrap);
      fragment.appendChild(section);
    }

    els.feedList.appendChild(fragment);
  }

  function updateComposerMeter() {
    const item = state.itemsById.get(state.selectedId);
    const text = els.tweetTextarea.value;
    const url = item ? item.url : "";
    const includeLink = els.includeLink.checked && Boolean(url);
    const count = countTweetLength(text, url, includeLink);
    const pct = Math.min(100, Math.round((count / MAX_TWEET_LENGTH) * 100));

    els.meterFill.style.width = `${pct}%`;
    els.meterFill.classList.toggle("is-warning", count >= 250 && count <= MAX_TWEET_LENGTH);
    els.meterFill.classList.toggle("is-over", count > MAX_TWEET_LENGTH);

    els.charCount.textContent = `${count} / ${MAX_TWEET_LENGTH}`;
    els.charCount.classList.toggle("is-warning", count >= 250 && count <= MAX_TWEET_LENGTH);
    els.charCount.classList.toggle("is-over", count > MAX_TWEET_LENGTH);

    const hasContent = text.trim().length > 0 || includeLink;
    els.tweetBtn.disabled = !item || !hasContent || count > MAX_TWEET_LENGTH;
    els.copyBtn.disabled = !item || !hasContent;
  }

  function selectUpdate(itemId, focusTextarea) {
    const item = state.itemsById.get(itemId);
    if (!item) return;

    state.selectedId = item.id;
    els.composerPlaceholder.hidden = true;
    els.composerForm.hidden = false;

    els.selectedCategory.className = categoryBadgeClass(item.category);
    els.selectedCategory.textContent = item.category;
    els.selectedDate.textContent = item.date;
    els.tweetTextarea.value = item.tweet_text;

    if (item.url) {
      els.includeLink.disabled = false;
      els.includeLink.checked = true;
      els.selectedLinkPreview.hidden = false;
      els.selectedLinkPreview.href = item.url;
      els.selectedLinkPreview.textContent = item.url;
    } else {
      els.includeLink.disabled = true;
      els.includeLink.checked = false;
      els.selectedLinkPreview.hidden = true;
    }

    updateComposerMeter();
    renderFeed();

    if (focusTextarea) {
      els.tweetTextarea.focus({ preventScroll: false });
    }
  }

  function openTweetIntent() {
    const item = state.itemsById.get(state.selectedId);
    if (!item) return;

    const text = els.tweetTextarea.value.trim();
    const params = new URLSearchParams();
    if (text) params.set("text", text);
    if (els.includeLink.checked && item.url && !text.includes(item.url)) {
      params.set("url", item.url);
    }

    const intentUrl = `https://x.com/intent/tweet?${params.toString()}`;
    window.open(intentUrl, "_blank", "noopener,noreferrer");
  }

  async function copyTweetText() {
    const item = state.itemsById.get(state.selectedId);
    if (!item) return;

    const text = els.tweetTextarea.value.trim();
    const parts = [];
    if (text) parts.push(text);
    if (els.includeLink.checked && item.url && !text.includes(item.url)) {
      parts.push(item.url);
    }
    const finalText = parts.join(" ");

    try {
      await navigator.clipboard.writeText(finalText);
      const original = els.copyBtn.textContent;
      els.copyBtn.textContent = "Copied!";
      setTimeout(() => {
        els.copyBtn.textContent = original;
      }, 1500);
    } catch {
      els.tweetTextarea.select();
      document.execCommand("copy");
      showBanner("Tweet text copied to clipboard.", "success", 2500);
    }
  }

  async function loadReleaseNotes(forceRefresh = false) {
    setLoading(true);
    if (state.itemsById.size === 0) {
      els.feedLoading.hidden = false;
    }
    if (forceRefresh) {
      showBanner("Refreshing BigQuery release notes…", "info");
    }

    try {
      const endpoint = forceRefresh ? "/api/release-notes?refresh=1" : "/api/release-notes";
      const response = await fetch(endpoint, { headers: { Accept: "application/json" } });
      const payload = await response.json();

      if (!response.ok) {
        throw new Error(payload.details || payload.error || `HTTP ${response.status}`);
      }

      state.entries = Array.isArray(payload.entries) ? payload.entries : [];
      state.categories = Array.isArray(payload.categories) ? payload.categories : [];
      state.itemsById = new Map();

      for (const entry of state.entries) {
        for (const item of entry.items) {
          state.itemsById.set(item.id, item);
        }
      }

      if (payload.fetched_at) {
        els.metaDivider.hidden = false;
        els.lastUpdated.textContent = `Checked ${formatTimestamp(payload.fetched_at)}`;
      }

      els.cacheBadge.hidden = false;
      els.cacheBadge.textContent = payload.stale
        ? "Stale cache"
        : payload.cached
          ? "Cached"
          : "Live";

      renderCategoryFilters();

      if (state.selectedId && !state.itemsById.has(state.selectedId)) {
        state.selectedId = null;
        els.composerForm.hidden = true;
        els.composerPlaceholder.hidden = false;
      }

      renderFeed();
      els.feedLoading.hidden = true;

      if (payload.warning) {
        showBanner(payload.warning, "warning");
      } else if (forceRefresh) {
        showBanner(
          `Refreshed ${state.itemsById.size} updates from Google Cloud.`,
          "success",
          3000
        );
      } else {
        hideBanner();
      }
    } catch (error) {
      els.feedLoading.hidden = true;
      if (state.itemsById.size === 0) {
        els.resultsCount.textContent = "Unable to load updates";
      }
      showBanner(`Could not load release notes: ${error.message}`, "error");
    } finally {
      setLoading(false);
    }
  }

  els.refreshBtn.addEventListener("click", () => loadReleaseNotes(true));

  els.searchInput.addEventListener("input", (event) => {
    state.searchQuery = event.target.value;
    renderFeed();
  });

  els.clearFiltersBtn.addEventListener("click", () => {
    state.searchQuery = "";
    state.activeCategory = "ALL";
    els.searchInput.value = "";
    renderCategoryFilters();
    renderFeed();
  });

  els.tweetTextarea.addEventListener("input", updateComposerMeter);
  els.includeLink.addEventListener("change", () => {
    els.selectedLinkPreview.hidden = !els.includeLink.checked;
    updateComposerMeter();
  });

  els.tweetBtn.addEventListener("click", openTweetIntent);
  els.copyBtn.addEventListener("click", copyTweetText);
  els.resetDraftBtn.addEventListener("click", () => {
    const item = state.itemsById.get(state.selectedId);
    if (!item) return;
    els.tweetTextarea.value = item.tweet_text;
    if (item.url) {
      els.includeLink.checked = true;
      els.selectedLinkPreview.hidden = false;
    }
    updateComposerMeter();
  });

  loadReleaseNotes(false);
})();
