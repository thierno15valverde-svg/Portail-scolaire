import base64
from contextlib import contextmanager
import hashlib
import hmac
import html
import io
import json
import os
from pathlib import Path
import secrets
import ssl
import time
import unicodedata
import urllib.error
import urllib.request
from uuid import uuid4

import pandas as pd
import streamlit as st
from posthog.contexts import identify_context, new_context
from posthog_client import get_posthog_client, get_posthog_logger

try:
    import certifi
except Exception:  # pragma: no cover
    certifi = None

try:
    from PIL import Image, ImageDraw
except Exception:  # pragma: no cover
    Image = None
    ImageDraw = None

try:
    import psycopg
    from psycopg.types.json import Jsonb
except Exception:  # pragma: no cover
    psycopg = None
    Jsonb = None

APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"
DATA_PATH = APP_DIR / "portal_data.json"
ROSTERS_DIR = APP_DIR / "classes_csv"
UPLOAD_DIR = APP_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

DB_DOC_KEY = "main_portal"
CODE_TTL_SECONDS = 300
DEFAULT_CACHE_TTL = 15.0

SEMESTRES = ["1er semestre", "2ème semestre"]
EVALUATIONS = ["1er devoir", "2ème devoir", "Composition"]
JOURS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi"]
HEURES_COURS = [
    "07:00", "08:00", "09:00", "10:00", "11:00", "12:00",
    "13:00", "14:00", "15:00", "16:00", "17:00", "18:00", "19:00", "20:00",
]
TYPES_INFO = ["Exercice", "Évaluation", "Annulation", "Annonce"]
STATUTS_ELEVE = ["actif", "transfere", "diplome"]
SCHOOL_ROLES = ("Établissement", "Admin")

CLASSES_PAR_CYCLE = {
    "Collège": ["6e", "5e", "4e", "3e"],
    "Lycée": [
        "2nde S", "2nde L", "1ère S1", "TS1",
        "1ère S2", "TS2", "1ère L2", "TL2",
    ],
}
ALL_CLASSES = [c for lst in CLASSES_PAR_CYCLE.values() for c in lst]

MATIERES_BASE = {
    "6e": ["Maths", "PC", "SVT", "HG", "Rédaction", "TSQ", "Dictée", "Informatique", "Anglais", "Espagnol/Arabe"],
    "5e": ["Maths", "PC", "SVT", "HG", "Anglais", "Espagnol/Arabe", "Rédaction", "TSQ", "Dictée", "Informatique"],
    "4e": ["Maths", "PC", "SVT", "HG", "Anglais", "Espagnol/Arabe", "Rédaction", "TSQ", "Dictée", "Informatique"],
    "3e": ["Maths", "PC", "SVT", "HG", "Anglais", "Espagnol/Arabe", "Rédaction", "TSQ", "Dictée", "Informatique"],
    "2nde S": ["Français", "PC", "HG", "Anglais", "Maths", "EPS", "SVT", "Espagnol/Arabe/Allemand/Russe"],
    "2nde L": ["Français", "PC", "HG", "Anglais", "Maths", "EPS", "SVT", "Espagnol/Arabe/Allemand/Russe"],
    "1ère S1": ["Français", "PC", "HG", "Anglais", "Maths", "EPS", "SVT"],
    "TS1": ["Français", "PC", "HG", "Anglais", "Maths", "EPS", "SVT"],
    "1ère S2": ["Maths", "PC", "SVT", "Français", "Anglais", "Espagnol/Arabe/Allemand/Russe", "HG", "EPS"],
    "TS2": ["Maths", "PC", "SVT", "Philosophie", "Anglais", "HG", "Français", "EPS"],
    "1ère L2": ["Français", "PC", "HG", "Anglais", "Maths", "EPS", "SVT", "Espagnol/Arabe/Allemand/Russe"],
    "TL2": ["Français", "PC", "HG", "Anglais", "Maths", "SVT", "Philosophie", "Espagnol/Arabe/Allemand/Russe"],
}

COEFFS_PAR_CLASSE = {
    "6e": {"Maths": 3, "PC": 2, "SVT": 2, "HG": 2, "Rédaction": 2, "TSQ": 1, "Dictée": 1, "Informatique": 1, "Anglais": 2, "Espagnol/Arabe": 1},
    "5e": {"Maths": 3, "PC": 2, "SVT": 2, "HG": 2, "Anglais": 2, "Espagnol/Arabe": 1, "Rédaction": 2, "TSQ": 1, "Dictée": 1, "Informatique": 1},
    "4e": {"Maths": 3, "PC": 2, "SVT": 2, "HG": 2, "Anglais": 2, "Espagnol/Arabe": 1, "Rédaction": 2, "TSQ": 1, "Dictée": 1, "Informatique": 1},
    "3e": {"Maths": 4, "PC": 2, "SVT": 2, "HG": 2, "Anglais": 2, "Espagnol/Arabe": 1, "Rédaction": 2, "TSQ": 1, "Dictée": 1, "Informatique": 1},
    "2nde S": {"Français": 3, "PC": 5, "HG": 2, "Anglais": 2, "Maths": 5, "EPS": 1, "SVT": 4, "Espagnol/Arabe/Allemand/Russe": 1},
    "2nde L": {"Français": 4, "PC": 2, "HG": 3, "Anglais": 3, "Maths": 2, "EPS": 1, "SVT": 2, "Espagnol/Arabe/Allemand/Russe": 2},
    "1ère S1": {"Français": 3, "PC": 5, "HG": 2, "Anglais": 2, "Maths": 5, "EPS": 1, "SVT": 2},
    "TS1": {"Français": 3, "PC": 5, "HG": 2, "Anglais": 2, "Maths": 5, "EPS": 1, "SVT": 2},
    "1ère S2": {"Maths": 5, "PC": 6, "SVT": 6, "Français": 3, "Anglais": 2, "Espagnol/Arabe/Allemand/Russe": 1, "HG": 2, "EPS": 1},
    "TS2": {"Maths": 5, "PC": 6, "SVT": 6, "Philosophie": 2, "Anglais": 2, "HG": 2, "Français": 3, "EPS": 1},
    "1ère L2": {"Français": 4, "PC": 2, "HG": 3, "Anglais": 3, "Maths": 2, "EPS": 1, "SVT": 2, "Espagnol/Arabe/Allemand/Russe": 2},
    "TL2": {"Français": 4, "PC": 2, "HG": 4, "Anglais": 3, "Maths": 2, "SVT": 2, "Philosophie": 5, "Espagnol/Arabe/Allemand/Russe": 2},
}

TOUTES_MATIERES = sorted(
    {m for lst in MATIERES_BASE.values() for m in lst} | {"Arabe", "Philosophie"}
)

DEFAULT_SCHOOL_SETTINGS = {
    "school_name": "Établissement Scolaire",
    "academic_year": "2026-2027",
    "director_title": "Le Proviseur / Directeur",
    "include_conduct_in_avg": False,
    "conduct_coeff": 1,
}

DEFAULT_DATA = {
    "infos": [],
    "official_schedule": {"6e": []},
    "student_schedules": {},
    "personal_grades": {},
    "official_grades": {},
    "users": {},
    "pending_users": {},
    "school_settings": dict(DEFAULT_SCHOOL_SETTINGS),
    "students": {},
    "rosters": {},
    "conduct_logs": {},
    "report_cards": {},
}

PREFIXES_SESSION_A_PURGER = (
    "historique",
    "info_",
    "edt_",
    "notes_",
    "calc_",
    "note_",
    "btn_",
    "adm_",
    "ctx_",
    "rec_",
    "pwd_",
    "off_",
    "vue_",
    "bul_",
    "stu_",
    "cond_",
)


def build_favicon_image(size: int = 128):
    """Dessine un emblème scolaire sans texte en mémoire pour l'onglet navigateur."""
    if Image is None or ImageDraw is None:
        return "🎓"
    img = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.06)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=int(size * 0.22),
        fill=(29, 78, 216, 255),
    )

    book_top = int(size * 0.54)
    book_bot = int(size * 0.78)
    draw.rounded_rectangle(
        [int(size * 0.22), book_top, int(size * 0.78), book_bot],
        radius=int(size * 0.06),
        fill=(255, 255, 255, 255),
    )
    draw.line(
        [(size // 2, book_top), (size // 2, book_bot)],
        fill=(15, 23, 42, 255),
        width=max(2, size // 32),
    )

    cx, cy = size // 2, int(size * 0.40)
    dx, dy = int(size * 0.30), int(size * 0.14)
    draw.polygon(
        [(cx, cy - dy), (cx + dx, cy), (cx, cy + dy), (cx - dx, cy)],
        fill=(56, 189, 248, 255),
    )

    draw.ellipse(
        [int(size * 0.68), int(size * 0.52), int(size * 0.78), int(size * 0.62)],
        fill=(250, 204, 21, 255),
    )
    return img


def resolve_logo_path() -> Path | None:
    candidats = [
        ASSETS_DIR / "logo_portail.png",
        ASSETS_DIR / "logo_portail.jpg",
        ASSETS_DIR / "logo_portail.jpeg",
        ASSETS_DIR / "logo_portail.webp",
        APP_DIR / "logo_portail.png",
    ]
    for p in candidats:
        if p.exists() and p.is_file():
            return p
    return None


def pil_to_data_uri(img) -> str | None:
    if Image is None or not isinstance(img, Image.Image):
        return None
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


FAVICON_IMG = build_favicon_image(128)
LOGO_FILE = resolve_logo_path()

st.set_page_config(
    page_title="Portail scolaire",
    page_icon=FAVICON_IMG,
    layout="wide",
)

st.markdown(
    """
    <style>
    :root {
        --ps-primary: #1d4ed8;
        --ps-primary-dark: #1e40af;
        --ps-accent: #0ea5e9;
        --ps-bg-soft: #eff6ff;
        --ps-border: #bfdbfe;
    }
    [data-testid="stSidebar"] {display: none;}
    [data-testid="stHeader"] {
        height: 2.5rem;
        background: transparent;
    }
    [data-testid="stMainBlockContainer"] {
        padding-top: 3rem;
        padding-bottom: 1.5rem;
        max-width: 1480px;
    }
    .ps-card {
        background: #f8fafc;
        color: #0f172a;
        border: 1px solid #e2e8f0;
        border-left: 4px solid #1d4ed8;
        border-radius: 10px;
        padding: 0.85rem 1rem;
        margin-bottom: 0.7rem;
    }
    .ps-auth-kicker {
        color: #1d4ed8;
        font-size: 12.5px;
        font-weight: 800;
        letter-spacing: 1.2px;
        margin: 0 0 6px;
    }
    .ps-auth-title {
        font-size: 32px;
        line-height: 1.15;
        color: #0f172a;
        font-weight: 800;
        margin: 0 0 12px;
    }
    .stButton > button[kind="primary"] {
        background-color: #1d4ed8;
        border-color: #1d4ed8;
        color: #ffffff;
        min-height: 44px;
        border-radius: 11px;
        font-weight: 700;
    }
    .stButton > button[kind="primary"]:hover {
        background-color: #1e40af;
        border-color: #1e40af;
    }
    div[data-testid="stHorizontalBlock"] .stButton > button {
        white-space: nowrap;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def purger_etat_role() -> None:
    for cle in list(st.session_state.keys()):
        if cle == "current_user" or cle.startswith(PREFIXES_SESSION_A_PURGER):
            st.session_state.pop(cle, None)
    st.session_state["historique"] = {s: {} for s in SEMESTRES}


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000
    ).hex()
    return salt, digest


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    _, actual = hash_password(password, salt)
    return hmac.compare_digest(actual, expected_hash)


def normalize_username(raw: str) -> str:
    cleaned = "".join(
        ch if (ch.isalnum() or ch in ("_", "-", ".")) else "_"
        for ch in (raw or "").strip().lower()
    )
    return cleaned.strip("_.")


def _nettoyer_jeton_matricule(texte: str) -> str:
    norm = unicodedata.normalize("NFKD", texte or "")
    ascii_txt = "".join(ch for ch in norm if not unicodedata.combining(ch))
    jeton = "".join(ch for ch in ascii_txt if ch.isalpha())
    return jeton.capitalize()


def extraire_jour_naissance(date_naissance: str) -> str:
    s = (date_naissance or "").strip()
    if not s:
        return "00"
    if "-" in s:
        parts = s.split("-")
        candidat = parts[-1] if len(parts[-1]) <= 2 else parts[0]
    elif "/" in s:
        parts = s.split("/")
        candidat = parts[0]
    else:
        candidat = "".join(ch for ch in s if ch.isdigit())
    digits = "".join(ch for ch in candidat if ch.isdigit())
    if not digits:
        return "00"
    jour = int(digits) % 100
    return f"{jour:02d}"


def generer_matricule_eleve(
    nom: str, prenom: str, date_naissance: str, existants: set[str] | None = None
) -> str:
    nom_clean = _nettoyer_jeton_matricule(nom) or "Eleve"
    prenom_premier = (prenom or "").strip().split()[0] if (prenom or "").strip() else "Prenom"
    prenom_clean = _nettoyer_jeton_matricule(prenom_premier) or "Prenom"
    jour = extraire_jour_naissance(date_naissance)

    base = f"{nom_clean}.{prenom_clean}{jour}"
    deja = {x.lower() for x in (existants or set())}
    if base.lower() not in deja:
        return base

    idx = 2
    while f"{base}-{idx}".lower() in deja:
        idx += 1
    return f"{base}-{idx}"


def _build_ssl_context() -> ssl.SSLContext:
    if certifi is not None:
        try:
            return ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
    return ssl.create_default_context()


def _get_mail_api_config() -> dict:
    cfg = {}
    try:
        if "mail_api" in st.secrets:
            cfg = dict(st.secrets["mail_api"])
    except Exception:
        cfg = {}

    return {
        "provider": str(cfg.get("provider") or os.getenv("MAIL_PROVIDER", "brevo")).strip().lower(),
        "api_key": str(cfg.get("api_key") or os.getenv("MAIL_API_KEY", "")).strip(),
        "from_addr": str(cfg.get("from_addr") or os.getenv("MAIL_FROM", "")).strip(),
    }


def envoyer_code_verification(
    destinataires: list[str], code: str, objet: str = "Code de vérification"
) -> tuple[bool, str]:
    cfg = _get_mail_api_config()
    emails = [e.strip().lower() for e in destinataires if e and "@" in e]
    api_key = cfg["api_key"]
    from_raw = cfg["from_addr"]
    provider = cfg["provider"]

    if not api_key or not from_raw:
        return False, "Clé API ou expéditeur manquant ([mail_api] / MAIL_API_KEY / MAIL_FROM)."
    if not emails:
        return False, "Aucun e-mail destinataire valide."

    texte = f"Code de vérification : {code}\nValide pendant 5 minutes.\n\nPortail scolaire"

    if provider == "brevo":
        if "<" in from_raw and ">" in from_raw:
            sender_name = from_raw.split("<", 1)[0].strip().strip('"') or "Portail scolaire"
            sender_email = from_raw.split("<", 1)[1].split(">", 1)[0].strip()
        else:
            sender_name = "Portail scolaire"
            sender_email = from_raw.strip()

        url = "https://api.brevo.com/v3/smtp/email"
        payload = {
            "sender": {"name": sender_name, "email": sender_email},
            "to": [{"email": addr} for addr in emails],
            "subject": f"{objet} — Portail scolaire",
            "textContent": texte,
        }
        headers = {
            "api-key": api_key,
            "Content-Type": "application/json",
            "accept": "application/json",
        }
    else:
        url = "https://api.resend.com/emails"
        payload = {
            "from": from_raw,
            "to": emails,
            "subject": f"{objet} — Portail scolaire",
            "text": texte,
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    ctx = _build_ssl_context()
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            if 200 <= resp.status < 300:
                return True, "OK"
            return False, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        return False, f"{provider.upper()} HTTP {exc.code} : {detail}"
    except Exception as exc:
        return False, f"Erreur réseau : {exc}"


def sauvegarder_media(uploaded_file, prefix: str, ext_defaut: str) -> str | None:
    if uploaded_file is None:
        return None
    ext = Path(uploaded_file.name).suffix.lower() if getattr(uploaded_file, "name", "") else ext_defaut
    cible = UPLOAD_DIR / f"{prefix}{ext}"
    cible.write_bytes(uploaded_file.getvalue())
    return str(cible)


def ensure_school_structures(data: dict) -> None:
    data.setdefault("school_settings", dict(DEFAULT_SCHOOL_SETTINGS))
    for k, v in DEFAULT_SCHOOL_SETTINGS.items():
        data["school_settings"].setdefault(k, v)
    data.setdefault("students", {})
    data.setdefault("rosters", {})
    data.setdefault("conduct_logs", {})
    data.setdefault("report_cards", {})


def _get_school_admin_config() -> tuple[str, str, str]:
    cfg = {}
    try:
        if "school_admin" in st.secrets:
            cfg = dict(st.secrets["school_admin"])
    except Exception:
        cfg = {}
    user = normalize_username(str(cfg.get("username") or os.getenv("SCHOOL_ADMIN_USER", "etablissement")))
    email = str(cfg.get("email") or os.getenv("SCHOOL_ADMIN_EMAIL", "direction@ecole.local")).strip().lower()
    password = str(cfg.get("password") or os.getenv("SCHOOL_ADMIN_PASS", "")).strip()
    return user, email, password


def _get_database_url() -> str:
    try:
        if "database" in st.secrets:
            url = str(st.secrets["database"].get("url", "")).strip()
            if url:
                return url
    except Exception:
        pass
    return str(os.getenv("DATABASE_URL", "")).strip()


def _db_connect(db_url: str):
    if psycopg is None:
        raise RuntimeError("psycopg n'est pas installé.")
    return psycopg.connect(db_url, connect_timeout=10, prepare_threshold=None)


def _init_db_if_needed(db_url: str) -> None:
    with _db_connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                create table if not exists public.portal_state (
                    doc_key text primary key,
                    payload jsonb not null default '{}'::jsonb,
                    updated_at timestamptz not null default now()
                );
                """
            )
        conn.commit()


@st.cache_resource(show_spinner=False)
def _init_db_once(db_url: str) -> bool:
    _init_db_if_needed(db_url)
    return True


def distinct_id_utilisateur(username: str) -> str:
    """Identifiant PostHog stable et pseudonyme, dérivé de la clé du compte."""
    return hashlib.sha256(f"portail-scolaire:{username}".encode("utf-8")).hexdigest()


@contextmanager
def contexte_utilisateur(username: str):
    """Attribue à l'utilisateur les événements et les erreurs émis dans le bloc."""
    client = get_posthog_client()
    if client is None:
        yield
        return
    with new_context(fresh=True, client=client):
        identify_context(distinct_id_utilisateur(username))
        yield


def definir_proprietes_personne(username: str, user_rec: dict) -> None:
    client = get_posthog_client()
    if client is None:
        return
    role = user_rec.get("role", "Élève")
    proprietes = {"role": role}
    # Les élèves pouvant être mineurs, ni leur nom d'utilisateur ni leur e-mail ne sont envoyés.
    if role != "Élève":
        proprietes["username"] = username
        if user_rec.get("email"):
            proprietes["email"] = user_rec["email"]
    with contexte_utilisateur(username):
        client.set(properties=proprietes)


def _normalize_data_dict(raw: dict | None) -> dict:
    data = json.loads(json.dumps(DEFAULT_DATA))
    if isinstance(raw, dict):
        for k, v in raw.items():
            data[k] = v
    ensure_school_structures(data)
    return data


def ensure_school_account(data: dict, persist: bool = False) -> bool:
    users = data.setdefault("users", {})
    school_user, school_email, school_pass = _get_school_admin_config()
    if school_user and school_user not in users and school_pass:
        salt, pwd_hash = hash_password(school_pass)
        users[school_user] = {
            "email": school_email,
            "recovery_email": "",
            "role": "Établissement",
            "eleve_id": "",
            "matiere": "",
            "classes": list(ALL_CLASSES),
            "jours_cours": list(JOURS),
            "salt": salt,
            "password_hash": pwd_hash,
            "verified": True,
            "reset_code": None,
            "reset_expires_at": 0,
        }
        if persist:
            save_data(data)
        return True
    return False


def save_data(data: dict) -> None:
    ensure_school_structures(data)
    db_url = _get_database_url()
    if not db_url or psycopg is None or Jsonb is None:
        DATA_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        st.session_state["portal_data_cache"] = data
        st.session_state["portal_data_ts"] = time.time()
        return

    _init_db_once(db_url)
    with _db_connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.portal_state (doc_key, payload, updated_at)
                values (%s, %s, now())
                on conflict (doc_key) do update
                set payload = excluded.payload,
                    updated_at = now();
                """,
                (DB_DOC_KEY, Jsonb(data)),
            )
        conn.commit()
    st.session_state["portal_data_cache"] = data
    st.session_state["portal_data_ts"] = time.time()


def load_data(force_refresh: bool = False, ttl_seconds: float = DEFAULT_CACHE_TTL) -> dict:
    cached = st.session_state.get("portal_data_cache")
    cached_ts = float(st.session_state.get("portal_data_ts", 0.0))
    if not force_refresh and isinstance(cached, dict) and (time.time() - cached_ts) < ttl_seconds:
        return cached

    db_url = _get_database_url()
    if not db_url or psycopg is None:
        if not DATA_PATH.exists():
            DATA_PATH.write_text(
                json.dumps(DEFAULT_DATA, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        raw = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        data = _normalize_data_dict(raw)
        ensure_school_account(data, persist=True)
        st.session_state["portal_data_cache"] = data
        st.session_state["portal_data_ts"] = time.time()
        return data

    try:
        _init_db_once(db_url)
        with _db_connect(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "select payload from public.portal_state where doc_key = %s",
                    (DB_DOC_KEY,),
                )
                row = cur.fetchone()

        if row is None:
            data = _normalize_data_dict(DEFAULT_DATA)
            ensure_school_account(data, persist=False)
            save_data(data)
        else:
            data = _normalize_data_dict(row[0])
            if ensure_school_account(data, persist=False):
                save_data(data)

        st.session_state["portal_data_cache"] = data
        st.session_state["portal_data_ts"] = time.time()
        return data
    except Exception as exc:
        client = get_posthog_client()
        if client:
            client.capture_exception(exc)
        get_posthog_logger().warning(
            "Base PostgreSQL inaccessible, repli local",
            extra={"error_type": type(exc).__name__},
        )
        st.warning(f"Base PostgreSQL temporairement inaccessible ({exc}). Repli local.")
        if DATA_PATH.exists():
            data = _normalize_data_dict(json.loads(DATA_PATH.read_text(encoding="utf-8")))
        else:
            data = _normalize_data_dict(DEFAULT_DATA)
        ensure_school_account(data, persist=False)
        return data


def normaliser_cours(raw) -> list[dict]:
    if isinstance(raw, dict):
        return [
            {
                "id": uuid4().hex[:8],
                "jour": jour,
                "heure_debut": "08:00",
                "heure_fin": "10:00",
                "cours": texte,
                "matiere": "",
                "salle": "",
            }
            for jour, texte in raw.items()
            if texte
        ]
    return list(raw) if isinstance(raw, list) else []


def construire_grille_edt(liste_cours: list[dict], jours: list[str]) -> pd.DataFrame:
    colonnes_set = {
        f"{c.get('heure_debut', '')} - {c.get('heure_fin', '')}"
        for c in liste_cours
        if c.get("heure_debut") and c.get("heure_fin")
    }
    colonnes = sorted(colonnes_set) if colonnes_set else ["08:00 - 10:00", "10:00 - 12:00", "14:00 - 16:00"]
    grille = {j: {col: "" for col in colonnes} for j in jours}
    for c in liste_cours:
        jour = c.get("jour")
        col = f"{c.get('heure_debut', '')} - {c.get('heure_fin', '')}"
        if jour in grille and col in grille[jour]:
            texte = c.get("cours") or c.get("activite", "")
            if c.get("salle"):
                texte = f"{texte} ({c['salle']})"
            grille[jour][col] = f"{grille[jour][col]} / {texte}" if grille[jour][col] else texte
    df = pd.DataFrame.from_dict(grille, orient="index")[colonnes]
    df.index.name = "Jour"
    return df


def cours_appartient_au_prof(cours_item: dict, user_rec: dict, classe_edt: str) -> bool:
    matiere_prof = (user_rec.get("matiere") or "").strip().lower()
    jours_prof = set(user_rec.get("jours_cours") or [])
    classes_prof = set(user_rec.get("classes") or [])

    if classes_prof and classe_edt not in classes_prof:
        return False
    if jours_prof and cours_item.get("jour") not in jours_prof:
        return False

    matiere_cours = (cours_item.get("matiere") or "").strip().lower()
    if matiere_prof and matiere_cours:
        return matiere_prof == matiere_cours

    texte = (cours_item.get("cours") or cours_item.get("activite") or "").lower()
    return not matiere_prof or matiere_prof in texte


def calculer_moyenne_ponderee(notes: dict[str, float], classe: str) -> float:
    coeffs = COEFFS_PAR_CLASSE.get(classe, {m: 1 for m in notes})
    total_pts = sum(notes[m] * coeffs.get(m, 1) for m in notes)
    total_coeff = sum(coeffs.get(m, 1) for m in notes)
    return total_pts / total_coeff if total_coeff > 0 else 0.0


def calculer_semestre(hist_semestre: dict) -> tuple[float | None, str]:
    d1 = hist_semestre.get("1er devoir")
    d2 = hist_semestre.get("2ème devoir")
    compo = hist_semestre.get("Composition")
    if d1 is not None and d2 is not None and compo is not None:
        return ((d1 + d2) / 2 + compo) / 2, "Formule complète"
    if d1 is not None and d2 is not None:
        return (d1 + d2) / 2, "Aperçu (2 devoirs)"
    vals = [v for v in (d1, d2, compo) if v is not None]
    return (sum(vals) / len(vals), "Aperçu partiel") if vals else (None, "Aucune note")


def enregistrer_moyenne_historique(
    data: dict,
    user_id: str,
    semestre: str,
    evaluation: str,
    classe: str,
    notes: dict[str, float],
    moyenne: float,
) -> None:
    st.session_state.setdefault("historique", {s: {} for s in SEMESTRES})
    st.session_state["historique"].setdefault(semestre, {})[evaluation] = round(moyenne, 2)

    hist_store = data.setdefault("personal_grades", {}).setdefault(user_id, {})
    hist_store.setdefault(semestre, {})[evaluation] = {
        "classe": classe,
        "moyenne": round(moyenne, 2),
        "notes": {k: float(v) for k, v in notes.items()},
        "updated_at": int(time.time()),
    }
    save_data(data)


def calculer_moyenne_officielle_eleve(
    data: dict, eleve_cible: str, classe: str, semestre: str
) -> tuple[float | None, dict]:
    bloc = data.get("official_grades", {}).get(eleve_cible, {}).get(semestre, {})
    if not isinstance(bloc, dict) or not bloc:
        return None, {}

    coeffs = COEFFS_PAR_CLASSE.get(classe, {})
    total_pts = 0.0
    total_coeff = 0.0
    details = {}

    for mat, entry in bloc.items():
        if isinstance(entry, dict):
            note = entry.get("moyenne")
            coeff = float(entry.get("coeff", coeffs.get(mat, 1)))
        else:
            note = entry
            coeff = float(coeffs.get(mat, 1))
        if note is None:
            continue
        note_f = float(note)
        total_pts += note_f * coeff
        total_coeff += coeff
        details[mat] = {"note": round(note_f, 2), "coeff": coeff}

    if total_coeff <= 0:
        return None, details
    return round(total_pts / total_coeff, 2), details


def extraire_notes_simples(notes_eleve: dict) -> list[dict]:
    lignes = []
    if not isinstance(notes_eleve, dict):
        return lignes
    for cle, val in notes_eleve.items():
        if cle in SEMESTRES and isinstance(val, dict):
            for mat, entry in val.items():
                if isinstance(entry, dict):
                    lignes.append(
                        {
                            "Semestre": cle,
                            "Matière": mat,
                            "Note": entry.get("moyenne"),
                            "Coeff.": entry.get("coeff", 1),
                            "Classe": entry.get("classe", ""),
                        }
                    )
                else:
                    lignes.append(
                        {
                            "Semestre": cle,
                            "Matière": mat,
                            "Note": val,
                            "Coeff.": 1,
                            "Classe": "",
                        }
                    )
        elif not isinstance(val, dict):
            lignes.append(
                {
                    "Semestre": "—",
                    "Matière": cle,
                    "Note": val,
                    "Coeff.": 1,
                    "Classe": "",
                }
            )
    return lignes


def calculer_synthese_encadrement(logs: list[dict], semestre: str) -> dict:
    items = [x for x in (logs or []) if x.get("semestre") == semestre]
    abs_nj = sum(int(x.get("absences_nj", 0)) for x in items)
    abs_j = sum(int(x.get("absences_j", 0)) for x in items)
    retards = sum(int(x.get("retards", 0)) for x in items)
    note_conduite = max(0.0, round(20.0 - (abs_nj * 1.0) - (retards * 0.25), 2))
    return {
        "absences_nj": abs_nj,
        "absences_j": abs_j,
        "retards": retards,
        "note_conduite": note_conduite,
        "observations": [x.get("observation", "") for x in items if x.get("observation")],
    }


def construire_bulletin_eleve(data: dict, matricule: str, semestre: str) -> dict:
    ensure_school_structures(data)
    fiche = data["students"].get(matricule, {})
    classe = fiche.get("classe", "")
    bloc_notes = data.get("official_grades", {}).get(matricule, {}).get(semestre, {})
    coeffs_def = COEFFS_PAR_CLASSE.get(classe, {})

    lignes = []
    total_pts = 0.0
    total_coeff = 0.0

    for mat, entry in bloc_notes.items():
        if isinstance(entry, dict):
            note = entry.get("moyenne")
            coeff = float(entry.get("coeff", coeffs_def.get(mat, 1)))
            appreciation = entry.get("appreciation", "")
        else:
            note = entry
            coeff = float(coeffs_def.get(mat, 1))
            appreciation = ""
        if note is None:
            continue
        note_f = float(note)
        pts = round(note_f * coeff, 2)
        total_pts += pts
        total_coeff += coeff
        lignes.append(
            {
                "Matière": mat,
                "Note / 20": round(note_f, 2),
                "Coeff.": coeff,
                "Points": pts,
                "Appréciation": appreciation,
            }
        )

    enc = calculer_synthese_encadrement(data["conduct_logs"].get(matricule, []), semestre)
    settings = data["school_settings"]
    if settings.get("include_conduct_in_avg") and lignes:
        c_cond = float(settings.get("conduct_coeff", 1))
        total_pts += enc["note_conduite"] * c_cond
        total_coeff += c_cond

    moyenne = round(total_pts / total_coeff, 2) if total_coeff > 0 else None

    classement = []
    for m_id, s_info in data["students"].items():
        if s_info.get("classe") == classe and s_info.get("statut", "actif") == "actif":
            b = data.get("official_grades", {}).get(m_id, {}).get(semestre, {})
            pts_c, coef_c = 0.0, 0.0
            for mat, entry in b.items():
                note_c = entry.get("moyenne") if isinstance(entry, dict) else entry
                coef_c_i = (
                    float(entry.get("coeff", coeffs_def.get(mat, 1)))
                    if isinstance(entry, dict)
                    else float(coeffs_def.get(mat, 1))
                )
                if note_c is not None:
                    pts_c += float(note_c) * coef_c_i
                    coef_c += coef_c_i
            if coef_c > 0:
                classement.append((m_id, pts_c / coef_c))

    classement.sort(key=lambda x: x[1], reverse=True)
    rang = next((i + 1 for i, (m_id, _) in enumerate(classement) if m_id == matricule), None)
    moy_classe = round(sum(v for _, v in classement) / len(classement), 2) if classement else None

    return {
        "matricule": matricule,
        "identite": f"{fiche.get('prenom', '')} {fiche.get('nom', '')}".strip() or matricule,
        "classe": classe,
        "semestre": semestre,
        "lignes": lignes,
        "total_coeff": total_coeff,
        "total_points": round(total_pts, 2),
        "moyenne": moyenne,
        "rang": rang,
        "effectif": len(classement),
        "moyenne_classe": moy_classe,
        "encadrement": enc,
    }


def generer_bulletin_html(settings: dict, bulletin: dict, decision: str = "") -> str:
    esc = html.escape
    rows_html = "".join(
        f"<tr><td>{esc(str(r['Matière']))}</td><td>{r['Note / 20']:.2f}</td><td>{r['Coeff.']}</td>"
        f"<td>{r['Points']:.2f}</td><td>{esc(str(r['Appréciation']))}</td></tr>"
        for r in bulletin["lignes"]
    )
    enc = bulletin["encadrement"]
    obs_txt = esc(" ; ".join(enc["observations"]) or "Aucune observation.")
    moy_txt = f"{bulletin['moyenne']:.2f} / 20" if bulletin["moyenne"] is not None else "—"
    rang_txt = f"{bulletin['rang']} / {bulletin['effectif']}" if bulletin["rang"] else "—"
    moy_cls_txt = f"{bulletin['moyenne_classe']:.2f} / 20" if bulletin["moyenne_classe"] is not None else "—"

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>Bulletin — {esc(bulletin['identite'])}</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 28px; color: #0f172a; }}
.hdr {{ display: flex; justify-content: space-between; border-bottom: 2px solid #1d4ed8; padding-bottom: 10px; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 16px; }}
th, td {{ border: 1px solid #cbd5e1; padding: 8px; text-align: left; font-size: 13px; }}
th {{ background: #eff6ff; }}
.box {{ margin-top: 16px; padding: 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; }}
</style>
</head>
<body>
<div class="hdr">
  <div>
    <h2 style="margin:0;">{esc(str(settings.get('school_name', 'Établissement Scolaire')))}</h2>
    <div>Année scolaire : {esc(str(settings.get('academic_year', '2026-2027')))}</div>
  </div>
  <div style="text-align:right;">
    <strong>BULLETIN SCOLAIRE</strong><br>
    {esc(bulletin['semestre'])}
  </div>
</div>
<p><strong>Élève :</strong> {esc(bulletin['identite'])} &nbsp;|&nbsp;
   <strong>Matricule :</strong> {esc(bulletin['matricule'])} &nbsp;|&nbsp;
   <strong>Classe :</strong> {esc(bulletin['classe'] or '—')}</p>
<table>
  <thead><tr><th>Matière</th><th>Note / 20</th><th>Coeff.</th><th>Points</th><th>Appréciation</th></tr></thead>
  <tbody>{rows_html}</tbody>
</table>
<div class="box">
  <strong>Moyenne générale :</strong> {moy_txt} &nbsp;|&nbsp;
  <strong>Rang :</strong> {rang_txt} &nbsp;|&nbsp;
  <strong>Moyenne classe :</strong> {moy_cls_txt}<br>
  <strong>Encadrement :</strong> Abs. NJ {enc['absences_nj']} — Abs. J {enc['absences_j']} — Retards {enc['retards']} — Conduite {enc['note_conduite']:.2f}/20<br>
  <strong>Observations :</strong> {obs_txt}<br>
  <strong>Décision du conseil :</strong> {esc(decision or '—')}
</div>
<p style="margin-top:24px;text-align:right;"><em>{esc(str(settings.get('director_title', 'Le Directeur')))}</em></p>
</body>
</html>"""


def inscrire_lot_eleves(data: dict, lignes: list[dict], classe_cible: str) -> tuple[int, list[dict]]:
    ensure_school_structures(data)
    existants = set(data["students"].keys())
    crees = []
    for row in lignes:
        nom_r = str(row.get("nom", "")).strip()
        prenom_r = str(row.get("prenom", "")).strip()
        ddn_r = str(row.get("date_naissance", "")).strip()
        parent_r = normalize_username(str(row.get("parent_user", "")))
        if not (nom_r and prenom_r and ddn_r):
            continue
        deja_present = any(
            s.get("nom", "").lower() == nom_r.lower()
            and s.get("prenom", "").lower() == prenom_r.lower()
            and s.get("date_naissance", "").strip() == ddn_r
            for s in data["students"].values()
        )
        if deja_present:
            continue
        mat_r = generer_matricule_eleve(nom_r, prenom_r, ddn_r, existants)
        existants.add(mat_r)
        fiche = {
            "matricule": mat_r,
            "nom": nom_r,
            "prenom": prenom_r,
            "date_naissance": ddn_r,
            "classe": classe_cible,
            "statut": "actif",
            "tuteur_users": [parent_r] if parent_r else [],
        }
        data["students"][mat_r] = fiche
        crees.append(fiche)

    data["rosters"][classe_cible] = {
        "updated_at": int(time.time()),
        "matricules": sorted(
            m for m, s in data["students"].items() if s.get("classe") == classe_cible
        ),
    }
    if crees or classe_cible in data["rosters"]:
        save_data(data)
    return len(crees), crees


def importer_dossier_classes(data: dict) -> dict[str, int]:
    if not ROSTERS_DIR.exists():
        return {}
    rapport = {}
    for fichier in sorted(ROSTERS_DIR.glob("*.csv")):
        classe_nom = fichier.stem.replace("_", " ")
        if classe_nom not in ALL_CLASSES:
            continue
        df_in = pd.read_csv(fichier, sep=None, engine="python")
        df_in.columns = [str(c).strip().lower() for c in df_in.columns]
        nb, _ = inscrire_lot_eleves(data, df_in.to_dict(orient="records"), classe_nom)
        data["rosters"][classe_nom]["fichier"] = fichier.name
        rapport[classe_nom] = nb
    save_data(data)
    return rapport


def render_banner(titre: str, sous_titre: str) -> None:
    titre_safe = html.escape(titre)
    sous_titre_safe = html.escape(sous_titre)
    logo_uri = pil_to_data_uri(FAVICON_IMG)
    logo_src = str(LOGO_FILE) if LOGO_FILE is not None else logo_uri

    img_html = (
        f'<img src="{logo_src}" width="54" height="54" '
        f'style="border-radius:10px;flex-shrink:0;background:#ffffff;padding:3px;" />'
        if logo_src
        else ""
    )

    st.markdown(
        f"""
        <div style="
            display:flex;
            align-items:center;
            gap:12px;
            background:linear-gradient(120deg, #0f172a 0%, #1d4ed8 55%, #0284c7 100%);
            color:#ffffff;
            padding:1rem 1.25rem;
            border-radius:14px;
            border:1px solid rgba(255, 255, 255, 0.16);
            margin-bottom:1rem;
        ">
            {img_html}
            <div>
                <div style="font-size:1.35rem;font-weight:700;line-height:1.2;">{titre_safe}</div>
                <div style="font-size:0.9rem;opacity:0.9;">{sous_titre_safe}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


data = load_data()
posthog_client = get_posthog_client()
st.session_state.setdefault("current_user", None)
st.session_state.setdefault("historique", {s: {} for s in SEMESTRES})
st.session_state.setdefault("auth_step", "gate")
st.session_state.setdefault("pwd_sub_mode", "changer")

# ---------------------------------------------------------------------------
# Authentification
# ---------------------------------------------------------------------------
if st.session_state.current_user is None:
    step = st.session_state["auth_step"]
    flash = st.session_state.pop("flash_msg", None)

    if step == "gate":
        render_banner("Portail scolaire", "Connexion ou création de compte.")
        if flash:
            st.success(flash)
        g1, g2 = st.columns(2)
        if g1.button("Se connecter", type="primary", use_container_width=True, key="gate_login"):
            st.session_state["auth_step"] = "connexion"
            st.rerun()
        if g2.button("Créer un compte", use_container_width=True, key="gate_register"):
            st.session_state["auth_step"] = "inscription"
            st.rerun()

    elif step == "inscription":
        render_banner("Inscription", "Créez votre compte.")
        if flash:
            st.success(flash)
        if st.button("← Retour", key="back_gate_from_reg"):
            st.session_state["auth_step"] = "gate"
            st.rerun()

        c1, c2 = st.columns(2)
        raw_user = c1.text_input("Nom d'utilisateur", key="reg_user")
        u_name = normalize_username(raw_user)
        u_email = c2.text_input("Adresse e-mail", key="reg_email").strip().lower()

        u_role = st.selectbox("Rôle", ["Parent", "Élève", "Professeur"], key="reg_role")

        u_recovery_email = ""
        u_eleve_id = u_name
        u_matiere, u_classes, u_jours = "", [], []

        if u_role == "Élève":
            u_recovery_email = st.text_input("E-mail de récupération (facultatif)", key="reg_recovery").strip().lower()
            matricules_ecole = sorted(data.get("students", {}).keys())
            if matricules_ecole:
                u_eleve_id = st.selectbox("Matricule", matricules_ecole, key="reg_matricule")
            else:
                st.info("Aucun matricule n'a encore été généré par l'école.")
                u_eleve_id = u_name
        elif u_role == "Parent":
            u_eleve_id = st.text_input("Matricule ou identifiant élève suivi", key="reg_eleve").strip()
        else:
            p1, p2, p3 = st.columns(3)
            u_matiere = p1.selectbox("Matière enseignée", TOUTES_MATIERES, key="reg_mat")
            u_classes = p2.multiselect("Classes", ALL_CLASSES, default=["6e"], key="reg_cls")
            u_jours = p3.multiselect("Jours de cours", JOURS, default=["Lundi", "Mercredi"], key="reg_jours")

        cp1, cp2 = st.columns(2)
        u_pass = cp1.text_input("Mot de passe (min. 8 car.)", type="password", key="reg_pass")
        u_pass2 = cp2.text_input("Confirmer le mot de passe", type="password", key="reg_pass2")

        if st.button("Créer mon compte et envoyer le code", type="primary", key="btn_reg"):
            email_ok = (
                bool(u_email)
                and u_email.count("@") == 1
                and "." in u_email.rsplit("@", 1)[-1]
                and not u_email.endswith(".")
            )
            recovery_ok = (not u_recovery_email) or (
                "@" in u_recovery_email
                and "." in u_recovery_email.rsplit("@", 1)[-1]
                and u_recovery_email != u_email
            )
            valide = bool(
                len(u_name) >= 3 and len(u_pass) >= 8 and u_pass == u_pass2
                and email_ok and recovery_ok
            )

            if not valide:
                st.error("Vérifiez le nom d'utilisateur (min. 3 car.), l'e-mail et le mot de passe (min. 8 car.).")
            elif u_name in data["users"]:
                st.error("Nom d'utilisateur déjà pris.")
            else:
                salt, pwd_hash = hash_password(u_pass)
                base_rec = {
                    "email": u_email,
                    "recovery_email": u_recovery_email,
                    "role": u_role,
                    "eleve_id": u_eleve_id or u_name,
                    "matiere": u_matiere,
                    "classes": u_classes,
                    "jours_cours": u_jours,
                    "salt": salt,
                    "password_hash": pwd_hash,
                    "reset_code": None,
                    "reset_expires_at": 0,
                }
                code = f"{secrets.randbelow(1_000_000):06d}"
                data.setdefault("pending_users", {})[u_name] = {
                    **base_rec,
                    "verified": False,
                    "verification_code": code,
                    "code_expires_at": time.time() + CODE_TTL_SECONDS,
                }
                save_data(data)

                dests = [u_email, u_recovery_email] if u_recovery_email else [u_email]
                ok_mail, err_mail = envoyer_code_verification(dests, code)
                if posthog_client:
                    with contexte_utilisateur(u_name):
                        posthog_client.capture(
                            event="account_signup_submitted",
                            properties={"role": u_role, "verification_email_sent": ok_mail},
                        )
                if ok_mail:
                    st.session_state["ver_user"] = u_name
                    st.session_state["auth_step"] = "verifier"
                    st.session_state["flash_msg"] = "Code envoyé par e-mail (valide 5 minutes)."
                    st.rerun()
                else:
                    st.error(f"L'envoi du code a échoué : {err_mail}")

    elif step == "verifier":
        render_banner("Vérification", "Validez votre adresse e-mail.")
        if flash:
            st.success(flash)
        if st.button("← Retour", key="back_reg_from_ver"):
            st.session_state["auth_step"] = "inscription"
            st.rerun()

        v1, v2 = st.columns(2)
        v_user = normalize_username(v1.text_input("Nom d'utilisateur", key="ver_user"))
        v_code = v2.text_input("Code à 6 chiffres", key="ver_code").strip()
        canal = st.selectbox("Renvoyer vers", ["E-mail principal", "E-mail de récupération"], key="rec_canal")

        b1, b2 = st.columns(2)
        if b1.button("Valider le code", type="primary", key="btn_verify", use_container_width=True):
            pending = data.setdefault("pending_users", {})
            rec = pending.get(v_user)
            if not rec:
                st.error("Aucune inscription en attente.")
            elif time.time() > rec.get("code_expires_at", 0):
                pending.pop(v_user, None)
                save_data(data)
                st.error("Code expiré.")
            elif not hmac.compare_digest(v_code, rec.get("verification_code") or ""):
                st.error("Code incorrect.")
            elif v_user in data["users"]:
                pending.pop(v_user, None)
                save_data(data)
                st.error("Ce nom d'utilisateur est déjà actif.")
            else:
                rec["verified"] = True
                rec.pop("verification_code", None)
                data["users"][v_user] = rec
                pending.pop(v_user, None)
                save_data(data)
                if posthog_client:
                    with contexte_utilisateur(v_user):
                        posthog_client.capture(event="account_verified", properties={"role": rec.get("role")})
                st.session_state["login_user"] = v_user
                st.session_state["auth_step"] = "connexion"
                st.session_state.pop("ver_code", None)
                st.session_state["flash_msg"] = "Compte vérifié."
                st.rerun()

        if b2.button("Envoyer un nouveau code", key="btn_resend", use_container_width=True):
            pending = data.setdefault("pending_users", {})
            rec = pending.get(v_user)
            if not rec:
                st.error("Aucune inscription en attente.")
            else:
                cible = rec.get("recovery_email") if canal == "E-mail de récupération" else rec.get("email")
                if not cible:
                    st.error("Aucun e-mail enregistré.")
                else:
                    code = f"{secrets.randbelow(1_000_000):06d}"
                    rec["verification_code"] = code
                    rec["code_expires_at"] = time.time() + CODE_TTL_SECONDS
                    save_data(data)
                    ok_mail, err_mail = envoyer_code_verification([cible], code, "Récupération")
                    if ok_mail:
                        st.success("Nouveau code envoyé.")
                    else:
                        st.error(f"Envoi e-mail indisponible : {err_mail}")

    elif step == "oublie":
        render_banner("Réinitialisation", "Récupérez l'accès à votre compte.")
        if flash:
            st.success(flash)
        if st.button("← Retour", key="back_login_from_rst"):
            st.session_state["auth_step"] = "connexion"
            st.rerun()

        o1, o2 = st.columns(2)
        r_user = normalize_username(o1.text_input("Nom d'utilisateur", key="rst_user"))
        r_canal = o2.selectbox(
            "Canal de réception",
            ["E-mail principal", "E-mail de récupération"],
            key="rst_canal",
        )

        if st.button("Envoyer le code", key="btn_send_reset"):
            rec = data["users"].get(r_user)
            if not rec:
                st.error("Compte introuvable.")
            else:
                cible = rec.get("recovery_email") if r_canal == "E-mail de récupération" else rec.get("email")
                if not cible:
                    st.error("Aucun e-mail configuré.")
                else:
                    code = f"{secrets.randbelow(1_000_000):06d}"
                    rec["reset_code"] = code
                    rec["reset_expires_at"] = time.time() + CODE_TTL_SECONDS
                    save_data(data)
                    ok_mail, err_mail = envoyer_code_verification([cible], code, "Réinitialisation mot de passe")
                    if ok_mail:
                        st.success("Code envoyé (valide 5 minutes).")
                    else:
                        st.error(f"Envoi e-mail indisponible : {err_mail}")

        st.divider()
        rc1, rc2, rc3 = st.columns(3)
        r_code = rc1.text_input("Code à 6 chiffres", key="rst_code").strip()
        r_pass = rc2.text_input("Nouveau mot de passe (min. 8 car.)", type="password", key="rst_pass")
        r_pass2 = rc3.text_input("Confirmer", type="password", key="rst_pass2")

        if st.button("Réinitialiser", type="primary", key="btn_do_reset"):
            rec = data["users"].get(r_user)
            if not rec:
                st.error("Compte introuvable.")
            elif time.time() > rec.get("reset_expires_at", 0):
                st.error("Code expiré.")
            elif not hmac.compare_digest(r_code, rec.get("reset_code") or ""):
                st.error("Code incorrect.")
            elif len(r_pass) < 8 or r_pass != r_pass2:
                st.error("Les mots de passe doivent correspondre (min. 8 car.).")
            else:
                salt, pwd_hash = hash_password(r_pass)
                rec["salt"] = salt
                rec["password_hash"] = pwd_hash
                rec["reset_code"] = None
                rec["reset_expires_at"] = 0
                rec["verified"] = True
                save_data(data)
                if posthog_client:
                    with contexte_utilisateur(r_user):
                        posthog_client.capture(event="password_updated", properties={"method": "reset_login_screen"})
                st.session_state["login_user"] = r_user
                st.session_state["auth_step"] = "connexion"
                st.session_state["flash_msg"] = "Mot de passe réinitialisé."
                st.rerun()

    else:
        left, right = st.columns([1, 1], gap="medium")
        with left:
            with st.container(border=True):
                if LOGO_FILE is not None:
                    st.image(str(LOGO_FILE), use_container_width=True)
                else:
                    st.image(FAVICON_IMG, width=180)
                st.caption("Informations, emplois du temps, notes, encadrement et bulletins.")
        with right:
            with st.container(border=True):
                if flash:
                    st.success(flash)
                st.markdown('<div class="ps-auth-kicker">CONNEXION</div>', unsafe_allow_html=True)
                st.markdown('<div class="ps-auth-title">Bienvenue</div>', unsafe_allow_html=True)
                l_user = normalize_username(st.text_input("Nom d'utilisateur", key="login_user"))
                l_pass = st.text_input("Mot de passe", type="password", key="login_pass")
                if st.button("Se connecter", type="primary", key="btn_login", use_container_width=True):
                    rec = data["users"].get(l_user)
                    if not rec or not verify_password(l_pass, rec["salt"], rec["password_hash"]):
                        get_posthog_logger().warning("Échec de connexion : identifiants incorrects")
                        st.error("Identifiants incorrects.")
                    elif not rec.get("verified"):
                        st.warning("Compte non vérifié.")
                    else:
                        purger_etat_role()
                        st.session_state.current_user = l_user
                        st.session_state["_role_actif"] = rec["role"]
                        definir_proprietes_personne(l_user, rec)
                        get_posthog_logger().info("Connexion réussie", extra={"role": rec["role"]})
                        if posthog_client:
                            with contexte_utilisateur(l_user):
                                posthog_client.capture(event="user_logged_in", properties={"role": rec["role"]})
                        st.rerun()
                if st.button("Mot de passe oublié ?", key="btn_jump_forgot", use_container_width=True):
                    st.session_state["auth_step"] = "oublie"
                    st.rerun()
                c_nav1, c_nav2 = st.columns(2)
                if c_nav1.button("Créer un compte", key="btn_parent_signup", use_container_width=True):
                    st.session_state["auth_step"] = "inscription"
                    st.rerun()
                if c_nav2.button("Accueil", key="btn_go_gate", use_container_width=True):
                    st.session_state["auth_step"] = "gate"
                    st.rerun()

    st.stop()

# ---------------------------------------------------------------------------
# Espace connecté
# ---------------------------------------------------------------------------
u_name = st.session_state.get("current_user")
if not u_name or u_name not in data.get("users", {}):
    purger_etat_role()
    st.session_state.current_user = None
    st.session_state["auth_step"] = "connexion"
    st.stop()

user_rec = data["users"][u_name]
role = user_rec.get("role", "Élève")

if st.session_state.get("_role_actif") != role:
    purger_etat_role()
    st.session_state["_role_actif"] = role

eleve_id = u_name if role == "Élève" else user_rec.get("eleve_id", "")
prof_matiere = user_rec.get("matiere", "")
prof_classes = user_rec.get("classes", [])
is_school_admin = role in SCHOOL_ROLES

col_info, col_logout = st.columns([5, 1.5])
with col_info:
    school_title = data["school_settings"].get("school_name", "Portail scolaire")
    render_banner(school_title, f"{u_name} — {role}")
with col_logout, contexte_utilisateur(u_name):
    if role in ("Parent", "Établissement", "Admin"):
        eleve_id = st.text_input("Matricule / ID élève", value=eleve_id, key="ctx_eleve_id_top").strip()
    if st.button("Actualiser", key="btn_refresh_top", use_container_width=True):
        data = load_data(force_refresh=True)
        st.rerun()
    if st.button("Déconnexion", key="btn_logout_top", use_container_width=True):
        if posthog_client:
            posthog_client.capture(event="user_logged_out", properties={"role": role})
        purger_etat_role()
        st.session_state.current_user = None
        st.session_state["auth_step"] = "gate"
        st.rerun()

onglets = [
    "Informations",
    "Emploi du temps",
    "Notes",
    "Calculateur de moyenne",
    "Bulletins & Encadrement",
    "Sécurité",
]
if is_school_admin:
    onglets.append("Établissement")

tabs = st.tabs(onglets)
tab_infos, tab_edt, tab_notes, tab_calc, tab_bull, tab_secu = tabs[:6]
tab_admin = tabs[6] if is_school_admin else None

with tab_infos, contexte_utilisateur(u_name):
    infos_visibles = (
        list(data["infos"])
        if role != "Professeur"
        else [
            item for item in data["infos"]
            if item.get("auteur") == u_name
            or (prof_matiere and item.get("matiere", "").lower() == prof_matiere.lower())
        ]
    )
    for item in infos_visibles:
        col_msg, col_del = st.columns([8, 1.4])
        with col_msg:
            meta_parts = [p for p in [item.get("matiere", ""), item.get("classe", "")] if p]
            meta_txt = f" ({' - '.join(meta_parts)})" if meta_parts else ""
            st.markdown(
                f'<div class="ps-card"><strong>[{html.escape(item.get("type_info", "Info"))}]{html.escape(meta_txt)} '
                f'{html.escape(item["titre"])}</strong><br>{html.escape(item["contenu"])}</div>',
                unsafe_allow_html=True,
            )
            if item.get("photo_path") and Path(item["photo_path"]).exists():
                st.image(item["photo_path"], width=360)
            if item.get("audio_path") and Path(item["audio_path"]).exists():
                st.audio(item["audio_path"])
        with col_del:
            peut_supprimer = is_school_admin or (
                role == "Professeur" and item.get("auteur") == u_name
            )
            if peut_supprimer and st.button("Supprimer", key=f"del_{role}_{item['id']}"):
                data["infos"] = [x for x in data["infos"] if x.get("id") != item["id"]]
                save_data(data)
                if posthog_client:
                    posthog_client.capture(
                        event="announcement_deleted",
                        properties={"role": role, "announcement_type": item.get("type_info")},
                    )
                st.rerun()

    if is_school_admin or role == "Professeur":
        st.divider()
        type_info = st.selectbox("Type", TYPES_INFO, key=f"info_type_{role}")
        choix_classes = prof_classes if (role == "Professeur" and prof_classes) else ALL_CLASSES
        classe_info = st.selectbox("Classe", choix_classes, key=f"info_classe_{role}")
        matiere_info = (
            prof_matiere
            if role == "Professeur"
            else st.selectbox("Matière", [""] + TOUTES_MATIERES, key="info_mat_admin")
        )
        titre_info = st.text_input("Titre", key=f"info_titre_{role}")
        contenu_info = st.text_area("Détails", key=f"info_contenu_{role}")
        c_cam, c_up = st.columns(2)
        photo_cam = c_cam.camera_input("Photo", key=f"info_cam_{role}")
        photo_up = c_up.file_uploader("Image", type=["png", "jpg", "jpeg", "webp"], key=f"info_up_{role}")
        audio_input = getattr(st, "audio_input", None)
        audio_clip = audio_input("Microphone", key=f"info_audio_{role}") if callable(audio_input) else None

        if st.button("Publier", type="primary", key=f"btn_pub_{role}"):
            if titre_info.strip() and contenu_info.strip():
                info_id = uuid4().hex[:8]
                photo_src = photo_cam or photo_up
                photo_path = sauvegarder_media(photo_src, f"info_{info_id}", ".jpg")
                audio_path = sauvegarder_media(audio_clip, f"audio_{info_id}", ".wav")
                data["infos"].insert(
                    0,
                    {
                        "id": info_id,
                        "auteur": u_name,
                        "type_info": type_info,
                        "classe": classe_info,
                        "matiere": matiere_info,
                        "titre": titre_info.strip(),
                        "contenu": contenu_info.strip(),
                        "photo_path": photo_path,
                        "audio_path": audio_path,
                    },
                )
                save_data(data)
                if posthog_client:
                    posthog_client.capture(
                        event="announcement_published",
                        properties={
                            "role": role,
                            "announcement_type": type_info,
                            "class_level": classe_info,
                            "subject": matiere_info,
                            "has_photo": bool(photo_path),
                            "has_audio": bool(audio_path),
                        },
                    )
                st.rerun()
            else:
                st.error("Titre et détails obligatoires.")

with tab_edt, contexte_utilisateur(u_name):
    st.subheader("Emploi du temps")
    classes_edt = list(dict.fromkeys(list(data.get("official_schedule", {}).keys()) + ALL_CLASSES))
    classe_edt = st.selectbox("Classe", classes_edt, key=f"edt_cls_{role}")
    liste_cours = normaliser_cours(data.get("official_schedule", {}).get(classe_edt, []))
    liste_cours_visibles = (
        [c for c in liste_cours if cours_appartient_au_prof(c, user_rec, classe_edt)]
        if role == "Professeur"
        else liste_cours
    )
    st.dataframe(construire_grille_edt(liste_cours_visibles, JOURS), use_container_width=True)

    if is_school_admin or role == "Professeur":
        st.divider()
        st.markdown("**Ajouter un cours**")
        ec1, ec2, ec3, ec4 = st.columns(4)
        jour_c = ec1.selectbox("Jour", JOURS, key=f"edt_j_{role}")
        h_deb = ec2.selectbox("Début", HEURES_COURS, index=1, key=f"edt_hd_{role}")
        h_fin = ec3.selectbox("Fin", HEURES_COURS, index=3, key=f"edt_hf_{role}")
        mat_c = (
            prof_matiere
            if role == "Professeur"
            else ec4.selectbox("Matière", [""] + TOUTES_MATIERES, key="edt_mat_adm")
        )
        ec5, ec6 = st.columns([3, 1])
        titre_c = ec5.text_input("Intitulé du cours", key=f"edt_txt_{role}")
        salle_c = ec6.text_input("Salle", key=f"edt_sal_{role}")

        if st.button("Ajouter le cours", type="primary", key=f"btn_add_cours_{role}"):
            if titre_c.strip():
                nouveau_cours = {
                    "id": uuid4().hex[:8],
                    "jour": jour_c,
                    "heure_debut": h_deb,
                    "heure_fin": h_fin,
                    "cours": titre_c.strip(),
                    "matiere": mat_c,
                    "salle": salle_c.strip(),
                }
                data.setdefault("official_schedule", {}).setdefault(classe_edt, [])
                data["official_schedule"][classe_edt] = (
                    normaliser_cours(data["official_schedule"][classe_edt]) + [nouveau_cours]
                )
                save_data(data)
                if posthog_client:
                    posthog_client.capture(
                        event="schedule_course_added",
                        properties={"role": role, "class_level": classe_edt, "day": jour_c, "subject": mat_c},
                    )
                st.rerun()
            else:
                st.error("Indiquez l'intitulé du cours.")

with tab_notes, contexte_utilisateur(u_name):
    st.subheader("Notes")
    cible_eleve = eleve_id or u_name
    notes_eleve = data.get("official_grades", {}).get(cible_eleve, {})
    lignes_notes = extraire_notes_simples(notes_eleve)
    if lignes_notes:
        st.dataframe(pd.DataFrame(lignes_notes), use_container_width=True)
    else:
        st.info("Aucune note enregistrée pour le moment.")

with tab_calc, contexte_utilisateur(u_name):
    st.subheader("Calculateur de moyenne")

    persisted_hist = data.get("personal_grades", {}).get(u_name, {})
    for s in SEMESTRES:
        if isinstance(persisted_hist.get(s), dict):
            for ev, payload in persisted_hist[s].items():
                if isinstance(payload, dict) and "moyenne" in payload:
                    st.session_state["historique"].setdefault(s, {}).setdefault(ev, payload["moyenne"])

    mode_calc = st.radio(
        "Mode",
        ["Simulation personnelle", "Moyennes officielles"]
        if (is_school_admin or role == "Professeur")
        else ["Simulation personnelle", "Consultation officielle"],
        horizontal=True,
        key=f"calc_mode_{role}",
    )

    if mode_calc == "Simulation personnelle":
        semestre = st.selectbox("Semestre", SEMESTRES, key=f"calc_s_{role}")
        evaluation = st.selectbox("Évaluation", EVALUATIONS, key=f"calc_e_{role}")
        classe_calc = st.selectbox("Classe", ALL_CLASSES, key=f"calc_c_{role}")
        matieres_calc = MATIERES_BASE.get(classe_calc, ["Maths"])

        notes_saisies = {}
        cols_m = st.columns(2)
        for idx, mat in enumerate(matieres_calc):
            coeff = COEFFS_PAR_CLASSE.get(classe_calc, {}).get(mat, 1)
            notes_saisies[mat] = cols_m[idx % 2].number_input(
                f"{mat} (coeff. {coeff})",
                min_value=0.0,
                max_value=20.0,
                value=10.0,
                step=0.5,
                key=f"note_{role}_{classe_calc}_{mat}",
            )

        if st.button("Calculer et enregistrer", type="primary", key=f"btn_calc_{role}"):
            moy = calculer_moyenne_ponderee(notes_saisies, classe_calc)
            enregistrer_moyenne_historique(
                data=data,
                user_id=u_name,
                semestre=semestre,
                evaluation=evaluation,
                classe=classe_calc,
                notes=notes_saisies,
                moyenne=moy,
            )
            if posthog_client:
                posthog_client.capture(
                    event="grade_average_simulated",
                    properties={
                        "role": role,
                        "semester": semestre,
                        "evaluation": evaluation,
                        "class_level": classe_calc,
                    },
                )
            st.success(f"Enregistré : {semestre} — {evaluation} = {moy:.2f} / 20")
            st.rerun()

        st.divider()
        m_cols = st.columns(len(SEMESTRES))
        for i, s in enumerate(SEMESTRES):
            moy_s, statut_s = calculer_semestre(st.session_state["historique"].get(s, {}))
            with m_cols[i]:
                if moy_s is not None:
                    st.metric(f"Moyenne {s}", f"{moy_s:.2f} / 20", delta=statut_s, delta_color="off")
                else:
                    st.metric(f"Moyenne {s}", "—", delta=statut_s, delta_color="off")

    elif mode_calc == "Moyennes officielles" and (is_school_admin or role == "Professeur"):
        students_map = data.get("students", {})
        options_matricules = sorted(set(students_map.keys()) | set(data.get("official_grades", {}).keys()))
        c_el, c_cl, c_sem = st.columns(3)
        eleve_sel = c_el.selectbox(
            "Matricule élève (Nom.PrenomJJ)",
            options_matricules or [eleve_id or "Kane.Thierno27"],
            key=f"off_el_{role}",
        )
        fiche_el = students_map.get(eleve_sel, {})
        classe_def = fiche_el.get("classe") if fiche_el.get("classe") in ALL_CLASSES else ALL_CLASSES[0]
        classes_dispo = prof_classes if (role == "Professeur" and prof_classes) else ALL_CLASSES
        idx_cls = classes_dispo.index(classe_def) if classe_def in classes_dispo else 0
        classe_off = c_cl.selectbox("Classe", classes_dispo, index=idx_cls, key=f"off_cls_{role}")
        semestre_off = c_sem.selectbox("Semestre", SEMESTRES, key=f"off_sem_{role}")

        matieres_off = (
            [prof_matiere]
            if (role == "Professeur" and prof_matiere)
            else MATIERES_BASE.get(classe_off, ["Maths"])
        )
        existant = data.get("official_grades", {}).get(eleve_sel, {}).get(semestre_off, {})

        notes_off = {}
        for mat in matieres_off:
            coeff_def = COEFFS_PAR_CLASSE.get(classe_off, {}).get(mat, 1)
            prev = existant.get(mat, {})
            prev_note = float(prev["moyenne"]) if isinstance(prev, dict) and "moyenne" in prev else 10.0
            prev_coeff = int(prev.get("coeff", coeff_def)) if isinstance(prev, dict) else int(coeff_def)
            prev_app = str(prev.get("appreciation", "")) if isinstance(prev, dict) else ""
            nc1, nc2, nc3 = st.columns([2, 1, 3])
            note_val = nc1.number_input(
                f"Note — {mat}",
                min_value=0.0,
                max_value=20.0,
                value=prev_note,
                step=0.25,
                key=f"off_note_{role}_{eleve_sel}_{semestre_off}_{mat}",
            )
            coeff_val = nc2.number_input(
                f"Coeff. ({mat})",
                min_value=1,
                max_value=10,
                value=prev_coeff,
                step=1,
                key=f"off_coeff_{role}_{eleve_sel}_{semestre_off}_{mat}",
            )
            app_val = nc3.text_input(
                f"Appréciation ({mat})",
                value=prev_app,
                key=f"off_app_{role}_{eleve_sel}_{semestre_off}_{mat}",
            )
            notes_off[mat] = (note_val, coeff_val, app_val.strip())

        if st.button("Calculer et enregistrer la moyenne officielle", type="primary", key=f"btn_save_off_{role}"):
            if not eleve_sel:
                st.error("Matricule élève requis.")
            else:
                bloc_eleve = data.setdefault("official_grades", {}).setdefault(eleve_sel, {})
                bloc_sem = bloc_eleve.setdefault(semestre_off, {})
                for mat, (note_v, coeff_v, app_v) in notes_off.items():
                    bloc_sem[mat] = {
                        "moyenne": round(float(note_v), 2),
                        "coeff": int(coeff_v),
                        "appreciation": app_v,
                        "auteur": u_name,
                        "classe": classe_off,
                        "updated_at": int(time.time()),
                    }
                save_data(data)
                if posthog_client:
                    posthog_client.capture(
                        event="official_grades_saved",
                        properties={
                            "role": role,
                            "semester": semestre_off,
                            "class_level": classe_off,
                            "subject_count": len(notes_off),
                        },
                    )
                moy_off, _ = calculer_moyenne_officielle_eleve(data, eleve_sel, classe_off, semestre_off)
                st.success(f"Moyenne officielle : {moy_off:.2f} / 20")
                st.rerun()

        st.divider()
        moy_off, details_off = calculer_moyenne_officielle_eleve(data, eleve_sel, classe_off, semestre_off)
        if moy_off is not None:
            st.metric(f"Moyenne officielle ({semestre_off})", f"{moy_off:.2f} / 20")
            st.dataframe(
                pd.DataFrame(
                    [{"Matière": m, "Note": d["note"], "Coeff.": d["coeff"]} for m, d in details_off.items()]
                ),
                use_container_width=True,
            )
        else:
            st.info("Aucune note officielle enregistrée pour ce semestre.")

    else:
        cible_eleve = eleve_id or u_name
        classe_vue = st.selectbox("Classe de référence", ALL_CLASSES, key=f"vue_cls_{role}")
        cols_v = st.columns(len(SEMESTRES))
        for i, s in enumerate(SEMESTRES):
            moy_off, _ = calculer_moyenne_officielle_eleve(data, cible_eleve, classe_vue, s)
            with cols_v[i]:
                if moy_off is not None:
                    st.metric(f"Officielle — {s}", f"{moy_off:.2f} / 20")
                else:
                    st.metric(f"Officielle — {s}", "—")

with tab_bull, contexte_utilisateur(u_name):
    st.subheader("Encadrement & Bulletins scolaires")
    students_map = data.get("students", {})
    if role == "Élève":
        matricules_dispo = [eleve_id or u_name]
    elif role == "Parent":
        lies = [m for m, s in students_map.items() if u_name in (s.get("tuteur_users") or [])]
        matricules_dispo = lies or ([eleve_id] if eleve_id else [])
    elif role == "Professeur":
        matricules_dispo = [m for m, s in students_map.items() if s.get("classe") in prof_classes] or sorted(students_map.keys())
    else:
        matricules_dispo = sorted(students_map.keys()) or ([eleve_id] if eleve_id else [])

    b1, b2 = st.columns(2)
    mat_sel = b1.selectbox("Élève (matricule)", matricules_dispo or ["Kane.Thierno27"], key=f"bul_mat_{role}")
    sem_sel = b2.selectbox("Semestre", SEMESTRES, key=f"bul_sem_{role}")

    if is_school_admin or role == "Professeur":
        ec1, ec2, ec3, ec4 = st.columns(4)
        abs_nj = ec1.number_input("Absences non justifiées", min_value=0, max_value=99, value=0, key=f"cond_nj_{role}")
        abs_j = ec2.number_input("Absences justifiées", min_value=0, max_value=99, value=0, key=f"cond_j_{role}")
        retards = ec3.number_input("Retards", min_value=0, max_value=99, value=0, key=f"cond_ret_{role}")
        obs_txt = ec4.text_input("Observation", key=f"cond_obs_{role}")
        if st.button("Enregistrer l'encadrement", key=f"btn_cond_{role}"):
            data.setdefault("conduct_logs", {}).setdefault(mat_sel, []).append(
                {
                    "semestre": sem_sel,
                    "absences_nj": int(abs_nj),
                    "absences_j": int(abs_j),
                    "retards": int(retards),
                    "observation": obs_txt.strip(),
                    "auteur": u_name,
                    "ts": int(time.time()),
                }
            )
            save_data(data)
            if posthog_client:
                posthog_client.capture(
                    event="conduct_record_saved",
                    properties={"role": role, "semester": sem_sel, "has_observation": bool(obs_txt.strip())},
                )
            st.success("Encadrement enregistré.")
            st.rerun()

    bulletin = construire_bulletin_eleve(data, mat_sel, sem_sel)
    st.divider()
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Élève", bulletin["identite"])
    m2.metric("Moyenne générale", f"{bulletin['moyenne']:.2f} / 20" if bulletin["moyenne"] is not None else "—")
    m3.metric("Rang", f"{bulletin['rang']} / {bulletin['effectif']}" if bulletin["rang"] else "—")
    m4.metric("Conduite indicative", f"{bulletin['encadrement']['note_conduite']:.2f} / 20")

    if bulletin["lignes"]:
        df_bul = pd.DataFrame(bulletin["lignes"])
        st.dataframe(df_bul, use_container_width=True)
        decision_txt = st.text_input("Décision du conseil de classe", key=f"bul_dec_{role}") if is_school_admin else ""
        html_bul = generer_bulletin_html(data["school_settings"], bulletin, decision_txt)
        d1, d2 = st.columns(2)
        if d1.download_button(
            "Télécharger le bulletin (HTML imprimable)",
            data=html_bul.encode("utf-8"),
            file_name=f"bulletin_{mat_sel}_{sem_sel.replace(' ', '_')}.html",
            mime="text/html",
            use_container_width=True,
        ) and posthog_client:
            posthog_client.capture(
                event="report_card_downloaded",
                properties={"role": role, "semester": sem_sel, "format": "html"},
            )
        if d2.download_button(
            "Télécharger les notes (CSV)",
            data=df_bul.to_csv(index=False).encode("utf-8"),
            file_name=f"notes_{mat_sel}_{sem_sel.replace(' ', '_')}.csv",
            mime="text/csv",
            use_container_width=True,
        ) and posthog_client:
            posthog_client.capture(
                event="report_card_downloaded",
                properties={"role": role, "semester": sem_sel, "format": "csv"},
            )
    else:
        st.info("Aucune note officielle enregistrée pour générer le bulletin.")

with tab_secu, contexte_utilisateur(u_name):
    st.subheader("Sécurité du compte")
    email_actuel = user_rec.get("email", "")
    rec_email_actuel = user_rec.get("recovery_email", "")

    nouveau_rec_email = st.text_input(
        "E-mail de récupération", value=rec_email_actuel, key="sec_rec_email"
    ).strip().lower()
    if st.button("Enregistrer mes coordonnées", key="btn_save_coords"):
        if nouveau_rec_email and "@" not in nouveau_rec_email:
            st.error("E-mail de récupération invalide.")
        else:
            user_rec["recovery_email"] = nouveau_rec_email
            save_data(data)
            st.success("Coordonnées mises à jour.")
            st.rerun()

    if email_actuel:
        st.caption(f"E-mail principal : {email_actuel}")

    st.divider()
    c_sec1, c_sec2 = st.columns(2)
    if c_sec1.button(
        "Changer mot de passe",
        type="primary" if st.session_state.pwd_sub_mode == "changer" else "secondary",
        use_container_width=True,
        key="sec_mode_changer",
    ):
        st.session_state.pwd_sub_mode = "changer"
        st.rerun()
    if c_sec2.button(
        "Mot de passe oublié",
        type="primary" if st.session_state.pwd_sub_mode == "oublie" else "secondary",
        use_container_width=True,
        key="sec_mode_oublie",
    ):
        st.session_state.pwd_sub_mode = "oublie"
        st.rerun()

    if st.session_state.pwd_sub_mode == "changer":
        c1, c2, c3 = st.columns(3)
        old_p = c1.text_input("Mot de passe actuel", type="password", key="pwd_old")
        new_p = c2.text_input("Nouveau mot de passe", type="password", key="pwd_new")
        new_p2 = c3.text_input("Confirmer", type="password", key="pwd_new2")
        if st.button("Mettre à jour le mot de passe", type="primary", key="btn_pwd_change"):
            if not verify_password(old_p, user_rec["salt"], user_rec["password_hash"]):
                st.error("Mot de passe actuel incorrect.")
            elif len(new_p) < 8 or new_p != new_p2:
                st.error("Les mots de passe doivent correspondre (8 caractères minimum).")
            else:
                salt, pwd_hash = hash_password(new_p)
                user_rec["salt"] = salt
                user_rec["password_hash"] = pwd_hash
                save_data(data)
                if posthog_client:
                    posthog_client.capture(event="password_updated", properties={"method": "change"})
                st.success("Mot de passe mis à jour.")
    else:
        canal_sec = st.selectbox(
            "Recevoir le code sur",
            ["E-mail principal", "E-mail de récupération"],
            key="sec_rst_canal",
        )
        if st.button("Envoyer un code de réinitialisation", key="btn_sec_send_code"):
            code = f"{secrets.randbelow(1_000_000):06d}"
            user_rec["reset_code"] = code
            user_rec["reset_expires_at"] = time.time() + CODE_TTL_SECONDS
            save_data(data)
            cible = rec_email_actuel if canal_sec == "E-mail de récupération" else email_actuel
            ok_mail, err_mail = envoyer_code_verification([cible], code, "Réinitialisation") if cible else (False, "E-mail absent.")
            if ok_mail:
                st.success("Code envoyé par e-mail (valide 5 minutes).")
            else:
                st.error(f"E-mail absent ou envoi indisponible : {err_mail}")

        rc1, rc2, rc3 = st.columns(3)
        r_code = rc1.text_input("Code à 6 chiffres", key="sec_rst_code").strip()
        r_pass = rc2.text_input("Nouveau mot de passe", type="password", key="sec_rst_pass")
        r_pass2 = rc3.text_input("Confirmer", type="password", key="sec_rst_pass2")
        if st.button("Valider la réinitialisation", type="primary", key="btn_sec_do_reset"):
            if time.time() > user_rec.get("reset_expires_at", 0):
                st.error("Code expiré.")
            elif not hmac.compare_digest(r_code, user_rec.get("reset_code") or ""):
                st.error("Code incorrect.")
            elif len(r_pass) < 8 or r_pass != r_pass2:
                st.error("Les mots de passe doivent correspondre (8 caractères minimum).")
            else:
                salt, pwd_hash = hash_password(r_pass)
                user_rec["salt"] = salt
                user_rec["password_hash"] = pwd_hash
                user_rec["reset_code"] = None
                user_rec["reset_expires_at"] = 0
                save_data(data)
                if posthog_client:
                    posthog_client.capture(event="password_updated", properties={"method": "reset_security_tab"})
                st.success("Mot de passe réinitialisé.")

if tab_admin is not None:
    with tab_admin, contexte_utilisateur(u_name):
        st.subheader("Paramètres de l'établissement")
        s_cfg = data["school_settings"]
        sc1, sc2, sc3 = st.columns(3)
        school_name = sc1.text_input("Nom de l'école", value=s_cfg.get("school_name", ""), key="adm_school_name")
        academic_year = sc2.text_input("Année scolaire", value=s_cfg.get("academic_year", "2026-2027"), key="adm_year")
        director_title = sc3.text_input("Titre direction", value=s_cfg.get("director_title", "Le Directeur"), key="adm_dir")
        inc_cond = st.checkbox(
            "Inclure la conduite dans la moyenne générale",
            value=bool(s_cfg.get("include_conduct_in_avg")),
            key="adm_inc_cond",
        )
        if st.button("Enregistrer les paramètres", key="btn_save_school_cfg"):
            s_cfg["school_name"] = school_name.strip() or "Établissement Scolaire"
            s_cfg["academic_year"] = academic_year.strip() or "2026-2027"
            s_cfg["director_title"] = director_title.strip() or "Le Directeur"
            s_cfg["include_conduct_in_avg"] = inc_cond
            save_data(data)
            st.success("Paramètres enregistrés.")
            st.rerun()

        st.divider()
        st.subheader("Import et matricules")
        if ROSTERS_DIR.exists() and st.button("Importer le dossier classes_csv/*.csv", key="btn_imp_dir"):
            rapport = importer_dossier_classes(data)
            if posthog_client and sum(rapport.values()):
                posthog_client.capture(
                    event="students_enrolled",
                    properties={
                        "source": "folder",
                        "student_count": sum(rapport.values()),
                        "class_count": len(rapport),
                    },
                )
            st.success(f"Import terminé : {rapport}")
            st.rerun()

        classe_import = st.selectbox("Classe cible", ALL_CLASSES, key="stu_imp_cls")
        mode_import = st.radio(
            "Source",
            ["Fichier CSV", "Coller depuis Excel / Texte"],
            horizontal=True,
            key="stu_imp_mode",
        )

        if mode_import == "Fichier CSV":
            csv_up = st.file_uploader(
                "CSV (nom, prenom, date_naissance, optionnel : parent_user)",
                type=["csv"],
                key="stu_csv_cls",
            )
            if csv_up is not None and st.button("Générer les matricules", type="primary", key="btn_imp_csv_cls"):
                df_in = pd.read_csv(io.BytesIO(csv_up.getvalue()), sep=None, engine="python")
                df_in.columns = [str(c).strip().lower() for c in df_in.columns]
                nb, crees = inscrire_lot_eleves(data, df_in.to_dict(orient="records"), classe_import)
                if nb:
                    if posthog_client:
                        posthog_client.capture(
                            event="students_enrolled",
                            properties={"source": "csv_file", "student_count": nb, "class_level": classe_import},
                        )
                    st.success(f"{nb} matricule(s) généré(s) pour {classe_import}.")
                    st.dataframe(pd.DataFrame(crees)[["matricule", "nom", "prenom", "date_naissance", "classe"]], use_container_width=True)
                else:
                    st.warning("Aucun nouvel élève ajouté.")
        else:
            texte_lot = st.text_area(
                "Format : Nom;Prénom;Date de naissance",
                height=140,
                key="stu_txt_lot",
            )
            if st.button("Générer les matricules", type="primary", key="btn_imp_txt_cls"):
                lignes_lot = []
                for raw_line in texte_lot.splitlines():
                    parts = [p.strip() for p in raw_line.replace("\t", ";").replace(",", ";").split(";")]
                    if len(parts) >= 3:
                        lignes_lot.append(
                            {
                                "nom": parts[0],
                                "prenom": parts[1],
                                "date_naissance": parts[2],
                                "parent_user": parts[3] if len(parts) >= 4 else "",
                            }
                        )
                nb, crees = inscrire_lot_eleves(data, lignes_lot, classe_import)
                if nb:
                    if posthog_client:
                        posthog_client.capture(
                            event="students_enrolled",
                            properties={"source": "pasted_text", "student_count": nb, "class_level": classe_import},
                        )
                    st.success(f"{nb} matricule(s) généré(s) pour {classe_import}.")
                    st.dataframe(pd.DataFrame(crees)[["matricule", "nom", "prenom", "date_naissance", "classe"]], use_container_width=True)
                else:
                    st.warning("Aucun nouvel élève ajouté.")

        if data.get("rosters"):
            st.caption("Classes : " + ", ".join(sorted(data["rosters"].keys())))

        if data["students"]:
            rows_cls = [v for v in data["students"].values() if v.get("classe") == classe_import]
            if rows_cls:
                df_exp = pd.DataFrame(rows_cls)[["matricule", "nom", "prenom", "date_naissance", "classe", "statut"]]
                st.download_button(
                    f"Exporter {classe_import} (CSV)",
                    data=df_exp.to_csv(index=False).encode("utf-8"),
                    file_name=f"matricules_{classe_import.replace(' ', '_')}.csv",
                    mime="text/csv",
                    key="btn_exp_cls_csv",
                )

            rows_stu = [
                {
                    "matricule": m,
                    "nom": v.get("nom"),
                    "prenom": v.get("prenom"),
                    "naissance": v.get("date_naissance"),
                    "classe": v.get("classe"),
                    "statut": v.get("statut"),
                    "parents": ", ".join(v.get("tuteur_users") or []),
                }
                for m, v in sorted(data["students"].items())
            ]
            st.dataframe(pd.DataFrame(rows_stu), use_container_width=True)

            tr1, tr2, tr3 = st.columns(3)
            mat_tr = tr1.selectbox("Transférer / modifier", sorted(data["students"].keys()), key="stu_tr_mat")
            nouvelle_cls = tr2.selectbox("Nouvelle classe", ALL_CLASSES, key="stu_tr_cls")
            nouveau_statut = tr3.selectbox("Statut", STATUTS_ELEVE, key="stu_tr_stat")
            if st.button("Mettre à jour la fiche élève", key="btn_upd_stu"):
                ancienne_cls = data["students"][mat_tr].get("classe")
                data["students"][mat_tr]["classe"] = nouvelle_cls
                data["students"][mat_tr]["statut"] = nouveau_statut
                for c_name in {c for c in (ancienne_cls, nouvelle_cls) if c}:
                    data["rosters"][c_name] = {
                        "updated_at": int(time.time()),
                        "matricules": sorted(
                            m for m, s in data["students"].items() if s.get("classe") == c_name
                        ),
                    }
                save_data(data)
                if posthog_client:
                    posthog_client.capture(
                        event="student_record_updated",
                        properties={
                            "status": nouveau_statut,
                            "class_level": nouvelle_cls,
                            "class_changed": ancienne_cls != nouvelle_cls,
                        },
                    )
                st.success(f"Fiche {mat_tr} mise à jour.")
                st.rerun()

        st.divider()
        st.subheader("Comptes enregistrés")
        users_rows = [
            {
                "utilisateur": k,
                "role": v.get("role"),
                "email": v.get("email"),
                "eleve_id": v.get("eleve_id"),
                "verifie": v.get("verified"),
            }
            for k, v in data.get("users", {}).items()
        ]
        st.dataframe(pd.DataFrame(users_rows), use_container_width=True)
