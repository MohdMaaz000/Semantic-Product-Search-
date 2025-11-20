import html
import io
import re
import textwrap
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd
import streamlit as st
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import AuthenticationException, ConnectionError, TransportError

from app_backend import (
    delete_dataset,
    clear_entire_index,
    ensure_index,
    get_es_client,
    get_sentence_model,
    index_dataframe,
    list_indexed_datasets,
    load_settings,
    scan_data_dir,
)

_UPLOAD_ENCODINGS = ("utf-8", "utf-8-sig", "latin1", "cp1252")
_RESULT_STYLE_KEY = "result_card_styles_injected"
_MODIFIER_WHITELIST = {
    "gaming", "budget", "cheap", "premium", "ultra", "lightweight", "thin", "portable",
    "wireless", "bluetooth", "noise-cancelling", "fast", "5g", "4g", "amoled", "oled",
    "hdr", "4k", "8k", "waterproof", "silent", "mechanical", "rgb", "workstation",
    "creator", "office", "student", "professional", "entry-level", "flagship",
}


st.set_page_config(page_title="Semantic Product Search", layout="wide")


@st.cache_resource
def get_settings() -> Dict[str, Any]:
    return load_settings()


@st.cache_resource
def get_cached_es(settings_signature: str) -> Optional[Elasticsearch]:
    """Get Elasticsearch client, returning None if connection fails."""
    settings = load_settings()
    try:
        es = get_es_client(settings)
        # Test connection with a simple ping
        if not es.ping():
            return None
        # Only create index if connection is successful
        ensure_index(es, settings)
        return es
    except Exception:
        return None


@st.cache_resource
def get_cached_model(model_name: str):
    return get_sentence_model(model_name)


def _settings_signature(settings: Dict[str, Any]) -> str:
    es_cfg = settings["elasticsearch"]
    return "|".join(
        [
            settings["app"]["index_name"],
            es_cfg.get("host", ""),
            es_cfg.get("username", ""),
            str(es_cfg.get("ca_cert_path", "")),
        ]
    )


def _ping_elasticsearch(es: Elasticsearch) -> bool:
    try:
        return bool(es.ping())
    except Exception:
        return False


def _format_snippet(text: Any, max_chars: int = 320) -> str:
    if text is None:
        return ""
    snippet = str(text)
    snippet = snippet.replace("|", " | ")
    snippet = " ".join(snippet.split())
    if len(snippet) <= max_chars:
        return snippet
    return textwrap.shorten(snippet, width=max_chars, placeholder="…")


def _score_to_similarity(score: float) -> Dict[str, float]:
    cosine = max(min(score - 1.0, 1.0), -1.0)
    percent = (cosine + 1.0) / 2.0 * 100.0
    return {"cosine": cosine, "percent": percent}


def _to_snake_case(value: str) -> str:
    cleaned = value.replace(" ", "_")
    return re.sub(r"(?<!^)(?=[A-Z])", "_", cleaned).lower()


def _expand_field_variants(field: Optional[str]) -> List[str]:
    if not field:
        return []
    variants: List[str] = [field]
    lower = field.lower()
    if lower not in variants:
        variants.append(lower)
    snake = _to_snake_case(field)
    if snake not in variants:
        variants.append(snake)
    return [name for name in dict.fromkeys(variants) if name and name != "descriptionvector"]


def _resolve_available_fields(
    es: Elasticsearch,
    index_name: str,
    candidates: List[str],
) -> List[str]:
    if not candidates:
        return []
    try:
        field_caps = es.field_caps(index=index_name, fields=",".join(candidates))
    except Exception:
        return candidates

    available_raw = {
        field_name
        for field_name, caps in field_caps.get("fields", {}).items()
        if any(ftype in caps for ftype in ("text", "search_as_you_type", "keyword"))
    }
    return [field for field in candidates if field in available_raw]


def _pick_primary_field(preferred: str, available: List[str]) -> Optional[str]:
    if not available:
        return None
    if preferred in available:
        return preferred
    preferred_lower = preferred.lower()
    for field in available:
        if field.lower() == preferred_lower:
            return field
    preferred_snake = _to_snake_case(preferred)
    for field in available:
        if field == preferred_snake:
            return field
    return available[0]


def _first_non_empty(source: Dict[str, Any], candidates: Iterable[str]) -> Optional[Any]:
    for field in candidates:
        if not field:
            continue
        value = source.get(field)
        if value not in (None, "", []):
            return value
    return None


def _format_timestamp(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    except Exception:
        return value


def _render_scan_report(report: Dict[str, Any], container: "st.delta_generator.DeltaGenerator") -> None:
    indexed = report.get("indexed", [])
    skipped = report.get("skipped", [])
    failed = report.get("failed", [])

    if not indexed and not skipped and not failed:
        container.info("No CSV files found in data directory.")
        return

    if indexed:
        lines = [
            "Indexed files:",
            *[
                f"• {item['file']} ({item['result'].get('indexed', 0):,} docs, source `{item['result'].get('source')}`)"
                for item in indexed
            ],
        ]
        container.success("\n".join(lines))
    if skipped:
        lines = ["Skipped (already up to date):", *[f"• {name}" for name in skipped]]
        container.info("\n".join(lines))
    if failed:
        lines = ["Failed files:", *[f"• {item['file']}: {item['error']}" for item in failed]]
        container.error("\n".join(lines))


def _read_uploaded_csv(uploaded_file, encoding_option: str = "auto") -> tuple[pd.DataFrame, str]:
    data = uploaded_file.getvalue()
    attempted: List[str] = []
    errors: Dict[str, str] = {}

    if encoding_option != "auto":
        encodings = [encoding_option]
    else:
        encodings = list(_UPLOAD_ENCODINGS)

    for enc in encodings:
        attempted.append(enc)
        try:
            buffer = io.BytesIO(data)
            df = pd.read_csv(buffer, encoding=enc)
            return df, enc
        except UnicodeDecodeError as exc:
            errors[enc] = f"UnicodeDecodeError: {exc}"
        except Exception as exc:  # pragma: no cover - defensive
            errors[enc] = f"{exc.__class__.__name__}: {exc}"
    error_details = "; ".join(f"{enc} -> {msg}" for enc, msg in errors.items())
    raise ValueError(
        f"Unable to read CSV. Tried encodings {', '.join(attempted)}. Errors: {error_details}"
    )


def _ensure_result_styles() -> None:
    if st.session_state.get(_RESULT_STYLE_KEY):
        return
    st.markdown(
        """
        <style>
            .result-card {
                background: linear-gradient(135deg, #1f2735, #151a21);
                padding: 1.25rem 1.5rem;
                border-radius: 18px;
                border: 1px solid rgba(255, 255, 255, 0.08);
                box-shadow: 0 22px 45px -28px rgba(7, 15, 35, 0.8);
                margin-bottom: 1.3rem;
            }
            .result-card .result-tag {
                font-size: 0.75rem;
                letter-spacing: 0.26em;
                text-transform: uppercase;
                color: rgba(255, 255, 255, 0.55);
                margin-bottom: 0.35rem;
                display: inline-block;
            }
            .result-card .result-title {
                font-weight: 700;
                font-size: 1.35rem;
                letter-spacing: -0.01em;
                color: #ffffff;
                margin-bottom: 0.75rem;
            }
            .result-card .result-text {
                font-size: 0.96rem;
                color: rgba(255, 255, 255, 0.88);
                line-height: 1.56;
                margin-bottom: 0.65rem;
            }
            .result-card .result-subtext {
                font-size: 0.86rem;
                color: rgba(255, 255, 255, 0.62);
                line-height: 1.5;
                margin-bottom: 0.75rem;
            }
            .result-card .result-chip-row {
                display: flex;
                flex-wrap: wrap;
                gap: 0.5rem;
                margin-bottom: 0.7rem;
            }
            .result-card .result-chip {
                background: rgba(255, 255, 255, 0.08);
                border: 1px solid rgba(255, 255, 255, 0.18);
                color: rgba(255, 255, 255, 0.88);
                padding: 0.32rem 0.75rem;
                border-radius: 999px;
                font-size: 0.78rem;
                line-height: 1.1;
                backdrop-filter: blur(6px);
            }
            .result-card .result-meta-extra {
                font-size: 0.78rem;
                color: rgba(255, 255, 255, 0.55);
                line-height: 1.4;
            }
            .result-card .result-meta-extra strong {
                font-weight: 600;
                color: rgba(255, 255, 255, 0.75);
            }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.session_state[_RESULT_STYLE_KEY] = True


def perform_search(
    query: str,
    es: Elasticsearch,
    settings: Dict[str, Any],
    model,
    top_k: int = 10,
) -> List[Dict[str, Any]]:
    vector = model.encode(query, normalize_embeddings=True, convert_to_numpy=True).tolist()

    base_text_fields = [settings["app"]["text_column"]] + settings["app"].get(
        "fallback_text_columns", []
    )
    expanded_fields: List[str] = []
    for field in base_text_fields:
        expanded_fields.extend(_expand_field_variants(field))
    text_fields = [
        field for field in dict.fromkeys(expanded_fields) if field and field != "DescriptionVector"
    ]
    available_fields = _resolve_available_fields(
        es, settings["app"]["index_name"], text_fields
    )
    primary_field = _pick_primary_field(settings["app"]["text_column"], available_fields)

    multi_match_fields: List[str] = []
    if available_fields:
        for field in available_fields:
            if primary_field and field == primary_field:
                multi_match_fields.append(f"{field}^2")
            else:
                multi_match_fields.append(field)

    should_clauses: List[Dict[str, Any]] = []
    if multi_match_fields:
        should_clauses.append(
            {
                "multi_match": {
                    "query": query,
                    "fields": multi_match_fields,
                    "type": "most_fields",
                    "fuzziness": "AUTO",
                }
            }
        )
        if primary_field:
            should_clauses.append(
                {
                    "match_phrase": {
                        primary_field: {
                            "query": query,
                            "boost": 2.5,
                            "slop": 2,
                        }
                    }
                }
            )

    inner_query: Dict[str, Any] = {"match_all": {}}
    if should_clauses:
        inner_query = {
            "bool": {
                "must": [{"match_all": {}}],
                "should": should_clauses,
            }
        }

    script_source = textwrap.dedent(
        """
        double vectorScore = cosineSimilarity(params.query_vector, 'DescriptionVector') + 1.0;
        double textScore = params.text_weight > 0 ? _score : 0.0;
        return vectorScore + (textScore * params.text_weight);
        """
    ).strip()

    search_body = {
        "size": top_k,
        "_source": {"excludes": ["DescriptionVector"]},
        "query": {
            "script_score": {
                "query": inner_query,
                "script": {
                    "source": script_source,
                    "params": {"query_vector": vector},
                },
            }
        },
    }
    text_weight = 1.2 if should_clauses else 0.0
    search_body["query"]["script_score"]["script"]["params"]["text_weight"] = text_weight

    response = es.search(index=settings["app"]["index_name"], body=search_body)
    return response.get("hits", {}).get("hits", [])


def render_result(hit: Dict[str, Any], text_column: str) -> None:
    source = hit.get("_source", {})
    _ensure_result_styles()

    title = _first_non_empty(
        source,
        [
            "ProductName",
            "product_name",
            "Name",
            "name",
            "title",
            "Title",
            "ProductBrand",
            "product_brand",
            text_column,
        ],
    )
    if not title:
        title = _format_snippet(source.get(text_column, ""), max_chars=60) or "Result"
    score = float(hit.get("_score", 0.0) or 0.0)
    similarity = _score_to_similarity(score)

    primary_text = _first_non_empty(
        source,
        [
            text_column,
            "Description",
            "description",
            "about_product",
            "details",
            "product_description",
            "Name",
            "name",
            "product_name",
        ],
    )
    primary_snippet = _format_snippet(primary_text)

    description_snippet = ""
    if text_column != "Description":
        description = _first_non_empty(
            source,
            ["Description", "description", "about_product", "details"],
        )
        description_snippet = _format_snippet(description)

    price = _first_non_empty(
        source,
        ["Price (INR)", "discounted_price", "actual_price", "price"],
    )
    chips: List[str] = []
    if price:
        chips.append(f"Price: ₹{price}")
    chips.append(f"Similarity {similarity['percent']:.1f}%")
    chips.append(f"Score {score:.3f}")

    indexed_at = _format_timestamp(source.get("indexed_at"))
    if indexed_at:
        chips.append(f"Indexed {indexed_at}")

    source_name = source.get("source")
    if source_name:
        chips.append(f"Dataset {source_name}")

    chip_html = "".join(
        f'<span class="result-chip">{html.escape(chip)}</span>'
        for chip in chips
        if chip
    )

    meta_entries: List[str] = []
    for key, value in source.items():
        if key in {
            text_column,
            "Description",
            "ProductName",
            "ProductBrand",
            "Price (INR)",
            "DescriptionVector",
            "source",
            "indexed_at",
        }:
            continue
        meta_entries.append(f"{key}: {value}")
    meta_html = ""
    if meta_entries:
        meta_html = (
            '<div class="result-meta-extra">'
            + " • ".join(html.escape(entry) for entry in meta_entries)
            + "</div>"
        )

    body_segments: List[str] = []
    if primary_snippet:
        body_segments.append(
            f'<p class="result-text">{html.escape(primary_snippet)}</p>'
        )
    if description_snippet:
        body_segments.append(
            f'<p class="result-subtext">{html.escape(description_snippet)}</p>'
        )

    card_html = textwrap.dedent(
        f"""\
        <div class="result-card">
          <div class="result-tag">Result</div>
          <div class="result-title">{html.escape(title)}</div>
          {''.join(body_segments)}
          <div class="result-chip-row">{chip_html}</div>
          {meta_html}
        </div>
        """
    )
    st.markdown(card_html, unsafe_allow_html=True)

    if primary_text and primary_snippet != " ".join(str(primary_text).split()):
        with st.expander("View full matched text"):
            st.write(primary_text)


def render_dataset_manager(
    es: Elasticsearch,
    settings: Dict[str, Any],
    model,
) -> None:
    st.sidebar.header("Dataset Manager")
    data_dir = settings["app"]["data_dir"]
    st.sidebar.caption(f"Data directory: `{data_dir}`")
    message_area = st.sidebar.empty()

    danger_col1, danger_col2 = st.sidebar.columns(2, gap="small")
    with danger_col1:
        if st.button("Clear index", type="secondary", key="clear_index_button"):
            if st.sidebar.checkbox("Confirm clear all documents", key="confirm_clear_index"):
                with st.spinner("Clearing all documents from index..."):
                    try:
                        clear_entire_index(settings, es=es)
                        message_area.warning("Index cleared. All documents removed.")
                    except Exception as exc:
                        message_area.error(f"Failed to clear index: {exc}")

    if st.sidebar.button("Scan data folder for new CSV files", key="scan_data_dir_button"):
        with st.spinner("Scanning data directory..."):
            try:
                report = scan_data_dir(settings, es=es, model=model)
                _render_scan_report(report, message_area)
            except Exception as exc:
                message_area.error(f"Failed to scan data directory: {exc}")

    if st.sidebar.button("Reindex all datasets", key="force_reindex_all_button"):
        with st.spinner("Reindexing all datasets..."):
            try:
                report = scan_data_dir(settings, es=es, model=model, force=True)
                _render_scan_report(report, message_area)
            except Exception as exc:
                message_area.error(f"Reindex failed: {exc}")

    with st.sidebar.expander("Indexed datasets", expanded=True):
        with st.spinner("Loading dataset metadata..."):
            datasets_payload = list_indexed_datasets(settings, es=es, refresh_counts=True)
        datasets = datasets_payload.get("datasets", [])
        if not datasets:
            st.caption(
                "No CSV datasets indexed yet. Place CSV files in the data directory and use the scan button above."
            )
        else:
            for dataset in datasets:
                name = dataset["name"]
                status = dataset.get("status", "ok")
                doc_count = dataset.get("document_count")
                last_index = dataset.get("last_index_count")
                indexed_at = _format_timestamp(dataset.get("indexed_at"))

                info_parts: List[str] = []
                if doc_count is not None:
                    info_parts.append(f"{doc_count:,} docs in index")
                if last_index is not None:
                    info_parts.append(f"{last_index:,} rows indexed last run")
                if indexed_at:
                    info_parts.append(f"Indexed {indexed_at}")
                if status != "ok":
                    info_parts.append(f"Status: {status}")

                st.markdown(f"**{name}**")
                if info_parts:
                    st.caption(" | ".join(info_parts))
                if dataset.get("status") == "error":
                    st.warning(dataset.get("error", "Dataset failed to index."))
                if not dataset.get("exists_on_disk", True):
                    st.warning("Source file missing from disk.")

                action_cols = st.columns(2, gap="small")
                with action_cols[0]:
                    if st.button("Reindex", key=f"dataset_reindex_{name}"):
                        with st.spinner(f"Reindexing {name}..."):
                            try:
                                report = scan_data_dir(
                                    settings,
                                    es=es,
                                    model=model,
                                    files=[name],
                                    force=True,
                                )
                                _render_scan_report(report, message_area)
                            except Exception as exc:
                                message_area.error(f"Failed to reindex {name}: {exc}")
                        st.rerun()
                with action_cols[1]:
                    if st.button("Delete", key=f"dataset_delete_{name}"):
                        with st.spinner(f"Removing {name} from index..."):
                            try:
                                delete_dataset(settings, name, es=es, refresh_registry=True)
                                message_area.info(f"Removed documents sourced from `{name}`.")
                            except Exception as exc:
                                message_area.error(f"Failed to delete dataset {name}: {exc}")
                        st.experimental_rerun()
                st.divider()

    st.sidebar.divider()
    st.sidebar.subheader("Upload CSV")
    uploaded_file = st.sidebar.file_uploader("Upload CSV", type=["csv"], key="uploaded_dataset")
    if uploaded_file is not None:
        try:
            encoding_option = st.sidebar.selectbox(
                "Encoding",
                ["auto", *_UPLOAD_ENCODINGS],
                key="uploaded_encoding_option",
                help="If your file contains special characters and fails to load, try selecting a different encoding.",
            )
            df, used_encoding = _read_uploaded_csv(uploaded_file, encoding_option)
        except Exception as exc:
            message_area.error(f"Unable to read CSV: {exc}")
            df = None
        if df is not None:
            columns = list(df.columns)
            if not columns:
                st.sidebar.warning("The uploaded file has no columns.")
            else:
                default_text_col = settings["app"]["text_column"]
                default_idx = columns.index(default_text_col) if default_text_col in columns else 0
                text_column = st.sidebar.selectbox(
                    "Text column",
                    columns,
                    index=default_idx,
                    key="uploaded_text_column",
                )

                id_options = ["<none>"] + columns
                default_id = settings["app"].get("id_column")
                default_id_idx = id_options.index(default_id) if default_id and default_id in id_options else 0
                id_column_selected = st.sidebar.selectbox(
                    "ID column (optional)",
                    id_options,
                    index=default_id_idx,
                    key="uploaded_id_column",
                )
                id_column = None if id_column_selected == "<none>" else id_column_selected

                include_candidates = [col for col in columns if col not in {text_column, id_column}]
                default_include = [col for col in settings["app"].get("include_columns", []) if col in include_candidates]
                include_columns = st.sidebar.multiselect(
                    "Additional fields to store",
                    include_candidates,
                    default=default_include,
                    key="uploaded_include_columns",
                )

                persist_to_data_dir = st.sidebar.checkbox("Save a copy to data directory", value=False)

                st.sidebar.caption(f"Rows detected: {len(df):,}")
                if st.sidebar.button("Index uploaded dataset", key="index_uploaded_button"):
                    source_name = f"upload:{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
                    try:
                        result = index_dataframe(
                            df,
                            settings,
                            es=es,
                            model=model,
                            text_column=text_column,
                            id_column=id_column,
                            include_columns=include_columns,
                            source_name=source_name,
                        )
                        message_area.success(
                            f"Indexed {result['indexed']} records from upload `{source_name}` "
                            f"(encoding: {used_encoding})."
                        )
                        if persist_to_data_dir:
                            dest_path = data_dir / f"{source_name}.csv"
                            df.to_csv(dest_path, index=False, encoding=used_encoding)
                            message_area.info(
                                f"Saved uploaded dataset to `{dest_path.name}` using {used_encoding}. "
                                "Re-run scan to index it persistently."
                            )
                    except Exception as exc:
                        message_area.error(f"Failed to index dataset: {exc}")


def main() -> None:
    settings = get_settings()
    settings_signature = _settings_signature(settings)

    es = get_cached_es(settings_signature)
    
    if es is None:
        st.error("⚠️ **Cannot connect to Elasticsearch**")
        st.markdown("""
        **Possible issues:**
        1. Elasticsearch is not running - Start your Elasticsearch service
        2. Incorrect host/port - Check `config.yaml` or environment variables
        3. Wrong credentials - Verify username/password
        4. Certificate path incorrect - Check `ca_cert_path` setting
        
        **Current configuration:**
        """)
        es_cfg = settings["elasticsearch"]
        st.code(f"""
Host: {es_cfg.get('host', 'Not set')}
Username: {es_cfg.get('username', 'Not set')}
CA Cert: {es_cfg.get('ca_cert_path', 'Not set')}
        """)
        st.info("💡 **Tip:** Update `config.yaml` or set environment variables, then refresh this page.")
        st.stop()
    
    if not _ping_elasticsearch(es):
        st.error("Elasticsearch ping failed. The connection was established but the cluster is not responding.")
        st.stop()

    model = get_cached_model(settings["app"]["model_name"])

    st.title("Semantic Product Search")
    st.caption(
        "Enter a natural language description or keywords to find the most relevant products "
        "using vector similarity powered by Sentence Transformers and Elasticsearch."
    )

    render_dataset_manager(es, settings, model)

    metrics_col, model_col = st.columns(2)
    try:
        doc_count = es.count(index=settings["app"]["index_name"]) or {}
        metrics_col.metric("Indexed documents", f"{doc_count.get('count', 0):,}")
    except Exception:
        metrics_col.metric("Indexed documents", "–")
    model_col.metric("Embedding model", settings["app"]["model_name"])

    with st.expander("Connection details", expanded=False):
        es_cfg = settings["elasticsearch"]
        st.write({
            "Host": es_cfg.get("host"),
            "Username": es_cfg.get("username"),
            "Index": settings["app"]["index_name"],
            "Data directory": str(settings["app"]["data_dir"]),
        })

    query = st.text_input(
        "What are you looking for?",
        placeholder="e.g. red summer dress for women",
        key="query_input",
    )
    top_k = st.slider("Number of results", min_value=1, max_value=30, value=10, step=1)

    if st.button("Search", type="primary"):
        if not query.strip():
            st.warning("Please enter a search query.")
        else:
            # Simple modifier carry-over: if last query had useful qualifiers and the current
            # query is short (likely a category), augment it to preserve user intent

            # Update modifiers memory

            with st.spinner("Searching for relevant products..."):
                try:
                    query_clean = query.strip()
                    hits = perform_search(query_clean, es, settings, model, top_k=top_k)

                except Exception as exc:
                    st.error(f"Search query failed: {exc}")
                    hits = None
            if hits is not None:
                if not hits:
                    st.info(f"No results found for '{query_clean}'.")
                else:
                    st.subheader(f"Search results for '{query_clean}'")
                    st.caption(f"Showing top {len(hits)} of {top_k} requested matches.")
                    for hit in hits:
                        render_result(hit, settings["app"]["text_column"])


if __name__ == "__main__":
    main()
