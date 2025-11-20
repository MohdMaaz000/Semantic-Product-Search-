import json
import logging
import os
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import yaml
from dotenv import load_dotenv
from elasticsearch import Elasticsearch
from elasticsearch.helpers import bulk
from sentence_transformers import SentenceTransformer

from indexMapping import indexMapping

load_dotenv()

DEFAULT_CONFIG_PATH = Path(os.getenv("APP_CONFIG_PATH", "config.yaml"))
_REGISTRY_FILENAME = ".index_registry.json"
_REGISTRY_VERSION = 3
_MODEL_CACHE: Dict[str, SentenceTransformer] = {}
_DEFAULT_ENCODINGS = ("utf-8", "utf-8-sig", "latin1")

logger = logging.getLogger(__name__)
if not logger.handlers:
    logging.basicConfig(
        level=os.getenv("APP_LOG_LEVEL", "INFO"),
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )


def load_settings(config_path: Optional[Path | str] = None) -> Dict[str, Any]:
    """Load configuration from YAML and environment variables."""

    if config_path is None:
        config_path = DEFAULT_CONFIG_PATH
    config_path = Path(config_path)

    raw_config: Dict[str, Any] = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as fh:
            raw_config = yaml.safe_load(fh) or {}

    app_cfg = raw_config.get("app", {})
    es_cfg = raw_config.get("elasticsearch", {})

    settings: Dict[str, Any] = {
        "app": {
            "index_name": app_cfg.get("index_name", "all_products"),
            "model_name": app_cfg.get("model_name", "sentence-transformers/all-mpnet-base-v2"),
            "data_dir": app_cfg.get("data_dir", "data"),
            "text_column": app_cfg.get("text_column", "Description"),
            "id_column": app_cfg.get("id_column"),
            "include_columns": app_cfg.get("include_columns", []),
            "fallback_text_columns": app_cfg.get(
                "fallback_text_columns",
                ["ProductName", "ProductBrand", "Gender"],
            ),
            "refresh_after_index": app_cfg.get("refresh_after_index", True),
        },
        "elasticsearch": {
            "host": es_cfg.get("host", "https://localhost:9200"),
            "username": es_cfg.get("username", "elastic"),
            "password": es_cfg.get("password", "G=cCQiAZ3cba9pfF3auU"),
            "ca_cert_path": es_cfg.get("ca_cert_path", ""),
        },
    }

    # Environment overrides
    settings["app"]["index_name"] = os.getenv("ES_INDEX_NAME", settings["app"]["index_name"])
    settings["app"]["model_name"] = os.getenv("MODEL_NAME", settings["app"]["model_name"])
    settings["app"]["data_dir"] = os.getenv("DATA_DIR", settings["app"]["data_dir"])
    settings["app"]["text_column"] = os.getenv("TEXT_COLUMN", settings["app"]["text_column"])
    settings["app"]["id_column"] = os.getenv("ID_COLUMN", settings["app"].get("id_column"))

    include_columns_env = os.getenv("INCLUDE_COLUMNS")
    if include_columns_env is not None:
        env_cols = [col.strip() for col in include_columns_env.split(",") if col.strip()]
        settings["app"]["include_columns"] = env_cols

    fallback_columns_env = os.getenv("FALLBACK_TEXT_COLUMNS")
    if fallback_columns_env is not None:
        fallback_cols = [col.strip() for col in fallback_columns_env.split(",") if col.strip()]
        if fallback_cols:
            settings["app"]["fallback_text_columns"] = fallback_cols

    refresh_after_index_env = os.getenv("REFRESH_AFTER_INDEX")
    if refresh_after_index_env is not None:
        settings["app"]["refresh_after_index"] = refresh_after_index_env.strip().lower() not in {
            "0",
            "false",
            "no",
        }

    include_columns_cfg = settings["app"].get("include_columns", [])
    if isinstance(include_columns_cfg, str):
        include_columns_cfg = [col.strip() for col in include_columns_cfg.split(",") if col.strip()]
    settings["app"]["include_columns"] = include_columns_cfg

    settings["elasticsearch"]["host"] = os.getenv("ES_HOST", settings["elasticsearch"]["host"])
    settings["elasticsearch"]["username"] = os.getenv("ES_USERNAME", settings["elasticsearch"]["username"])
    settings["elasticsearch"]["password"] = os.getenv("ES_PASSWORD", settings["elasticsearch"]["password"])
    settings["elasticsearch"]["ca_cert_path"] = os.getenv("ES_CA_CERT", settings["elasticsearch"]["ca_cert_path"])

    data_dir = Path(settings["app"]["data_dir"])
    if not data_dir.is_absolute():
        base_dir = config_path.parent if config_path.exists() else Path.cwd()
        data_dir = (base_dir / data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    settings["app"]["data_dir"] = data_dir

    ca_cert = settings["elasticsearch"]["ca_cert_path"]
    if ca_cert:
        settings["elasticsearch"]["ca_cert_path"] = Path(ca_cert).expanduser().resolve()

    return settings


def get_sentence_model(model_name: str) -> SentenceTransformer:
    if model_name not in _MODEL_CACHE:
        _MODEL_CACHE[model_name] = SentenceTransformer(model_name)
    return _MODEL_CACHE[model_name]


def get_es_client(settings: Dict[str, Any], timeout: int = 5) -> Elasticsearch:
    """Create Elasticsearch client with connection timeout."""
    es_settings = settings["elasticsearch"]
    host = es_settings["host"]
    if not host:
        raise ValueError("Elasticsearch host must be configured")

    basic_auth: Optional[Tuple[str, str]] = None
    if es_settings.get("username"):
        basic_auth = (es_settings["username"], es_settings.get("password", ""))

    es_kwargs: Dict[str, Any] = {
        "hosts": [host],
        "request_timeout": timeout,
        "max_retries": 1,
    }
    if basic_auth:
        es_kwargs["basic_auth"] = basic_auth
    if es_settings.get("ca_cert_path"):
        ca_path = Path(es_settings["ca_cert_path"])
        if not ca_path.exists():
            raise FileNotFoundError(f"CA certificate not found: {ca_path}")
        es_kwargs["ca_certs"] = str(ca_path)

    return Elasticsearch(**es_kwargs)


def ensure_index(es: Elasticsearch, settings: Dict[str, Any]) -> None:
    index_name = settings["app"]["index_name"]
    if not es.indices.exists(index=index_name):
        es.indices.create(index=index_name, mappings=indexMapping)


def _clean_dataframe(
    df: pd.DataFrame,
    text_column: str,
    fallback_text_columns: Optional[List[str]] = None,
) -> pd.DataFrame:
    df = df.copy()
    if text_column not in df.columns:
        df[text_column] = ""

    fallback_text_columns = fallback_text_columns or []
    fallback_text_columns = [
        col for col in fallback_text_columns if col in df.columns and col != text_column
    ]

    def compose_text(row: pd.Series) -> str:
        parts: List[str] = []

        primary = row.get(text_column, "")
        if pd.notna(primary):
            primary_str = str(primary).strip()
            if primary_str:
                parts.append(primary_str)

        for col in fallback_text_columns:
            value = row.get(col, "")
            if pd.isna(value):
                continue
            text = str(value).strip()
            if text:
                parts.append(text)

        cleaned_parts: List[str] = []
        seen: set[str] = set()
        for part in parts:
            signature = part.lower()
            if signature not in seen:
                seen.add(signature)
                cleaned_parts.append(part)

        return " ".join(cleaned_parts).strip()

    df[text_column] = df.apply(compose_text, axis=1)
    df[text_column] = df[text_column].fillna("").astype(str)
    df[text_column] = df[text_column].str.replace(r"\s+", " ", regex=True).str.strip()
    df = df[df[text_column] != ""]
    return df.reset_index(drop=True)


def _validate_columns(df: pd.DataFrame, columns: List[str]) -> List[str]:
    valid_columns = []
    for column in columns:
        if column in df.columns:
            valid_columns.append(column)
    return valid_columns


def _auto_detect_text_column(df: pd.DataFrame, preferred: Optional[str], candidates: Optional[List[str]]) -> Tuple[str, List[str]]:
    """
    Pick a reasonable text column if configured one is missing.
    - Prefer common names: Description, description, about_product, details, Name, name, title
    - Else choose object dtype column with the highest average string length
    Returns (chosen_text_column, fallback_columns_used)
    """
    columns = list(df.columns)
    heuristics = [
        preferred or "",
        "Description",
        "description",
        "about_product",
        "About",
        "about",
        "details",
        "Details",
        "Name",
        "name",
        "title",
        "Title",
        "product_name",
    ]
    for col in heuristics:
        if col and col in columns:
            fallback = [c for c in (candidates or []) if c in columns and c != col]
            return col, fallback

    # Fallback: choose longest average length among object dtype columns
    object_cols = [c for c in columns if df[c].dtype == "object"]
    if not object_cols:
        # As a last resort, pick the first column
        chosen = columns[0]
        fallback = [c for c in (candidates or []) if c in columns and c != chosen]
        return chosen, fallback

    avg_lengths: List[Tuple[str, float]] = []
    for c in object_cols:
        series = df[c].dropna().astype(str).str.len()
        avg = float(series.mean()) if not series.empty else 0.0
        avg_lengths.append((c, avg))
    avg_lengths.sort(key=lambda x: x[1], reverse=True)
    chosen = avg_lengths[0][0]
    fallback = [c for c in (candidates or []) if c in columns and c != chosen]
    return chosen, fallback


def _build_actions(
    df: pd.DataFrame,
    embeddings: List[List[float]],
    settings: Dict[str, Any],
    text_column: str,
    id_column: Optional[str],
    include_columns: List[str],
    source_name: str,
) -> Iterable[Dict[str, Any]]:
    index_name = settings["app"]["index_name"]
    indexed_at = datetime.now(timezone.utc).isoformat()

    for idx, row in df.iterrows():
        document: Dict[str, Any] = {
            text_column: row[text_column],
            "DescriptionVector": embeddings[idx],
            "source": source_name,
            "indexed_at": indexed_at,
        }
        for col in include_columns:
            value = row.get(col)
            if pd.isna(value):
                continue
            document[col] = value.item() if hasattr(value, "item") else value
        action: Dict[str, Any] = {
            "_index": index_name,
            "_source": document,
        }
        if id_column:
            id_value = row.get(id_column)
            if pd.notna(id_value):
                action["_id"] = str(id_value)
        yield action


def index_dataframe(
    df: pd.DataFrame,
    settings: Dict[str, Any],
    es: Optional[Elasticsearch] = None,
    model: Optional[SentenceTransformer] = None,
    text_column: Optional[str] = None,
    id_column: Optional[str] = None,
    include_columns: Optional[List[str]] = None,
    source_name: str = "manual_upload",
    batch_size: int = 64,
    normalize_embeddings: bool = True,
    fallback_text_columns: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if text_column is None:
        text_column = settings["app"]["text_column"]
    if include_columns is None:
        include_columns = settings["app"].get("include_columns", [])
    if fallback_text_columns is None:
        fallback_text_columns = settings["app"].get("fallback_text_columns", [])

    fallback_text_columns = fallback_text_columns or []
    available_fallback = [col for col in fallback_text_columns if col in df.columns]

    if text_column not in df.columns:
        # Auto-detect a reasonable text column for arbitrary CSVs
        text_column, detected_fallback = _auto_detect_text_column(df, text_column, fallback_text_columns)
        # Merge with config fallback columns
        available_fallback = list(dict.fromkeys(available_fallback + detected_fallback))
    
    # Handle ID column: if specified but missing, try to find a suitable ID column
    # or auto-generate one. If id_column is None, auto-generate.
    if id_column and id_column not in df.columns:
        # Try to find an alternative ID column
        potential_id_cols = ['id', 'ID', 'product_id', 'ProductID', 'product_ID', 'Item ID', 'ItemID']
        found_id_col = None
        for col in potential_id_cols:
            if col in df.columns:
                id_column = col
                found_id_col = True
                break
        if not found_id_col:
            # Auto-generate IDs based on row index
            id_column = None

    include_columns = _validate_columns(df, include_columns)
    include_columns = list(dict.fromkeys(include_columns + available_fallback))

    raw_rows = len(df)
    df = _clean_dataframe(df, text_column, available_fallback)
    cleaned_rows = len(df)
    if df.empty:
        return {
            "indexed": 0,
            "skipped": raw_rows,
            "processed": cleaned_rows,
            "source": source_name,
            "info": "No rows contained usable text for indexing.",
        }

    model = model or get_sentence_model(settings["app"]["model_name"])
    es = es or get_es_client(settings)
    ensure_index(es, settings)

    texts = df[text_column].tolist()
    embeddings = model.encode(
        texts,
        batch_size=batch_size,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=normalize_embeddings,
    ).tolist()

    actions = _build_actions(
        df,
        embeddings,
        settings,
        text_column=text_column,
        id_column=id_column,
        include_columns=include_columns,
        source_name=source_name,
    )

    success, errors = bulk(es, actions, raise_on_error=False)
    indexed = success or 0
    skipped = max(cleaned_rows - indexed, 0)
    ensure_refresh = settings["app"].get("refresh_after_index", True)
    if ensure_refresh:
        with suppress(Exception):
            es.indices.refresh(index=settings["app"]["index_name"])

    return {
        "indexed": indexed,
        "skipped": skipped,
        "processed": cleaned_rows,
        "raw_rows": raw_rows,
        "source": source_name,
        "errors": errors,
    }


def _read_csv_with_fallbacks(
    csv_path: Path,
    encoding: Optional[str] = None,
    encodings: Iterable[str] = _DEFAULT_ENCODINGS,
) -> Tuple[pd.DataFrame, str]:
    attempts: List[str] = []
    errors: Dict[str, str] = {}

    candidate_encodings: List[str] = []
    if encoding:
        candidate_encodings.append(encoding)
    for enc in encodings:
        if enc not in candidate_encodings:
            candidate_encodings.append(enc)

    for enc in candidate_encodings:
        attempts.append(enc)
        try:
            df = pd.read_csv(csv_path, encoding=enc)
            return df, enc
        except UnicodeDecodeError as exc:
            errors[enc] = f"UnicodeDecodeError: {exc}"
            continue
        except Exception as exc:
            errors[enc] = f"{exc.__class__.__name__}: {exc}"
            if enc == candidate_encodings[-1]:
                raise
            continue

    error_messages = "; ".join(f"{enc} -> {msg}" for enc, msg in errors.items())
    raise ValueError(
        f"Unable to load CSV '{csv_path.name}'. Tried encodings: {', '.join(attempts)}. Errors: {error_messages}"
    )


def index_csv_file(
    csv_path: Path | str,
    settings: Dict[str, Any],
    es: Optional[Elasticsearch] = None,
    model: Optional[SentenceTransformer] = None,
    text_column: Optional[str] = None,
    id_column: Optional[str] = None,
    include_columns: Optional[List[str]] = None,
    encoding: str = "utf-8",
    source_name: Optional[str] = None,
) -> Dict[str, Any]:
    csv_path = Path(csv_path)
    df, used_encoding = _read_csv_with_fallbacks(csv_path, encoding=encoding)
    result = index_dataframe(
        df,
        settings,
        es=es,
        model=model,
        text_column=text_column,
        id_column=id_column,
        include_columns=include_columns,
        source_name=source_name or csv_path.name,
    )
    result["encoding"] = used_encoding
    return result


def _get_registry_path(data_dir: Path) -> Path:
    return data_dir / _REGISTRY_FILENAME


def _normalise_registry(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    registry: Dict[str, Any] = {}
    if isinstance(raw, dict):
        registry.update(raw)

    files = registry.get("files")
    if isinstance(files, dict):
        normalised: Dict[str, Dict[str, Any]] = {}
        for name, entry in files.items():
            entry_dict: Dict[str, Any]
            if isinstance(entry, dict):
                entry_dict = dict(entry)
            else:
                entry_dict = {"signature": entry}
            entry_dict.setdefault("source", name)
            entry_dict.setdefault("status", "ok")
            normalised[name] = entry_dict
        registry["files"] = normalised
    else:
        registry["files"] = {}

    registry["version"] = _REGISTRY_VERSION
    return registry


def _load_registry(data_dir: Path) -> Dict[str, Any]:
    path = _get_registry_path(data_dir)
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except json.JSONDecodeError as exc:
            logger.warning("Registry file %s is corrupted (%s). Recreating.", path, exc)
            return _normalise_registry(None)
        return _normalise_registry(raw)
    return _normalise_registry(None)


def _save_registry(data_dir: Path, registry: Dict[str, Any]) -> None:
    path = _get_registry_path(data_dir)
    normalised = _normalise_registry(registry)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(normalised, fh, indent=2)


def _file_signature(path: Path) -> str:
    stat = path.stat()
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def scan_data_dir(
    settings: Dict[str, Any],
    es: Optional[Elasticsearch] = None,
    model: Optional[SentenceTransformer] = None,
    text_column: Optional[str] = None,
    id_column: Optional[str] = None,
    include_columns: Optional[List[str]] = None,
    encoding: Optional[str] = None,
    files: Optional[Iterable[str]] = None,
    force: bool = False,
) -> Dict[str, Any]:
    data_dir: Path = settings["app"]["data_dir"]
    registry = _load_registry(data_dir)
    registry_files = registry.setdefault("files", {})

    indexed: List[Dict[str, Any]] = []
    skipped: List[str] = []
    failed: List[Dict[str, Any]] = []

    file_whitelist = {Path(name).name for name in files} if files else None
    target_files = sorted(data_dir.glob("*.csv"))

    effective_text_column = text_column or settings["app"]["text_column"]
    effective_id_column = id_column or settings["app"].get("id_column")
    effective_include_columns = include_columns or settings["app"].get("include_columns", [])

    es_client = es
    if es_client is None:
        es_client = get_es_client(settings)
    if model is None:
        model = get_sentence_model(settings["app"]["model_name"])
    ensure_index(es_client, settings)

    for csv_file in target_files:
        if file_whitelist and csv_file.name not in file_whitelist:
            continue

        signature = _file_signature(csv_file)
        entry = registry_files.get(csv_file.name, {})
        already_indexed = isinstance(entry, dict) and entry.get("signature") == signature and entry.get("status") == "ok"
        if already_indexed and not force:
            skipped.append(csv_file.name)
            continue

        try:
            result = index_csv_file(
                csv_file,
                settings,
                es=es_client,
                model=model,
                text_column=effective_text_column,
                id_column=effective_id_column,
                include_columns=effective_include_columns,
                encoding=encoding,
                source_name=csv_file.name,
            )
            registry_files[csv_file.name] = {
                "signature": signature,
                "status": "ok",
                "indexed_at": datetime.now(timezone.utc).isoformat(),
                "last_index_count": result.get("indexed", 0),
                "raw_rows": result.get("raw_rows"),
                "processed_rows": result.get("processed"),
                "text_column": effective_text_column,
                "id_column": effective_id_column,
                "include_columns": effective_include_columns,
                "encoding": result.get("encoding"),
                "source": csv_file.name,
            }
            indexed.append({"file": csv_file.name, "result": result})
        except Exception as exc:
            logger.exception("Failed to index %s: %s", csv_file.name, exc)
            registry_files[csv_file.name] = {
                "signature": signature,
                "status": "error",
                "error": str(exc),
                "indexed_at": datetime.now(timezone.utc).isoformat(),
                "source": csv_file.name,
            }
            failed.append({"file": csv_file.name, "error": str(exc)})

    _save_registry(data_dir, registry)
    return {"indexed": indexed, "skipped": skipped, "failed": failed}


def _count_documents_for_source(
    es: Elasticsearch,
    index_name: str,
    source_name: str,
) -> Optional[int]:
    try:
        response = es.count(
            index=index_name,
            body={"query": {"term": {"source.keyword": source_name}}},
        )
        return response.get("count", 0)
    except Exception as exc:  # pragma: no cover - defensive logging
        logger.warning("Failed to count documents for %s: %s", source_name, exc)
        return None


def list_indexed_datasets(
    settings: Dict[str, Any],
    es: Optional[Elasticsearch] = None,
    refresh_counts: bool = True,
) -> Dict[str, Any]:
    data_dir: Path = settings["app"]["data_dir"]
    registry = _load_registry(data_dir)
    files_meta: Dict[str, Dict[str, Any]] = registry.get("files", {})

    datasets: List[Dict[str, Any]] = []
    es_client = es
    if refresh_counts:
        es_client = es_client or get_es_client(settings)
        ensure_index(es_client, settings)

    for name in sorted(files_meta.keys()):
        meta = dict(files_meta[name])
        csv_path = data_dir / name
        meta["name"] = name
        meta["exists_on_disk"] = csv_path.exists()

        if refresh_counts and es_client is not None:
            count = _count_documents_for_source(es_client, settings["app"]["index_name"], name)
            meta["document_count"] = count

        datasets.append(meta)

    return {"datasets": datasets, "registry": registry}


def delete_dataset(
    settings: Dict[str, Any],
    source_name: str,
    es: Optional[Elasticsearch] = None,
    refresh_registry: bool = True,
) -> Dict[str, Any]:
    es_client = es or get_es_client(settings)
    ensure_index(es_client, settings)

    timestamp = datetime.now(timezone.utc).isoformat()
    response = es_client.delete_by_query(
        index=settings["app"]["index_name"],
        body={"query": {"term": {"source.keyword": source_name}}},
        conflicts="proceed",
        refresh=settings["app"].get("refresh_after_index", True),
        ignore_unavailable=True,
    )

    data_dir: Path = settings["app"]["data_dir"]
    registry = _load_registry(data_dir)
    entry = registry["files"].setdefault(source_name, {"source": source_name})
    entry.update(
        {
            "status": "deleted",
            "deleted_at": timestamp,
            "last_delete_result": response,
        }
    )
    if refresh_registry:
        _save_registry(data_dir, registry)

    return {"result": response, "registry": registry}


def clear_entire_index(settings: Dict[str, Any], es: Optional[Elasticsearch] = None) -> Dict[str, Any]:
    """
    Remove all documents from the configured index.
    Leaves the index and mappings intact, just clears contents.
    Also resets file registry statuses to 'deleted' for traceability.
    """
    es_client = es or get_es_client(settings)
    ensure_index(es_client, settings)

    result = es_client.delete_by_query(
        index=settings["app"]["index_name"],
        body={"query": {"match_all": {}}},
        conflicts="proceed",
        refresh=settings["app"].get("refresh_after_index", True),
        ignore_unavailable=True,
    )

    # Reset registry
    data_dir: Path = settings["app"]["data_dir"]
    registry = _load_registry(data_dir)
    for name, entry in registry.get("files", {}).items():
        if isinstance(entry, dict):
            entry["status"] = "deleted"
            entry["deleted_at"] = datetime.now(timezone.utc).isoformat()
    _save_registry(data_dir, registry)

    return {"result": result, "registry": registry}
