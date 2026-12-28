"""Die Verbindung zwischen Fenster und Programm - ohne Netz.

Die Oberflaeche ist HTML und laeuft in der Webansicht des Systems. Sie ruft diese
Methoden direkt auf (window.pywebview.api.xyz): kein Port, keine Adresse, kein
HTTP - ein Funktionsaufruf in denselben Prozess.

Alle Methoden geben ein Woerterbuch zurueck. Geht etwas schief, steht darin
"fehler" (und bei einem Schreibkonflikt zusaetzlich "art": "konflikt" mit der
Fassung, die auf der Platte liegt). Ausnahmen fliegen nicht durch die Bruecke:
auf der anderen Seite kaeme nur eine unverstaendliche Zeichenkette an.
"""
from __future__ import annotations

import base64
import functools
import os
import re
import shutil
import subprocess
import threading
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

import aktualisieren
import einfuhr
import ferne
import konfig
import reinigen
import speicher
import tresor

HIER = Path(__file__).resolve().parent
VERSION = (HIER / "VERSION").read_text(encoding="utf-8").strip()
MAX_ELEMENTE = 500


class Abbruch(Exception):
    """Etwas, das der Benutzer wissen muss - kein Programmfehler."""

    def __init__(self, text: str, **mehr):
        super().__init__(text)
        self.mehr = mehr


_letzte_tat = time.time()
_minuten_geholt = (0.0, 0)


def _ruhe_minuten() -> int:
    """Wie lange ohne Benutzung bis zum Zusperren. 0 = gar nicht.

    Gepuffert: _takt() laeuft bei jedem Tastendruck mit, und die Einstellung
    jedes Mal von der Platte zu lesen waere Verschwendung."""
    global _minuten_geholt
    jetzt = time.time()
    if jetzt - _minuten_geholt[0] > 5:
        try:
            wert = int(konfig.lesen().get("sperre_minuten", 0) or 0)
        except (TypeError, ValueError):
            wert = 0
        _minuten_geholt = (jetzt, max(0, min(wert, 24 * 60)))
    return _minuten_geholt[1]


def _takt() -> None:
    global _letzte_tat
    jetzt = time.time()
    minuten = _ruhe_minuten()
    if minuten and tresor.offen() and jetzt - _letzte_tat > minuten * 60:
        zusperren()
    _letzte_tat = jetzt


def zusperren() -> None:
    """Schluessel aus dem Arbeitsspeicher - und die Klartextkopien weg, die zum
    Oeffnen von Anhaengen noetig waren."""
    tresor.sperren()
    global _klartext_ordner
    if _klartext_ordner:
        shutil.rmtree(_klartext_ordner, ignore_errors=True)
        _klartext_ordner = None


_klartext_ordner = None


def _woerterbuch(wert) -> dict:
    """Was aus der Oberflaeche kommt, ist nicht zwangslaeufig ein Woerterbuch.

    Kommt statt dessen eine Zahl oder eine Liste an, gaebe es ohne das hier
    einen rohen Programmfehler statt einer Meldung - und im Fenster stuende
    eine Zeile, die nach einem kaputten Programm aussieht.
    """
    return wert if isinstance(wert, dict) else {}


def _ins_protokoll(wo: str, x: Exception) -> None:
    """Fehler mit Spur in eine Datei schreiben.

    traceback.print_exc() allein nuetzt nichts: die Windows-Fassung ist ohne
    Konsole gebaut, dort geht die Ausgabe ins Leere. Uebrig bleibt im Fenster
    eine Zeile wie "TypeError: ..." - und niemand weiss, woher sie kommt. Genau
    danach habe ich einmal lange gesucht.
    """
    import traceback
    traceback.print_exc()
    try:
        # In dieselbe Datei wie fenster.notieren() - und nicht daneben. Unter
        # Linux lag die eine im Programmordner und die andere unter
        # ~/.local/share: "Protokoll anzeigen" im Fenster zeigte damit genau
        # die Spuren NICHT, um die es hier geht.
        import fenster                                       # noqa: PLC0415
        datei = fenster.PROTOKOLL
        datei.parent.mkdir(parents=True, exist_ok=True)
        if datei.exists() and datei.stat().st_size > 1024 * 1024:
            datei.unlink()                      # nicht endlos wachsen lassen
        with datei.open("a", encoding="utf-8") as p:
            p.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')}  bei {wo}\n")
            # Der Fehler selbst, und zwar aus dem Argument. format_exc() allein
            # kennt nur die Ausnahme, die gerade behandelt wird - wird diese
            # Stelle von woanders aufgerufen, stand dort "NoneType: None" und
            # die eigentliche Meldung fehlte.
            p.write(f"{type(x).__name__}: {x}\n")
            spur = traceback.format_exc()
            if "NoneType: None" not in spur:
                p.write(spur)
    except Exception:                           # noqa: BLE001 - Protokoll ist nett, nicht wichtig
        pass


# Was bei bestehender Verbindung auf dem Server passiert statt hier. Dieselbe
# Liste, die der Server freigibt - alles andere bleibt oertlich: die eigenen
# Schriften, die eigene Sperre, die eigenen Updates.
# "baum" steht hier absichtlich NICHT drin: verbunden soll die Leiste beide
# Seiten zeigen - die am Server und die eigenen. Die Methode holt sich den
# fernen Teil deshalb selbst und haengt den eigenen daran. Damit "was geht
# ueberhaupt hinaus" weiterhin an einer Stelle steht, ist sie hier genannt.
# Was die Vorschau liest. Die Endungen stehen fest: eine Methode, die jede
# Datei als Daten herausgibt, waere am Server ein Werkzeug zum Stoebern.
ROH_ENDUNGEN = (".stl", ".obj", ".fbx", ".zip")
MAX_ROH = 40 * 1024 * 1024

# Diese holen sich ihren fernen Teil selbst, statt umgeleitet zu werden:
# baum zeigt beide Seiten, anhang_roh geht ueber /anhang.
def _gtk_ablage(arbeit):
    """Die Zwischenablage ueber GTK selbst - ohne wl-paste/xclip.

    Das Fenster laeuft ohnehin in GTK, also liegt der Zugriff direkt daneben.
    GTK darf nur aus seinem Hauptfaden angefasst werden, die Bruecke laeuft
    aber in einem anderen: deshalb wird die Arbeit dorthin gegeben und hier
    gewartet. None, wenn es kein GTK gibt oder nichts zurueckkam.
    """
    if sys.platform in ("win32", "darwin"):
        return None
    try:
        import gi                                            # noqa: PLC0415
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk, GLib, Gtk             # noqa: PLC0415
    except Exception:                                        # noqa: BLE001
        return None
    fertig = threading.Event()
    kasten: list = []

    def los():
        try:
            kasten.append(arbeit(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)))
        except Exception:                                    # noqa: BLE001
            pass
        fertig.set()
        return False

    GLib.idle_add(los)
    if not fertig.wait(4):
        return None
    return kasten[0] if kasten else None


FERN_SELBST = {"baum", "anhang_roh"}
FERN = {
    "notizbuch_anlegen", "abschnitt_anlegen", "seite_anlegen",
    "seite_lesen", "seite_speichern", "seite_umbenennen", "stand", "loeschen",
    "anhang_ablegen", "anhang_bild", "favorit_setzen",
    "versionen", "version_lesen", "version_zurueck",
    "papierkorb", "papierkorb_zurueck", "papierkorb_weg", "papierkorb_leeren",
}


def _gefasst(f):
    """Fehler als Antwort, nicht als Ausnahme."""
    @functools.wraps(f)
    def innen(*args, **kwargs):
        _takt()
        # Verbunden arbeitet das Fenster gegen den Server, und zwar ganz. Hier
        # umzuleiten statt in jeder Methode einzeln heisst: es kann keine
        # Methode geben, die versehentlich doch in den eigenen Ordner schreibt.
        if f.__name__ in FERN and ferne.aktiv():
            try:
                return ferne.ruf(f.__name__, list(args[1:]))
            except ferne.NichtAngemeldet as x:
                # Nicht in den eigenen Ordner ausweichen. Wer am Server
                # arbeitet, will am Server arbeiten - und nicht unbemerkt
                # eine zweite, oertliche Mappe fuellen.
                return {"fehler": str(x), "art": "anmelden"}
            except ferne.FerneFehler as x:
                return {"fehler": str(x), "art": "ferne"}
        try:
            return f(*args, **kwargs)
        except ferne.NichtAngemeldet as x:
            return {"fehler": str(x), "art": "anmelden"}
        except ferne.FerneFehler as x:
            # Methoden aus FERN_SELBST rufen den Server in ihrem eigenen
            # Rumpf. Ohne diese Zeile faellt ein abgelaufenes Kennzeichen
            # unten als "irgendein Fehler" heraus - und die Oberflaeche
            # zeigte einen roten Balken statt der Anmeldung.
            return {"fehler": str(x), "art": "ferne"}
        except tresor.TresorFehler as x:
            # "art" sagt der Oberflaeche, dass sie den Sperrschirm zeigen soll -
            # und nicht etwa einen roten Fehlerbalken ueber leeren Notizen.
            return {"fehler": str(x), "art": "zu"}
        except Abbruch as x:
            return {"fehler": str(x), **x.mehr}
        except speicher.KonfliktFehler as x:
            return {"fehler": str(x), "art": "konflikt", "aktuell": x.seite}
        except speicher.SpeicherFehler as x:
            return {"fehler": str(x)}
        except Exception as x:                      # noqa: BLE001 - nichts soll durchfallen
            _ins_protokoll(f.__name__, x)
            return {"fehler": f"{type(x).__name__}: {x}", "wo": f.__name__}
    return innen


def _elemente(roh) -> list[dict]:
    """Nur bekannte Felder uebernehmen. Was die Oberflaeche sonst mitschickt, hat
    auf der Platte nichts zu suchen - spaetere Fassungen lesen die Datei wieder."""
    if not isinstance(roh, list):
        raise Abbruch("elemente muss eine Liste sein")
    if len(roh) > MAX_ELEMENTE:
        raise Abbruch(f"Mehr als {MAX_ELEMENTE} Elemente auf einer Seite")
    aus = []
    for e in roh:
        if not isinstance(e, dict):
            continue
        art = e.get("typ")
        if art not in {"text", "bild", "datei", "stift"}:
            continue
        gemein = {
            "id": reinigen.text(e.get("id"), 40) or speicher.uuid.uuid4().hex[:12],
            "typ": art,
            "x": reinigen.zahl(e.get("x"), 40, 0),
            "y": reinigen.zahl(e.get("y"), 40, 0),
            "b": reinigen.zahl(e.get("b"), 420, 40, 4000),
        }
        if art == "text":
            gemein["html"] = reinigen.html(e.get("html") or "")
        elif art == "stift":
            # Die Zeichenebene der Seite. Steht einmal pro Seite da und hat
            # keine Groesse - sie liegt ueber allem.
            gemein["striche"] = reinigen.striche(e.get("striche"))
            # Linien, Kaestchen oder Punkte hinter der Seite. Steht hier und
            # nicht an der Seite selbst: so kommt kein neues Feld in die
            # Seitendatei, das aeltere Fassungen beim Speichern wegwerfen.
            gemein["hg"] = reinigen.hintergrund(e.get("hg"))
            if not gemein["striche"] and not gemein["hg"]:
                continue                    # leere Zeichnung nicht mitschleppen
        else:
            # Der Dateiname kommt von der Oberflaeche zurueck. Beim Ablegen hat ihn
            # slug() schon geformt und genau so zurueckgegeben - kommt er veraendert
            # wieder, hat ihn nie dieses Programm vergeben. Dann ist das Element
            # Muell (oder ein Versuch) und fliegt raus, statt als Leiche in der
            # Datei zu stehen und spaeter "Bild fehlt" anzuzeigen.
            roh_name = reinigen.text(e.get("datei"), 120)
            datei = speicher.slug(roh_name)
            if not datei or datei != roh_name or datei.startswith("."):
                continue
            gemein["datei"] = datei
            gemein["beschriftung"] = reinigen.text(e.get("beschriftung"), 200)
            if art == "datei":
                gemein["groesse"] = int(reinigen.zahl(e.get("groesse"), 0, 0, 10 ** 9))
        aus.append(gemein)
    return aus


class Bruecke:
    """Was die Oberflaeche aufrufen darf. Das Fenster haengt daran.

    **Der Unterstrich vor `_fenster` ist nicht Geschmack, er ist Pflicht.**
    pywebview baut die Liste der aufrufbaren Methoden, indem es `dir()` auf
    dieses Objekt anwendet und in jedes oeffentliche Feld hinabsteigt, das
    keine Funktion ist (`webview/util.py`, get_functions: Namen mit `_` am
    Anfang werden uebersprungen). Hiess das Feld `fenster`, lief der Gang
    also ueber das pywebview-Fenster weiter in `Window.native` - und das ist
    unter Windows das lebende WinForms/WebView2-Objekt. Jeder Zugriff darauf
    ist ein Aufruf ueber die Thread-Grenze, und zwar mit der GIL in der Hand,
    die genau der Thread braucht, der die Fensternachrichten abarbeitet.
    Ergebnis: "Notizmappe reagiert nicht", und Windows macht das Fenster zu.
    """

    def __init__(self):
        self._fenster = None           # setzt fenster.py, fuer die Datei-Dialoge

    # --- Notizbuecher, Abschnitte, Seiten ---------------------------------

    @_gefasst
    def baum(self) -> dict:
        """Beide Seiten in einer Leiste: was am Server liegt und was hier liegt.

        Verbunden zeigte die Leiste bisher nur die Notizbuecher dort - die
        eigenen sahen aus, als waeren sie weg. Jedes Notizbuch traegt deshalb,
        woher es kommt; die Oberflaeche stellt beim Anklicken um.

        Der eigene Teil darf dabei nicht mitreissen: ist der Ordner weg oder
        die Mappe zugesperrt, bleibt eben der Serverteil stehen. Umgekehrt
        waere es schlimmer - man sieht gar nichts mehr, obwohl der Server
        antwortet.
        """
        stand = ferne.stand()
        if stand["abgelaufen"]:
            # Verbunden, aber die Sitzung gilt nicht mehr. Hier einfach die
            # eigenen Notizbuecher zu zeigen waere die schlimmste Antwort:
            # es sieht aus, als waere alles vom Server verschwunden - und
            # wer dann weiterschreibt, schreibt in die falsche Mappe.
            raise ferne.NichtAngemeldet(ferne.ABGELAUFEN)
        if not stand["angemeldet"]:
            return {"notizbuecher": speicher.baum(), "ordner": str(speicher.wurzel())}

        eigen, fern = [], []
        try:
            eigen = [{**b, "quelle": "eigen"} for b in speicher.baum()]
        except Exception:                               # noqa: BLE001
            pass                                        # zugesperrt, Ordner weg
        try:
            dort = ferne.ruf("baum", [])
            if isinstance(dort, dict) and not dort.get("fehler"):
                fern = [{**b, "quelle": "server"} for b in (dort.get("notizbuecher") or [])]
        except ferne.FerneFehler:
            # Verbunden gehoert der Fehler gezeigt - sonst sieht es aus, als
            # waere dort nichts. Oertlich ist es eine Nebensache: dann fehlt
            # eben die Liste von drueben, die eigenen Notizen stehen da.
            if stand["aktiv"]:
                raise
        return {
            # Der Server steht immer oben. Nach der gerade aktiven Seite zu
            # sortieren war naheliegend und in der Leiste unruhig: beim
            # Umschalten sprangen die Notizbuecher aneinander vorbei, und man
            # sucht hinterher, wo das eigene geblieben ist. Wo man schreibt,
            # sagt die Ueberschrift in der Akzentfarbe.
            "notizbuecher": fern + eigen,
            "ordner": str(speicher.wurzel()) if not stand["aktiv"] else "",
            "jetzt": "server" if stand["aktiv"] else "eigen",
            "mappe": stand.get("mappe") or "Servermappe",
        }

    @_gefasst
    def notizbuch_anlegen(self, name: str) -> dict:
        name = reinigen.text(name, 80)
        if not name:
            raise Abbruch("Name fehlt")
        return {"name": speicher.notizbuch_anlegen(name)}

    @_gefasst
    def abschnitt_anlegen(self, notizbuch: str, name: str) -> dict:
        buch = reinigen.text(notizbuch, 80)
        name = reinigen.text(name, 80)
        if not buch or not name:
            raise Abbruch("Notizbuch oder Name fehlt")
        return {"name": speicher.abschnitt_anlegen(buch, name)}

    @_gefasst
    def seite_anlegen(self, notizbuch: str, abschnitt: str, titel: str = "") -> dict:
        buch = reinigen.text(notizbuch, 80)
        absch = reinigen.text(abschnitt, 80)
        titel = reinigen.text(titel, 120) or "Neue Seite"
        if not buch or not absch:
            raise Abbruch("Notizbuch oder Abschnitt fehlt")
        return {"name": speicher.seite_anlegen(buch, absch, titel)}

    @_gefasst
    def seite_lesen(self, notizbuch: str, abschnitt: str, name: str) -> dict:
        return speicher.seite_lesen(notizbuch, abschnitt, name)

    @_gefasst
    def seite_speichern(self, rumpf: dict) -> dict:
        rumpf = _woerterbuch(rumpf)
        buch = reinigen.text(rumpf.get("notizbuch"), 80)
        absch = reinigen.text(rumpf.get("abschnitt"), 80)
        name = reinigen.text(rumpf.get("name"), 120)
        if not (buch and absch and name):
            raise Abbruch("Pfad unvollstaendig")
        try:
            rev = int(rumpf.get("rev"))
        except (TypeError, ValueError):
            raise Abbruch("rev fehlt")
        elemente = _elemente(rumpf.get("elemente"))
        ergebnis = speicher.seite_speichern(
            buch, absch, name, rev,
            reinigen.text(rumpf.get("titel"), 120),
            elemente,
            reinigen.text(rumpf.get("geraet"), 40),
        )
        # Erst nach dem erfolgreichen Schreiben: solange die Seite nicht auf der
        # Platte steht, zeigt sie noch auf die Dateien.
        ergebnis["aufgeraeumt"] = speicher.anhaenge_aufraeumen(buch, absch, name, elemente)
        return ergebnis

    @_gefasst
    def seite_umbenennen(self, notizbuch: str, abschnitt: str, name: str, titel: str) -> dict:
        buch = reinigen.text(notizbuch, 80)
        absch = reinigen.text(abschnitt, 80)
        name = reinigen.text(name, 120)
        titel = reinigen.text(titel, 120)
        if not (buch and absch and name and titel):
            raise Abbruch("Angaben unvollstaendig")
        return {"name": speicher.seite_umbenennen(buch, absch, name, titel)}

    @_gefasst
    def stand(self, notizbuch: str, abschnitt: str, name: str) -> dict:
        return speicher.stand(notizbuch, abschnitt, name)

    @_gefasst
    def loeschen(self, art: str, pfad: list) -> dict:
        """Loescht Notizbuch, Abschnitt oder Seite - je nachdem, was in "art" steht.
        Die Art kommt von der Oberflaeche und wird nicht aus dem Pfad geraten, damit
        nicht ein Abschnitt namens "Seite" versehentlich als Datei behandelt wird."""
        art = reinigen.text(art, 20)
        teile = [reinigen.text(t, 120) for t in (pfad if isinstance(pfad, list) else []) if reinigen.text(t, 120)]
        erwartet = {"notizbuch": 1, "abschnitt": 2, "seite": 3}
        if art not in erwartet or len(teile) != erwartet[art]:
            raise Abbruch("Art oder Pfad passt nicht")
        if art == "seite":
            teile[-1] = speicher.slug(teile[-1]) + ".json"
        speicher.in_papierkorb(teile)
        return {"ok": True}

    # --- Anhaenge ---------------------------------------------------------

    @_gefasst
    def anhang_ablegen(self, notizbuch: str, abschnitt: str, name: str,
                       dateiname: str, daten_b64: str) -> dict:
        buch = reinigen.text(notizbuch, 80)
        absch = reinigen.text(abschnitt, 80)
        seite = reinigen.text(name, 120)
        if not (buch and absch and seite):
            raise Abbruch("Pfad unvollstaendig")
        try:
            daten = base64.b64decode(daten_b64 or "", validate=True)
        except Exception:
            raise Abbruch("Die Datei kam beschädigt an")
        if len(daten) > speicher.MAX_ANHANG:
            raise Abbruch(f"Datei ist größer als {speicher.MAX_ANHANG // 1024 // 1024} MB")
        if not daten:
            raise Abbruch("Datei ist leer")

        abgelegt = speicher.anhang_ablegen(buch, absch, seite, dateiname or "Datei", daten)
        typ = reinigen.bildtyp(daten)
        abgelegt["art"] = "bild" if typ else "datei"
        abgelegt["medientyp"] = typ or "application/octet-stream"
        return abgelegt

    @_gefasst
    def anhang_aus_pfad(self, notizbuch: str, abschnitt: str, name: str,
                        pfad: str) -> dict:
        """Eine Datei anhaengen, von der nur die Adresse bekannt ist.

        Beim Ziehen aus dem Dateimanager gibt die Webansicht nicht ueberall
        eine Datei heraus - unter Wayland kommt oft nur "file:///...".  Dann
        liest das Programm sie selbst. Danach geht es denselben Weg wie der
        Dateiwaehler: anhang_ablegen entscheidet, ob das hier landet oder am
        Server, und niemand muss daran denken.

        Ausdruecklich nicht in FERN: gelesen wird immer an diesem Rechner.
        Der Server hat die Datei nicht, und ein Pfad, den jemand anderes
        vorgibt, waere dort ein Weg in fremde Ordner.
        """
        if not isinstance(pfad, str) or len(pfad) > 4096 or "\x00" in pfad:
            raise Abbruch("Damit lässt sich keine Datei finden")
        roh = pfad.strip()
        if roh.startswith("file://"):
            # file://rechner/pfad gibt es auch - gelesen wird aber nur, was an
            # diesem Rechner liegt. Alles andere waere ein Zugriff irgendwohin.
            # Nach "file://" steht der Rechner, und der bleibt hier leer:
            # "file:///home/..." - drei Striche. Steht dort ein Name, liegt die
            # Datei woanders, und dorthin greift das Programm nicht.
            ohne = roh[len("file://"):]
            rechner, strich, rest = ohne.partition("/")
            if rechner:
                raise Abbruch("Die Datei liegt auf einem anderen Rechner")
            roh = urllib.parse.unquote(strich + rest)
        if not roh.startswith("/") and sys.platform != "win32":
            raise Abbruch("Damit lässt sich keine Datei finden")
        quelle = Path(roh)
        if quelle.is_dir():
            raise Abbruch("Das ist ein Ordner, keine Datei")
        if not quelle.is_file():
            raise Abbruch("Die Datei gibt es nicht (mehr)")
        try:
            groesse = quelle.stat().st_size
        except OSError as f:
            raise Abbruch(f"Ließ sich nicht lesen: {f}")
        if groesse > speicher.MAX_ANHANG:
            raise Abbruch(f"Datei ist größer als {speicher.MAX_ANHANG // 1024 // 1024} MB")
        if not groesse:
            raise Abbruch("Datei ist leer")
        try:
            daten = quelle.read_bytes()
        except OSError as f:
            raise Abbruch(f"Ließ sich nicht lesen: {f}")
        antwort = self.anhang_ablegen(notizbuch, abschnitt, name, quelle.name,
                                      base64.b64encode(daten).decode("ascii"))
        if isinstance(antwort, dict) and not antwort.get("fehler"):
            # Wie die Datei hiess, bevor sie abgelegt wurde - die Kachel
            # beschriftet sich danach.
            antwort.setdefault("beschriftung", quelle.name)
        return antwort

    @_gefasst
    def anhang_bild(self, notizbuch: str, abschnitt: str, name: str, datei: str) -> dict:
        """Bilddaten fuer die Anzeige. Als data:-Adresse, nicht als Dateipfad: eine
        Seite, die beliebige lokale Dateien laden darf, kann auch solche laden, die
        sie nichts angehen."""
        daten = speicher.anhang_inhalt(notizbuch, abschnitt, name, datei)
        typ = reinigen.bildtyp(daten)
        if not typ:
            # Kein erkanntes Bild: nicht anzeigen. Sonst fuehrt eine hochgeladene
            # SVG- oder HTML-Datei im Fenster eigenen Code aus.
            raise Abbruch("Das ist kein Bild")
        return {"medientyp": typ, "daten": base64.b64encode(daten).decode("ascii")}

    # Was die Vorschau selbst liest: 3D-Modelle und Gerber-Pakete. Anders als
    # anhang_bild kommen die Bytes roh heraus - gezeichnet wird daraus im
    # Fenster, angezeigt wird nie etwas davon als HTML. Die Endungen stehen
    # trotzdem fest: eine Methode, die jede Datei als Daten herausgibt, waere
    # am Server (wo dieselbe Bruecke steht) ein Werkzeug zum Stoebern.
    @_gefasst
    def anhang_roh(self, notizbuch: str, abschnitt: str, name: str, datei: str) -> dict:
        """Ein Anhang als Base64 - fuer die Vorschau von Modellen und Platinen.

        Holt sich die Bytes selbst, statt ueber FERN umgeleitet zu werden: am
        Server steht diese Methode nicht auf der Positivliste (und bei einer
        aelteren Fassung dort wird sie es auch nie). Ueber /anhang kommt man
        trotzdem heran - denselben Weg geht das Herunterladen eines Anhangs.
        """
        datei = reinigen.text(datei, 200)
        if not datei.lower().endswith(ROH_ENDUNGEN):
            raise Abbruch("Diese Art von Anhang wird hier nicht gelesen")
        if ferne.aktiv():
            daten = ferne.anhang_holen(notizbuch, abschnitt, name, datei)
        else:
            daten = speicher.anhang_inhalt(notizbuch, abschnitt, name, datei)
        if len(daten) > MAX_ROH:
            raise Abbruch(f"Die Datei ist groesser als {MAX_ROH // 1024 // 1024} MB")
        return {"daten": base64.b64encode(daten).decode("ascii"), "groesse": len(daten)}

    @_gefasst
    def server_seite(self, art: str, weg: str, rumpf=None) -> dict:
        """Eine Seite des Servers - das eigene Profil, der zweite Schritt.

        Nur verbunden: oertlich gibt es kein Konto, das man einstellen
        koennte. Welche Seiten gehen, steht in ferne.SERVERSEITEN.
        """
        import fenster                                       # noqa: PLC0415
        if not ferne.aktiv():
            raise Abbruch("Das gibt es nur, wenn du an einem Server arbeitest")
        art, weg = str(art or "GET"), str(weg or "")
        wohin = ferne.stand().get("adresse") or "?"
        try:
            antwort = ferne.serverseite(art, weg,
                                        rumpf if isinstance(rumpf, dict) else None)
        except Exception as f:                               # noqa: BLE001
            fenster.notieren(f"Server-Seite: {art} {weg} an {wohin} → "
                             f"{type(f).__name__}: {f}")
            raise
        # Nur die Adresse und was zurueckkam, nie der Rumpf: dort stehen
        # Passwoerter (Mailkonto, eigenes Konto). Sonst liegt das Protokoll
        # voll mit Zugangsdaten, und man schickt es jemandem zum Anschauen.
        kurz = (antwort.get("fehler") or antwort.get("hinweis")
                or f"ok, {len(antwort)} Felder") if isinstance(antwort, dict) else "?"
        fenster.notieren(f"Server-Seite: {art} {weg} an {wohin} → {kurz}")
        return antwort

    @_gefasst
    def anhang_oeffnen(self, notizbuch: str, abschnitt: str, name: str, datei: str) -> dict:
        """Mit dem Programm oeffnen, das das System dafuer vorsieht. Ein Download
        waere hier sinnlos - die Datei liegt ja schon auf dieser Platte."""
        pfad = self._zum_oeffnen(notizbuch, abschnitt, name, datei)
        try:
            if sys.platform == "win32":
                os.startfile(str(pfad))                      # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(pfad)])
            else:
                subprocess.Popen(["xdg-open", str(pfad)])
        except OSError as f:
            raise Abbruch(f"Ließ sich nicht öffnen: {f}")
        return {"ok": True, "pfad": str(pfad)}

    @_gefasst
    def anhang_speichern_unter(self, notizbuch: str, abschnitt: str, name: str, datei: str) -> dict:
        """Kopie irgendwohin legen, wo der Benutzer sie haben will."""
        if ferne.aktiv():
            inhalt = ferne.anhang_holen(notizbuch, abschnitt, name, datei)
            ziel = self._dialog_speichern(speicher.slug(datei) or "anhang")
            if not ziel:
                return {"abgebrochen": True}
            Path(ziel).write_bytes(inhalt)
            return {"ok": True, "ziel": str(ziel)}
        pfad = speicher.anhang_lesen(notizbuch, abschnitt, name, datei)
        ziel = self._dialog_speichern(pfad.name)
        if not ziel:
            return {"abgebrochen": True}
        Path(ziel).write_bytes(speicher.anhang_inhalt(notizbuch, abschnitt, name, datei))
        return {"ok": True, "ziel": str(ziel)}

    def _zum_oeffnen(self, notizbuch: str, abschnitt: str, name: str, datei: str) -> Path:
        """Pfad, den ein anderes Programm oeffnen kann.

        Ohne Sperre ist das die Datei selbst. Mit Sperre kann kein fremdes
        Programm etwas damit anfangen, also muss eine lesbare Kopie her. Sie
        liegt in einem Ordner nur fuer diesen Benutzer und verschwindet, sobald
        wieder zugesperrt wird."""
        global _klartext_ordner
        if ferne.aktiv():
            # Vom Server geholt und hier abgelegt - oeffnen kann nur der eigene
            # Rechner, und das ist der Vorteil gegenueber dem Browser.
            if not _klartext_ordner:
                _klartext_ordner = tempfile.mkdtemp(prefix="notizmappe-offen-")
            kopie = Path(_klartext_ordner) / (speicher.slug(datei) or "anhang")
            kopie.write_bytes(ferne.anhang_holen(notizbuch, abschnitt, name, datei))
            return kopie
        pfad = speicher.anhang_lesen(notizbuch, abschnitt, name, datei)
        if not speicher.verschluesselt():
            return pfad
        if not _klartext_ordner:
            _klartext_ordner = tempfile.mkdtemp(prefix="notizmappe-offen-")
        kopie = Path(_klartext_ordner) / pfad.name
        kopie.write_bytes(speicher.anhang_inhalt(notizbuch, abschnitt, name, datei))
        return kopie

    # --- Sperre -----------------------------------------------------------

    @_gefasst
    def sperre_stand(self) -> dict:
        return {
            "eingerichtet": speicher.verschluesselt(),
            "offen": tresor.offen(),
            "minuten": _ruhe_minuten(),
        }

    @_gefasst
    def sperre_einrichten(self, rumpf: dict) -> dict:
        """Sperre anlegen und vorhandene Notizen verschluesseln."""
        passwort = str(_woerterbuch(rumpf).get("passwort") or "")
        if speicher.verschluesselt():
            raise Abbruch("Die Sperre ist schon eingerichtet")
        try:
            rettung = tresor.einrichten(speicher.wurzel(), passwort)
        except tresor.TresorFehler as f:
            raise Abbruch(str(f))
        ergebnis = speicher.umstellen(True)
        return {"rettung": rettung, "umgestellt": ergebnis["getan"],
                "nicht_umgestellt": ergebnis["schief"][:10]}

    @_gefasst
    def sperre_nachholen(self) -> dict:
        """Dateien nachtraeglich verschluesseln, die beim Einschalten klemmten.

        Zum Beispiel, weil ein Netzlaufwerk gerade nicht da war. Ohne das bliebe
        nur, die Sperre ab- und wieder einzuschalten - und dabei liegt alles
        zwischendurch im Klartext.
        """
        if not speicher.verschluesselt():
            raise Abbruch("Die Sperre ist gar nicht eingeschaltet")
        ergebnis = speicher.umstellen(True)
        return {"nachgeholt": ergebnis["getan"], "offen": len(ergebnis["schief"]),
                "grund": ergebnis["schief"][0] if ergebnis["schief"] else ""}

    @_gefasst
    def entsperren(self, rumpf: dict) -> dict:
        geheim = str(_woerterbuch(rumpf).get("geheim") or "").strip()
        if not speicher.verschluesselt():
            return {"ok": True}
        try:
            tresor.entsperren(speicher.wurzel(), geheim)
        except tresor.TresorFehler as f:
            # Nicht verraten, ob das Passwort oder der Benutzername "fast" stimmte,
            # und etwas bremsen: ohne das waere Durchprobieren nur eine Schleife.
            time.sleep(0.5)
            raise Abbruch(str(f))
        return {"ok": True}

    @_gefasst
    def sperren(self) -> dict:
        zusperren()
        return {"ok": True}

    @_gefasst
    def sperre_passwort(self, rumpf: dict) -> dict:
        d = _woerterbuch(rumpf)
        try:
            tresor.passwort_aendern(speicher.wurzel(), str(d.get("alt") or ""),
                                    str(d.get("neu") or ""))
        except tresor.TresorFehler as f:
            raise Abbruch(str(f))
        return {"ok": True}

    @_gefasst
    def sperre_zuruecksetzen(self, rumpf: dict) -> dict:
        """Neues Passwort mit dem Wiederherstellungsschluessel."""
        d = _woerterbuch(rumpf)
        try:
            tresor.passwort_zuruecksetzen(speicher.wurzel(), str(d.get("rettung") or ""),
                                          str(d.get("neu") or ""))
        except tresor.TresorFehler as f:
            time.sleep(0.5)
            raise Abbruch(str(f))
        return {"ok": True}

    @_gefasst
    def sperre_rettung_neu(self, rumpf: dict) -> dict:
        try:
            neu = tresor.rettung_erneuern(speicher.wurzel(), str(_woerterbuch(rumpf).get("passwort") or ""))
        except tresor.TresorFehler as f:
            raise Abbruch(str(f))
        return {"rettung": neu}

    @_gefasst
    def sperre_aus(self, rumpf: dict) -> dict:
        """Sperre abschalten: alles wieder im Klartext auf die Platte."""
        passwort = str(_woerterbuch(rumpf).get("passwort") or "")
        if not speicher.verschluesselt():
            return {"ok": True}
        wurzel = speicher.wurzel()
        try:
            tresor.entsperren(wurzel, passwort)        # erst beweisen, dann aufmachen
            ergebnis = speicher.umstellen(False)
        except tresor.TresorFehler as f:
            raise Abbruch(str(f))
        if ergebnis["schief"]:
            # Den Schluessel jetzt zu loeschen, hiesse diese Dateien wegzuwerfen.
            # Lieber bleibt die Sperre an und sagt, woran es liegt.
            raise Abbruch(
                f"{len(ergebnis['schief'])} Dateien ließen sich nicht entschlüsseln - "
                "die Sperre bleibt an, sonst wären sie für immer zu. "
                + ergebnis["schief"][0])
        tresor.abschalten(wurzel, passwort)
        return {"ok": True, "umgestellt": ergebnis["getan"]}

    @_gefasst
    def sperre_minuten(self, rumpf: dict) -> dict:
        try:
            minuten = max(0, min(int(_woerterbuch(rumpf).get("minuten") or 0), 24 * 60))
        except (TypeError, ValueError):
            raise Abbruch("Keine Zahl")
        konfig.aendern(sperre_minuten=minuten)
        global _minuten_geholt
        _minuten_geholt = (0.0, 0)
        return {"minuten": minuten}

    RETTUNGSDATEI = "notizmappe-wiederherstellungsschluessel.txt"

    @_gefasst
    def rettung_ziel(self) -> dict:
        """Wo die Schluesseldatei vorgeschlagen wird: Dokumente im eigenen Ordner.
        Nicht der Datenordner - ein Schluessel neben dem Schloss ist keiner."""
        return {"pfad": str(speicher.dokumentenordner() / self.RETTUNGSDATEI)}

    @_gefasst
    def rettung_speichern(self, rumpf: dict) -> dict:
        """Den Wiederherstellungsschluessel in eine Datei legen.

        Mit "pfad" genau dorthin, sonst ueber den Dialog des Systems."""
        d = _woerterbuch(rumpf)
        schluessel = str(d.get("rettung") or "").strip()
        if not schluessel:
            raise Abbruch("Kein Schlüssel übergeben")

        roh = str(d.get("pfad") or "").strip()
        if roh:
            ziel = Path(roh).expanduser()
            if ziel.is_dir():
                ziel = ziel / self.RETTUNGSDATEI          # Ordner angegeben: Name dran
            if not ziel.name:
                raise Abbruch("Da fehlt ein Dateiname")
            if not ziel.parent.is_dir():
                # Nicht stillschweigend anlegen: ein Tippfehler im Pfad legt sonst
                # einen Ordner an, und die Datei liegt irgendwo, wo niemand sucht.
                raise Abbruch(f"Den Ordner gibt es nicht: {ziel.parent}")
        else:
            gewaehlt = self._dialog_speichern(self.RETTUNGSDATEI)
            if not gewaehlt:
                return {"abgebrochen": True}
            ziel = Path(gewaehlt)

        warnung = ""
        try:
            # Liegt die Datei im Datenordner, nuetzt sie nichts: wer dorthin kommt,
            # hat ohnehin alles. Nicht verbieten - sagen.
            ziel.resolve().relative_to(speicher.wurzel().resolve())
            warnung = ("Achtung: Die Datei liegt im Notizordner selbst. "
                       "Wer dorthin kommt, hat damit auch den Schlüssel.")
        except (ValueError, speicher.SpeicherFehler, OSError):
            pass

        try:
            ziel.write_text(
                "Notizmappe - Wiederherstellungsschlüssel\n\n"
                f"{schluessel}\n\n"
                "Damit lässt sich das Passwort neu setzen, wenn es verloren ist.\n"
                "Nicht im selben Ordner aufbewahren wie die Notizen.\n",
                encoding="utf-8")
        except OSError as f:
            raise Abbruch(f"Ließ sich nicht schreiben: {f}")
        return {"ok": True, "ziel": str(ziel), "warnung": warnung}

    @_gefasst
    def schriften(self) -> dict:
        """Die Schriften, die auf diesem Rechner installiert sind.

        Eine feste Liste im Programm waere immer falsch: sie enthielte Schriften,
        die hier fehlen, und kennte die nicht, die da sind.
        """
        gefunden = set()

        if sys.platform == "win32":
            try:
                import winreg
                pfad = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, pfad) as k:
                    for i in range(winreg.QueryInfoKey(k)[1]):
                        name = winreg.EnumValue(k, i)[0]
                        # "Arial (TrueType)" -> "Arial"; Schnitte zusammenfassen
                        name = re.sub(r"\s*\((TrueType|OpenType)\)$", "", name)
                        name = re.sub(r"\s+(Bold|Italic|Bold Italic|Regular)$", "", name)
                        for teil in name.split("&"):
                            gefunden.add(teil.strip())
            except Exception:
                pass
        else:
            try:
                lauf = subprocess.run(["fc-list", "--format", "%{family[0]}\n"],
                                      capture_output=True, text=True, timeout=20)
                for zeile in lauf.stdout.splitlines():
                    gefunden.add(zeile.strip())
            except (OSError, subprocess.TimeoutExpired):
                pass

        sauber = sorted({n for n in gefunden
                         if n and reinigen.schriftname_ok(n)}, key=str.lower)
        vorhanden = {n.lower() for n in sauber}

        # Nur vorschlagen, was es hier auch gibt - eine Schrift, die nicht
        # installiert ist, sieht im Auswahlfeld aus wie ein Angebot und waere
        # beim Anklicken wirkungslos.
        empfohlen = {}
        for fach, namen in reinigen.EMPFEHLUNGEN.items():
            da = [n for n in namen if n.lower() in vorhanden]
            if da:
                empfohlen[fach] = {"name": reinigen.FACHNAMEN[fach], "schriften": da}

        return {
            "schriften": sauber,
            "vorschlaege": reinigen.SCHRIFT_GRUPPEN,
            "empfohlen": empfohlen,
            "favoriten": self._favoriten_lesen(),
        }

    @staticmethod
    def _favoriten_lesen() -> list:
        roh = konfig.lesen().get("schrift_favoriten")
        if not isinstance(roh, list):
            return []
        return [n for n in roh if isinstance(n, str) and reinigen.schriftname_ok(n)]

    @_gefasst
    def favorit_setzen(self, name: str, an: bool) -> dict:
        """Einen Stern setzen oder wegnehmen. Favoriten stehen oben im Auswahlfeld."""
        name = str(name or "").strip()
        if not reinigen.schriftname_ok(name):
            raise Abbruch("Das ist kein gültiger Schriftname")
        liste = self._favoriten_lesen()
        if an and name not in liste:
            liste.append(name)
        elif not an and name in liste:
            liste.remove(name)
        konfig.aendern(schrift_favoriten=liste)
        return {"favoriten": liste}

    # --- Einstellungen, Ordner, Updates -----------------------------------

    @_gefasst
    def einstellungen(self) -> dict:
        try:
            ordner = speicher.wurzel()
            fehlt = ""
        except speicher.SpeicherFehler as f:
            # Ordner nicht da: trotzdem antworten, sonst kommt man nicht einmal an
            # die Einstellung, mit der man ihn umstellt.
            ordner, fehlt = None, str(f)
        gesamt = 0
        if ordner:
            for buch in speicher.baum():
                gesamt += sum(len(a["seiten"]) for a in buch["abschnitte"])
        korb = ordner / speicher.PAPIERKORB if ordner else None
        verbindung = ferne.stand()
        if verbindung["aktiv"]:
            # Der Pfad in der Leiste muss unmissverstaendlich sein: wer nicht
            # sieht, wohin er schreibt, schreibt irgendwann ins Falsche.
            ordner = None
            fehlt = ""
        return {
            "version": VERSION,
            "ferne": verbindung,
            # Sitzt die Oberflaeche auf demselben Rechner wie das Programm? Im
            # Fenster immer ja. Die Oberflaeche haengt daran, ob sie den
            # Datenordner umstellen und Updates einspielen laesst - fehlt das
            # Feld, ist das Ordnerfeld stillschweigend weg (genau das war es).
            "hier": True,
            # Was in der Leiste steht. Am Server der Name der Mappe dort -
            # "Servermappe (wolfi)". Ohne Namen (aeltere Serverfassung) die
            # Adresse, und dann mit "Server:" davor, sonst stuende da eine
            # nackte Adresse ohne Zusammenhang. Oertlich steht "Eigener
            # Ordner": der Pfad ist eine Angabe fuer die Informationen-Seite,
            # nicht fuer die Leiste.
            "ordner": (f"{verbindung['mappe']} ({verbindung['benutzer']})"
                       if verbindung["aktiv"] and verbindung.get("mappe")
                       # Ohne Namen (aeltere Serverfassung) nur "Server
                       # verbunden": eine Adresse in der schmalen Leiste wird
                       # ohnehin abgeschnitten und beantwortet die Frage nicht,
                       # die man dort hat. Sie steht im Hinweis daran.
                       else ("Server verbunden" if verbindung["aktiv"]
                             else (str(ordner) if ordner else speicher.gewaehlter_ordner()))),
            "ordner_fehlt": fehlt,
            "ordner_quelle": speicher.ordner_quelle(),
            "ordner_waehlbar": True,          # der Dialog kommt vom Fenster selbst
            "seiten": gesamt,
            "frei": shutil.disk_usage(ordner).free if ordner else 0,
            "papierkorb": sum(1 for _ in korb.glob("*")) if korb and korb.is_dir() else 0,
            # Wenn hier nichts liegt: wo liegt dann etwas? Ein leerer Ordner
            # heisst meistens nicht, dass alles weg ist.
            "andere_orte": speicher.andere_orte(ordner) if ordner and not gesamt else [],
            "aus_installation": aktualisieren.aus_installation(),
            "optionen": aktualisieren.optionen_lesen(),
            "quelle": aktualisieren.QUELLE,
        }

    @_gefasst
    def optionen_setzen(self, rumpf: dict) -> dict:
        try:
            return aktualisieren.optionen_schreiben(_woerterbuch(rumpf))
        except RuntimeError as f:
            raise Abbruch(str(f))

    @_gefasst
    def ordner_waehlen(self) -> dict:
        """Der Ordner-Dialog der Webansicht - kein kdialog, kein zenity."""
        gewaehlt = self._dialog_ordner()
        return {"ordner": gewaehlt or None}

    @_gefasst
    def ordner_setzen(self, rumpf: dict) -> dict:
        """Datenordner umstellen. Gilt sofort; die Oberflaeche laedt danach neu,
        damit keine offene Seite noch auf den alten Ordner zeigt."""
        rumpf = _woerterbuch(rumpf)
        if speicher.ordner_quelle() == "umgebung":
            raise Abbruch("Der Ordner ist über NOTIZEN_ORDNER fest vorgegeben")
        if rumpf.get("standard"):
            konfig.aendern(ordner=None)
            return {"ordner": str(speicher.wurzel()), "kopiert": 0}
        try:
            alt = speicher.wurzel()
        except speicher.SpeicherFehler:
            alt = None            # alter Ordner nicht da - dann gibt es nichts mitzunehmen
        neu = speicher.ordner_pruefen(str(rumpf.get("ordner") or ""))
        kopiert = 0
        if rumpf.get("mitnehmen") and alt and neu != alt.resolve():
            kopiert = speicher.inhalt_kopieren(alt, neu)
        konfig.aendern(ordner=str(neu))
        return {"ordner": str(neu), "kopiert": kopiert}

    @_gefasst
    def version(self, frisch: bool = False) -> dict:
        return aktualisieren.pruefen(frisch=bool(frisch))

    @_gefasst
    def update(self) -> dict:
        try:
            return aktualisieren.einspielen()
        except RuntimeError as f:
            raise Abbruch(str(f))

    @_gefasst
    def update_stand(self) -> dict:
        return aktualisieren.protokoll()

    @_gefasst
    def update_neustart(self) -> dict:
        """Nach dem Update neu aufmachen. Das Fenster hier geht dabei zu."""
        return aktualisieren.neu_starten()

    @_gefasst
    def zwischenablage_lesen(self) -> dict:
        """Text aus der Zwischenablage des Systems.

        Die Webansicht gibt sie einer Seite ohne Adresse nicht heraus, also
        liest das Programm sie selbst. Nur lokal: am Server waere es die
        Zwischenablage des Servers, nicht die des Benutzers.
        """
        text = _gtk_ablage(lambda c: c.wait_for_text())
        if text is not None:
            return {"text": text[:2_000_000]}
        if sys.platform == "win32":
            befehle = [["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]]
        else:
            befehle = [["wl-paste", "--no-newline"],
                       ["xclip", "-selection", "clipboard", "-o"],
                       ["xsel", "--clipboard", "--output"]]
        for b in befehle:
            try:
                lauf = subprocess.run(b, capture_output=True, timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if lauf.returncode == 0:
                text = lauf.stdout.decode("utf-8", "replace")
                if sys.platform == "win32":
                    text = text.rstrip("\r\n")
                return {"text": text[:2_000_000]}
        raise Abbruch("Die Zwischenablage ließ sich nicht lesen")

    @_gefasst
    def zwischenablage_schreiben(self, text: str) -> dict:
        """Text in die Zwischenablage des Systems - fuers Kopieren aus dem Fenster.

        Die Webansicht darf das nicht immer (und "Kopieren" im Protokoll tat
        dann nichts). Nur lokal, wie das Lesen.
        """
        text = str(text or "")[:2_000_000]
        if not text:
            raise Abbruch("Nichts zu kopieren")

        def _setzen(c):
            c.set_text(text, -1)
            c.store()
            return True

        if _gtk_ablage(_setzen):
            return {"ok": True}
        if sys.platform == "win32":
            befehle = [["clip"]]
        else:
            befehle = [["wl-copy"], ["xclip", "-selection", "clipboard"],
                       ["xsel", "--clipboard", "--input"]]
        for b in befehle:
            try:
                lauf = subprocess.run(
                    b, input=text.encode("utf-16-le" if b == ["clip"] else "utf-8"),
                    capture_output=True, timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if lauf.returncode == 0:
                return {"ok": True}
        raise Abbruch("Die Zwischenablage ließ sich nicht beschreiben")

    @_gefasst
    def zwischenablage_bild(self) -> dict:
        """Ein Bild aus der Zwischenablage des Systems, als PNG in base64.

        Liegt keins darin, kommt ein leeres Woerterbuch - das ist kein Fehler,
        sondern der Normalfall, wenn Text kopiert wurde. Nur lokal, wie
        zwischenablage_lesen.
        """
        import base64

        def _png(c):
            bild = c.wait_for_image()
            if bild is None:
                return b""
            ok, daten = bild.save_to_bufferv("png", [], [])
            return bytes(daten) if ok else b""

        roh = _gtk_ablage(_png)
        if roh and roh[:8] == b"\x89PNG\r\n\x1a\n" and len(roh) <= 40 * 1024 * 1024:
            return {"daten": base64.b64encode(roh).decode("ascii"),
                    "medientyp": "image/png"}
        if sys.platform == "win32":
            skript = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                      "$i=[Windows.Forms.Clipboard]::GetImage();"
                      "if($i){$m=New-Object IO.MemoryStream;"
                      "$i.Save($m,[Drawing.Imaging.ImageFormat]::Png);"
                      "[Convert]::ToBase64String($m.ToArray())}")
            befehle = [["powershell", "-NoProfile", "-STA", "-Command", skript]]
        else:
            befehle = [["wl-paste", "--type", "image/png"],
                       ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]]
        for b in befehle:
            try:
                lauf = subprocess.run(b, capture_output=True, timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if lauf.returncode != 0 or not lauf.stdout:
                continue
            if sys.platform == "win32":
                try:
                    roh = base64.b64decode(lauf.stdout.strip(), validate=True)
                except ValueError:
                    continue
            else:
                roh = lauf.stdout
            if roh[:8] == b"\x89PNG\r\n\x1a\n" and len(roh) <= 40 * 1024 * 1024:
                return {"daten": base64.b64encode(roh).decode("ascii"),
                        "medientyp": "image/png"}
        return {}

    @_gefasst
    def datei_speichern(self, rumpf: dict) -> dict:
        """Etwas aus der Oberflaeche als Datei ablegen - zum Beispiel den Export.

        Der Inhalt kommt als Text; wohin, entscheidet der Dialog des Systems.
        Nicht in den Notizordner schreiben: was exportiert wird, ist zum
        Weitergeben gedacht und nicht Teil der Ablage.
        """
        d = _woerterbuch(rumpf)
        text = d.get("text")
        if not isinstance(text, str) or not text:
            raise Abbruch("Nichts zu speichern")
        if len(text) > 80 * 1024 * 1024:
            raise Abbruch("Das ist zu groß")
        name = speicher.slug(reinigen.text(d.get("name"), 120)) or "Export.html"
        ziel = self._dialog_speichern(name)
        if not ziel:
            return {"abgebrochen": True}
        try:
            Path(ziel).write_text(text, encoding="utf-8")
        except OSError as f:
            raise Abbruch(f"Ließ sich nicht schreiben: {f}")
        return {"ok": True, "ziel": str(ziel)}

    # --- Was die Oberflaeche erlebt ---------------------------------------
    #
    # Das Fenster hat keine Konsole. Geht in der Oberflaeche etwas schief -
    # ein Fehler im Skript, ein Aufruf, der nie zurueckkommt -, sieht man
    # nichts und es steht auch nirgends. "Passiert nix" war deshalb bisher
    # nicht nachvollziehbar: weder aus dem Protokoll noch aus dem Terminal.
    # Ab hier schreibt die Oberflaeche ihre eigenen Schritte mit, in dieselbe
    # Datei wie das Fenster.
    #
    # Mit Absicht nicht in FERN und am Server nicht freigegeben: das gehoert
    # zu diesem Rechner, nicht in die Mappe.

    @_gefasst
    def protokoll(self, text: str) -> dict:
        import fenster                                       # noqa: PLC0415
        zeile = reinigen.text(text, 500) or ""
        if not zeile:
            return {"ok": False}
        fenster.notieren("Oberfläche: " + zeile
                         + (" [am Server]" if ferne.aktiv() else ""))
        return {"ok": True}

    @_gefasst
    def debug_fenster(self) -> dict:
        """Das Protokoll in einem zweiten Fenster, das live mitlaeuft.

        Nur lokal und nicht am Server freigegeben - es gehoert zu diesem Rechner.
        """
        import fenster                                       # noqa: PLC0415
        if not fenster.debug_fenster_oeffnen():
            raise Abbruch("Das Debug-Fenster ging nicht auf (siehe Protokoll)")
        return {"ok": True}

    @_gefasst
    def protokoll_lesen(self, zeilen: int = 60) -> dict:
        """Die letzten Zeilen des Protokolls - zum Anschauen im Fenster.

        Sonst muesste man sie im Dateimanager suchen; wer nach "es passiert
        nichts" fragt, soll die Antwort im Fenster vorfinden.
        """
        import fenster                                       # noqa: PLC0415
        try:
            wieviel = int(zeilen or 60)
        except (TypeError, ValueError):
            # Unsinn aus der Oberflaeche ist kein Grund fuer einen
            # Programmfehler - dann eben die uebliche Menge.
            wieviel = 60
        wieviel = max(10, min(wieviel, 400))
        try:
            alles = fenster.PROTOKOLL.read_text(encoding="utf-8", errors="replace")
        except OSError as f:
            return {"datei": str(fenster.PROTOKOLL), "text": f"Nicht lesbar: {f}"}
        teile = alles.rstrip("\n").split("\n")
        return {"datei": str(fenster.PROTOKOLL), "zeilen": len(teile),
                "text": "\n".join(teile[-wieviel:])}

    # --- Verbindung zu einem Server ---------------------------------------

    @_gefasst
    def ferne_stand(self) -> dict:
        return ferne.stand()

    @_gefasst
    def ferne_anmelden(self, rumpf: dict) -> dict:
        d = _woerterbuch(rumpf)
        try:
            return ferne.anmelden(str(d.get("adresse") or ""), str(d.get("benutzer") or ""),
                                  str(d.get("passwort") or ""))
        except ferne.FerneFehler as f:
            raise Abbruch(str(f))

    @_gefasst
    def ferne_code(self, rumpf: dict) -> dict:
        """Den zweiten Schritt abschliessen."""
        try:
            return ferne.code_senden(str(_woerterbuch(rumpf).get("code") or ""))
        except ferne.FerneFehler as f:
            raise Abbruch(str(f))

    @_gefasst
    def ferne_abmelden(self) -> dict:
        return ferne.abmelden()

    # Mehrere Speicher in einer Leiste (NAS, ...) gibt es nur in der
    # Serverfassung im Browser - dort faengt der Server diese beiden Aufrufe
    # selbst ab. Hier stehen sie, damit ein Aufruf einen Satz zurueckbekommt
    # statt "is not a function"; die Oberflaeche ruft sie nur, wenn der Baum
    # eine Speicherliste mitbringt, und das tut er im Fenster nicht.
    @_gefasst
    def quelle_wechseln(self, rumpf: dict) -> dict:
        raise Abbruch("Eigene Speicher gibt es nur in der Serverfassung.")

    @_gefasst
    def verschieben(self, rumpf: dict) -> dict:
        raise Abbruch("Verschieben zwischen Speichern gibt es nur in der Serverfassung.")

    @_gefasst
    def ferne_umschalten(self, rumpf: dict) -> dict:
        d = _woerterbuch(rumpf)
        try:
            return ferne.umschalten(bool(d.get("an")))
        except ferne.FerneFehler as f:
            raise Abbruch(str(f))

    # --- Verlauf ----------------------------------------------------------

    @_gefasst
    def versionen(self, notizbuch: str, abschnitt: str, name: str) -> dict:
        return {"versionen": speicher.verlauf_liste(notizbuch, abschnitt, name)}

    @_gefasst
    def version_lesen(self, notizbuch: str, abschnitt: str, name: str, marke: str) -> dict:
        return speicher.verlauf_lesen(notizbuch, abschnitt, name, reinigen.text(marke, 40))

    @_gefasst
    def version_zurueck(self, rumpf: dict) -> dict:
        d = _woerterbuch(rumpf)
        return speicher.verlauf_zurueck(d.get("notizbuch", ""), d.get("abschnitt", ""),
                                        d.get("name", ""), reinigen.text(d.get("marke"), 40))

    @_gefasst
    def papierkorb(self) -> dict:
        return {"eintraege": speicher.papierkorb_liste()}

    @_gefasst
    def papierkorb_zurueck(self, rumpf: dict) -> dict:
        eintrag = str(_woerterbuch(rumpf).get("eintrag") or "")
        if not eintrag:
            raise Abbruch("Kein Eintrag angegeben")
        return speicher.papierkorb_zurueck(eintrag)

    @_gefasst
    def papierkorb_weg(self, rumpf: dict) -> dict:
        eintrag = str(_woerterbuch(rumpf).get("eintrag") or "")
        if not eintrag:
            raise Abbruch("Kein Eintrag angegeben")
        return speicher.papierkorb_weg(eintrag)

    @_gefasst
    def papierkorb_leeren(self) -> dict:
        return speicher.papierkorb_leeren()

    # --- Aus OneNote einlesen ---------------------------------------------

    @_gefasst
    def onenote_einlesen(self, rumpf: dict | None = None) -> dict:
        """Eine .one- oder .onepkg-Datei als neues Notizbuch anlegen.

        Immer als **neues** Notizbuch: ein Einlesen, das vorhandene Notizen
        anfasst, waere im Zweifel nicht rueckgaengig zu machen.
        """
        pfad = str(_woerterbuch(rumpf).get("pfad") or "").strip()
        if not pfad:
            pfad = self._dialog_oeffnen(("OneNote (*.one;*.onepkg)", "Alle Dateien (*.*)"))
            if not pfad:
                return {"abgebrochen": True}
        quelle = Path(pfad).expanduser()
        if not quelle.is_file():
            raise Abbruch(f"Gibt es nicht: {quelle}")
        if quelle.stat().st_size > 500 * 1024 * 1024:
            raise Abbruch("Die Datei ist größer als 500 MB")
        try:
            bericht = einfuhr.einlesen(quelle, reinigen.text(_woerterbuch(rumpf).get("name"), 80))
        except einfuhr.EinfuhrFehler as f:
            raise Abbruch(str(f))
        if not bericht["seiten"]:
            # Nicht mit "fertig" antworten, wenn nichts herausgekommen ist - das
            # ist der Fall, der nach Erfolg aussieht und keiner ist.
            raise Abbruch("Aus der Datei ließ sich kein Text lesen. Ist der Abschnitt "
                          "mit einem Passwort geschützt?")
        return bericht

    # --- Dialoge des Fensters ---------------------------------------------

    def _dialog_ordner(self) -> str | None:
        import webview
        if not self._fenster:
            return None
        gewaehlt = self._fenster.create_file_dialog(webview.FOLDER_DIALOG)
        return gewaehlt[0] if gewaehlt else None

    def _dialog_oeffnen(self, muster: tuple[str, ...] | None = None) -> str | None:
        import webview
        if not self._fenster:
            return None
        gewaehlt = self._fenster.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=False,
            file_types=muster or ("Alle Dateien (*.*)",))
        if not gewaehlt:
            return None
        return gewaehlt if isinstance(gewaehlt, str) else gewaehlt[0]

    def _dialog_speichern(self, vorschlag: str) -> str | None:
        import webview
        if not self._fenster:
            return None
        gewaehlt = self._fenster.create_file_dialog(
            webview.SAVE_DIALOG, save_filename=vorschlag)
        if not gewaehlt:
            return None
        return gewaehlt if isinstance(gewaehlt, str) else gewaehlt[0]
