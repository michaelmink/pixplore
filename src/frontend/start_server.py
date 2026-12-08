# app.py
import base64
import io
import math
import os
import re
import threading
from urllib.parse import unquote

import chromadb
import requests
import streamlit as st
from PIL import Image

# -------------------------------
# Konfiguration
# -------------------------------

# Base path (GCS FUSE mount on Cloud Run, local dir otherwise)
BASE_PATH = os.getenv("BASE_PATH", "/tmp/images")
THUMBNAIL_PATH = os.path.join(BASE_PATH, "thumbnails")
TEXT2VEC_URL = os.getenv("TEXT2VEC_URL", "http://localhost:8081")
CHROMA_HOST = os.getenv("CHROMA_HOST", "")
CHROMA_URL = os.getenv("CHROMA_URL", "")
# leer -> kein Original-Download (z.B. Cloud Run ohne java-api)
JAVA_API_URL = os.getenv("JAVA_API_URL", "")


def _get_id_token(audience: str) -> str | None:
    """Fetch ID token from GCP metadata server (only works on Cloud Run)."""
    try:
        token_resp = requests.get(
            "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity",
            params={"audience": audience},
            headers={"Metadata-Flavor": "Google"},
            timeout=2,
        )
        if token_resp.status_code == 200:
            return token_resp.text
    except Exception:
        pass
    return None


def _warm_up_text2vec():
    """Ping text2vec so a scaled-to-zero instance starts before the first search."""
    try:
        headers = {}
        token = _get_id_token(TEXT2VEC_URL)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        requests.get(f"{TEXT2VEC_URL}/health", headers=headers, timeout=300)
    except Exception:
        pass


if not st.session_state.get("text2vec_warmup_started"):
    st.session_state.text2vec_warmup_started = True
    threading.Thread(target=_warm_up_text2vec, daemon=True).start()


def _get_chroma_client():
    """Return HttpClient for Cloud Run/GKE, or PersistentClient for local."""
    if CHROMA_URL:
        # Cloud Run: full URL like https://chromadb-xxxxx-ew.a.run.app
        from urllib.parse import urlparse

        parsed = urlparse(CHROMA_URL)
        ssl = parsed.scheme == "https"
        port = parsed.port or (443 if ssl else 8000)
        headers = {}
        token = _get_id_token(CHROMA_URL)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return chromadb.HttpClient(
            host=parsed.hostname, port=port, ssl=ssl, headers=headers
        )

    if CHROMA_HOST:
        return chromadb.HttpClient(host=CHROMA_HOST, port=8000)

    # chromadb-client ships only the HTTP client; embedded mode needs a server.
    raise RuntimeError(
        "No ChromaDB server configured. Set CHROMA_HOST or CHROMA_URL "
        "(e.g. start the chromadb service from docker-compose)."
    )


# chromadb client
@st.cache_resource(ttl=60)
def get_chromadb_data():
    client = _get_chroma_client()
    collection = client.get_collection("image_tags")
    results = collection.get(include=["metadatas", "documents"])
    print(f"Loaded {len(results['ids'])} images from ChromaDB collection 'image_tags'")
    metadata = {}
    for doc_id, meta in zip(results["ids"], results["metadatas"]):
        metadata[doc_id] = meta
    return metadata


image_metadata = get_chromadb_data()


@st.cache_resource(ttl=60)
def get_embedding_collection():
    client = _get_chroma_client()
    return client.get_collection("image_embeddings")


def search_by_text(query: str, n_results: int = 50):
    """Get text embedding from text2vec service and query ChromaDB for similar images."""
    try:
        headers = {"Content-Type": "application/json"}
        token = _get_id_token(TEXT2VEC_URL)
        if token:
            headers["Authorization"] = f"Bearer {token}"

        resp = requests.post(
            f"{TEXT2VEC_URL}/embed_text",
            json={"text": query},
            headers=headers,
            timeout=180,
        )
        resp.raise_for_status()
        text_embedding = resp.json()["embedding"]

        collection = get_embedding_collection()
        results = collection.query(
            query_embeddings=[text_embedding],
            n_results=n_results,
            include=["distances"],
        )
        return list(zip(results["ids"][0], results["distances"][0]))
    except Exception as e:
        st.error(f"Text-Suche fehlgeschlagen: {e}")
        return None


def fetch_original(filepath_orig: str) -> bytes:
    """Stream the original from pCloud via java-api."""
    headers = {}
    token = _get_id_token(JAVA_API_URL)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = requests.get(
        f"{JAVA_API_URL}/stream_file",
        params={"path": filepath_orig},
        headers=headers,
        timeout=120,
    )
    resp.raise_for_status()
    return resp.content


# Beispiel: Labels / Scores (kann aus DB kommen)
labels_scores = {
    "face_001.jpg": ("Person A", 0.97),
    "face_002.jpg": ("Person B", 0.88),
}

st.set_page_config(page_title="Pixplore", layout="wide")
st.title("Pixplore - AI Image Explorer")


def reset_all():
    st.cache_resource.clear()
    st.session_state.search_results = None
    st.session_state.search_query = ""
    st.session_state.filter_year = "Alle"
    st.session_state.filter_month = "Alle"
    st.session_state.filter_model = "Alle"
    st.session_state.page = 0


st.sidebar.button("🔄 Daten neu laden", on_click=reset_all)

# -------------------------------
# Filter & Suche
# -------------------------------
# Jahre und Modelle aus ChromaDB-Metadaten extrahieren
years = sorted(
    set(
        meta.get("date_taken", "")[:4]
        for meta in image_metadata.values()
        if meta.get("date_taken")
    )
)
months = sorted(
    set(
        meta.get("date_taken", "")[:7].replace(":", "-")
        for meta in image_metadata.values()
        if meta.get("date_taken")
    )
)
models = sorted(
    set(meta.get("model", "") for meta in image_metadata.values() if meta.get("model"))
)

with st.sidebar.form(key="search_form"):
    llm_input = st.text_input(
        "Search images (e.g., 'A sunset over mountains')",
        help="Bitte auf Englisch suchen – das Modell versteht nur englische Begriffe.",
        key="search_query",
    )
    selected_year = st.selectbox("Jahr", options=["Alle"] + years, key="filter_year")
    selected_month = st.selectbox(
        "Monat", options=["Alle"] + months, key="filter_month"
    )
    selected_model = st.selectbox(
        "Kamera", options=["Alle"] + models, key="filter_model"
    )
    search_submitted = st.form_submit_button("🔍 Suchen")

# Persist search results in session state
if search_submitted:
    if llm_input:
        st.session_state.search_results = search_by_text(llm_input)
    else:
        st.session_state.search_results = None

search_results = st.session_state.get("search_results")

# -------------------------------
# Alle Bilder laden
# -------------------------------
all_image_files = (
    [
        f
        for f in os.listdir(THUMBNAIL_PATH)
        if f.lower().endswith((".png", ".jpg", ".jpeg"))
    ]
    if os.path.isdir(THUMBNAIL_PATH)
    else []
)

# Build set of matching filenames from text search (ranked by similarity)
search_ranked_names = None
if search_results:
    search_ranked_names = {name: dist for name, dist in search_results}


# Filter anwenden — Thumbnail-Name zu Original-Name mappen für Metadaten-Lookup
def thumb_to_original(thumb_name):
    return thumb_name.replace("_thumb", "")


image_files = []
for f in all_image_files:
    original_name = thumb_to_original(f)
    meta = image_metadata.get(original_name, {})
    date_taken = meta.get("date_taken", "")
    model = meta.get("model", "")

    # Text search filter: only show images that matched
    if search_ranked_names is not None and original_name not in search_ranked_names:
        continue

    if selected_year != "Alle" and not date_taken.startswith(selected_year):
        continue
    if selected_month != "Alle" and not date_taken[:7].replace(":", "-").startswith(
        selected_month
    ):
        continue
    if selected_model != "Alle" and model != selected_model:
        continue
    image_files.append(f)

# Sort by similarity score when text search is active
if search_ranked_names is not None:
    image_files.sort(
        key=lambda f: search_ranked_names.get(thumb_to_original(f), float("inf"))
    )

# -------------------------------
# Pagination
# -------------------------------
IMAGES_PER_PAGE = 30

if "page" not in st.session_state:
    st.session_state.page = 0

total_pages = max(1, math.ceil(len(image_files) / IMAGES_PER_PAGE))
st.session_state.page = min(st.session_state.page, total_pages - 1)

start_idx = st.session_state.page * IMAGES_PER_PAGE
end_idx = start_idx + IMAGES_PER_PAGE
page_files = image_files[start_idx:end_idx]

st.write(
    f"{len(image_files)} Bilder | Seite {st.session_state.page + 1} von {total_pages}"
)

# -------------------------------
# Galerie: Klick auf Thumbnail zeigt Aktionen, "Groß" öffnet ein Overlay
# -------------------------------
num_cols = 6

if "selected_image" not in st.session_state:
    st.session_state.selected_image = None


def toggle_selection(filename):
    st.session_state.selected_image = (
        None if st.session_state.selected_image == filename else filename
    )


def clear_selection():
    st.session_state.selected_image = None


@st.dialog("Bild", width="large")
def show_large(filename):
    st.image(
        os.path.join(THUMBNAIL_PATH, filename),
        caption=thumb_to_original(filename),
        width="stretch",
    )


def thumb_key(filename):
    # Streamlit rendert den Key als CSS-Klasse st-key-<key>
    return "thumb_" + re.sub(r"[^A-Za-z0-9_-]", "_", filename)


PREVIEW_SIZE = 400


# mtime im Cache-Key, damit ein ersetztes Thumbnail neu verkleinert wird
@st.cache_data(max_entries=5000, show_spinner=False)
def preview_b64(path: str, mtime: float) -> str:
    with Image.open(path) as img:
        img.thumbnail((PREVIEW_SIZE, PREVIEW_SIZE))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


# Thumbnails als klickbare Buttons mit Hintergrundbild
thumb_css = []
for filename in page_files:
    path = os.path.join(THUMBNAIL_PATH, filename)
    img_data = preview_b64(path, os.path.getmtime(path))
    thumb_css.append(
        f".st-key-{thumb_key(filename)} button {{"
        f"background-image: url('data:image/jpeg;base64,{img_data}');}}"
    )
st.html(
    "<style>"
    "[class*='st-key-thumb_'] button {aspect-ratio: 1; padding: 0;"
    " border: none; border-radius: 4px; background-size: cover;"
    " background-position: center; margin-bottom: 8px;}"
    "[class*='st-key-thumb_'] button:hover {opacity: 0.85;}"
    + "".join(thumb_css)
    + "</style>"
)
selected_css = ""
if st.session_state.selected_image:
    # !important + :focus, sonst überschreibt Streamlits Fokus-Style den Rahmen am gerade geklickten Button
    sel = f".st-key-{thumb_key(st.session_state.selected_image)} button"
    selected_css = (
        f"{sel}, {sel}:focus, {sel}:focus-visible, {sel}:active"
        " {outline: 3px solid #ff4b4b !important; outline-offset: 0 !important;}"
    )
# immer rendern, damit der Style-Block beim ersten Markieren nicht neu eingefügt werden muss
st.html(f"<style>{selected_css}</style>")

open_large = None
cols = st.columns(num_cols)

for idx, filename in enumerate(page_files):
    with cols[idx % num_cols]:
        st.button(
            "\u00a0",
            key=thumb_key(filename),
            on_click=toggle_selection,
            args=(filename,),
            width="stretch",
        )

    if (idx + 1) % num_cols == 0:
        cols = st.columns(num_cols)

# Auswahl: Metadaten und Aktionen in der Sidebar unter der Suche
selected = st.session_state.selected_image
if selected:
    original_name = thumb_to_original(selected)
    meta = image_metadata.get(original_name, {})
    filepath_orig = meta.get("filepath_orig")
    with st.sidebar:
        st.divider()
        st.subheader(original_name)
        if st.button("🔍 Groß anschauen", width="stretch"):
            open_large = selected
        st.download_button(
            "💾 Original speichern",
            data=lambda: fetch_original(filepath_orig),
            file_name=unquote(os.path.basename(filepath_orig or original_name)),
            mime="image/jpeg",
            on_click="ignore",
            width="stretch",
            disabled=not (JAVA_API_URL and filepath_orig),
        )
        st.button("✖ Auswahl aufheben", on_click=clear_selection, width="stretch")
        st.markdown("**Metadaten**")
        for key, value in meta.items():
            st.write(f"**{key}:** {value}")

if open_large:
    show_large(open_large)

# -------------------------------
# Pagination Buttons
# -------------------------------
col_prev, col_info, col_next = st.columns([1, 2, 1])
with col_prev:
    if st.button("← Zurück", disabled=st.session_state.page == 0):
        st.session_state.page -= 1
        st.rerun()
with col_next:
    if st.button("Weiter →", disabled=st.session_state.page >= total_pages - 1):
        st.session_state.page += 1
        st.rerun()
