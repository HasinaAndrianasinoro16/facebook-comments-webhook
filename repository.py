import oracledb

CLOB = oracledb.DB_TYPE_CLOB

# Tant que la réponse n'est pas partie, une modification du texte relance le traitement
REPROCESS_STATUSES = "'CREE', 'CREER', 'PROPOSITION_REPONSE', 'ERREUR_LLM'"

# ----------------------------------------------------------------------------- publication
INSERT_PUBLICATION = """
INSERT INTO publication (id_pub, source, updated_at)
SELECT :id_pub, :source, CURRENT_TIMESTAMP FROM dual
WHERE NOT EXISTS (SELECT 1 FROM publication p WHERE p.id_pub = :id_pub)
"""

UPDATE_PUBLICATION = """
UPDATE publication
SET versions   = CASE WHEN descriptions IS NULL THEN versions ELSE versions + 1 END,
    updated_at = CASE WHEN descriptions IS NULL THEN updated_at ELSE CURRENT_TIMESTAMP END,
    descriptions = :descriptions
WHERE id_pub = :id_pub
  AND (descriptions IS NULL OR DBMS_LOB.COMPARE(descriptions, :descriptions) <> 0)
"""

DELETE_PUBLICATION = """
UPDATE publication
SET deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP, versions = versions + 1
WHERE id_pub = :id_pub AND deleted_at IS NULL
"""

# ----------------------------------------------------------------------------- commentaire
INSERT_COMMENT = """
INSERT INTO commentaire (publication_id, created_by, updated_by, statut, id_com, updated_at)
SELECT p.id, :author, :author, 'CREE', :id_com, CURRENT_TIMESTAMP FROM publication p
WHERE p.id_pub = :id_pub
  AND NOT EXISTS (SELECT 1 FROM commentaire c WHERE c.id_com = :id_com)
"""

UPDATE_COMMENT = f"""
UPDATE commentaire
SET versions   = CASE WHEN contenu IS NULL THEN versions ELSE versions + 1 END,
    updated_at = CASE WHEN contenu IS NULL THEN updated_at ELSE CURRENT_TIMESTAMP END,
    created_by = CASE WHEN created_by IS NULL THEN :author ELSE created_by END,
    updated_by = CASE WHEN contenu IS NULL THEN updated_by ELSE :author END,
    statut     = CASE WHEN contenu IS NOT NULL AND statut IN ({REPROCESS_STATUSES})
                      THEN 'CREE' ELSE statut END,
    contenu    = :contenu
WHERE id_com = :id_com
  AND deleted_at IS NULL
  AND (contenu IS NULL OR DBMS_LOB.COMPARE(contenu, :contenu) <> 0)
"""

DELETE_COMMENT = """
UPDATE commentaire
SET deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP, versions = versions + 1
WHERE id_com = :id_com AND deleted_at IS NULL
"""

FILL_COMMENT = """
UPDATE commentaire SET contenu = :contenu
WHERE id_com = :id_com AND contenu IS NULL AND deleted_at IS NULL
"""

SELECT_MISSING_CONTENT = """
SELECT c.id_com, p.id_pub
FROM commentaire c
JOIN publication p ON p.id = c.publication_id
WHERE c.contenu IS NULL AND c.deleted_at IS NULL AND p.deleted_at IS NULL
ORDER BY c.created_at DESC
FETCH FIRST :max_rows ROWS ONLY
"""

# ----------------------------------------------------------------------------- reaction
INSERT_REACTION = """
INSERT INTO reaction (id_commentaire, reaction, created_by, updated_at)
SELECT c.id, :reaction, :author, CURRENT_TIMESTAMP FROM commentaire c
WHERE c.id_com = :id_com
  AND NOT EXISTS (SELECT 1 FROM reaction r WHERE r.id_commentaire = c.id AND r.created_by = :author)
"""

UPDATE_REACTION = """
UPDATE reaction
SET reaction = :reaction, updated_by = :author, updated_at = CURRENT_TIMESTAMP,
    version = version + 1, deleted_at = NULL
WHERE created_by = :author
  AND id_commentaire = (SELECT c.id FROM commentaire c WHERE c.id_com = :id_com)
  AND (reaction IS NULL OR reaction <> :reaction OR deleted_at IS NOT NULL)
"""

DELETE_REACTION = """
UPDATE reaction
SET deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP,
    updated_by = :author, version = version + 1
WHERE created_by = :author AND deleted_at IS NULL
  AND id_commentaire = (SELECT c.id FROM commentaire c WHERE c.id_com = :id_com)
"""


def _many(conn, sql: str, rows: list[dict], clobs: tuple = ()) -> int:
    """Exécute une requête pour toutes les lignes en un seul aller-retour. Renvoie le nombre de lignes touchées."""
    if not rows:
        return 0
    with conn.cursor() as cursor:  # un curseur par requête : le typage CLOB ne déborde pas sur la suivante
        if clobs:
            cursor.setinputsizes(**{name: CLOB for name in clobs})
        cursor.executemany(sql, rows)
        return cursor.rowcount


def write_batch(conn, batch: dict) -> dict:
    """Écrit un lot (publications, puis commentaires, puis réactions). L'appelant valide la transaction."""
    counts = {}

    pubs = batch["publications"]
    live = [p for p in pubs if not p["deleted"]]
    counts["publications_creees"] = _many(
        conn, INSERT_PUBLICATION, [{"id_pub": p["id_pub"], "source": p["source"]} for p in live]
    )
    counts["publications_modifiees"] = _many(
        conn, UPDATE_PUBLICATION,
        [{"id_pub": p["id_pub"], "descriptions": p["descriptions"]} for p in live if p["descriptions"]],
        clobs=("descriptions",),
    )
    counts["publications_supprimees"] = _many(
        conn, DELETE_PUBLICATION, [{"id_pub": p["id_pub"]} for p in pubs if p["deleted"]]
    )

    comments = batch["comments"]
    live = [c for c in comments if not c["deleted"]]
    counts["commentaires_crees"] = _many(
        conn, INSERT_COMMENT,
        [{"id_com": c["id_com"], "id_pub": c["id_pub"], "author": c["author"]} for c in live],
    )
    counts["commentaires_modifies"] = _many(
        conn, UPDATE_COMMENT,
        [{"id_com": c["id_com"], "author": c["author"], "contenu": c["contenu"]} for c in live if c["contenu"]],
        clobs=("contenu",),
    )
    counts["commentaires_supprimes"] = _many(
        conn, DELETE_COMMENT, [{"id_com": c["id_com"]} for c in comments if c["deleted"]]
    )

    reactions = batch["reactions"]
    live = [r for r in reactions if not r["deleted"]]
    counts["reactions_creees"] = _many(
        conn, INSERT_REACTION,
        [{"id_com": r["id_com"], "author": r["author"], "reaction": r["reaction"]} for r in live],
    )
    counts["reactions_modifiees"] = _many(
        conn, UPDATE_REACTION,
        [{"id_com": r["id_com"], "author": r["author"], "reaction": r["reaction"]} for r in live if r["reaction"]],
    )
    counts["reactions_supprimees"] = _many(
        conn, DELETE_REACTION,
        [{"id_com": r["id_com"], "author": r["author"]} for r in reactions if r["deleted"]],
    )
    return counts


def select_missing_content(conn, max_rows: int) -> list[tuple]:
    """Commentaires enregistrés sans texte : [(id_com, id_pub), ...]."""
    with conn.cursor() as cursor:
        cursor.execute(SELECT_MISSING_CONTENT, {"max_rows": max_rows})
        return [(row[0], row[1]) for row in cursor]


def fill_contents(conn, rows: list[dict]) -> int:
    """Renseigne le texte de commentaires qui n'en avaient pas : [{'id_com', 'contenu'}, ...]."""
    return _many(conn, FILL_COMMENT, rows, clobs=("contenu",))


def existing_with_content(conn, ids) -> set:
    """Parmi ces identifiants, ceux qui sont déjà en base avec leur texte (pour le rejeu du dump)."""
    ids, found = list(ids), set()
    with conn.cursor() as cursor:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            placeholders = ",".join(f":{i}" for i in range(1, len(chunk) + 1))
            cursor.execute(
                f"SELECT id_com FROM commentaire WHERE contenu IS NOT NULL AND id_com IN ({placeholders})",
                chunk,
            )
            found.update(row[0] for row in cursor)
    return found