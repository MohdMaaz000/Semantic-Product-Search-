import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

import typer

from app_backend import (
    ensure_index,
    get_es_client,
    get_sentence_model,
    index_csv_file,
    clear_entire_index,
    load_settings,
    scan_data_dir,
)
from elasticsearch.exceptions import AuthenticationException, ConnectionError, TransportError

app = typer.Typer(help="Management commands for the Semantic Search application.")


def _resolve_config(config: Optional[Path]) -> Path:
    return Path(config or "config.yaml").resolve()


@app.command()
def launch(
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to configuration YAML."),
    app_path: Path = typer.Option(Path("searchApp.py"), help="Path to the Streamlit application."),
) -> None:
    """Launch the Streamlit application with the configured environment."""

    config_path = _resolve_config(config)
    env = os.environ.copy()
    env["APP_CONFIG_PATH"] = str(config_path)

    typer.echo(f"Using configuration: {config_path}")
    cmd = [sys.executable, "-m", "streamlit", "run", str(app_path)]
    typer.echo("Launching Streamlit app...")
    typer.echo(" ".join(cmd))
    subprocess.run(cmd, check=True, env=env)


@app.command()
def ingest(
    csv: Path = typer.Argument(..., exists=True, readable=True, help="CSV file to ingest."),
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to configuration YAML."),
    text_column: Optional[str] = typer.Option(None, help="Column containing text to embed."),
    id_column: Optional[str] = typer.Option(None, help="Optional ID column for Elasticsearch documents."),
    include_columns: Optional[str] = typer.Option(
        None,
        help="Comma separated list of additional columns to include in Elasticsearch documents.",
    ),
) -> None:
    """Ingest a CSV file into Elasticsearch using the configured settings."""

    config_path = _resolve_config(config)
    settings = load_settings(config_path)
    es = get_es_client(settings)
    ensure_index(es, settings)
    model = get_sentence_model(settings["app"]["model_name"])

    include_cols = None
    if include_columns:
        include_cols = [col.strip() for col in include_columns.split(",") if col.strip()]

    result = index_csv_file(
        csv,
        settings,
        es=es,
        model=model,
        text_column=text_column,
        id_column=id_column,
        include_columns=include_cols,
    )

    typer.secho(
        f"Indexed {result['indexed']} records from {csv.name} (skipped {result['skipped']}).",
        fg=typer.colors.GREEN,
    )


@app.command()
def test_connection(
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to configuration YAML."),
) -> None:
    """Test Elasticsearch connection and display configuration."""

    config_path = _resolve_config(config)
    settings = load_settings(config_path)

    es_cfg = settings["elasticsearch"]
    typer.echo("Testing Elasticsearch connection...")
    typer.echo(f"Host: {es_cfg.get('host', 'Not set')}")
    typer.echo(f"Username: {es_cfg.get('username', 'Not set')}")
    typer.echo(f"CA Cert: {es_cfg.get('ca_cert_path', 'Not set')}")

    try:
        es = get_es_client(settings, timeout=10)
        if es.ping():
            typer.secho("✓ Connection successful!", fg=typer.colors.GREEN)
            info = es.info()
            typer.echo(f"Cluster: {info.get('cluster_name', 'Unknown')}")
            typer.echo(f"Version: {info.get('version', {}).get('number', 'Unknown')}")
        else:
            typer.secho("✗ Connection failed: Ping unsuccessful", fg=typer.colors.RED)
    except FileNotFoundError as e:
        typer.secho(f"✗ Certificate file not found: {e}", fg=typer.colors.RED)
    except (ConnectionError, TransportError) as e:
        typer.secho(f"✗ Connection error: {e}", fg=typer.colors.RED)
        typer.echo("\nTroubleshooting:")
        typer.echo("1. Ensure Elasticsearch is running")
        typer.echo("2. Check if host/port is correct")
        typer.echo("3. Verify firewall settings")
    except AuthenticationException as e:
        typer.secho(f"✗ Authentication failed: {e}", fg=typer.colors.RED)
        typer.echo("\nTroubleshooting:")
        typer.echo("1. Verify username and password")
        typer.echo("2. Check if user has required permissions")
    except Exception as e:
        typer.secho(f"✗ Unexpected error: {type(e).__name__}: {e}", fg=typer.colors.RED)


@app.command()
def scan(
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to configuration YAML."),
    text_column: Optional[str] = typer.Option(None, help="Override text column for indexing."),
    id_column: Optional[str] = typer.Option(None, help="Override ID column."),
    include_columns: Optional[str] = typer.Option(
        None,
        help="Comma separated list of additional fields to include when indexing directory CSV files.",
    ),
) -> None:
    """Scan the configured data directory for CSV files and ingest any new or changed datasets."""

    config_path = _resolve_config(config)
    settings = load_settings(config_path)
    es = get_es_client(settings)
    ensure_index(es, settings)
    model = get_sentence_model(settings["app"]["model_name"])

    include_cols = None
    if include_columns:
        include_cols = [col.strip() for col in include_columns.split(",") if col.strip()]

    report = scan_data_dir(
        settings,
        es=es,
        model=model,
        text_column=text_column,
        id_column=id_column,
        include_columns=include_cols,
    )

    indexed_files = report.get("indexed", [])
    skipped_files = report.get("skipped", [])

    if indexed_files:
        typer.secho("Indexed files:", fg=typer.colors.GREEN)
        for item in indexed_files:
            typer.echo(f" • {item['file']} ({item['result']['indexed']} docs)")
    else:
        typer.echo("No new files indexed.")

    if skipped_files:
        typer.secho("Skipped (already indexed):", fg=typer.colors.YELLOW)
        for name in skipped_files:
            typer.echo(f" • {name}")


@app.command()
def clear_index(
    config: Optional[Path] = typer.Option(None, "--config", "-c", help="Path to configuration YAML."),
) -> None:
    """Delete all documents from the configured index (keeps mappings)."""

    config_path = _resolve_config(config)
    settings = load_settings(config_path)
    es = get_es_client(settings)
    ensure_index(es, settings)

    result = clear_entire_index(settings, es=es)
    deleted = result.get("result", {}).get("deleted")
    typer.secho(f"Cleared index '{settings['app']['index_name']}' (deleted {deleted} docs).", fg=typer.colors.RED)


if __name__ == "__main__":
    app()
