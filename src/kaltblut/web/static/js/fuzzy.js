/* Lightweight, zero-dependency Fuzzy Finder with fzf-style boundary-aware DP scoring,
   1-edit typo tolerance for words >= 4 chars, and matched-character highlighting. */
(() => {
  "use strict";

  const SEP_RE = /[\s\-_\/().,:·|#]/;

  function isWordBoundary(text, idx) {
    if (idx === 0) return true;
    const prev = text[idx - 1];
    const curr = text[idx];
    if (SEP_RE.test(prev)) return true;
    // camelCase or letter<->digit transition
    const prevIsDigit = prev >= "0" && prev <= "9";
    const currIsDigit = curr >= "0" && curr <= "9";
    if (prevIsDigit !== currIsDigit) return true;
    if (prev >= "a" && prev <= "z" && curr >= "A" && curr <= "Z") return true;
    return false;
  }

  function damerauLevenshteinMax1(a, b) {
    const la = a.length;
    const lb = b.length;
    if (Math.abs(la - lb) > 1) return 2;
    if (a === b) return 0;

    let i = 0;
    while (i < la && i < lb && a[i] === b[i]) i++;

    if (la === lb) {
      // Substitution or adjacent transposition
      if (i + 1 < la && a[i] === b[i + 1] && a[i + 1] === b[i]) {
        return a.slice(i + 2) === b.slice(i + 2) ? 1 : 2;
      }
      return a.slice(i + 1) === b.slice(i + 1) ? 1 : 2;
    }
    if (la > lb) {
      return a.slice(i + 1) === b.slice(i) ? 1 : 2;
    }
    return a.slice(i) === b.slice(i + 1) ? 1 : 2;
  }

  function exactSubstringMatch(tokenLower, text, textLower) {
    let bestPos = -1;
    let bestScore = -Infinity;
    let from = 0;
    while (true) {
      const pos = textLower.indexOf(tokenLower, from);
      if (pos === -1) break;
      const boundary = isWordBoundary(text, pos) ? 28 : 0;
      const endBoundary = (pos + tokenLower.length === text.length || SEP_RE.test(text[pos + tokenLower.length])) ? 10 : 0;
      const score = 120 + tokenLower.length * 12 + boundary + endBoundary - pos * 0.15;
      if (score > bestScore) {
        bestScore = score;
        bestPos = pos;
      }
      from = pos + 1;
    }
    if (bestPos === -1) return null;
    const indices = [];
    for (let k = 0; k < tokenLower.length; k++) indices.push(bestPos + k);
    return { score: bestScore, indices };
  }

  function subsequenceMatch(tokenLower, text, textLower) {
    const m = tokenLower.length;
    const n = textLower.length;
    if (m === 0 || m > n) return null;

    // Quick feasibility check
    let ti = 0;
    for (let j = 0; j < n && ti < m; j++) {
      if (textLower[j] === tokenLower[ti]) ti++;
    }
    if (ti < m) return null;

    // Boundary-aware DP for optimal subsequence alignment
    const NEG_INF = -1e9;
    const dp = new Float64Array(m * n);
    const parent = new Int32Array(m * n);
    dp.fill(NEG_INF);
    parent.fill(-1);

    for (let j = 0; j < n; j++) {
      if (textLower[j] === tokenLower[0]) {
        const boundary = isWordBoundary(text, j) ? 20 : 0;
        dp[j] = 10 + boundary - j * 0.08;
      }
    }

    for (let i = 1; i < m; i++) {
      const ch = tokenLower[i];
      let bestPrevScore = NEG_INF;
      let bestPrevIdx = -1;
      for (let j = i; j < n; j++) {
        // Update best non-consecutive previous candidate at j - 1
        const prevCell = dp[(i - 1) * n + (j - 1)];
        if (prevCell > bestPrevScore) {
          bestPrevScore = prevCell;
          bestPrevIdx = j - 1;
        }
        if (textLower[j] !== ch) continue;

        const boundary = isWordBoundary(text, j) ? 18 : 0;
        let score = NEG_INF;
        let fromIdx = -1;

        // Option A: consecutive match from (i-1, j-1)
        const consecPrev = dp[(i - 1) * n + (j - 1)];
        if (consecPrev > NEG_INF / 2) {
          score = consecPrev + 10 + 16 + boundary * 0.4;
          fromIdx = j - 1;
        }

        // Option B: non-consecutive match from bestPrevIdx
        if (bestPrevIdx !== -1 && bestPrevIdx !== j - 1) {
          const gap = j - bestPrevIdx - 1;
          const gapPenalty = Math.min(gap * 0.6, 12);
          const cand = bestPrevScore + 10 + boundary - gapPenalty;
          if (cand > score) {
            score = cand;
            fromIdx = bestPrevIdx;
          }
        }

        dp[i * n + j] = score;
        parent[i * n + j] = fromIdx;
      }
    }

    let bestEnd = -1;
    let bestScore = NEG_INF;
    const lastRow = (m - 1) * n;
    for (let j = m - 1; j < n; j++) {
      if (dp[lastRow + j] > bestScore) {
        bestScore = dp[lastRow + j];
        bestEnd = j;
      }
    }
    if (bestEnd === -1 || bestScore <= NEG_INF / 2) return null;

    const indices = new Array(m);
    let cur = bestEnd;
    for (let i = m - 1; i >= 0; i--) {
      indices[i] = cur;
      cur = parent[i * n + cur];
    }
    return { score: bestScore, indices };
  }

  function typoFallbackMatch(tokenLower, textLower) {
    if (tokenLower.length < 4 || /^\d+$/.test(tokenLower)) return null;
    const wordRe = /[a-z0-9]+/g;
    let match;
    let best = null;
    while ((match = wordRe.exec(textLower)) !== null) {
      const word = match[0];
      if (word.length < 3) continue;
      // Check whole word or prefix of similar length
      const candidates = [word];
      if (word.length > tokenLower.length + 1) {
        candidates.push(word.slice(0, tokenLower.length));
        candidates.push(word.slice(0, tokenLower.length + 1));
      }
      for (const cand of candidates) {
        if (damerauLevenshteinMax1(tokenLower, cand) <= 1) {
          const score = 35 + tokenLower.length * 4 - match.index * 0.1;
          if (!best || score > best.score) {
            const indices = [];
            for (let k = 0; k < cand.length; k++) indices.push(match.index + k);
            best = { score, indices };
          }
          break;
        }
      }
    }
    return best;
  }

  function scoreToken(tokenLower, text) {
    if (!text) return null;
    const textLower = text.toLowerCase();
    const exact = exactSubstringMatch(tokenLower, text, textLower);
    if (exact) return exact;
    const sub = subsequenceMatch(tokenLower, text, textLower);
    if (sub) return sub;
    return typoFallbackMatch(tokenLower, textLower);
  }

  function searchItems(items, rawQuery, getFields) {
    const query = String(rawQuery || "").trim();
    if (!query) {
      return items.map((item) => ({ item, score: 0, primaryIndices: [], secondaryIndices: [] }));
    }
    const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
    const results = [];

    for (const item of items) {
      const fields = getFields(item);
      const primary = String(fields.primary || "");
      const secondary = String(fields.secondary || "");
      let totalScore = 0;
      let matchedAll = true;
      const primarySet = new Set();
      const secondarySet = new Set();

      for (const tok of tokens) {
        const pMatch = scoreToken(tok, primary);
        const sMatch = scoreToken(tok, secondary);
        if (!pMatch && !sMatch) {
          matchedAll = false;
          break;
        }
        if (pMatch && (!sMatch || pMatch.score * 1.25 >= sMatch.score)) {
          totalScore += pMatch.score * 1.25;
          for (const idx of pMatch.indices) primarySet.add(idx);
        } else {
          totalScore += sMatch.score;
          for (const idx of sMatch.indices) secondarySet.add(idx);
        }
      }

      if (matchedAll) {
        results.push({
          item,
          score: totalScore,
          primaryIndices: Array.from(primarySet).sort((a, b) => a - b),
          secondaryIndices: Array.from(secondarySet).sort((a, b) => a - b)
        });
      }
    }

    results.sort((a, b) => b.score - a.score);
    return results;
  }

  function highlight(text, indices, escFn) {
    const str = String(text ?? "");
    const escape = escFn || ((s) => s
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;"));
    if (!indices || !indices.length) return escape(str);

    const set = new Set(indices);
    let out = "";
    let i = 0;
    while (i < str.length) {
      if (set.has(i)) {
        let j = i;
        while (j < str.length && set.has(j)) j++;
        out += `<mark class="fuzzy-hl">${escape(str.slice(i, j))}</mark>`;
        i = j;
      } else {
        let j = i;
        while (j < str.length && !set.has(j)) j++;
        out += escape(str.slice(i, j));
        i = j;
      }
    }
    return out;
  }

  window.FuzzyFinder = {
    scoreToken,
    searchItems,
    highlight
  };
})();
