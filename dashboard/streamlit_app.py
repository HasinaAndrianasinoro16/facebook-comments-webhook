"""Vue Streamlit pour consulter le contenu de la base Oracle du webhook Facebook.

Lancement (depuis la racine du projet) :
    streamlit run views/streamlit_app.py
"""

import sys
from pathlib import Path

# Permet d'importer config.py, db.py, etc. depuis le dossier parent
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import oracledb
import pandas as pd
import streamlit as st

from config import DB_ENABLED, DB_HOST, DB_PORT, DB_SERVICE_NAME, DB_USERNAME, SOURCE_NAME
from db.db import connection

st.set_page_config(
    page_title="Facebook Webhook — Base Oracle",
    page_icon=">",
    layout="wide",
)


# --------------------------------------------------------------------------- requêtes
@st.cache_data(ttl=30)
def load_publications(limit: int = 500) -> pd.DataFrame:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, id_pub, source, descriptions, versions,
                       created_at, updated_at, deleted_at
                FROM publication
                ORDER BY created_at DESC
                FETCH FIRST :n ROWS ONLY
                """,
                {"n": limit},
            )
            rows = cur.fetchall()
            cols = [d[0].lower() for d in cur.description]
    return pd.DataFrame(rows, columns=cols)


@st.cache_data(ttl=30)
def load_comments(limit: int = 500) -> pd.DataFrame:
    for attempt in range(2):
        try:
            with connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT c.id, c.id_com, p.id_pub, c.created_by, c.updated_by,
                               c.statut, c.contenu, c.versions,
                               c.created_at, c.updated_at, c.deleted_at
                        FROM commentaire c
                        JOIN publication p ON p.id = c.publication_id
                        ORDER BY c.created_at DESC
                        FETCH FIRST :n ROWS ONLY
                        """,
                        {"n": limit},
                    )
                    rows = cur.fetchall()
                    cols = [d[0].lower() for d in cur.description]
            return pd.DataFrame(rows, columns=cols)
        except oracledb.InterfaceError as exc:
            if attempt == 0 and "DPY-1001" in str(exc):
                continue  # retente une fois avec une nouvelle connexion du pool
            raise
    return pd.DataFrame()

@st.cache_data(ttl=30)
def load_reactions(limit: int = 500) -> pd.DataFrame:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT r.id, r.reaction, r.created_by, r.updated_by,
                       c.id_com, p.id_pub, r.version,
                       r.created_at, r.updated_at, r.deleted_at
                FROM reaction r
                JOIN commentaire c ON c.id = r.id_commentaire
                JOIN publication p ON p.id = c.publication_id
                ORDER BY r.created_at DESC
                FETCH FIRST :n ROWS ONLY
                """,
                {"n": limit},
            )
            rows = cur.fetchall()
            cols = [d[0].lower() for d in cur.description]
    return pd.DataFrame(rows, columns=cols)


@st.cache_data(ttl=30)
def load_counts() -> dict:
    with connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM publication")
            pubs = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM commentaire")
            coms = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM reaction")
            reacts = cur.fetchone()[0]
    return {"publications": pubs, "commentaires": coms, "reactions": reacts}


# --------------------------------------------------------------------------- interface
def main() -> None:
    st.title("📊 Facebook Webhook — Base Oracle")

    # Bandeau de connexion
    if not DB_ENABLED:
        st.error(
            "La base n'est pas configurée. Vérifiez `DB_HOST`, `DB_PORT`, "
            "`DB_SERVICE_NAME`, `DB_USERNAME` et `DB_PASSWORD` dans le `.env`."
        )
        st.stop()

    st.caption(
        f"Connecté à **{DB_HOST}:{DB_PORT}/{DB_SERVICE_NAME}** "
        f"en tant que **{DB_USERNAME}** — source : `{SOURCE_NAME}`"
    )

    # Test de connexion
    try:
        with connection() as conn:
            version = conn.version
            # Force un ping complet
            conn.ping()
        st.success(f"Connexion Oracle OK (version {version})")
    except Exception as exc:
        st.error(f"Connexion Oracle impossible : {exc}")
        st.stop()

    # Compteurs
    try:
        counts = load_counts()
    except Exception as exc:
        st.error(f"Impossible de lire les compteurs : {exc}")
        st.stop()

    col1, col2, col3 = st.columns(3)
    col1.metric("Publications", counts["publications"])
    col2.metric("Commentaires", counts["commentaires"])
    col3.metric("Réactions", counts["reactions"])

    st.divider()

    # Onglets
    tab_pubs, tab_coms, tab_reacts = st.tabs(
        ["📰 Publications", "💬 Commentaires", "👍 Réactions"]
    )

    limit = st.sidebar.slider(
        "Nombre de lignes à afficher (par table)", 10, 2000, 200, step=10
    )

    with tab_pubs:
        render_publications(limit)

    with tab_coms:
        render_comments(limit)

    with tab_reacts:
        render_reactions(limit)


def render_publications(limit: int) -> None:
    try:
        df = load_publications(limit)
    except Exception as exc:
        st.error(f"Erreur de lecture des publications : {exc}")
        return

    if df.empty:
        st.info("Aucune publication en base.")
        return

    # Filtre texte
    search = st.text_input("Filtrer par `id_pub` ou `descriptions`", key="search_pub")
    if search:
        mask = (
            df["id_pub"].astype(str).str.contains(search, case=False, na=False)
            | df["descriptions"].astype(str).str.contains(search, case=False, na=False)
        )
        df = df[mask]

    # Filtre supprimés
    only_deleted = st.checkbox("Afficher uniquement les supprimées", key="deleted_pub")
    if only_deleted:
        df = df[df["deleted_at"].notna()]

    df_display = df.copy()
    df_display["descriptions"] = df_display["descriptions"].apply(_truncate_clob)
    df_display["deleted_at"] = df_display["deleted_at"].astype(str)

    st.dataframe(df_display, use_container_width=True, hide_index=True)
    st.caption(f"{len(df_display)} ligne(s) affichée(s)")

    # Détail d'une publication
    if not df.empty:
        st.subheader("Détail d'une publication")
        selected = st.selectbox(
            "Choisir un `id_pub`", df["id_pub"].astype(str).tolist(), key="sel_pub"
        )
        if selected:
            row = df[df["id_pub"].astype(str) == selected].iloc[0]
            st.write(f"**id_pub** : `{row['id_pub']}`")
            st.write(f"**source** : `{row['source']}`")
            st.write(f"**versions** : `{row['versions']}`")
            st.write(f"**created_at** : `{row['created_at']}`")
            st.write(f"**updated_at** : `{row['updated_at']}`")
            st.write(f"**deleted_at** : `{row['deleted_at']}`")
            st.text_area(
                "descriptions",
                _clob_to_str(row["descriptions"]) or "",
                height=150,
                disabled=True,
            )


def render_comments(limit: int) -> None:
    try:
        df = load_comments(limit)
    except Exception as exc:
        st.error(f"Erreur de lecture des commentaires : {exc}")
        return

    if df.empty:
        st.info("Aucun commentaire en base.")
        return

    search = st.text_input("Filtrer par `id_com`, `created_by` ou `contenu`", key="search_com")
    if search:
        mask = (
            df["id_com"].astype(str).str.contains(search, case=False, na=False)
            | df["created_by"].astype(str).str.contains(search, case=False, na=False)
            | df["contenu"].astype(str).str.contains(search, case=False, na=False)
        )
        df = df[mask]

    only_deleted = st.checkbox("Afficher uniquement les supprimés", key="deleted_com")
    if only_deleted:
        df = df[df["deleted_at"].notna()]

    df_display = df.copy()
    df_display["contenu"] = df_display["contenu"].apply(_truncate_clob)
    df_display["deleted_at"] = df_display["deleted_at"].astype(str)

    st.dataframe(df_display, use_container_width=True, hide_index=True)
    st.caption(f"{len(df_display)} ligne(s) affichée(s)")

    # Détail d'un commentaire
    if not df.empty:
        st.subheader("Détail d'un commentaire")
        selected = st.selectbox(
            "Choisir un `id_com`", df["id_com"].astype(str).tolist(), key="sel_com"
        )
        if selected:
            row = df[df["id_com"].astype(str) == selected].iloc[0]
            st.write(f"**id_com** : `{row['id_com']}`")
            st.write(f"**id_pub** : `{row['id_pub']}`")
            st.write(f"**created_by** : `{row['created_by']}`")
            st.write(f"**statut** : `{row['statut']}`")
            st.write(f"**versions** : `{row['versions']}`")
            st.write(f"**created_at** : `{row['created_at']}`")
            st.write(f"**updated_at** : `{row['updated_at']}`")
            st.write(f"**deleted_at** : `{row['deleted_at']}`")
            st.text_area(
                "contenu",
                _clob_to_str(row["contenu"]) or "",
                height=150,
                disabled=True,
            )


def render_reactions(limit: int) -> None:
    try:
        df = load_reactions(limit)
    except Exception as exc:
        st.error(f"Erreur de lecture des réactions : {exc}")
        return

    if df.empty:
        st.info("Aucune réaction en base.")
        return

    search = st.text_input("Filtrer par `id_com`, `created_by` ou `reaction`", key="search_react")
    if search:
        mask = (
            df["id_com"].astype(str).str.contains(search, case=False, na=False)
            | df["created_by"].astype(str).str.contains(search, case=False, na=False)
            | df["reaction"].astype(str).str.contains(search, case=False, na=False)
        )
        df = df[mask]

    only_deleted = st.checkbox("Afficher uniquement les supprimées", key="deleted_react")
    if only_deleted:
        df = df[df["deleted_at"].notna()]

    # Répartition par type de réaction
    st.subheader("Répartition par type")
    repartition = (
        df["reaction"].fillna("(aucune)").astype(str).value_counts().reset_index()
    )
    repartition.columns = ["réaction", "nombre"]
    st.bar_chart(repartition.set_index("réaction"))

    df_display = df.copy()
    df_display["deleted_at"] = df_display["deleted_at"].astype(str)
    st.dataframe(df_display, use_container_width=True, hide_index=True)
    st.caption(f"{len(df_display)} ligne(s) affichée(s)")


# --------------------------------------------------------------------------- helpers
def _clob_to_str(value) -> str | None:
    """Convertit un CLOB Oracle (ou une valeur nulle) en chaîne Python."""
    if value is None:
        return None
    # oracledb renvoie un CLOB ou une str selon le mode
    if hasattr(value, "read"):
        return value.read()
    return str(value)


def _truncate_clob(value, max_len: int = 200) -> str | None:
    """Tronque un CLOB pour l'affichage tabulaire."""
    text = _clob_to_str(value)
    if text is None:
        return None
    return text if len(text) <= max_len else text[:max_len] + "…"


if __name__ == "__main__":
    main()