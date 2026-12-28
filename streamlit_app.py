"""Point d'entrée : `streamlit run streamlit_app.py`.

Streamlit intercepte lui-même les erreurs du script, donc l'autocapture de PostHog
ne les voit pas. `on_script_error` les lui transmet, à un seul endroit.
"""

import streamlit as st

from posthog_client import get_posthog_client


def signaler_erreur(exc: Exception) -> None:
    """Envoie l'erreur à PostHog ; Streamlit l'affiche ensuite comme d'habitude."""
    posthog_client = get_posthog_client()
    if posthog_client:
        posthog_client.capture_exception(exc)


app = st.App("app4_streamlit.py", on_script_error=signaler_erreur)
