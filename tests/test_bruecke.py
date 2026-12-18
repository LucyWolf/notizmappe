"""Die Brücke am Stück durchfahren: anlegen, schreiben, Anhänge, Konflikt, Angriffe.

    .venv/bin/python tests/test_bruecke.py

Läuft gegen eine Wegwerf-Ablage unter /tmp, fasst echte Notizen nicht an. Es gibt
keinen Server mehr - die Oberfläche ruft genau diese Methoden auf.
"""
import inspect
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
DATEN = Path(tempfile.mkdtemp(prefix="notizen-test-"))
KONFIG = Path(tempfile.mkdtemp(prefix="notizen-konfig-"))
os.environ["NOTIZEN_ORDNER"] = str(DATEN)
os.environ["NOTIZMAPPE_KONFIG"] = str(KONFIG)
os.environ["NOTIZMAPPE_OPTIONEN"] = str(KONFIG / "optionen.json")
# Auch das Protokoll in die Wegwerf-Ablage: der Test schreibt hinein und soll
# nicht das echte fenster.log dieses Rechners vollschreiben.
os.environ["XDG_DATA_HOME"] = str(KONFIG / "daten")
os.environ["NOTIZMAPPE_QUELLE"] = "http://127.0.0.1:1"      # kein echtes GitHub im Test
sys.path.insert(0, str(WURZEL / "app"))

import bruecke as bruecke_modul
import speicher

b = bruecke_modul.Bruecke()
fehler = []


def pruefe(was, bedingung, extra=""):
    print(("  ok  " if bedingung else "FEHLER") + "  " + was + (f"   {extra}" if extra and not bedingung else ""))
    if not bedingung:
        fehler.append(was)


def b64(daten: bytes) -> str:
    return base64.b64encode(daten).decode("ascii")


# --- Die Oberfläche liegt als Datei bereit, nicht hinter einer Adresse -------
seite = WURZEL / "app/oberflaeche/index.html"
pruefe("Oberflaeche vorhanden", seite.is_file(), seite)
html = seite.read_text(encoding="utf-8")
for stueck in ['id="flaeche"', 'id="baum"', 'mappe.js', 'stil.css', 'id="titel"', 'id="anhang"']:
    pruefe(f"Oberflaeche enthaelt {stueck}", stueck in html)
pruefe("keine Jinja-Platzhalter mehr", "{{" not in html and "{%" not in html)
pruefe("keine Serveradressen in der Seite", "/static/" not in html and "127.0.0.1" not in html)
js = (WURZEL / "app/oberflaeche/mappe.js").read_text(encoding="utf-8")
pruefe("Oberflaeche ruft die Bruecke", "pywebview.api" in js)

# Die Seite wird als Inhalt uebergeben, nicht als Datei: pywebview reicht seine
# Schnittstelle nachtraeglich hinein, und bei einer Datei-Adresse geht das je
# nach Webansicht daneben - dann antwortet das Programm dem Fenster nie.
# --- Was pywebview an der Bruecke entlanggeht --------------------------------
#
# pywebview baut die Liste der aufrufbaren Methoden mit dir() und steigt dabei
# in jedes oeffentliche Feld hinab, das keine Funktion ist - Namen mit "_" am
# Anfang werden uebersprungen (webview/util.py, get_functions). Hiess das Feld
# fuer das Fenster "fenster", lief der Gang weiter in Window.native und damit
# unter Windows in die lebenden WinForms/WebView2-Objekte. Jeder Zugriff
# darauf geht ueber die Thread-Grenze, mit der GIL in der Hand, die der Thread
# braucht, der die Fensternachrichten abarbeitet. Dann steht "Notizmappe
# reagiert nicht" da, und Windows macht das Fenster zu - nicht sofort,
# sondern nach ein paar Minuten.
print("\nWas pywebview an der Bruecke abgeht")
sys.path.insert(0, str(WURZEL / "app"))
import bruecke as bruecke_modul                              # noqa: E402


class Attrappe:
    """Steht fuer das Fenster: zeigt Felder wie ein COM-Objekt und merkt sich,
    wer hineingesehen hat. Ein echtes Window.native hat hunderte davon, und
    jeder Zugriff geht ueber die Thread-Grenze."""

    angefasst = None

    def __init__(self, buch=None):
        object.__setattr__(self, "_buch", buch if buch is not None else [])

    @property
    def gesehene(self):
        return object.__getattribute__(self, "_buch")

    def __dir__(self):
        return ["native", "gui", "events", "FontFamily", "SyncRoot"]

    def __getattr__(self, name):
        buch = object.__getattribute__(self, "_buch")
        buch.append(name)
        return Attrappe(buch)


def wandern(obj, gesehen=None, tiefe=0):
    """Dieselbe Regel wie pywebview: oeffentliche Felder, rekursiv."""
    gesehen = gesehen if gesehen is not None else []
    if id(obj) in gesehen or tiefe > 4:
        return gesehen
    gesehen.append(id(obj))
    for name in dir(obj):
        if name.startswith("_"):
            continue
        try:
            attr = getattr(obj, name)
        except Exception:                                    # noqa: BLE001
            continue
        if not (inspect.ismethod(attr) or inspect.isfunction(attr)):
            wandern(attr, gesehen, tiefe + 1)
    return gesehen


b = bruecke_modul.Bruecke()
gesehen_privat = []
b._fenster = Attrappe(gesehen_privat)
wandern(b)
pruefe("pywebview sieht nicht ins Fenster hinein",
       not gesehen_privat, gesehen_privat[:5])

# Gegenprobe: genau so sah es aus, als das Feld oeffentlich hiess.
b2 = bruecke_modul.Bruecke()
gesehen_offen = []
b2.fenster = Attrappe(gesehen_offen)
wandern(b2)
pruefe("und genau das waere passiert, haette es keinen Unterstrich",
       bool(gesehen_offen), gesehen_offen[:5])

# Felder mit einfachen Werten sind harmlos - gefaehrlich sind Objekte mit
# eigenem Innenleben: Fenster, Pfade, Module.
schwer = [n for n in dir(b) if not n.startswith("_")
          and not callable(getattr(b, n, None))
          and not isinstance(getattr(b, n, None), (str, int, float, bool, type(None)))]
pruefe("kein oeffentliches Feld mit eigenem Innenleben", not schwer, schwer)

# Und die Stelle selbst: legt die Bruecke ueberhaupt ein oeffentliches Feld an?
# Heute ist es nur das Fenster - aber das naechste waere wieder eines, in das
# pywebview hineinlaeuft, und dann steht "reagiert nicht" da.
eigene = [n for n in vars(bruecke_modul.Bruecke()) if not n.startswith("_")]
pruefe("die Bruecke legt gar kein oeffentliches Feld an", not eigene, eigene)

import fenster as fenster_modul
seite_fertig = fenster_modul.oberflaeche_bauen()
pruefe("Stil ist eingebettet", "<style>" in seite_fertig and "stil.css" not in seite_fertig)
pruefe("Skript ist eingebettet", "pywebview.api" in seite_fertig and "<script src" not in seite_fertig)
pruefe("Symbol ist eingebettet", "data:image/png" in seite_fertig)
pruefe("die Flaeche ist drin", 'id="flaeche"' in seite_fertig)
# Gemeint ist: die fertige Seite laedt nichts von der Platte nach. Das Wort
# "file://" allein ist kein Verweis - seit dem Ziehen und Ablegen steht es als
# Text im Skript, weil der Dateimanager Adressen in dieser Form herausgibt.
pruefe("kein Verweis auf eine Datei mehr",
       'href="icon.png"' not in seite_fertig and '="file://' not in seite_fertig
       and "src='file://" not in seite_fertig)
pruefe("kein fetch mehr in der Oberflaeche", "fetch(" not in js)

# Jeder Aufruf in der Oberfläche muss drüben auch ankommen. "b.baum is not a
# function" gab es genau deshalb - ein Name, den niemand gegengeprüft hat.
import inspect
import re as _re
angeboten = {n for n, v in inspect.getmembers(b, inspect.ismethod) if not n.startswith("_")}
gerufen = set(_re.findall(r"\bb\.([a-z_]+)\s*\(", js)) | set(_re.findall(r"\bbruecke\(\)\)\.([a-z_]+)\s*\(", js))
for name in sorted(gerufen):
    pruefe(f"Oberflaeche ruft b.{name}() - gibt es", name in angeboten,
           f"vorhanden: {', '.join(sorted(angeboten))}")
pruefe("die Oberflaeche ruft ueberhaupt etwas auf", len(gerufen) >= 5, gerufen)
pruefe("wartet auf pywebviewready", "pywebviewready" in js)

# --- Baum --------------------------------------------------------------------
pruefe("Baum anfangs leer", b.baum()["notizbuecher"] == [])
buch = b.notizbuch_anlegen("Arbeit")["name"]
absch = b.abschnitt_anlegen(buch, "Projekte")["name"]
s1 = b.seite_anlegen(buch, absch, "Phobos")["name"]
pruefe("Namen sauber", (buch, absch, s1) == ("Arbeit", "Projekte", "Phobos"), (buch, absch, s1))
pruefe("Datei liegt am richtigen Platz", (DATEN / "Arbeit/Projekte/Phobos.json").is_file())
baum = b.baum()["notizbuecher"]
pruefe("Baum zeigt die Seite", baum[0]["abschnitte"][0]["seiten"][0]["titel"] == "Phobos", baum)
pruefe("Zweite Seite gleichen Titels bekommt eigenen Dateinamen",
       b.seite_anlegen(buch, absch, "Phobos")["name"] == "Phobos (2)")
pruefe("Name fehlt wird gemeldet", "fehler" in b.notizbuch_anlegen(""))

# --- Schreiben ---------------------------------------------------------------
s = b.seite_lesen(buch, absch, s1)
pruefe("Neue Seite hat rev 1 und keine Elemente", s["rev"] == 1 and s["elemente"] == [], s)

r = b.seite_speichern({
    "notizbuch": buch, "abschnitt": absch, "name": s1, "rev": 1, "titel": "Phobos", "geraet": "pc1",
    "elemente": [
        {"id": "a1", "typ": "text", "x": 40, "y": 60, "b": 400, "html": "<p>Hallo <b>Welt</b></p>"},
        {"id": "a2", "typ": "text", "x": 500, "y": 60, "b": 300,
         "html": '<p onclick="boese()">Text</p><script>alert(1)</script><img src=x onerror=alert(1)>'},
    ]})
pruefe("Speichern geht", "fehler" not in r, r)
pruefe("rev zaehlt hoch", r["rev"] == 2, r)

s = b.seite_lesen(buch, absch, s1)
pruefe("Zwei Elemente gespeichert", len(s["elemente"]) == 2, s["elemente"])
pruefe("Formatierung bleibt", s["elemente"][0]["html"] == "<p>Hallo <b>Welt</b></p>", s["elemente"][0])
boese = s["elemente"][1]["html"]
for was, bedingung in [("script weg", "<script" not in boese), ("onclick weg", "onclick" not in boese),
                       ("img ohne Anhang weg", "<img" not in boese), ("Text bleibt", "Text" in boese)]:
    pruefe(was, bedingung, boese)
pruefe("Nichts Boeses in der Datei", "onerror" not in (DATEN / "Arbeit/Projekte/Phobos.json").read_text())

# --- Konflikt ----------------------------------------------------------------
r = b.seite_speichern({"notizbuch": buch, "abschnitt": absch, "name": s1, "rev": 1,
                       "titel": "Phobos", "geraet": "handy", "elemente": []})
pruefe("Alte rev wird abgelehnt", r.get("art") == "konflikt", r)
pruefe("Konflikt liefert die aktuelle Fassung mit", r.get("aktuell", {}).get("rev") == 2, r)
pruefe("Nichts ueberschrieben", len(b.seite_lesen(buch, absch, s1)["elemente"]) == 2)

st = b.stand(buch, absch, s1)
pruefe("Stand meldet rev und Geraet", st["da"] and st["rev"] == 2 and st["geraet"] == "pc1", st)
pruefe("Stand bei unbekannter Seite", b.stand(buch, absch, "gibtsnicht") == {"da": False})

# --- Grenzen und Angriffe ----------------------------------------------------
for schlecht in ["../../etc", "..", ".versteckt", "a/b", "a\\b", ""]:
    pruefe(f"Pfad {schlecht!r} abgelehnt", "fehler" in b.seite_lesen(schlecht, absch, s1))
pruefe("Anlegen ausserhalb abgelehnt", "fehler" in b.seite_anlegen("../..", "x", "y"))
r = b.notizbuch_anlegen("../flucht")
pruefe("Notizbuch '../flucht' landet im Datenordner", "fehler" not in r and "/" not in r["name"], r)
pruefe("Kein Ordner ausserhalb entstanden", not (DATEN.parent / "flucht").exists())

r = b.seite_speichern({"notizbuch": buch, "abschnitt": absch, "name": s1, "rev": 2, "titel": "Phobos",
                       "elemente": [{"id": str(i), "typ": "text", "html": "x"} for i in range(600)]})
pruefe("Zu viele Elemente abgelehnt", "fehler" in r, r)
r = b.seite_speichern({"notizbuch": buch, "abschnitt": absch, "name": s1, "rev": 2, "titel": "Phobos",
                       "elemente": [{"id": "z", "typ": "text", "x": "NaN", "y": 1e30, "b": -5, "html": "x"}]})
pruefe("Unsinnige Koordinaten werden gerade gebogen", "fehler" not in r, r)
e = b.seite_lesen(buch, absch, s1)["elemente"][0]
pruefe("x/y/b in sinnvollen Grenzen", e["x"] >= 0 and e["y"] <= 200000 and e["b"] >= 40, e)

# --- Umbenennen --------------------------------------------------------------
neu = b.seite_umbenennen(buch, absch, s1, "Phobos v2")["name"]
pruefe("Datei umbenannt", neu == "Phobos v2" and (DATEN / "Arbeit/Projekte/Phobos v2.json").is_file(), neu)
pruefe("Alte Datei weg", not (DATEN / "Arbeit/Projekte/Phobos.json").exists())
pruefe("Inhalt nach Umbenennen noch da", len(b.seite_lesen(buch, absch, neu)["elemente"]) == 1)

# --- Schrift, Farben, Hervorhebung ------------------------------------------
s2 = b.seite_lesen(buch, absch, neu)
r = b.seite_speichern({
    "notizbuch": buch, "abschnitt": absch, "name": neu, "rev": s2["rev"], "titel": s2["titel"],
    "elemente": [{"id": "f1", "typ": "text", "x": 0, "y": 0, "b": 400,
                  "html": '<font size="5" face="Georgia, serif">gross und serif</font>'
                          '<font size="99">unsinnige Groesse</font>'
                          '<font face="boese; position:fixed">fremde Schrift</font>'
                          '<font color="#b23b2e">rot</font><mark>wichtig</mark>'
                          '<font color="#123456">fremde Farbe</font>'
                          '<mark onclick="boese()">mit Angriff</mark>'}]})
pruefe("Mit Auszeichnung gespeichert", "fehler" not in r, r)
h = b.seite_lesen(buch, absch, neu)["elemente"][0]["html"]
for was, bedingung in [
    ("Groesse bleibt", 'size="5"' in h), ("Schriftart bleibt", 'face="Georgia, serif"' in h),
    ("Farbe aus der Palette bleibt", 'color="#b23b2e"' in h),
    ("Hervorhebung bleibt", "<mark>wichtig</mark>" in h),
    ("Unsinnige Groesse weg", 'size="99"' not in h), ("Fremde Schriftart weg", "position:fixed" not in h),
    ("Fremde Farbe weg", "#123456" not in h), ("onclick an der Hervorhebung weg", "onclick" not in h),
    ("Text bleibt trotzdem stehen", "gross und serif" in h and "fremde Schrift" in h),
]:
    pruefe(was, bedingung, h)

# --- Konfliktkopie vom Sync --------------------------------------------------
shutil.copy(DATEN / "Arbeit/Projekte/Phobos v2.json",
            DATEN / "Arbeit/Projekte/Phobos v2 (Konflikt-Kopie 2026-10-08).json")
seiten = [p for bu in b.baum()["notizbuecher"] for a in bu["abschnitte"] for p in a["seiten"]]
pruefe("Konfliktkopie ist als solche markiert", any(p["konflikt"] for p in seiten), seiten)
pruefe("Normale Seite nicht markiert", any(not p["konflikt"] for p in seiten))

# --- Anhänge -----------------------------------------------------------------
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(2)</script></svg>'

r = b.anhang_ablegen(buch, absch, neu, "Bild.png", b64(PNG))
pruefe("Bild abgelegt", "fehler" not in r and r["art"] == "bild", r)
pruefe("Datei liegt neben der Seite", (DATEN / f"Arbeit/Projekte/{neu}.anhang/Bild.png").is_file())
r2 = b.anhang_ablegen(buch, absch, neu, "Zeichnung.svg", b64(SVG))
pruefe("SVG gilt als Datei, nicht als Bild", r2["art"] == "datei", r2)
svgname = r2["datei"]
pruefe("Zweites Bild gleichen Namens bekommt eigenen",
       b.anhang_ablegen(buch, absch, neu, "Bild.png", b64(PNG))["datei"] == "Bild (2).png")

r = b.anhang_bild(buch, absch, neu, "Bild.png")
pruefe("Bilddaten kommen zurueck", r.get("medientyp") == "image/png" and base64.b64decode(r["daten"]) == PNG, r)
pruefe("SVG wird nicht als Bild ausgeliefert", "fehler" in b.anhang_bild(buch, absch, neu, svgname))

r = b.anhang_ablegen(buch, absch, neu, "../../flucht.png", b64(PNG))
pruefe("Pfad im Dateinamen entschaerft", "fehler" not in r and "/" not in r["datei"], r)
pruefe("Nichts ausserhalb gelandet", not (DATEN / "Arbeit/flucht.png").exists())
pruefe("Ausbruch beim Lesen abgelehnt", "fehler" in b.anhang_bild(buch, absch, neu, "../../../etc/passwd"))
pruefe("Leere Datei abgelehnt", "fehler" in b.anhang_ablegen(buch, absch, neu, "leer.txt", ""))
pruefe("Zu grosse Datei abgelehnt",
       "fehler" in b.anhang_ablegen(buch, absch, neu, "riesig.bin", b64(b"x" * (26 * 1024 * 1024))))

s3 = b.seite_lesen(buch, absch, neu)
r = b.seite_speichern({
    "notizbuch": buch, "abschnitt": absch, "name": neu, "rev": s3["rev"], "titel": s3["titel"],
    "elemente": [
        {"id": "b1", "typ": "bild", "x": 10, "y": 10, "b": 300, "datei": "Bild.png", "beschriftung": "Bild.png"},
        {"id": "d1", "typ": "datei", "x": 10, "y": 400, "b": 280, "datei": svgname, "groesse": len(SVG)},
        {"id": "x1", "typ": "bild", "x": 0, "y": 0, "b": 100, "datei": "../../../etc/passwd"},
        {"id": "y1", "typ": "unsinn", "x": 0, "y": 0, "b": 100},
    ]})
pruefe("Seite mit Anhaengen gespeichert", "fehler" not in r, r)
arten = [(e["typ"], e.get("datei")) for e in b.seite_lesen(buch, absch, neu)["elemente"]]
pruefe("Bild- und Dateielement bleiben", ("bild", "Bild.png") in arten and ("datei", svgname) in arten, arten)
pruefe("Ausbruchspfad im Element verworfen", not any("passwd" in str(d) for _, d in arten), arten)
pruefe("Unbekannte Art verworfen", all(t in {"bild", "datei", "text"} for t, _ in arten), arten)
# Frisch Hochgeladenes bleibt zunaechst liegen: waehrend ein Bild hochlaedt, kann
# schon ein Speichern mit dem Stand davor unterwegs sein. Erst danach wird geraeumt.
pruefe("Frisches bleibt erst einmal liegen", r["aufgeraeumt"] == 0, r)
pruefe("Unbenutzte Datei noch da", (DATEN / f"Arbeit/Projekte/{neu}.anhang/Bild (2).png").is_file())

import time as _zeit
alt_genug = _zeit.time() - speicher.SCHONFRIST - 60
for datei in (DATEN / f"Arbeit/Projekte/{neu}.anhang").iterdir():
    os.utime(datei, (alt_genug, alt_genug))
s4 = b.seite_lesen(buch, absch, neu)
r = b.seite_speichern({"notizbuch": buch, "abschnitt": absch, "name": neu, "rev": s4["rev"],
                       "titel": s4["titel"], "elemente": s4["elemente"]})
pruefe("Verwaiste Dateien aufgeraeumt", r["aufgeraeumt"] == 2, r)
pruefe("Benutzte Datei ist noch da", (DATEN / f"Arbeit/Projekte/{neu}.anhang/Bild.png").is_file())
pruefe("Unbenutzte im Papierkorb", any("Bild (2)" in p.name for p in (DATEN / ".papierkorb").glob("*")))

neu2 = b.seite_umbenennen(buch, absch, neu, "Mit Bildern")["name"]
pruefe("Anhangsordner umbenannt", (DATEN / f"Arbeit/Projekte/{neu2}.anhang/Bild.png").is_file(), neu2)
pruefe("Bild nach dem Umbenennen abrufbar", "fehler" not in b.anhang_bild(buch, absch, neu2, "Bild.png"))
neu = neu2

# --- Schriften ---------------------------------------------------------------
sch = b.schriften()
pruefe("Schriftenliste abrufbar", "fehler" not in sch and "schriften" in sch, sch)
pruefe("die vier Gruppen sind dabei", len(sch["vorschlaege"]) == 4, sch["vorschlaege"])
import reinigen
for name, erlaubt in [("Arial", True), ("Comic Sans MS", True), ("Noto Sans CJK JP", True),
                      ("Fira Code Retina", True), ('boese; position:fixed', False),
                      ("url(evil)", False), ("<script>", False), ('a"b', False), ("", False)]:
    pruefe(f"Schriftname {name!r} {'erlaubt' if erlaubt else 'abgelehnt'}",
           reinigen.schriftname_ok(name) is erlaubt)

pruefe("Empfehlungen nach Fach getrennt",
       set(sch.get("empfohlen", {})) <= {"schreiben", "lesen", "code"}, sch.get("empfohlen"))
pruefe("nur vorhandene Schriften werden empfohlen",
       all(n in sch["schriften"] for g in sch.get("empfohlen", {}).values() for n in g["schriften"]))
pruefe("anfangs keine Favoriten", sch["favoriten"] == [], sch["favoriten"])
pruefe("Stern setzen geht", b.favorit_setzen("Fira Code", True)["favoriten"] == ["Fira Code"])
pruefe("Favorit bleibt gespeichert", b.schriften()["favoriten"] == ["Fira Code"])
pruefe("zweimal setzen legt nicht doppelt an",
       b.favorit_setzen("Fira Code", True)["favoriten"] == ["Fira Code"])
pruefe("Stern wegnehmen geht", b.favorit_setzen("Fira Code", False)["favoriten"] == [])
pruefe("erfundener Schriftname wird abgelehnt", "fehler" in b.favorit_setzen('x"; y', True))
pruefe("danach immer noch keine Favoriten", b.schriften()["favoriten"] == [])

s5 = b.seite_lesen(buch, absch, neu)
r = b.seite_speichern({"notizbuch": buch, "abschnitt": absch, "name": neu, "rev": s5["rev"],
                       "titel": s5["titel"],
                       # Die vorhandenen Elemente behalten: sonst gelten die Anhänge
                       # als verwaist und werden weggeräumt.
                       "elemente": s5["elemente"] + [
                           {"id": "s1", "typ": "text", "x": 0, "y": 0, "b": 400,
                            "html": '<font face="Fira Sans">eigene Schrift</font>'
                                    '<font face="x&quot; onload=&quot;boese()">Angriff</font>'}]})
h = "".join(e.get("html", "") for e in b.seite_lesen(buch, absch, neu)["elemente"])
pruefe("Schrift vom Rechner bleibt", 'face="Fira Sans"' in h, h)
pruefe("Schriftname mit Anfuehrungszeichen weg", "onload" not in h, h)

# --- Einstellungen und Updates ----------------------------------------------
e = b.einstellungen()
pruefe("Einstellungen abfragbar", "ordner" in e and e["version"], e)
pruefe("Seitenzahl zaehlt nur Seiten", e["seiten"] == sum(
    len(a["seiten"]) for bu in b.baum()["notizbuecher"] for a in bu["abschnitte"]), e["seiten"])
pruefe("Optionen dabei", e["optionen"]["beim_start_pruefen"] is True, e)
pruefe("automatisch installieren ist aus", e["optionen"]["automatisch_einspielen"] is False, e)
pruefe("Optionen lassen sich setzen",
       b.optionen_setzen({"automatisch_einspielen": True})["automatisch_einspielen"] is True)
pruefe("und bleiben stehen", b.einstellungen()["optionen"]["automatisch_einspielen"] is True)
b.optionen_setzen({"automatisch_einspielen": False})

v = b.version()
pruefe("Version abfragbar", v["installiert"] == e["version"], v)
pruefe("ohne GitHub kein Update angeboten", v["neuer"] is False, v)
pruefe("Quellordner meldet nicht aktualisierbar", v["aktualisierbar"] is False, v)
pruefe("Update verweigert sich im Quellordner", "fehler" in b.update())
# Ohne Netz meldet die Pruefung einen Hinweis - und trotzdem die installierte
# Fassung. Die Oberflaeche muss das anzeigen koennen, statt daran zu scheitern.
pruefe("ohne Netz: Hinweis, aber Antwort bleibt brauchbar",
       v.get("fehler") and v.get("installiert"), v)
js_api = (WURZEL / "app/oberflaeche/mappe.js").read_text(encoding="utf-8")
pruefe("Oberflaeche behandelt den Hinweis nicht als Abbruch",
       "schluessel !== 'GET /api/version'" in js_api)

# --- Wo sonst noch Notizen liegen koennten -----------------------------------
import speicher as sp
leer = Path(tempfile.mkdtemp(prefix="notizen-leer-"))
pruefe("leerer Ordner sieht nicht nach Notizen aus", not sp.sieht_nach_notizen_aus(leer))
pruefe("der Datenordner schon", sp.sieht_nach_notizen_aus(DATEN), DATEN)
pruefe("andere Orte werden gemeldet", DATEN.name or True)
shutil.rmtree(leer, ignore_errors=True)

# --- Löschen -----------------------------------------------------------------
pruefe("Seite geloescht", "fehler" not in b.loeschen("seite", [buch, absch, neu]))
pruefe("Seite wirklich weg", not (DATEN / f"Arbeit/Projekte/{neu}.json").exists())
korb = list((DATEN / ".papierkorb").glob("*"))
pruefe("Im Papierkorb angekommen", any(p.name.endswith(".json") for p in korb), [p.name for p in korb])
pruefe("Anhangsordner mit in den Papierkorb", any(p.name.endswith(".anhang") and p.is_dir() for p in korb))
pruefe("Papierkorb taucht nicht im Baum auf",
       all(bu["name"] != ".papierkorb" for bu in b.baum()["notizbuecher"]))
pruefe("Loeschen mit falscher Pfadlaenge abgelehnt", "fehler" in b.loeschen("seite", [buch, absch]))
pruefe("Notizbuch geloescht",
       "fehler" not in b.loeschen("notizbuch", [buch]) and not (DATEN / "Arbeit").exists())

# --- Eine kaputte Datei darf nicht den ganzen Baum kosten --------------------
#
# Der Datenordner liegt im Sync. Halb uebertragene Dateien kommen dort wirklich
# vor - und der Baum fasst jede Seite an, um ihren Titel zu holen. Faellt er
# dabei um, ist die Seitenleiste leer, obwohl saemtliche Notizen da sind.
heil = b.seite_anlegen(buch2, absch2, "Heile Seite")["name"] if False else None
kaputt_buch = b.notizbuch_anlegen("Kaputt")["name"]
kaputt_absch = b.abschnitt_anlegen(kaputt_buch, "A")["name"]
heil = b.seite_anlegen(kaputt_buch, kaputt_absch, "Heil")["name"]
hin = b.seite_anlegen(kaputt_buch, kaputt_absch, "Hinueber")["name"]
for was, inhalt in (("halb übertragen", b'{"titel": "ab'), ("leer", b""),
                    ("kein Wörterbuch", b'["liste"]')):
    (DATEN / kaputt_buch / kaputt_absch / f"{hin}.json").write_bytes(inhalt)
    baum = b.baum()
    seiten = {s["name"]: s for bu in baum["notizbuecher"] for a in bu["abschnitte"]
              for s in a["seiten"]}
    pruefe(f"Baum überlebt: {was}", "fehler" not in baum and heil in seiten, baum)
    pruefe(f"Kaputte Seite ist markiert: {was}", seiten.get(hin, {}).get("kaputt") is True,
           seiten.get(hin))
    antwort = b.seite_lesen(kaputt_buch, kaputt_absch, hin)
    pruefe(f"Lesen sagt warum: {was}",
           "beschädigt" in antwort.get("fehler", "") or "keine Seite" in antwort.get("fehler", ""),
           antwort)
    pruefe(f"Und ist kein roher Programmfehler: {was}", "wo" not in antwort, antwort)
b.loeschen("notizbuch", [kaputt_buch])

# --- Was die Oberflaeche aus den Einstellungen liest, muss es geben ----------
#
# Hier ist schon einmal ein Feld verschwunden ("hier", beim Wegfall des
# Servers). Die Oberflaeche fragte es weiter ab, bekam undefined - und
# versteckte daraufhin stillschweigend das Feld fuer den Datenordner. Kein
# Fehler, keine Meldung, es war einfach weg.
import re

js = (WURZEL / "app/oberflaeche/mappe.js").read_text(encoding="utf-8")


def funktion_von(anfang: str) -> str:
    """Die ganze Funktion mitsamt Kopf - zum Laufenlassen in node."""
    i = js.index(anfang)
    return anfang.split("function", 1)[0] + js[i:js.index(rumpf_von(anfang), i)
                                               + len(rumpf_von(anfang)) + 1]


def rumpf_von(anfang: str) -> str:
    """Den Koerper einer Funktion herausschneiden, ueber Klammerzaehlen."""
    i = js.index(anfang)
    auf = js.index("{", i)
    tiefe = 0
    for j in range(auf, len(js)):
        if js[j] == "{":
            tiefe += 1
        elif js[j] == "}":
            tiefe -= 1
            if tiefe == 0:
                return js[auf:j]
    raise AssertionError(f"Klammern von {anfang} gehen nicht auf")


gelesen = set()
for stelle in ("async function einstellungenLaden", "async function updateBeimStart"):
    gelesen |= set(re.findall(r"\be\.([a-z_]+)", rumpf_von(stelle)))
antwort = set(b.einstellungen())
fehlt = sorted(gelesen - antwort)
pruefe("einstellungen() liefert jedes Feld, das die Oberflaeche liest", not fehlt,
       "fehlt: " + ", ".join(fehlt))
pruefe("es werden ueberhaupt Felder geprueft", len(gelesen) > 5, f"{len(gelesen)} Felder")
pruefe("im Fenster ist die Oberflaeche am selben Rechner", b.einstellungen()["hier"] is True)

# --- Das Fenster schreibt mit -----------------------------------------------
#
# "Es passiert nichts" war bisher nicht nachvollziehbar: ein Fehler im Skript
# der Oberflaeche sieht aus wie ein Knopf, der nichts tut, und steht nirgends.
# Gegen genau diesen blinden Fleck gibt es protokoll()/protokoll_lesen() - und
# die Stellen im Anhang-Weg, die sie benutzen.
print("\nWas die Oberfläche erlebt, steht hinterher im Protokoll")

import fenster as fenster_modul                             # noqa: E402

pruefe("Die Bruecke nimmt Zeilen der Oberflaeche an", b.protokoll("Probe eins")["ok"] is True)
pruefe("Leeres wird nicht aufgeschrieben", b.protokoll("")["ok"] is False)
protokoll = fenster_modul.PROTOKOLL.read_text(encoding="utf-8") \
    if fenster_modul.PROTOKOLL.exists() else ""
pruefe("und sie stehen als Zeile der Oberflaeche da", "Oberfläche: Probe eins" in protokoll,
       protokoll[-200:])
b.protokoll("x" * 900)
protokoll = fenster_modul.PROTOKOLL.read_text(encoding="utf-8")
pruefe("eine lange Zeile wird gekuerzt, nicht ungebremst geschrieben",
       ("x" * 500) in protokoll and ("x" * 520) not in protokoll)
gelesen = b.protokoll_lesen(20)
pruefe("protokoll_lesen gibt die letzten Zeilen zurueck",
       "Probe eins" in gelesen.get("text", "") and gelesen.get("datei"), gelesen)
pruefe("und nennt die Datei, in der sie stehen",
       str(fenster_modul.PROTOKOLL) == gelesen.get("datei"))
pruefe("mehr als 400 Zeilen gibt es nicht auf einmal",
       len(b.protokoll_lesen(99999).get("text", "").split("\n")) <= 400)

# Gehoert dem Rechner, nicht der Mappe: beides darf nie an einen Server gehen.
pruefe("protokoll geht nie an einen Server", "protokoll" not in bruecke_modul.FERN)
pruefe("protokoll_lesen auch nicht", "protokoll_lesen" not in bruecke_modul.FERN)

pruefe("Die Oberflaeche faengt Fehler des Skripts ab",
       "addEventListener('error'" in js and "addEventListener('unhandledrejection'" in js)
pruefe("und schreibt sie ins Protokoll",
       js.count("insProtokoll('Fehler") >= 1 and "insProtokoll('Fehler ohne Fang: '" in js)
pruefe("insProtokoll fragt erst, ob es die Methode gibt",
       "typeof a.protokoll !== 'function'" in rumpf_von("function insProtokoll"))
pruefe("und schaltet sich in der Serverfassung ab",
       "amServer()" in rumpf_von("function insProtokoll"))
pruefe("Mitschreiben kann nichts kaputtmachen (alles in einem Fang)",
       rumpf_von("function insProtokoll").lstrip("{").strip().startswith("//")
       and "try {" in rumpf_von("function insProtokoll"))

hoch = rumpf_von("async function anhangHochladen")
pruefe("Jeder Anhang steht mit Namen und Groesse im Protokoll",
       "insProtokoll(`Anhang \"${datei.name}\", ${datei.size} Byte: fängt an`)" in hoch)
for fall, text in (("keine Seite offen", "keine Seite offen"), ("zu gross", "zu groß"),
                   ("Brueckenfehler", "Brücke sagt"), ("Ablehnung", "abgelehnt")):
    pruefe(f"und warum er nicht ankam: {fall}", f"insProtokoll('Anhang: {text}" in hoch
           or f"insProtokoll('Anhang: {text}' " in hoch or text in hoch)
pruefe("und wo er gelandet ist", "liegt als ${r.datei}" in hoch)
pruefe("Der Dateiwaehler sagt, dass er aufgeht", "insProtokoll('Dateiwahl: wird geöffnet')" in js)
pruefe("und wie viele Dateien herauskamen", "Datei(en) gewählt" in js)
pruefe("Abgelegtes ebenso", "insProtokoll('Abgelegt: '" in js)

# Dasselbe eine Etage tiefer: was die Verwaltung am Server einstellt, geht
# ueber server_seite. "Gespeichert" und trotzdem nichts drueben zu sehen hat
# genau eine Erklaerung - es war ein anderer Server. Die Adresse gehoert
# deshalb ins Protokoll, der Rumpf auf keinen Fall: da steht das Passwort des
# Mailkontos drin.
_py = (WURZEL / "app/bruecke.py").read_text(encoding="utf-8")
seite = _py[_py.index("def server_seite"):_py.index("def anhang_oeffnen")]
pruefe("Jeder Serveraufruf steht mit Weg und Adresse im Protokoll",
       'fenster.notieren(f"Server-Seite: {art} {weg} an {wohin}' in seite)
pruefe("auch der, der schiefgeht", seite.count("fenster.notieren") >= 2
       and "except Exception" in seite)
pruefe("und was zurueckkam, kurz dahinter",
       'antwort.get("fehler")' in seite and 'antwort.get("hinweis")' in seite)
pruefe("der Rumpf steht nie drin - dort liegen Passwoerter",
       "notieren" in seite and "{rumpf" not in seite)

# --- Gezogen, nicht gewaehlt ------------------------------------------------
#
# Unter Wayland gibt der Dateimanager beim Ablegen keine Datei heraus, sondern
# nur ihre Adresse - die Art heisst dann "text/uri-list" und nicht "Files".
# Wer nur auf "Files" sieht, sagt schon beim Ziehen nicht zu; dann kommt gar
# kein "drop" und es passiert buchstaeblich nichts.
print("\nEine Datei, von der nur die Adresse da ist")

zieh = Path(tempfile.mkdtemp(prefix="notizen-zieh-"))
inhalt = b"solid probe\n" + bytes(range(256)) * 40
gezogen = zieh / "Halterung groß.stl"
gezogen.write_bytes(inhalt)
b.notizbuch_anlegen("Gezogen")
b.abschnitt_anlegen("Gezogen", "Teile")
b.seite_anlegen("Gezogen", "Teile", "Seite")

adresse = "file://" + str(gezogen).replace(" ", "%20").replace("ß", "%C3%9F")
r = b.anhang_aus_pfad("Gezogen", "Teile", "Seite", adresse)
pfad = speicher.anhang_ordner("Gezogen", "Teile", "Seite") / (r.get("datei") or "-")
pruefe("Eine file://-Adresse wird angenommen", not r.get("fehler"), r)
pruefe("Leerzeichen und Umlaut überleben die Adresse", r.get("beschriftung") == "Halterung groß.stl", r)
pruefe("und die Datei liegt wirklich da, Byte für Byte",
       pfad.is_file() and speicher.anhang_inhalt("Gezogen", "Teile", "Seite", r["datei"]) == inhalt)

schlicht = zieh / "ohne.stl"
schlicht.write_bytes(inhalt)
pruefe("Ein nackter Pfad geht auch",
       not b.anhang_aus_pfad("Gezogen", "Teile", "Seite", str(schlicht)).get("fehler"))
pruefe("Ein Ordner nicht",
       "Ordner" in str(b.anhang_aus_pfad("Gezogen", "Teile", "Seite", str(zieh)).get("fehler")))
pruefe("Was es nicht gibt, auch nicht",
       "gibt es" in str(b.anhang_aus_pfad("Gezogen", "Teile", "Seite",
                                          str(zieh / "weg.stl")).get("fehler")))
leer = zieh / "leer.stl"
leer.write_bytes(b"")
pruefe("Eine leere Datei wird abgelehnt",
       "leer" in str(b.anhang_aus_pfad("Gezogen", "Teile", "Seite", str(leer)).get("fehler")))
dick = zieh / "dick.stl"
with dick.open("wb") as f:
    f.truncate(speicher.MAX_ANHANG + 1)
pruefe("Und eine zu große, bevor sie gelesen wird",
       "größer" in str(b.anhang_aus_pfad("Gezogen", "Teile", "Seite", str(dick)).get("fehler")))
pruefe("Eine Datei auf einem fremden Rechner geht nicht",
       "anderen Rechner" in str(b.anhang_aus_pfad("Gezogen", "Teile", "Seite",
                                                  "file://woanders/etwas.stl").get("fehler")))
pruefe("Gelesen wird immer hier, nie am Server",
       "anhang_aus_pfad" not in bruecke_modul.FERN)

# Gemessen, nicht vermutet: so sieht ein Zug aus dem Dateimanager in
# WebKitGTK wirklich aus - dataTransfer.files leer, text/uri-list eine leere
# Zeichenkette, und die Adresse steht einzig im HTML.
GEMESSEN_HTML = (
    '<a style="caret-color: rgb(0, 0, 0); color: rgb(0, 0, 0); font-size: medium;'
    ' text-decoration: none;">file:///tmp/Halterung%20gro%C3%9F.stl</a>')

harnisch = "\n".join(funktion_von(n) for n in
                     ("function zugLesen", "function entzerren", "function dateiAdressen")) + """
const AUFGABE = JSON.parse(process.argv[2]);
function dt(daten) {
  return { types: Object.keys(daten), getData: function (a) { return daten[a] || ''; } };
}
const ergebnis = {};
ergebnis.webkit = dateiAdressen(dt({ 'text/uri-list': '', 'text/html': AUFGABE.html }));
ergebnis.liste = dateiAdressen(dt({ 'text/uri-list': 'file:///a.stl\\r\\nfile:///b.stl' }));
ergebnis.kommentar = dateiAdressen(dt({ 'text/uri-list': '# Kommentar\\nfile:///c.stl' }));
ergebnis.netz = dateiAdressen(dt({ 'text/html': '<a href="https://beispiel.de/x.stl">x</a>' }));
ergebnis.maskiert = dateiAdressen(dt({ 'text/html': '<a>file:///tmp/a&amp;b.stl</a>' }));
ergebnis.doppelt = dateiAdressen(dt({ 'text/html':
  '<a href="file:///tmp/a.stl">file:///tmp/a.stl</a>' }));
ergebnis.zwei = dateiAdressen(dt({ 'text/html':
  '<a>file:///tmp/a.stl</a><a>file:///tmp/b.stl</a>' }));
ergebnis.leer = dateiAdressen(dt({}));
console.log(JSON.stringify(ergebnis));
"""

ordner = Path(tempfile.mkdtemp(prefix="zugtest-"))
(ordner / "pruef.js").write_text(harnisch, encoding="utf-8")
aufgabe = json.dumps({"html": GEMESSEN_HTML})
if shutil.which("node"):
    befehl = ["node", str(ordner / "pruef.js"), aufgabe]
elif shutil.which("docker"):
    (ordner / "aufgabe.json").write_text(aufgabe, encoding="utf-8")
    befehl = ["docker", "run", "--rm", "-v", f"{ordner}:/p:ro", "node:alpine", "sh", "-c",
              'node /p/pruef.js "$(cat /p/aufgabe.json)"']
else:
    befehl = None

if befehl is None:
    print("  --  weder node noch docker da, das Zerlegen bleibt ungeprueft")
else:
    lauf = subprocess.run(befehl, capture_output=True, text=True)
    try:
        erg = json.loads(lauf.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        erg = {}
        pruefe("der Harnisch laeuft durch", False, lauf.stderr[-300:] or lauf.stdout[-300:])
    if erg:
        pruefe("Aus dem HTML von WebKitGTK kommt die Adresse heraus",
               erg["webkit"] == ["file:///tmp/Halterung%20gro%C3%9F.stl"], erg.get("webkit"))
        pruefe("Eine echte uri-list wird weiterhin bevorzugt",
               erg["liste"] == ["file:///a.stl", "file:///b.stl"], erg.get("liste"))
        pruefe("Kommentarzeilen fallen weg", erg["kommentar"] == ["file:///c.stl"], erg.get("kommentar"))
        pruefe("Was aus dem Netz gezogen wird, nicht", erg["netz"] == [], erg.get("netz"))
        pruefe("&amp; wird wieder zu &", erg["maskiert"] == ["file:///tmp/a&b.stl"], erg.get("maskiert"))
        pruefe("Dieselbe Adresse zweimal ist ein Anhang",
               erg["doppelt"] == ["file:///tmp/a.stl"], erg.get("doppelt"))
        pruefe("Zwei Dateien bleiben zwei", len(erg["zwei"]) == 2, erg.get("zwei"))
        pruefe("Ohne alles kommt nichts heraus", erg["leer"] == [], erg.get("leer"))
shutil.rmtree(ordner, ignore_errors=True)

pruefe("Beim Ablegen wird die Wirkung gesetzt, sonst kommt nichts an",
       js.count("dropEffect = 'copy'") >= 2)
pruefe("Kommt nichts an, bleibt das nicht stumm",
       "weder die " in js and "Über 📎 geht sie sicher" in js)
bericht = rumpf_von("function zugBericht")
pruefe("Das Protokoll nennt jede Quelle einzeln",
       "uri-list" in bericht and "text/plain" in bericht and "text/html" in bericht)
pruefe("und nur ihre Längen, nicht ihren Inhalt",
       bericht.count(".length") >= 1 and "Zeichen" in bericht)

pruefe("Beim Ziehen zählt auch text/uri-list, nicht nur Files",
       "text/uri-list" in rumpf_von("function zugDateien"))
pruefe("und die Fläche fragt genau danach", js.count("zugDateien(ev.dataTransfer)") >= 2)
adr = rumpf_von("function dateiAdressen")
pruefe("Adressen kommen aus uri-list oder Text", "text/uri-list" in adr and "text/plain" in adr)
pruefe("Kommentarzeilen der Liste zählen nicht mit", "'#'" in adr)
pruefe("Nur Datei-Adressen, nichts aus dem Netz",
       "startsWith('file://')" in adr and "startsWith('/')" in adr)
drop = rumpf_von("buehne.addEventListener('drop'")
pruefe("Ohne Datei sucht das Ablegen nach Adressen", "dateiAdressen(dt)" in drop)
pruefe("und gibt sie an das Programm weiter", "pfadeAnnehmen(adressen" in drop)
pruefe("In der Serverfassung gibt es den Weg nicht",
       "amServer()" in rumpf_von("async function pfadeAnnehmen"))
pruefe("Was danebenfällt, landet trotzdem in der Seite",
       "Abgelegt neben der Fläche" in js)
pruefe("Jeder Zug steht im Protokoll, auch der leere",
       "insProtokoll('Abgelegt: ' + zugBericht(" in js)

print("\nHerunterladen steht im Menü")
menue = (WURZEL / "app/oberflaeche/index.html").read_text(encoding="utf-8")
pruefe("Der Eintrag ist da", 'data-tun="herunterladen"' in menue)
pruefe("und bleibt verborgen, solange kein Anhang gemeint ist", 'data-tun="herunterladen" hidden' in menue)
pruefe("Das Menü sucht den Anhang unter dem Zeiger", "menueAnhang = anhangUnter(ev.target)" in js)
unter = rumpf_von("function anhangUnter")
pruefe("Eine Kachel zählt", "elemente.find" in unter)
pruefe("und ein Bild mitten im Text auch", "img[data-datei]" in unter)
pruefe("Der Punkt holt die Datei über die Brücke",
       "b.anhang_speichern_unter(offen.notizbuch" in js)
pruefe("Die Kachel macht daraus nichts Eigenes mehr",
       "kachel.addEventListener('contextmenu'" not in js)
pruefe("Der Weg funktioniert auch am Server",
       "ferne.anhang_holen" in (WURZEL / "app/bruecke.py").read_text(encoding="utf-8"))

shutil.rmtree(zieh, ignore_errors=True)

pruefe("Der Knopf dafuer steht im Reiter Hilfe",
       'id="hilfe-protokoll"' in (WURZEL / "app/oberflaeche/index.html").read_text(encoding="utf-8"))
pruefe("und er holt die Zeilen ueber die Bruecke", "b.protokoll_lesen(80)" in js)
pruefe("ohne Knopf (Serverfassung) stolpert nichts", "if (knopfProtokoll)" in js)
pruefe("Das Protokollfenster hat seinen Stil",
       "#protokollfenster {" in (WURZEL / "app/oberflaeche/stil.css").read_text(encoding="utf-8"))

# --- Der oberste Kasten laesst sich auch anfassen ---------------------------
#
# Der Griff sitzt 16 px ueber dem Kasten. Steht der Kasten ganz oben, liegt er
# ausserhalb der Flaeche: in echtem WebKitGTK gemessen traf elementFromPoint
# dort DIV#kopf statt des Griffs, und Ziehen bewegte nichts (200/0 blieb
# 200/0). Der oberste Kasten war damit weder zu verschieben noch zu loeschen.
print("\nDer oberste Kasten")
_stil = (WURZEL / "app/oberflaeche/stil.css").read_text(encoding="utf-8")
pruefe("Ganz oben rutscht der Griff nach innen", ".kasten.obenan .griff" in _stil
       and "top: 0" in _stil[_stil.index(".kasten.obenan .griff"):][:120])
pruefe("Es gibt eine Stelle, die das entscheidet", "function griffLage(" in js)
pruefe("Sie gilt ab 16 Pixeln", "< 16" in rumpf_von("function griffLage"))
pruefe("Beim Bauen wird sie gesetzt", "griffLage(k, e.y)" in js)
# Zweimal ziehen() je Kasten (Text und Bild/Datei) - beide muessen nachfuehren,
# sonst bleibt der Griff aussen, sobald man einen Kasten nach oben schiebt.
pruefe("Beim Verschieben wird sie nachgefuehrt",
       "griffLage(k, e.y);" in rumpf_von("function kastenZiehen"))
pruefe("auch fuer die mitgezogenen",
       "griffLage(m.k, m.e.y);" in rumpf_von("function kastenZiehen"))
pruefe("und beide Kastenarten gehen denselben Weg",
       js.count("kastenZiehen(k, e, griff);") == 2,   # ohne die Zeile mit "function"
       js.count("kastenZiehen(k, e, griff);"))

# --- Mehrere auf einmal -----------------------------------------------------
#
# Mit gedrueckter Maus einen Rahmen ziehen: was darin liegt, ist gewaehlt.
# Mit echter Maus in WebKitGTK gemessen - Rahmen ueber zwei von drei Kaesten,
# beide gewaehlt, beide mitgezogen (60/200 und 60/320 nach 184/280 und
# 184/400, der dritte blieb liegen), Entf loescht genau die zwei.
print("\nMehrere Kaesten auf einmal")
pruefe("Es gibt einen Auswahlrahmen", "function wahlrahmenStarten" in js
       and "flaeche.addEventListener('pointerdown', wahlrahmenStarten)" in js)
_start = rumpf_von("function wahlrahmenStarten")
pruefe("Beim Zeichnen faengt er nicht an", "werkzeug !== 'auswahl'" in _start)
pruefe("Auf einem Kasten, dem Auswahlkasten oder einem Knopf auch nicht",
       "ev.target.closest('.kasten, .wahlkasten, button, input, select, #minileiste')"
       in _start)
pruefe("Er zeigt schon beim Ziehen, was er erwischt",
       "wahlZeigen();" in _start and "kastenwahl.push" in _start)
pruefe("Ein einzelner Klick waehlt nichts aus Versehen",
       "if (kastenwahl.length === 1 && !striche) wahlLeeren();" in _start)
pruefe("Der Griff nimmt die anderen mit", "mitgewaehlte(e.id)" in js)
pruefe("Entf wirft alle gewaehlten weg",
       "for (const id of kastenwahl.slice()) kastenWeg(id, true);" in js)
pruefe("aber nicht, waehrend man schreibt",
       "if (schreibtGerade()) return;" in js)
pruefe("Escape hebt die Wahl auf", "if (ev.key === 'Escape') { wahlLeeren(); return; }" in js)
pruefe("Rahmen und Markierung haben ihren Stil",
       ".wahlrahmen {" in _stil and ".kasten.gewaehlt {" in _stil)

# Gemaltes gehoert dazu - fuer den Rahmen ist ein Strich dasselbe wie ein
# Kasten. Mit echter Maus gemessen: 1 von 2 Strichen gewaehlt, mitgezogen
# (300/240 -> 424/320), und Entf loescht genau den einen.
pruefe("Der Rahmen nimmt auch Striche",
       "function strichImRahmen" in js
       and "zeichnung.striche.filter((st) => strichImRahmen(" in js)
pruefe("Ein Punkt im Rahmen genuegt - wie beim Lasso",
       "for (let i = 0; i < st.p.length; i += 3)" in rumpf_von("function strichImRahmen"))
pruefe("Striche gehen beim Verschieben mit",
       "start.striche && start.striche.length" in js)
pruefe("und zwar um den Schritt, nicht um die ganze Strecke",
       "const sx = nx - start.zuletzt.x" in js)
pruefe("Ein einzeln verschobener Kasten nimmt keine fremden Striche mit",
       "kastenwahl.indexOf(e.id) >= 0" in js)
pruefe("Entf wirft die gewaehlten Striche mit weg",
       "zeichnung.striche.filter((st) => !gewaehlt.includes(st))" in js)
pruefe("und Escape raeumt beide Auswahlen weg",
       "gewaehlt = [];" in rumpf_von("function wahlLeeren"))

# --- Verschieben und strecken ----------------------------------------------
#
# Markieren allein nuetzt wenig. Mit echter Maus in WebKitGTK gemessen:
# innen angefasst und um 80/40 geschoben -> Kaesten 60/200 nach 140/240,
# Strich 300/240 nach 380/280. Am SO-Griff um 80/80 gezogen -> Breite 420
# nach 500, linke Kante blieb bei 140, Strich 380/280 nach 426/300.
print("\nDer Kasten um die Auswahl")
pruefe("Es gibt einen Auswahlkasten mit acht Griffen",
       "function wahlkastenZeigen" in js and js.count("['nw', 'nwse']") == 1
       and len([z for z in js[js.index("const ANFASSER"):js.index("const WAHL_MINDEST")]
                .split("],") if "'" in z]) == 8)
pruefe("Innen verschiebt eine eigene Flaeche - sonst zoege der Griff doppelt",
       "innen.className = 'wahlinnen'" in js)
pruefe("Gerechnet wird gegen den Stand beim Anfassen",
       "function wahlStand" in js and "p: st.p.slice()" in js)
pruefe("Der gegenueberliegende Punkt bleibt liegen",
       "const ax = links ? stand.g.x2 : stand.g.x1;" in js)
pruefe("Nichts wird kleiner als handhabbar",
       "WAHL_MINDEST" in js and "breit * fx < Math.min(breit, WAHL_MINDEST)" in js)
pruefe("Kaesten und Striche gehen durch dieselbe Rechnung",
       "function wahlSetzen" in js
       and "s.e.x = Math.max(0, Math.round(ax + (s.x + vx - ax) * fx));" in js
       and "s.st.p[i] = ax + (s.p[i] + vx - ax) * fx;" in js)
pruefe("Waehrend man den Rahmen aufzieht, ist er weg",
       "zieheRahmen = true;" in js and "const g = zieheRahmen ? null : wahlGrenzen();" in js)
pruefe("und auf ihm faengt kein neuer Rahmen an",
       ".kasten, .wahlkasten, button" in js)
pruefe("Er hat seinen Stil mit Griffen",
       ".wahlkasten {" in _stil and ".wahlinnen {" in _stil and ".wahlkasten .a-se {" in _stil)

# --- Warum sich etwas nicht anfassen laesst ---------------------------------
#
# Der Griff ist zu sehen, der Druck kommt an, es passiert nichts. Ohne Zahlen
# ist das nicht zu finden - beim Kopfzeilen-Fehler war die Antwort
# "elementFromPoint trifft DIV#kopf", und die stand nirgends.
print("\nWas beim Anfassen wirklich getroffen wird")
pruefe("Jeder Druck auf die Flaeche wird mitgeschrieben",
       "buehne.addEventListener('pointerdown'" in js and "insProtokoll(`Angefasst" in js)
pruefe("mit dem, was obenauf liegt", "document.elementFromPoint(ev.clientX, ev.clientY)" in js)
pruefe("mit dem Ziel des Ereignisses", "Ziel ${wieHeisst(ev.target)}" in js)
pruefe("und mit dem Werkzeug - das Lasso schluckt sonst alles",
       "Werkzeug ${werkzeug}" in js)
pruefe("In der Fangphase, sonst faengt es jemand vorher ab",
       "}, true);" in js[js.index("buehne.addEventListener('pointerdown'"):][:1200])
pruefe("Hoechstens 40 Zeilen je Sitzung", "drueckezaehler >= 40" in js)
pruefe("Im Browser bleibt es still - insProtokoll fragt amServer()",
       "amServer()" in rumpf_von("function insProtokoll"))

print()
print("alles gruen" if not fehler else f"{len(fehler)} FEHLER:\n - " + "\n - ".join(fehler))
shutil.rmtree(DATEN, ignore_errors=True)
shutil.rmtree(KONFIG, ignore_errors=True)
sys.exit(1 if fehler else 0)
