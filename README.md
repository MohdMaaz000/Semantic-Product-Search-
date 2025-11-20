# Semantic Search

Semantic search demo powered by Elasticsearch dense vector retrieval and Sentence Transformers. The app ships with tooling to ingest product datasets manually or automatically and to launch Streamlit with one command.

## Requirements

- Python 3.10+
- Elasticsearch 8.x with vector search enabled
- An HTTPS connection (download the cluster `http_ca.crt` file)

## Quick Start

```powershell
# PowerShell
./run.ps1
```

```bat
:: Command Prompt
run.bat
```

Each launcher will create `.venv/`, install dependencies from `requirements.txt`, and invoke `python manage.py launch`.

To launch manually:

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python manage.py launch
```

## Configuration

Update `config.yaml` or export environment variables before launching.

Key settings:

- `app.index_name` – Elasticsearch index name (default `all_products`)
- `app.model_name` – Hugging Face model (default `sentence-transformers/all-mpnet-base-v2`)
- `app.data_dir` – Local folder scanned for CSV files (`data/`)
- `app.text_column`, `app.id_column`, `app.include_columns` – Column handling for ingestion
- `elasticsearch.*` – Host, credentials, CA certificate

Environment overrides (set via shell or `.env` file):

```
ES_HOST, ES_USERNAME, ES_PASSWORD, ES_CA_CERT,
ES_INDEX_NAME, MODEL_NAME, DATA_DIR,
TEXT_COLUMN, ID_COLUMN, INCLUDE_COLUMNS
```

## Dataset ingestion

The Streamlit sidebar exposes two flows:

- **Manual upload** – drag & drop a CSV, select the text column, optional ID column, and extra fields, then index directly.
- **Automatic expansion** – drop CSV files into `data/` and press “Scan data folder”. A registry file tracks modifications so only new or changed files are re-indexed.

Behind the scenes the app uses `SentenceTransformer` to embed the text column, writes vectors to `DescriptionVector`, and stores additional fields alongside.

### CLI utilities

```powershell
# Test Elasticsearch connection
python manage.py test-connection

# Ingest a CSV file
python manage.py ingest path/to/file.csv --text-column Description --id-column ProductID

# Scan data directory for new files
python manage.py scan

# Launch the app
python manage.py launch --config custom-config.yaml
```

### Troubleshooting Connection Issues

If you see "Connection refused" or similar errors:

1. **Test your connection first:**
   ```powershell
   python manage.py test-connection
   ```

2. **Verify Elasticsearch is running:**
   - Check if the service is started
   - Try accessing `https://localhost:9200` in a browser (you'll need to accept the certificate)

3. **Check your configuration:**
   - Update `config.yaml` with correct values
   - Or set environment variables: `ES_HOST`, `ES_PASSWORD`, `ES_CA_CERT`

4. **Common issues:**
   - **Wrong port**: Default is 9200, but your installation might use a different port
   - **Certificate path**: Use forward slashes on Windows: `C:/path/to/http_ca.crt`
   - **Password**: Make sure `ES_PASSWORD` is set correctly (the original hardcoded password may have expired)

## Notes

- Ensure the target index exists. The app will create it with the mapping in `indexMapping.py` if missing.
- Update `ES_PASSWORD` and `ES_CA_CERT` with your secure values. Avoid keeping secrets in source control.
- The included `myntra_products_catalog.csv` can be used as a starter dataset.

