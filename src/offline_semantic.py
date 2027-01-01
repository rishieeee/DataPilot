"""Local, 100%-offline semantic intent & column matcher (Option A).

Uses `fastembed` (BAAI/bge-small-en-v1.5 ONNX on CPU, ~67 MB, zero PyTorch)
when available and cached locally, with a transparent, instant pure-NumPy
character+word TF-IDF & synonym fallback so the offline engine works even on
air-gapped machines without downloading any weights.
"""

from __future__ import annotations

import difflib
import logging
import math
import re
import threading
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

MODEL_NAME = "BAAI/bge-small-en-v1.5"
MODEL_CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "local_models"

SYNONYMS: dict[str, tuple[str, ...]] = {
    "price": ("cost", "costs", "pricing", "fee", "rate", "expensive", "cheapest", "priciest", "dollar", "amount", "spend"),
    "revenue": ("rev", "sales", "turnover", "income", "earnings", "gmv", "gross", "total_sales", "sale_price"),
    "quantity": ("qty", "units", "volume", "pieces", "items_sold", "stock", "inventory"),
    "stock": ("inventory", "qty", "quantity", "available", "on_hand", "supply"),
    "brand": ("manufacturer", "maker", "vendor", "supplier", "label", "company"),
    "category": ("cat", "type", "group", "department", "segment", "class", "kind", "section"),
    "customer": ("client", "buyer", "user", "users", "account", "member", "shopper"),
    "product": ("item", "items", "sku", "goods", "merchandise", "listing"),
    "color": ("colour", "shade", "hue", "tint"),
    "date": ("time", "timestamp", "created", "updated", "day", "month", "year", "period", "when"),
    "status": ("state", "availability", "condition", "stage"),
    "name": ("title", "label", "product_name", "item_name"),
    "gender": ("sex", "male", "males", "female", "females", "men", "man", "women", "woman", "boy", "boys", "girl", "girls"),
    "city": ("town", "location", "place", "metro"),
    "country": ("nation", "region", "territory", "locale"),
    "salary": ("pay", "wage", "compensation", "income", "ctc"),
    "age": ("old", "years", "birthdate", "dob"),
    "department": ("dept", "team", "division", "unit"),
    "rating": ("score", "stars", "review", "rank"),
    "email": ("mail", "e-mail", "email_address"),
    "order": ("purchase", "transaction", "invoice", "booking"),
}

# Common natural-language aliases for categorical values (maps user word -> canonical value token)
VALUE_ALIASES: dict[str, tuple[str, ...]] = {
    "female": ("female", "females", "woman", "women", "girl", "girls", "lady", "ladies", "f"),
    "male": ("male", "males", "man", "men", "boy", "boys", "guy", "guys", "gentleman", "m"),
    "active": ("active", "enabled", "open", "live"),
    "inactive": ("inactive", "disabled", "closed", "paused"),
    "pending": ("pending", "waiting", "queued", "processing"),
    "completed": ("completed", "complete", "done", "finished", "fulfilled", "delivered"),
    "cancelled": ("cancelled", "canceled", "aborted", "void"),
}

# Canonical intent exemplars for semantic matching
INTENT_PROTOTYPES: dict[str, tuple[str, ...]] = {
    "even_columns": (
        "give me even columns",
        "show every second column",
        "alternate fields in the table",
        "columns at even positions 2 4 6",
    ),
    "odd_columns": (
        "give me odd columns",
        "show first third fifth columns",
        "columns at odd positions 1 3 5",
    ),
    "even_rows": (
        "show even rows",
        "even numbered records",
        "every second row",
    ),
    "odd_rows": (
        "show odd rows",
        "odd numbered records",
        "alternate rows",
    ),
    "schema_info": (
        "what columns are in this table",
        "list all column names and types",
        "describe the schema and fields",
        "what data attributes exist",
    ),
    "missing_values": (
        "check missing values and nulls",
        "find blank or empty cells",
        "how incomplete is this dataset",
        "records with missing information",
    ),
    "duplicates": (
        "find duplicate entries",
        "repeated values in a column",
        "are there any duplicates",
    ),
    "distinct": (
        "show unique values",
        "list distinct options",
        "what different categories exist",
    ),
    "rank_desc": (
        "which item costs the most",
        "highest priced products",
        "most expensive records",
        "top performers by value",
        "biggest amounts first",
    ),
    "rank_asc": (
        "which item is the cheapest",
        "lowest priced products",
        "least expensive records",
        "smallest values first",
        "bottom performers",
    ),
    "percentage": (
        "percentage breakdown of records",
        "share of total by category",
        "what percent does each group represent",
        "proportion distribution",
    ),
    "agg_sum": (
        "what is the combined total",
        "how much altogether",
        "sum up the values",
        "overall revenue or total amount",
    ),
    "agg_avg": (
        "what is the typical price",
        "average value across records",
        "on average how much",
        "mean amount per group",
    ),
    "agg_max": (
        "what is the maximum value",
        "peak number in the dataset",
        "highest single value",
    ),
    "agg_min": (
        "what is the minimum value",
        "lowest single value",
        "smallest recorded number",
    ),
    "agg_count": (
        "how many rows are there",
        "total number of records",
        "count of items per group",
    ),
    "summary": (
        "give me an overview of the data",
        "quick statistical summary",
        "tell me the main insights",
        "summarize this table",
    ),
    "preview": (
        "show me a sample of the data",
        "let me peek at the rows",
        "browse records in the table",
        "display first few entries",
    ),
}

_LOCK = threading.Lock()
_EMBEDDER: Any = None
_EMBEDDER_TRIED = False
_PROTO_VECS: dict[str, np.ndarray] = {}
_BACKEND_NAME = "tfidf_numpy"


def _norm_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _expand_synonyms(text: str) -> str:
    toks = _norm_text(text).split()
    expanded = list(toks)
    for tok in toks:
        for canon, syns in SYNONYMS.items():
            if tok == canon or tok in syns:
                expanded.append(canon)
                expanded.extend(syns[:3])
    return " ".join(expanded)


def _char_word_vec(text: str, vocab: dict[str, int]) -> np.ndarray:
    vec = np.zeros(len(vocab), dtype=np.float32)
    normed = _expand_synonyms(text)
    toks = normed.split()
    counts = Counter(toks)
    for tok, c in counts.items():
        if tok in vocab:
            vec[vocab[tok]] += float(c) * 1.5
    # Character 3-grams for typo resilience
    compact = f" {normed} "
    for i in range(max(0, len(compact) - 2)):
        tri = compact[i : i + 3]
        if tri in vocab:
            vec[vocab[tri]] += 0.4
    n = np.linalg.norm(vec)
    return vec / n if n > 0 else vec


def _get_tfidf_vocab() -> dict[str, int]:
    vocab: dict[str, int] = {}
    all_texts = [p for phrases in INTENT_PROTOTYPES.values() for p in phrases]
    for txt in all_texts:
        normed = _expand_synonyms(txt)
        for tok in normed.split():
            if tok not in vocab:
                vocab[tok] = len(vocab)
        compact = f" {normed} "
        for i in range(max(0, len(compact) - 2)):
            tri = compact[i : i + 3]
            if tri not in vocab:
                vocab[tri] = len(vocab)
    return vocab


_TFIDF_VOCAB = _get_tfidf_vocab()
_TFIDF_PROTOS = {
    intent: np.stack([_char_word_vec(p, _TFIDF_VOCAB) for p in phrases])
    for intent, phrases in INTENT_PROTOTYPES.items()
}


def _try_load_fastembed(allow_download: bool = True) -> Any:
    """Lazy-load BAAI/bge-small-en-v1.5 ONNX model via fastembed."""
    global _EMBEDDER, _EMBEDDER_TRIED, _PROTO_VECS, _BACKEND_NAME
    with _LOCK:
        if _EMBEDDER_TRIED:
            return _EMBEDDER
        _EMBEDDER_TRIED = True
        try:
            from fastembed import TextEmbedding

            MODEL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            has_cached = any(MODEL_CACHE_DIR.rglob("*.onnx"))
            if not has_cached and not allow_download:
                log.info("No cached fastembed ONNX model found; using built-in NumPy TF-IDF matcher.")
                return None

            emb = TextEmbedding(model_name=MODEL_NAME, cache_dir=str(MODEL_CACHE_DIR))
            # Pre-embed all intent prototypes once
            flat_phrases: list[str] = []
            spans: list[tuple[str, int, int]] = []
            for intent, phrases in INTENT_PROTOTYPES.items():
                start = len(flat_phrases)
                flat_phrases.extend(phrases)
                spans.append((intent, start, len(flat_phrases)))

            vecs = np.array(list(emb.embed(flat_phrases)), dtype=np.float32)
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            vecs = vecs / norms

            _PROTO_VECS = {intent: vecs[s:e] for intent, s, e in spans}
            _EMBEDDER = emb
            _BACKEND_NAME = "fastembed"
            log.info("Local semantic matcher initialized with %s", MODEL_NAME)
        except Exception as exc:  # noqa: BLE001
            log.info("fastembed unavailable (%s); falling back to pure-NumPy TF-IDF matcher.", exc)
            _EMBEDDER = None
            _BACKEND_NAME = "tfidf_numpy"
        return _EMBEDDER


def semantic_backend_status() -> dict[str, Any]:
    has_cached = MODEL_CACHE_DIR.exists() and any(MODEL_CACHE_DIR.rglob("*.onnx"))
    return {
        "active_backend": _BACKEND_NAME,
        "model_name": MODEL_NAME,
        "onnx_cached_locally": has_cached,
    }


def match_intent_semantic(
    question: str,
    *,
    allow_download: bool = False,
) -> tuple[str | None, float, str]:
    """Match a messy question to the closest canonical analytics intent.

    Returns (intent_name_or_None, cosine_score, backend_used).
    """
    emb = _try_load_fastembed(allow_download=allow_download)
    if emb is not None and _PROTO_VECS:
        qv = np.array(list(emb.embed([question]))[0], dtype=np.float32)
        n = np.linalg.norm(qv)
        if n > 0:
            qv = qv / n
        best_intent, best_score = None, -1.0
        for intent, mat in _PROTO_VECS.items():
            score = float(np.max(mat @ qv))
            if score > best_score:
                best_score = score
                best_intent = intent
        if best_score >= 0.62:
            return best_intent, round(best_score, 3), "fastembed"
        return None, round(best_score, 3), "fastembed"

    # Pure-NumPy TF-IDF + char 3-gram + synonym fallback (instant, zero download)
    qv = _char_word_vec(question, _TFIDF_VOCAB)
    best_intent, best_score = None, -1.0
    for intent, mat in _TFIDF_PROTOS.items():
        score = float(np.max(mat @ qv))
        if score > best_score:
            best_score = score
            best_intent = intent
    if best_score >= 0.36:
        return best_intent, round(best_score, 3), "tfidf_numpy"
    return None, round(best_score, 3), "tfidf_numpy"


def fuzzy_similarity(a: str, b: str) -> float:
    """Fast typo-tolerant string similarity in [0, 1]."""
    try:
        from rapidfuzz import fuzz

        return fuzz.WRatio(a, b) / 100.0
    except Exception:  # noqa: BLE001
        return difflib.SequenceMatcher(None, a, b).ratio()


def fuzzy_match_token_to_column(token: str, col_names: list[str], cutoff: float = 0.78) -> str | None:
    """Resolve typos (e.g. 'cetegory' -> 'category') or synonyms ('cost' -> 'price')."""
    tl = _norm_text(token)
    if len(tl) < 3:
        return None

    # 1. Exact
    for cn in col_names:
        if _norm_text(cn) == tl:
            return cn

    # 2. Synonym map
    for canon, syns in SYNONYMS.items():
        if tl == canon or tl in syns:
            for cn in col_names:
                cnn = _norm_text(cn)
                if canon in cnn or any(s in cnn for s in syns[:3]):
                    return cn

    # 3. Typo fuzzy match
    best_col, best_sim = None, 0.0
    for cn in col_names:
        sim = fuzzy_similarity(tl, _norm_text(cn))
        if sim > best_sim:
            best_sim = sim
            best_col = cn
    return best_col if best_sim >= cutoff else None


_EMB_CACHE_LOCK = threading.Lock()
_EMB_VEC_CACHE: dict[tuple[str, ...], np.ndarray] = {}


def _embed_normalized(texts: list[str], allow_download: bool = False) -> np.ndarray | None:
    """Return L2-normalized local ONNX embeddings (cached), or None if fastembed unavailable."""
    if not texts:
        return None
    key = tuple(texts)
    with _EMB_CACHE_LOCK:
        cached = _EMB_VEC_CACHE.get(key)
    if cached is not None:
        return cached
    emb = _try_load_fastembed(allow_download=allow_download)
    if emb is None:
        return None
    try:
        mat = np.array(list(emb.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        mat = mat / norms
        with _EMB_CACHE_LOCK:
            if len(_EMB_VEC_CACHE) > 128:
                _EMB_VEC_CACHE.clear()
            _EMB_VEC_CACHE[key] = mat
        return mat
    except Exception:  # noqa: BLE001
        return None


def match_column_semantic(
    phrase: str,
    col_names: list[str],
    *,
    min_score: float = 0.66,
    min_margin: float = 0.06,
    allow_download: bool = False,
) -> tuple[str | None, float]:
    """Match a natural-language phrase to a column name using local ONNX embeddings.

    Enforces both a minimum similarity and a margin over the runner-up so unrelated
    terms (e.g. 'margin' or 'salary') do not force a false column hit.
    """
    p = _norm_text(phrase)
    if len(p) < 3 or not col_names:
        return None, 0.0
    cand_labels = [_norm_text(c) for c in col_names]
    qv = _embed_normalized([p], allow_download=allow_download)
    cv = _embed_normalized(cand_labels, allow_download=allow_download)
    if qv is None or cv is None:
        return None, 0.0
    scores = (cv @ qv[0]).tolist()
    ranked = sorted(enumerate(scores), key=lambda pair: pair[1], reverse=True)
    best_idx, best_score = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    # When only 1 candidate exists there is no runner-up margin, so require stricter similarity.
    eff_min = max(min_score, 0.78) if len(ranked) == 1 else min_score
    if best_score >= eff_min and (len(ranked) == 1 or (best_score - runner_up) >= min_margin):
        return col_names[best_idx], round(float(best_score), 3)
    return None, round(float(best_score), 3)


def match_value_semantic(
    phrase: str,
    values: list[str],
    *,
    min_score: float = 0.74,
    min_margin: float = 0.05,
    allow_download: bool = False,
) -> tuple[str | None, float]:
    """Match a user word/phrase to a sampled categorical value via aliases or local ONNX."""
    p = _norm_text(phrase)
    if len(p) < 2 or not values:
        return None, 0.0
    # 1. Exact alias check (e.g. "women" -> "Female", "men" -> "Male")
    for canon, aliases in VALUE_ALIASES.items():
        if p in aliases:
            for v in values:
                if _norm_text(v) == canon:
                    return v, 0.96
    # 2. Local ONNX embedding similarity
    val_labels = [_norm_text(v) for v in values]
    qv = _embed_normalized([p], allow_download=allow_download)
    vv = _embed_normalized(val_labels, allow_download=allow_download)
    if qv is None or vv is None:
        return None, 0.0
    scores = (vv @ qv[0]).tolist()
    ranked = sorted(enumerate(scores), key=lambda pair: pair[1], reverse=True)
    best_idx, best_score = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    if best_score >= min_score and (len(ranked) == 1 or (best_score - runner_up) >= min_margin):
        return values[best_idx], round(float(best_score), 3)
    return None, round(float(best_score), 3)
