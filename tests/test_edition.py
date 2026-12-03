"""Tests de l'édition de 7 h (TD 7).

On teste les fonctions pures : le rendu (HTML, JSON) et surtout les contrôles en sortie,
un par un (une édition qui franchit un contrôle ne doit pas être publiable). Aucun de ces
tests n'a besoin d'une base.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from gazette.edition import (
    Couverture,
    Edition,
    ThemeEdition,
    Titre,
    controler_edition,
    rendre_html,
    rendre_json,
)

# 05:00 UTC (= 06:00 à Paris en hiver) : avant 07:30 dans les deux fuseaux.
GEN = datetime(2026, 12, 4, 5, 0, tzinfo=timezone.utc)

CONFIG = {
    "format": "html",
    "titres_par_theme": 5,
    "controles": {
        "age_max_heures": 24,
        "min_articles": 10,
        "min_sources": 3,
        "heure_limite": "07:30",
    },
}


def titre(lien="https://ex.fr/a", source="Le Monde", heures=3):
    return Titre(titre="Un titre", source=source, lien=lien,
                 publie_le=GEN - timedelta(hours=heures))


def edition_correcte(**couverture):
    cov = dict(nb_articles=28, nb_sources=8, nb_pqr=4, nb_pqn=4, genere_le=GEN,
               version_modele="v1", run_id="run1")
    cov.update(couverture)
    return Edition(
        jour=GEN.date(),
        themes=[
            ThemeEdition("Budget", 12, [titre("https://ex.fr/1"), titre("https://ex.fr/2")]),
            ThemeEdition("Climat", 9, [titre("https://ex.fr/3", source="Sud Ouest")]),
        ],
        couverture=Couverture(**cov),
    )


# --- Le rendu --------------------------------------------------------------------

def test_html_contient_les_elements_cles():
    html = rendre_html(edition_correcte())
    assert "La gazette" in html
    assert "Budget" in html and "Climat" in html       # les thèmes
    assert "https://ex.fr/1" in html                    # un lien
    assert "modèle" in html and "v1" in html            # le pied de page porte la version
    assert "4 PQR" in html and "4 PQN" in html          # la couverture


def test_html_echappe_le_contenu():
    e = edition_correcte()
    e.themes[0].titres[0].titre = "Pépin <script>alert(1)</script>"
    html = rendre_html(e)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_json_respecte_le_contrat():
    data = rendre_json(edition_correcte())
    assert data["contrat_version"] == "1.0"
    assert data["jour"] == "2026-12-04"
    assert data["couverture"]["version_modele"] == "v1"
    assert len(data["themes"]) == 2
    assert data["themes"][0]["titres"][0]["lien"] == "https://ex.fr/1"


# --- Les contrôles en sortie, un par un ------------------------------------------

def test_edition_correcte_passe():
    assert controler_edition(edition_correcte(), CONFIG, verifier_heure=True) == []


def test_fraicheur_bloque_un_article_trop_vieux():
    e = edition_correcte()
    e.themes[0].titres[0].publie_le = GEN - timedelta(hours=30)  # > 24 h
    codes = [p.code for p in controler_edition(e, CONFIG, verifier_heure=False)]
    assert "fraicheur" in codes


def test_theme_vide_bloque():
    e = edition_correcte()
    e.themes[1].titres = []
    codes = [p.code for p in controler_edition(e, CONFIG, verifier_heure=False)]
    assert "theme_vide" in codes


def test_doublon_de_lien_bloque():
    e = edition_correcte()
    e.themes[1].titres[0].lien = "https://ex.fr/1"  # déjà utilisé dans le thème Budget
    codes = [p.code for p in controler_edition(e, CONFIG, verifier_heure=False)]
    assert "doublon_lien" in codes


def test_trop_peu_articles_bloque():
    e = edition_correcte(nb_articles=4)
    codes = [p.code for p in controler_edition(e, CONFIG, verifier_heure=False)]
    assert "trop_peu_articles" in codes


def test_trop_peu_sources_bloque():
    e = edition_correcte(nb_sources=2)
    codes = [p.code for p in controler_edition(e, CONFIG, verifier_heure=False)]
    assert "trop_peu_sources" in codes


def test_heure_limite_bloque_une_generation_trop_tardive():
    # 08:00 UTC (= 09:00 à Paris) : après 07:30 dans les deux fuseaux.
    tard = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    e = edition_correcte(genere_le=tard)
    codes = [p.code for p in controler_edition(e, CONFIG, verifier_heure=True)]
    assert "trop_tard" in codes


def test_heure_limite_ignoree_hors_run_planifie():
    tard = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
    e = edition_correcte(genere_le=tard)
    codes = [p.code for p in controler_edition(e, CONFIG, verifier_heure=False)]
    assert "trop_tard" not in codes


def test_une_edition_mauvaise_cumule_les_problemes():
    e = edition_correcte(nb_articles=2, nb_sources=1)
    e.themes[0].titres[1].lien = e.themes[0].titres[0].lien  # doublon
    codes = {p.code for p in controler_edition(e, CONFIG, verifier_heure=False)}
    assert {"doublon_lien", "trop_peu_articles", "trop_peu_sources"} <= codes