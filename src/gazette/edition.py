"""Génération de l'édition de 7 h (TD 7).

À partir des thèmes du jour (vue ``themes_du_jour``, TD 5/6) et des articles propres
(``articles_propres``, TD 4), on fabrique l'édition : une page HTML qui ressemble à une
une de journal, et un fichier JSON de même contenu (le contrat de données, pour qu'un
consommateur puisse compter dessus).

Avant de publier, des **contrôles en sortie BLOQUANTS** vérifient l'édition. Une édition
qui ne passe pas un contrôle **n'est pas publiée**, et la raison est tracée (table
``editions`` + journal). C'est le TD 8 qui fera sonner l'alerte ; ici, la trace suffit.

Chaque édition est **archivée** : ``editions/AAAA-MM-JJ.html`` (+ ``.json``), et l'édition
du jour a une **adresse stable** : ``editions/index.html``. Une ligne par édition dans la
table ``editions``.

Le pied de page porte la **version du modèle en service** (vue ``version_en_service``,
TD 6) : l'édition dit avec quel modèle elle a été fabriquée.

Lançable sans Prefect :
    python -m gazette.edition              # l'édition d'aujourd'hui
    python -m gazette.edition --forcer     # republie même si une édition du jour existe
"""

from __future__ import annotations

import argparse
import html
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import yaml

CONTRAT_VERSION = "1.0"  # version du schéma de sortie (voir docs/donnees.md)


def chemin_config() -> Path:
    return Path(__file__).resolve().parents[2] / "config" / "edition.yaml"


def dossier_editions() -> Path:
    return Path(__file__).resolve().parents[2] / "editions"


def charger_config(chemin: Path | None = None) -> dict:
    """Lit config/edition.yaml et vérifie les sections attendues."""
    chemin = Path(chemin or chemin_config())
    config = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    for section in ("format", "titres_par_theme", "controles"):
        if section not in config:
            raise ValueError(f"{chemin} : section manquante « {section} »")
    return config


# --- Les données d'une édition (objets purs, testables sans base) -----------------

@dataclass
class Titre:
    titre: str
    source: str
    lien: str
    publie_le: datetime


@dataclass
class ThemeEdition:
    nom: str
    taille: int               # nombre total d'articles du thème (pas seulement affichés)
    titres: list[Titre] = field(default_factory=list)


@dataclass
class Couverture:
    nb_articles: int
    nb_sources: int
    nb_pqr: int
    nb_pqn: int
    genere_le: datetime
    version_modele: str
    run_id: str | None = None


@dataclass
class Edition:
    jour: date
    themes: list[ThemeEdition]
    couverture: Couverture


# --- Contrôles en sortie (purs) : une édition qui ne passe pas ne part pas --------

@dataclass
class Probleme:
    code: str
    message: str


def controler_edition(edition: Edition, config: dict, *,
                      verifier_heure: bool = True) -> list[Probleme]:
    """Renvoie la liste des contrôles BLOQUANTS franchis. Liste vide = édition publiable.

    - fraicheur     : aucun titre de plus de ``age_max_heures`` (à l'heure de génération) ;
    - theme_vide    : aucun thème sans titre ;
    - doublon_lien  : aucun lien présent deux fois dans toute l'édition ;
    - trop_peu      : au moins ``min_articles`` articles et ``min_sources`` sources ;
    - trop_tard     : génération terminée avant ``heure_limite`` (contrôle du run de 7 h).
    """
    seuils = config["controles"]
    problemes: list[Probleme] = []
    gen = edition.couverture.genere_le

    # Fraîcheur : rien de plus vieux que l'âge max.
    age_max = timedelta(hours=float(seuils.get("age_max_heures", 24)))
    for theme in edition.themes:
        for t in theme.titres:
            if gen - t.publie_le > age_max:
                problemes.append(Probleme(
                    "fraicheur",
                    f"« {t.titre[:60]} » ({t.source}) date de plus de "
                    f"{seuils.get('age_max_heures', 24)} h.",
                ))
                break  # un seul exemple par thème suffit à bloquer

    # Aucun thème vide.
    for theme in edition.themes:
        if not theme.titres:
            problemes.append(Probleme("theme_vide", f"Le thème « {theme.nom} » n'a aucun titre."))

    # Aucun doublon de lien dans toute l'édition.
    vus: set[str] = set()
    for theme in edition.themes:
        for t in theme.titres:
            if t.lien in vus:
                problemes.append(Probleme("doublon_lien", f"Lien en double : {t.lien}"))
            vus.add(t.lien)

    # Assez d'articles et de sources.
    min_articles = int(seuils.get("min_articles", 10))
    if edition.couverture.nb_articles < min_articles:
        problemes.append(Probleme(
            "trop_peu_articles",
            f"{edition.couverture.nb_articles} articles (minimum {min_articles}).",
        ))
    min_sources = int(seuils.get("min_sources", 3))
    if edition.couverture.nb_sources < min_sources:
        problemes.append(Probleme(
            "trop_peu_sources",
            f"{edition.couverture.nb_sources} sources (minimum {min_sources}).",
        ))

    # Génération terminée avant l'heure limite (seulement pour le run planifié).
    if verifier_heure and seuils.get("heure_limite"):
        h, m = (int(x) for x in str(seuils["heure_limite"]).split(":"))
        limite = time(h, m)
        locale = gen.astimezone()  # fuseau de la machine
        if locale.time() > limite:
            problemes.append(Probleme(
                "trop_tard",
                f"Édition générée à {locale:%H:%M} (limite {limite:%H:%M}).",
            ))

    return problemes


# --- Rendu (purs) : HTML pour les humains, JSON pour les machines -----------------

def _fr_date(j: date) -> str:
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
            "septembre", "octobre", "novembre", "décembre"]
    return f"{j.day} {mois[j.month - 1]} {j.year}"


def rendre_json(edition: Edition) -> dict:
    """Le contenu de l'édition en données structurées (le contrat, voir docs/donnees.md)."""
    return {
        "contrat_version": CONTRAT_VERSION,
        "jour": edition.jour.isoformat(),
        "couverture": {
            "nb_articles": edition.couverture.nb_articles,
            "nb_sources": edition.couverture.nb_sources,
            "nb_pqr": edition.couverture.nb_pqr,
            "nb_pqn": edition.couverture.nb_pqn,
            "genere_le": edition.couverture.genere_le.isoformat(),
            "version_modele": edition.couverture.version_modele,
            "run_id": edition.couverture.run_id,
        },
        "themes": [
            {
                "nom": th.nom,
                "taille": th.taille,
                "titres": [
                    {"titre": t.titre, "source": t.source, "lien": t.lien,
                     "publie_le": t.publie_le.isoformat()}
                    for t in th.titres
                ],
            }
            for th in edition.themes
        ],
    }


def rendre_html(edition: Edition) -> str:
    """Une page HTML autonome (styles inclus) : une une de journal, archivable telle quelle."""
    e = html.escape
    cov = edition.couverture
    lignes: list[str] = []
    for i, th in enumerate(edition.themes, start=1):
        lignes.append('  <article class="theme">')
        lignes.append('    <h2 class="theme__titre">')
        lignes.append(f'      <span class="theme__num">{i:02d}</span>')
        lignes.append(f'      <span class="theme__nom">{e(th.nom)}</span>')
        lignes.append(f'      <span class="theme__compte">{th.taille} articles</span>')
        lignes.append('    </h2>')
        lignes.append('    <ul class="titres">')
        for t in th.titres:
            lignes.append(
                f'      <li><a href="{e(t.lien)}" target="_blank" rel="noopener">'
                f'{e(t.titre)}</a><span class="source">{e(t.source)}</span></li>'
            )
        lignes.append('    </ul>')
        lignes.append('  </article>')
    corps = "\n".join(lignes)
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>La gazette — {e(_fr_date(edition.jour))}</title>
<style>
  :root {{
    --encre:#1b1a17; --gris:#6c6a63; --hair:#d7d4ca; --rule:#201f1c;
    --fond:#f4f1e9; --carte:#fbfaf5; --accent:#8b1e1e;
  }}
  * {{ box-sizing:border-box; }}
  body {{
    margin:0; background:var(--fond); color:var(--encre);
    font-family:"Iowan Old Style","Palatino Linotype",Georgia,"Times New Roman",serif;
    line-height:1.55; -webkit-font-smoothing:antialiased;
  }}
  .page {{ max-width:840px; margin:0 auto; padding:2.5rem 1.5rem 4rem; }}

  .masthead {{ text-align:center; border-bottom:4px double var(--rule); padding-bottom:1rem; }}
  .masthead .kicker {{
    font-family:system-ui,-apple-system,sans-serif; text-transform:uppercase;
    letter-spacing:.34em; font-size:.62rem; color:var(--gris); margin-bottom:.6rem;
  }}
  .masthead h1 {{
    margin:0; font-size:clamp(2.6rem,9vw,4.2rem); font-weight:700; letter-spacing:.02em;
    line-height:1;
  }}
  .masthead h1::first-letter {{ color:var(--accent); }}

  .dateline {{
    display:flex; flex-wrap:wrap; gap:.4rem 1rem; justify-content:space-between;
    align-items:baseline; font-family:system-ui,sans-serif; text-transform:uppercase;
    letter-spacing:.14em; font-size:.68rem; color:var(--gris);
    padding:.55rem 0; border-bottom:1px solid var(--hair); margin-bottom:2rem;
  }}

  .theme {{ margin:0 0 2rem; }}
  .theme__titre {{
    display:flex; align-items:baseline; gap:.7rem; margin:0 0 .7rem;
    padding-bottom:.35rem; border-bottom:2px solid var(--rule);
  }}
  .theme__num {{
    font-family:system-ui,sans-serif; font-size:.8rem; font-weight:700;
    color:var(--accent); letter-spacing:.05em;
  }}
  .theme__nom {{ font-size:1.5rem; font-weight:700; flex:1; }}
  .theme__compte {{
    font-family:system-ui,sans-serif; font-size:.66rem; text-transform:uppercase;
    letter-spacing:.12em; color:var(--gris); white-space:nowrap;
  }}

  .titres {{ list-style:none; margin:0; padding:0; }}
  .titres li {{
    padding:.5rem 0; border-bottom:1px solid var(--hair);
    display:flex; flex-direction:column; gap:.15rem;
  }}
  .titres li:last-child {{ border-bottom:none; }}
  .titres a {{ color:var(--encre); text-decoration:none; font-size:1.08rem; }}
  .titres a:hover {{ color:var(--accent); text-decoration:underline; }}
  .source {{
    font-family:system-ui,sans-serif; font-size:.72rem; text-transform:uppercase;
    letter-spacing:.09em; color:var(--gris);
  }}

  footer {{
    margin-top:2.5rem; border-top:4px double var(--rule); padding-top:1rem;
    color:var(--gris); font-size:.72rem; font-family:system-ui,sans-serif;
    text-transform:uppercase; letter-spacing:.1em;
    display:flex; flex-wrap:wrap; gap:.4rem 1.4rem; justify-content:center;
  }}
  footer b {{ color:var(--encre); font-weight:700; }}
</style>
</head>
<body>
<div class="page">
  <header class="masthead">
    <div class="kicker">Revue de presse quotidienne · M2Ops</div>
    <h1>La gazette</h1>
  </header>
  <div class="dateline">
    <span>Édition du {e(_fr_date(edition.jour))}</span>
    <span>{cov.nb_articles} articles · {cov.nb_sources} sources</span>
  </div>
{corps}
  <footer>
    <span><b>{cov.nb_articles}</b> articles</span>
    <span><b>{cov.nb_sources}</b> sources ({cov.nb_pqr} PQR · {cov.nb_pqn} PQN)</span>
    <span>générée à <b>{cov.genere_le.astimezone():%H:%M}</b></span>
    <span>modèle <b>{e(cov.version_modele)}</b></span>
  </footer>
</div>
</body>
</html>
"""


# --- Lecture en base : construit une Edition depuis PostgreSQL --------------------

def _version_en_service(conn) -> str:
    ligne = conn.execute("SELECT version FROM version_en_service").fetchone()
    return ligne[0] if ligne else "inconnue"


def construire_edition_depuis_base(conn, jour: date, genere_le: datetime, config: dict) -> Edition:
    """Lit les thèmes du jour + leurs articles et assemble l'objet Edition."""
    n = int(config.get("titres_par_theme", 5))
    themes_rows = conn.execute(
        "SELECT run_id, theme, nom, taille FROM themes_du_jour"
    ).fetchall()

    themes: list[ThemeEdition] = []
    run_id = themes_rows[0][0] if themes_rows else None
    for run, theme, nom, taille in themes_rows:
        titres = [
            Titre(titre=r[0], source=r[1], lien=r[2], publie_le=r[3])
            for r in conn.execute(
                "SELECT a.titre, a.source, a.lien, a.publie_le "
                "FROM articles_themes at JOIN articles_propres a ON a.item_id = at.item_id "
                "WHERE at.run_id = %s AND at.theme = %s "
                "ORDER BY a.publie_le DESC LIMIT %s",
                (run, theme, n),
            ).fetchall()
        ]
        themes.append(ThemeEdition(nom=nom, taille=taille, titres=titres))

    nb_articles = 0
    nb_pqr = nb_pqn = 0
    nb_sources = 0
    if run_id:
        nb_articles = conn.execute(
            "SELECT count(*) FROM articles_themes WHERE run_id = %s", (run_id,)
        ).fetchone()[0]
        nb_sources = conn.execute(
            "SELECT count(DISTINCT a.source) FROM articles_themes at "
            "JOIN articles_propres a ON a.item_id = at.item_id WHERE at.run_id = %s",
            (run_id,),
        ).fetchone()[0]
        for typ, nb in conn.execute(
            "SELECT s.type, count(DISTINCT a.source) FROM articles_themes at "
            "JOIN articles_propres a ON a.item_id = at.item_id "
            "JOIN sources s ON s.nom = a.source WHERE at.run_id = %s GROUP BY s.type",
            (run_id,),
        ).fetchall():
            if typ == "PQR":
                nb_pqr = nb
            elif typ == "PQN":
                nb_pqn = nb

    couverture = Couverture(
        nb_articles=nb_articles, nb_sources=nb_sources, nb_pqr=nb_pqr, nb_pqn=nb_pqn,
        genere_le=genere_le, version_modele=_version_en_service(conn), run_id=run_id,
    )
    return Edition(jour=jour, themes=themes, couverture=couverture)


# --- Archive + enregistrement ----------------------------------------------------

def _ecrire_archive(edition: Edition, verdict: str) -> dict:
    """Écrit editions/AAAA-MM-JJ.html + .json et met à jour l'édition du jour (index.html)."""
    dossier = dossier_editions()
    dossier.mkdir(parents=True, exist_ok=True)
    nom = edition.jour.isoformat()
    html_txt = rendre_html(edition)
    (dossier / f"{nom}.html").write_text(html_txt, encoding="utf-8")
    (dossier / f"{nom}.json").write_text(
        json.dumps(rendre_json(edition), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # Adresse stable de l'édition du jour.
    (dossier / "index.html").write_text(html_txt, encoding="utf-8")
    return {"html": str(dossier / f"{nom}.html"), "json": str(dossier / f"{nom}.json")}


def _enregistrer(conn, edition: Edition, verdict: str, problemes: list[Probleme],
                 chemins: dict) -> None:
    cov = edition.couverture
    conn.execute(
        "INSERT INTO editions (jour, run_id, verdict, publie, nb_articles, nb_sources, "
        "nb_pqr, nb_pqn, version_modele, genere_le, chemin, problemes) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (jour) DO UPDATE SET run_id=EXCLUDED.run_id, verdict=EXCLUDED.verdict, "
        "publie=EXCLUDED.publie, nb_articles=EXCLUDED.nb_articles, nb_sources=EXCLUDED.nb_sources, "
        "nb_pqr=EXCLUDED.nb_pqr, nb_pqn=EXCLUDED.nb_pqn, version_modele=EXCLUDED.version_modele, "
        "genere_le=EXCLUDED.genere_le, chemin=EXCLUDED.chemin, problemes=EXCLUDED.problemes",
        (edition.jour, cov.run_id, verdict, verdict == "publie", cov.nb_articles,
         cov.nb_sources, cov.nb_pqr, cov.nb_pqn, cov.version_modele, cov.genere_le,
         chemins.get("html"), json.dumps([asdict(p) for p in problemes], ensure_ascii=False)),
    )


# --- Point d'entrée du pipeline --------------------------------------------------

def etape_edition(maintenant: datetime | None = None, *, forcer: bool = False,
                  verifier_heure: bool = True) -> dict:
    """Génère, contrôle, puis publie (ou refuse) l'édition du jour. Renvoie un résumé."""
    from gazette.connexion import ouvrir_connexion
    from gazette.migrations import appliquer_migrations

    maintenant = maintenant or datetime.now(timezone.utc)
    jour = maintenant.astimezone().date()
    config = charger_config()

    conn = ouvrir_connexion()
    conn.autocommit = True
    appliquer_migrations(conn)
    try:
        edition = construire_edition_depuis_base(conn, jour, maintenant, config)
        problemes = controler_edition(edition, config, verifier_heure=verifier_heure)
        if problemes:
            # Refusée : on ne publie pas, mais on archive le JSON pour la trace et on enregistre.
            _enregistrer(conn, edition, "refuse", problemes, {})
            logging.warning("Édition %s refusée : %s", jour,
                            "; ".join(p.message for p in problemes))
            return {"jour": jour.isoformat(), "verdict": "refuse",
                    "problemes": [asdict(p) for p in problemes]}
        chemins = _ecrire_archive(edition, "publie")
        _enregistrer(conn, edition, "publie", [], chemins)
        logging.info("Édition %s publiée : %s", jour, chemins["html"])
        return {"jour": jour.isoformat(), "verdict": "publie",
                "nb_articles": edition.couverture.nb_articles,
                "nb_themes": len(edition.themes), "chemins": chemins}
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Édition de 7 h (TD 7)")
    parser.add_argument("--forcer", action="store_true", help="republie l'édition du jour")
    parser.add_argument("--ignorer-heure", action="store_true",
                        help="ne pas bloquer sur l'heure limite (démo hors 7 h)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    resume = etape_edition(forcer=args.forcer, verifier_heure=not args.ignorer_heure)
    print(json.dumps(resume, ensure_ascii=False, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())