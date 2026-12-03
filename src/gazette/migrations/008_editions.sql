-- TD 7 : l'édition de 7 h. Une ligne par jour (publiée ou refusée), pour répondre à
-- « a-t-elle paru chaque jour, à quelle heure, avec quel modèle ? » en une requête.
CREATE TABLE IF NOT EXISTS editions (
    jour            DATE PRIMARY KEY,          -- un numéro par jour
    run_id          TEXT REFERENCES runs_themes (run_id) ON DELETE SET NULL,
    verdict         TEXT NOT NULL,             -- 'publie' | 'refuse'
    publie          BOOLEAN NOT NULL,
    nb_articles     INTEGER NOT NULL DEFAULT 0,
    nb_sources      INTEGER NOT NULL DEFAULT 0,
    nb_pqr          INTEGER NOT NULL DEFAULT 0,
    nb_pqn          INTEGER NOT NULL DEFAULT 0,
    version_modele  TEXT,
    genere_le       TIMESTAMPTZ NOT NULL,
    chemin          TEXT,                      -- editions/AAAA-MM-JJ.html si publiée
    problemes       JSONB NOT NULL DEFAULT '[]'::jsonb  -- contrôles franchis si refusée
);