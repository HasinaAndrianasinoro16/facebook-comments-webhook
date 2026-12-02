CREATE TABLE publication (
    id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_pub VARCHAR2(255) NOT NULL,
    source VARCHAR2(20) NOT NULL,
    descriptions CLOB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP,
    deleted_at TIMESTAMP,
    versions NUMBER DEFAULT 1,

    CONSTRAINT uk_publication_externe
        UNIQUE (id_pub)
);

CREATE TABLE commentaire (
    id NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    publication_id NUMBER NOT NULL,
    created_by VARCHAR2(100),
    updated_by VARCHAR2(100),
    contenu CLOB,
    statut VARCHAR2(50) DEFAULT 'CREER',
    id_com VARCHAR2(100),
    proposition_reponse CLOB,
    categorie VARCHAR2(200),
    urgence VARCHAR2(50),
    sentiment VARCHAR2(50),
    reponse_final CLOB,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP,
    deleted_at TIMESTAMP,
    versions NUMBER DEFAULT 1,

    CONSTRAINT fk_commentaire_publication
        FOREIGN KEY (publication_id)
        REFERENCES publication(id),

    CONSTRAINT uk_commentaire_externe
        UNIQUE (id_com),
);

CREATE TABLE reaction (
    id              NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_commentaire  NUMBER NOT NULL,
    reaction        VARCHAR2(100),
    created_by      VARCHAR2(100),
    updated_by      VARCHAR2(100),
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP,
    deleted_at      TIMESTAMP,
    version         NUMBER DEFAULT 1,

    CONSTRAINT fk_reaction_commentaire
        FOREIGN KEY (id_commentaire)
        REFERENCES commentaire(id)
);

-- statut 
--  'CREE',
--  'PROPOSITION_REPONSE',
--  'ERREUR_LLM',
--  'VALIDE',
--  'EN_ATTENTE_REPONSE',
--  'ERREUR_REPONSE',
--  'REPONDU'

CREATE OR REPLACE VIEW v_commentaires_a_traiter AS
SELECT
    c.id                  AS comment_id,
    c.publication_id      AS publication_id,
    c.id_com              AS id_com,
    c.contenu             AS contenu,
    c.statut              AS statut,
    c.created_at          AS created_at,
    p.id_pub              AS id_pub,
    p.source              AS source,
    p.descriptions        AS publication_description,
    (SELECT COUNT(*)
       FROM reaction r
      WHERE r.id_commentaire = c.id
        AND r.deleted_at IS NULL) AS nb_reactions
FROM commentaire c
JOIN publication p
    ON p.id = c.publication_id
WHERE c.statut IN ('CREE', 'CREER')
  AND c.deleted_at IS NULL
  AND p.deleted_at IS NULL
  AND c.contenu IS NOT NULL;