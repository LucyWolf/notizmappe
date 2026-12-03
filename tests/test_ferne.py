"""Verbindung zu einer Notizmappe auf einem Server.

    .venv/bin/python tests/test_ferne.py

Geprüft wird gegen einen kleinen Gegenserver im Test selbst - er tut so, als
wäre er die Serverfassung. Worauf es ankommt:

* Angemeldet wird mit Adresse, Name und Passwort; gemerkt wird das
  Sitzungs-Kennzeichen, **nicht das Passwort**.
* Verbunden gehen die Aufrufe wirklich dorthin und nicht in den eigenen Ordner.
  Das ist der Punkt, an dem man Notizen am falschen Ort anlegt, ohne es zu
  merken.
* Läuft die Anmeldung ab, wird das gesagt - nicht stillschweigend weiter in den
  eigenen Ordner geschrieben.
"""
import base64
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

WURZEL = Path(__file__).resolve().parent.parent
DATEN = Path(tempfile.mkdtemp(prefix="notizen-ferne-"))
KONFIG = Path(tempfile.mkdtemp(prefix="notizen-ferne-konfig-"))
os.environ["NOTIZEN_ORDNER"] = str(DATEN)
os.environ["NOTIZMAPPE_KONFIG"] = str(KONFIG)
os.environ["NOTIZMAPPE_OPTIONEN"] = str(KONFIG / "optionen.json")
os.environ["NOTIZMAPPE_QUELLE"] = "http://127.0.0.1:1"
os.environ["LOCALAPPDATA"] = str(KONFIG)
sys.path.insert(0, str(WURZEL / "app"))

import bruecke as bruecke_modul                                     # noqa: E402
import ferne                                                        # noqa: E402

b = bruecke_modul.Bruecke()
fehler = []
gerufen = []
GUELTIG = "lucy:99999999999:abc123:unterschrift"


def pruefe(was, bedingung, extra=""):
    print(("  ok  " if bedingung else "FEHLER") + "  " + was + (f"   {extra}" if extra and not bedingung else ""))
    if not bedingung:
        fehler.append(was)


class Gegenserver(BaseHTTPRequestHandler):
    """Tut so, als wäre er die Serverfassung - gerade so viel wie nötig."""

    abgelaufen = False
    # Antwortet der Server auf 401 mit HTML statt JSON (ein Reverse Proxy, eine
    # Fehlerseite): die Oberfläche muss trotzdem "neu anmelden" zu sehen
    # bekommen und keinen roten Balken.
    html_401 = False

    def log_message(self, *args):
        pass

    def _antwort(self, lage, rumpf=b"", kopf=None):
        self.send_response(lage)
        for k, v in (kopf or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(rumpf)))
        self.end_headers()
        if rumpf:
            self.wfile.write(rumpf)

    def do_POST(self):
        laenge = int(self.headers.get("Content-Length") or 0)
        rumpf = self.rfile.read(laenge)
        if self.path == "/anmelden":
            felder = parse_qs(rumpf.decode("utf-8"))
            name = (felder.get("name") or [""])[0]
            passwort = (felder.get("passwort") or [""])[0]
            if name == "zweitschritt" and passwort == "richtigespasswort":
                # Passwort stimmt, jetzt fehlt der Code. Der Zwischen-Keks
                # öffnet nichts.
                self._antwort(303, b"", {
                    "Location": "/zweiter-schritt",
                    "Set-Cookie": "notizmappe_halb=halb123; HttpOnly; Path=/"})
            elif name == "lucy" and passwort == "richtigespasswort":
                self._antwort(303, b"", {"Location": "/",
                                         "Set-Cookie": f"notizmappe={GUELTIG}; HttpOnly; Path=/"})
            else:
                self._antwort(303, b"", {"Location": "/anmelden?fehler=Name+oder+Passwort+stimmt+nicht."})
            return
        if self.path.startswith("/bruecke/"):
            methode = self.path[len("/bruecke/"):]
            keks = self.headers.get("Cookie") or ""
            if Gegenserver.abgelaufen or GUELTIG not in keks:
                self._antwort(401, json.dumps({"fehler": "Nicht angemeldet"}).encode())
                return
            if self.headers.get("X-Notizmappe") != "1":
                self._antwort(400, json.dumps({"fehler": "Falscher Aufruf"}).encode())
                return
            gerufen.append((methode, json.loads(rumpf or b"{}").get("args")))
            if methode == "baum":
                antwort = {"notizbuecher": [{"name": "Vom Server", "abschnitte": []}]}
            elif methode == "notizbuch_anlegen":
                antwort = {"name": "Vom Server angelegt"}
            else:
                antwort = {"ok": True, "methode": methode}
            self._antwort(200, json.dumps(antwort).encode())
            return
        self._antwort(404)

    def do_GET(self):
        if self.path == "/profil":
            keks = self.headers.get("Cookie") or ""
            if Gegenserver.html_401 or GUELTIG not in keks:
                if Gegenserver.html_401:
                    self._antwort(401, b"<html><body>Bitte anmelden</body></html>",
                                  {"Content-Type": "text/html"})
                else:
                    self._antwort(401, b'{"fehler": "Nicht angemeldet"}')
                return
            self._antwort(200, json.dumps({"ich": "lucy", "rolle": "Verwalter",
                                           "zwei": False, "email": "",
                                           "darf_verwalten": True}).encode())
            return
        if self.path.startswith("/anhang"):
            keks = self.headers.get("Cookie") or ""
            if GUELTIG not in keks:
                self._antwort(401, b'{"fehler": "Nicht angemeldet"}')
                return
            self._antwort(200, b"DATEIINHALT", {"Content-Type": "application/octet-stream"})
            return
        self._antwort(404)


server = ThreadingHTTPServer(("127.0.0.1", 0), Gegenserver)
threading.Thread(target=server.serve_forever, daemon=True).start()
ADRESSE = f"http://127.0.0.1:{server.server_port}"

# --- Kein Modul verstellt die Voreinstellung des ganzen Programms ------------
#
# ferne.py will Umleitungen nicht verfolgen: eine Anmeldung, die woandershin
# zeigt, soll auffallen. Das per install_opener zu setzen gilt aber
# prozessweit - und hat dem Updater prompt die Downloads zerschossen, weil
# GitHub dabei umleitet ("HTTP Error 302: Found"). Gemerkt hat es niemand, bis
# die Windows-Probe das Selbstupdate durchspielte.
print("Nebenwirkungen")
import urllib.request                                               # noqa: E402


class Umleiter(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/um":
            self.send_response(302)
            self.send_header("Location", "/ziel")
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")


umleitung = ThreadingHTTPServer(("127.0.0.1", 0), Umleiter)
threading.Thread(target=umleitung.serve_forever, daemon=True).start()
wohin = f"http://127.0.0.1:{umleitung.server_port}/um"
try:
    gelesen = urllib.request.urlopen(wohin, timeout=5).read()
except Exception as f:                                              # noqa: BLE001
    gelesen = f"FEHLER {f}"
pruefe("Umleitungen funktionieren trotz geladenem ferne.py", gelesen == b"ok", gelesen)
# Nur der Code zählt - im Kommentar darüber darf das Wort stehen, dort erklärt
# es ja gerade, warum es nicht benutzt wird.
ohne_kommentare = "\n".join(
    z.split("#")[0] for z in (WURZEL / "app/ferne.py").read_text(encoding="utf-8").splitlines())
pruefe("ferne.py setzt keinen prozessweiten Öffner",
       "install_opener" not in ohne_kommentare)
umleitung.shutdown()

# --- Anmelden ----------------------------------------------------------------
print("Anmelden")
pruefe("Vorher nicht verbunden", ferne.stand()["aktiv"] is False)
a = b.ferne_anmelden({"adresse": ADRESSE, "benutzer": "lucy", "passwort": "falsch"})
pruefe("Falsches Passwort wird gemeldet", "fehler" in a and "stimmt nicht" in a["fehler"], a)
pruefe("Und nichts gemerkt", not ferne.stand()["angemeldet"])
a = b.ferne_anmelden({"adresse": ADRESSE, "benutzer": "Lucy", "passwort": "richtigespasswort"})
pruefe("Richtiges Passwort meldet an", "fehler" not in a, a)
pruefe("Jetzt angemeldet und verbunden", ferne.stand()["aktiv"] is True, ferne.stand())

import konfig                                                       # noqa: E402

gemerkt = konfig.lesen()
pruefe("Das Passwort wird NICHT gemerkt",
       "richtigespasswort" not in json.dumps(gemerkt), list(gemerkt))
pruefe("Das Sitzungs-Kennzeichen schon", gemerkt.get("ferne_keks") == GUELTIG)
pruefe("Adresse und Name auch",
       gemerkt.get("ferne_adresse") == ADRESSE and gemerkt.get("ferne_benutzer") == "lucy")
pruefe("Unsinn als Adresse wird abgelehnt",
       "fehler" in b.ferne_anmelden({"adresse": "ftp://x", "benutzer": "a", "passwort": "b"}))

# --- Verbunden geht alles dorthin --------------------------------------------
print("\nVerbunden")
baum = b.baum()
pruefe("Der Baum kommt vom Server",
       baum.get("notizbuecher", [{}])[0].get("name") == "Vom Server", baum)
pruefe("Und nicht aus dem eigenen Ordner", not list(DATEN.glob("*")), list(DATEN.glob("*")))
angelegt = b.notizbuch_anlegen("Neues Buch")
pruefe("Anlegen passiert auf dem Server", angelegt.get("name") == "Vom Server angelegt", angelegt)
pruefe("Im eigenen Ordner entsteht dabei nichts", not list(DATEN.glob("*")), list(DATEN.glob("*")))
pruefe("Die Werte kommen mit", ("notizbuch_anlegen", ["Neues Buch"]) in gerufen, gerufen[-3:])
e = b.einstellungen()
# Kurz halten: in der schmalen Leiste wird eine Adresse ohnehin
# abgeschnitten. Hat die Mappe am Server einen Namen, steht der da.
pruefe("Die Leiste zeigt den Server statt eines Pfads",
       e["ordner"] == "Server verbunden", e["ordner"])
pruefe("Und kein Pfad und keine Adresse",
       "/" not in e["ordner"] and ":" not in e["ordner"], e["ordner"])
pruefe("Und die Einstellungen kennen den Zustand", e["ferne"]["aktiv"] is True)

# Was oertlich bleiben muss, bleibt oertlich
pruefe("Die Schriften bleiben die eigenen", "schriften" in b.schriften())
pruefe("Die Sperre gilt weiter den eigenen Notizen", "eingerichtet" in b.sperre_stand())
# Was hinausgeht, steht an einer Stelle: FERN wird vom Umleiter benutzt,
# FERN_SELBST sind die, die den Server in ihrem eigenen Rumpf rufen (baum
# holt beide Seiten). Alles andere darf den Ordner hier nie verlassen.
_darf_hinaus = bruecke_modul.FERN | bruecke_modul.FERN_SELBST
pruefe("Nur bekannte Methoden gehen hinaus",
       all(m in _darf_hinaus for m, _ in gerufen), {m for m, _ in gerufen})

# --- Beide Seiten in einer Leiste --------------------------------------------
#
# Verbunden sah man nur noch die Notizbuecher am Server - die eigenen wirkten
# wie weg. Jetzt stehen beide da, jedes mit seiner Herkunft, und oben die
# Seite, an der gerade gearbeitet wird.
print("\nBeide Seiten in der Leiste")
(DATEN / "Hier daheim" / "Teil").mkdir(parents=True, exist_ok=True)
baum = b.baum()
_namen = [(x.get("name"), x.get("quelle")) for x in baum.get("notizbuecher") or []]
pruefe("Der Server steht oben", _namen[:1] == [("Vom Server", "server")], _namen)
pruefe("Und die eigenen stehen auch da",
       ("Hier daheim", "eigen") in _namen, _namen)
pruefe("Die Leiste weiss, welche Seite gerade gilt", baum.get("jetzt") == "server", baum.get("jetzt"))

b.ferne_umschalten({"an": False})
baum = b.baum()
_namen = [(x.get("name"), x.get("quelle")) for x in baum.get("notizbuecher") or []]
pruefe("Der Server bleibt auch dann oben - die Leiste springt nicht",
       _namen[:1] == [("Vom Server", "server")], _namen)
pruefe("Der Server bleibt trotzdem sichtbar", ("Vom Server", "server") in _namen, _namen)
pruefe("Und die Seite stimmt", baum.get("jetzt") == "eigen", baum.get("jetzt"))

# Ist der Server nicht erreichbar, waehrend man oertlich arbeitet, ist das
# eine Nebensache - die eigenen Notizen stehen da. Ein roter Balken waere
# hier falsch: man arbeitet ja gar nicht dort. (Die Anmeldung bleibt dabei
# unangetastet, deshalb eine tote Adresse statt eines abgelaufenen Kekses.)
konfig.aendern(ferne_adresse="http://127.0.0.1:1")
baum = b.baum()
_namen = [(x.get("name"), x.get("quelle")) for x in baum.get("notizbuecher") or []]
pruefe("Ist der Server weg, bleiben die eigenen stehen",
       _namen == [("Hier daheim", "eigen")] and not baum.get("fehler"), (baum, _namen))
konfig.aendern(ferne_adresse=ADRESSE)
b.ferne_umschalten({"an": True})

# Die Vorschau von Modellen und Platinen holt ihre Bytes ueber /anhang, nicht
# ueber die Bruecke: am Server steht anhang_roh nicht auf der Positivliste,
# und bei einer aelteren Fassung dort wird sie es auch nie. Genau daran
# scheiterte sie zuerst - "Modell liess sich nicht holen: Das geht nur am
# eigenen Rechner".
r = b.anhang_roh("Buch", "Teil", "Seite", "Koerper.stl")
pruefe("Ein Modell vom Server kommt an",
       not r.get("fehler") and base64.b64decode(r["daten"]) == b"DATEIINHALT", r)
pruefe("Die Bruecke wurde dafuer nicht bemueht",
       not any(m == "anhang_roh" for m, _ in gerufen), gerufen[-2:])
pruefe("Eine andere Endung nimmt sie nicht",
       "fehler" in b.anhang_roh("Buch", "Teil", "Seite", "geheim.json"))

# Das eigene Konto am Server, aus dem Fenster heraus. Die Seiten dafuer sind
# keine Brueckenmethoden, also gibt es eine feste Liste - eine freie Adresse
# waere eine Stelle, mit der sich jede Route des Servers aufrufen laesst.
p = b.server_seite("GET", "/profil")
pruefe("Das Profil kommt vom Server", p.get("ich") == "lucy", p)
pruefe("Eine Seite, die nicht auf der Liste steht, geht nicht",
       "fehler" in b.server_seite("GET", "/verwaltung/benutzer"))
pruefe("Und auch keine erfundene", "fehler" in b.server_seite("GET", "/../etc/passwd"))

# --- Umschalten --------------------------------------------------------------
print("\nUmschalten")
b.ferne_umschalten({"an": False})
pruefe("Zurück bei den eigenen Notizen", ferne.stand()["aktiv"] is False)
eigenes = b.notizbuch_anlegen("Hier zuhause")
pruefe("Jetzt entsteht es wieder hier", (DATEN / eigenes["name"]).is_dir(), eigenes)
pruefe("Angemeldet bleibt man trotzdem", ferne.stand()["angemeldet"] is True)
b.ferne_umschalten({"an": True})
pruefe("Und wieder hinüber", ferne.stand()["aktiv"] is True)

# --- Abgelaufene Anmeldung ---------------------------------------------------
print("\nWenn die Anmeldung abläuft")
Gegenserver.abgelaufen = True
antwort = b.baum()
pruefe("Das wird gesagt", antwort.get("art") == "anmelden"
       and "abgelaufen" in antwort.get("fehler", ""), antwort)
pruefe("Und das Kennzeichen weggeworfen", not konfig.lesen().get("ferne_keks"))
pruefe("Nicht stillschweigend in den eigenen Ordner geschrieben",
       not (DATEN / "Vom Server").exists())

# Das ist der eigentliche Fehler gewesen, nicht die Meldung: bis 1.2.30 hing
# am "arbeite ich gegen einen Server?" auch das Sitzungs-Kennzeichen. Faellt
# das nach zwei Wochen weg, galt das Fenster als nicht verbunden - und ab da
# ging *jeder* Aufruf stillschweigend in den eigenen Ordner. Man sah seine
# oertlichen Notizen, niemand sagte etwas, und der naechste Satz waere in die
# falsche Mappe geschrieben worden.
pruefe("Der Serverbetrieb bleibt eingeschaltet", ferne.aktiv() is True)
pruefe("aber angemeldet ist man nicht mehr", ferne.angemeldet() is False)
pruefe("und der Stand sagt genau das",
       ferne.stand()["abgelaufen"] is True and ferne.stand()["angemeldet"] is False,
       ferne.stand())
# Kein einziger Aufruf darf jetzt noch oertlich landen.
vorher = sorted(p_.name for p_ in DATEN.iterdir())
zweites = b.notizbuch_anlegen("Darf hier nicht entstehen")
pruefe("Anlegen geht nicht in den eigenen Ordner",
       zweites.get("art") == "anmelden", zweites)
pruefe("und es ist nichts entstanden",
       sorted(p_.name for p_ in DATEN.iterdir()) == vorher,
       sorted(p_.name for p_ in DATEN.iterdir()))
pruefe("Auch der Baum kommt nicht aus dem eigenen Ordner",
       b.baum().get("art") == "anmelden", b.baum())

Gegenserver.abgelaufen = False

# Eine Serverseite (Profil, Verwaltung) antwortet nicht immer mit JSON. Steht
# ein Proxy davor oder kommt eine Fehlerseite, war aus der abgelaufenen
# Anmeldung ein "Der Server antwortet nicht verständlich" geworden - und statt
# des Knopfes zum Neuanmelden stand ein roter Balken da.
print("\nAbgelaufen, und der Server antwortet mit HTML")
konfig.aendern(ferne_keks=GUELTIG, ferne_aktiv=True)
Gegenserver.html_401 = True
antwort = b.server_seite("GET", "/profil")
pruefe("Daraus wird 'neu anmelden', nicht 'unverständlich'",
       antwort.get("art") == "anmelden", antwort)
pruefe("Und das Kennzeichen ist weg", not konfig.lesen().get("ferne_keks"))
Gegenserver.html_401 = False

# --- Zweiter Schritt: der alte Keks muss weg ---------------------------------
#
# Wer sich neu anmeldet - mit demselben oder einem anderen Namen - und dabei
# beim zweiten Schritt landet, war vorher vielleicht angemeldet. Bleibt das
# alte Kennzeichen liegen, steht der neue Name in der Einstellung, gearbeitet
# wird aber weiter in der alten Sitzung: das Fenster sagt "angemeldet",
# während der zweite Schritt noch offen ist.
print("\nAnmeldung mit zweitem Schritt")
konfig.aendern(ferne_keks=GUELTIG, ferne_aktiv=True, ferne_benutzer="lucy",
               ferne_mappe="Alte Mappe")
zwei = b.ferne_anmelden({"adresse": ADRESSE, "benutzer": "zweitschritt",
                         "passwort": "richtigespasswort"})
pruefe("Der Code wird verlangt", zwei.get("braucht_code") is True, zwei)
pruefe("Das alte Kennzeichen ist weggeworfen",
       not konfig.lesen().get("ferne_keks"), konfig.lesen().get("ferne_keks"))
pruefe("Und der Name der alten Mappe auch",
       not konfig.lesen().get("ferne_mappe"), konfig.lesen().get("ferne_mappe"))
pruefe("Der Stand sagt: es fehlt der Code",
       ferne.stand()["braucht_code"] is True and ferne.stand()["angemeldet"] is False,
       ferne.stand())
pruefe("Und kein Aufruf landet jetzt im eigenen Ordner",
       b.seite_lesen("Vom Server", "Teil", "Seite").get("art") == "anmelden",
       b.seite_lesen("Vom Server", "Teil", "Seite"))
konfig.aendern(ferne_halb=None, ferne_keks=GUELTIG, ferne_benutzer="lucy")

print()
# --- Die Verwaltung im Fenster ------------------------------------------------
#
# verwaltung.js ist dieselbe Datei wie im Browser. Dort geht jeder Aufruf
# per fetch an den eigenen Server; hier geht er über die Brücke, und die
# lässt nur durch, was in ferne.SERVERSEITEN steht. Fehlt dort ein Weg,
# sagt das Fenster "Diese Seite ruft das Fenster nicht auf" - und zwar
# erst, wenn jemand den Knopf drückt.
print("\nWas die Verwaltung aufruft, darf das Fenster auch")
verwaltung = (WURZEL / "app/oberflaeche/verwaltung.js").read_text(encoding="utf-8")
# hol(weg) ist ein GET, hol(weg, rumpf) ein POST - genau wie im Browser.
import re as _re                                              # noqa: E402
wege = {}
for treffer in _re.finditer(r"hol\('(/[a-z0-9/-]+)'(\s*,)?", verwaltung):
    weg, rumpf = treffer.group(1), bool(treffer.group(2))
    wege.setdefault(weg, set()).add("POST" if rumpf else "GET")
# Die Speicher-Knoepfe gehen nicht ueber hol(), sondern ueber speicherSchritt()
# - ein POST wie jeder andere. Ohne diese Zeile stuenden ihre Wege gleich
# darauf als "tot" da, weil der Test sie nicht findet.
for treffer in _re.finditer(r"speicherSchritt\('(/[a-z0-9/-]+)'", verwaltung):
    wege.setdefault(treffer.group(1), set()).add("POST")
pruefe("es werden ueberhaupt Wege gefunden", len(wege) >= 8, sorted(wege))
fehlt = sorted(f"{art} {weg}" for weg, arten in wege.items() for art in arten
               if weg not in ferne.SERVERSEITEN.get(art, ()))
pruefe("jeder Weg steht in ferne.SERVERSEITEN", not fehlt, ", ".join(fehlt))
# Seit 1.2.63 baut sich der Speicherteil auch im Fenster: gefehlt hat nur die
# Ansage an den Server, dass diese Oberflaeche mehrere Speicher zeigen kann.
pruefe("die Speicherseite baut sich im Fenster mit",
       "if (!serverDa()) return;" in
       verwaltung.split("function speicherBauen()")[1][:200])
pruefe("und das Fenster sagt dem Server, dass es die Leiste kann",
       '"X-Notizmappe-Quellen": "1"' in (WURZEL / "app/ferne.py").read_text(encoding="utf-8"))
pruefe("die Leiste dafuer steht in der gemeinsamen Oberflaeche",
       "baumQuellen" in (WURZEL / "app/oberflaeche/mappe.js").read_text(encoding="utf-8"))
# Und andersherum nichts Totes: ein Weg, den niemand ruft, ist eine offene
# Tuer ohne Zweck.
VON_HAND = {"GET /profil", "GET /zwei-schritte", "GET /bereiche",
            "POST /profil/email", "POST /profil/passwort", "POST /profil/meldung",
            "POST /zwei-schritte", "POST /bereich"}
alle = {f"{art} {weg}" for art, menge in ferne.SERVERSEITEN.items() for weg in menge}
gerufen = {f"{art} {weg}" for weg, arten in wege.items() for art in arten} | VON_HAND
# GET /verwaltung ruft verwaltung.js, POST /verwaltung gibt es nicht.
tot = sorted(alle - gerufen)
pruefe("und kein Weg steht da, den niemand ruft", not tot, ", ".join(tot))

# --- Anmelden schaltet auch die Oberflaeche um -------------------------------
#
# ferne.anmelden() setzt ferne_aktiv - ab da liegt die Bruecke am Server. Die
# Oberflaeche zeigte aber weiter den eigenen Ordner: alter Baum, alte offene
# Seite. Deren Abgleich fragte dann beim Server nach einer Seite, die es dort
# nicht gibt ("Die Seite ist nicht mehr da"), und an die eigenen kam man auch
# nicht mehr. Es half nur, das Fenster zu schliessen und neu zu oeffnen.
print("\nNach dem Anmelden zeigt das Fenster, was es soll")
import re as _re                                                  # noqa: E402

_q = (WURZEL / "app/ferne.py").read_text(encoding="utf-8")
pruefe("anmelden() schaltet die Verbindung ein",
       bool(_re.search(r"ferne_aktiv=True", _q)), "ferne.py")
_m = (WURZEL / "app/oberflaeche/mappe.js").read_text(encoding="utf-8")
for knopf, weg in (("e-ferne-anmelden", "/api/ferne/anmelden"),
                   ("e-ferne-code-senden", "/api/ferne/code")):
    _h = _re.search(r"\$\('#" + knopf + r"'\)\.addEventListener\(.*?^\}\);", _m, _re.S | _re.M)
    pruefe(f"{knopf} steht in mappe.js", bool(_h))
    if _h:
        _t = _h.group(0)
        pruefe(f"{knopf} meldet an", weg in _t, _t[:200])
        pruefe(f"und übernimmt es danach ins Fenster",
               "angemeldetUebernehmen()" in _t, _t)
_u = _re.search(r"^async function angemeldetUebernehmen\(.*?^\}", _m, _re.S | _re.M)
pruefe("angemeldetUebernehmen steht in mappe.js", bool(_u))
if _u:
    # seitenwechsel() leert die offene Seite, laedt den Baum und macht die
    # erste Seite drueben auf - genau das, was sonst nur ein Neustart tat.
    pruefe("und geht über seitenwechsel", "seitenwechsel(true" in _u.group(0), _u.group(0))
_s = _re.search(r"^async function seitenwechsel\(.*?^\}", _m, _re.S | _re.M)
if _s:
    _t = _s.group(0)
    pruefe("seitenwechsel vergisst die offene Seite", "offen = null" in _t, _t[:400])
    pruefe("und lädt den Baum neu", "baumLaden()" in _t, _t[:600])

print("alles gruen" if not fehler else f"{len(fehler)} FEHLER:\n - " + "\n - ".join(fehler))
server.shutdown()
shutil.rmtree(DATEN, ignore_errors=True)
shutil.rmtree(KONFIG, ignore_errors=True)
sys.exit(1 if fehler else 0)
