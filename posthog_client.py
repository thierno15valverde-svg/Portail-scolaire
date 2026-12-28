"""Client PostHog partagé entre le lanceur (streamlit_app.py) et le script de l'application."""

import atexit
import logging
import os

import streamlit as st
from dotenv import load_dotenv
from posthog import Posthog

load_dotenv()


@st.cache_resource(show_spinner=False)
def get_posthog_client() -> Posthog | None:
    """Un seul client PostHog par processus, partagé entre les réexécutions du script."""
    token = os.getenv("POSTHOG_PROJECT_TOKEN", "").strip()
    host = os.getenv("POSTHOG_HOST", "").strip()
    manquantes = [
        nom
        for nom, valeur in (("POSTHOG_PROJECT_TOKEN", token), ("POSTHOG_HOST", host))
        if not valeur
    ]
    if manquantes:
        if os.getenv("ENV", os.getenv("PYTHON_ENV", "development")).lower() != "production":
            for nom in manquantes:
                logging.getLogger(__name__).warning(
                    "%s variable required by PostHog is missing or un-configured, "
                    "this causes events to be silently missed. "
                    "This error stops appearing once %s is configured",
                    nom,
                    nom,
                )
        return None

    client = Posthog(token, host=host, enable_exception_autocapture=True)
    # Attente bornée à la sortie : une panne PostHog ne doit pas retenir le processus.
    atexit.register(client.flush, timeout_seconds=3)
    return client


@st.cache_resource(show_spinner=False)
def get_posthog_logger() -> logging.Logger:
    """Logger réservé à PostHog Logs : seules les lignes qu'on lui confie sont exportées."""
    logger = logging.getLogger("portail_scolaire.posthog")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False

    # La configuration manquante est déjà signalée par get_posthog_client().
    if get_posthog_client() is None:
        logger.addHandler(logging.NullHandler())
        return logger

    try:
        from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
        from opentelemetry.instrumentation.logging.handler import LoggingHandler
        from opentelemetry.sdk.logs import LoggerProvider
        from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.resources import Resource

        host = os.getenv("POSTHOG_HOST", "").strip().rstrip("/")
        token = os.getenv("POSTHOG_PROJECT_TOKEN", "").strip()
        # Envoi par lots en arrière-plan ; le fournisseur vide sa file à l'arrêt du processus.
        provider = LoggerProvider(resource=Resource.create({"service.name": "portail-scolaire"}))
        provider.add_log_record_processor(
            BatchLogRecordProcessor(
                OTLPLogExporter(
                    endpoint=f"{host}/i/v1/logs",
                    headers={"Authorization": f"Bearer {token}"},
                )
            )
        )
        logger.addHandler(LoggingHandler(logger_provider=provider))
    except Exception:
        logger.addHandler(logging.NullHandler())
        logging.getLogger(__name__).warning("Export PostHog Logs indisponible.", exc_info=True)
    return logger
