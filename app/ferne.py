"""Verbindung zu einer Notizmappe, die auf einem Server läuft.

Das ist das **einzige** Modul des Programms, das eine Adresse kennt und über
das Netz spricht - neben `aktualisieren.py`, das bei GitHub nach Updates sieht.
Alles andere arbeitet weiter mit Dateien auf der Platte, und die Prüfung
`tests/test_kein_server.py` hält das fest.

Der Gedanke dahinter: Es gibt keinen Server **im** Programm. Es gibt die
Möglichkeit, sich mit einem zu **verbinden** - mit einem, der ihr gehört, dessen
Adresse sie selbst einträgt. Verbunden arbeitet das Fenster gegen den Server
statt gegen den eigenen Ordner, und zwar ganz: derselbe Baum, dieselben Seiten,
dieselben Methoden. Umgeschaltet wird in den Einstellungen.

Gemerkt werden Adresse und Benutzername. Das **Passwort nicht** - gemerkt wird
das Sitzungs-Kennzeichen, das der Server ausgibt. Es läuft nach zwei Wochen ab,
gilt nur für diesen Server, und ein Passwortwechsel dort beendet es sofort.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

import konfig

ZEIT = 20                       # Sekunden, bis eine Antwort da sein muss
MAX_ANTWORT = 64 * 1024 * 1024  # ein Anhang kommt als Base64 zurueck
KEKS = "notizmappe"
HALBKEKS = "notizmappe_halb"


class FerneFehler(Exception):
    """Keine Verbindung, falsche Anmeldung, der Server mag nicht."""


class NichtAngemeldet(FerneFehler):
    """Serverbetrieb ist eingeschaltet, aber die Anmeldung gilt nicht mehr.

    Eigene Klasse, damit die Oberflaeche daraus einen Knopf machen kann:
    "neu anmelden" ist etwas anderes als "der Server antwortet nicht".
    """


def _einstellung() -> dict:
    d = konfig.lesen()
    return {
        "adresse": str(d.get("ferne_adresse") or "").strip(),
        "benutzer": str(d.get("ferne_benutzer") or "").strip(),
        "keks": str(d.get("ferne_keks") or "").strip(),
        "aktiv": bool(d.get("ferne_aktiv")),
        "mappe": str(d.get("ferne_mappe") or "").strip(),
    }


def aktiv() -> bool:
    """Arbeitet das Fenster gegen einen Server?

    Gefragt ist die Einstellung, nicht die Anmeldung. Das ist der Unterschied,
    an dem 1.2.30 gescheitert ist: hing hier auch der Keks mit drin, dann
    fiel nach zwei Wochen - wenn die Sitzung ablaeuft - *jeder* Aufruf
    stillschweigend in den eigenen Ordner zurueck. Das Fenster zeigte dann
    die oertlichen Notizen, sagte aber nichts, und der naechste Satz waere in
    die falsche Mappe geschrieben worden.

    Ob die Anmeldung noch gilt, beantwortet angemeldet().
    """
    e = _einstellung()
    return bool(e["aktiv"] and e["adresse"])


def angemeldet() -> bool:
    """Gilt die Sitzung am Server noch?"""
    return bool(_einstellung()["keks"])


ABGELAUFEN = ("Die Anmeldung am Server ist abgelaufen. "
              "Bitte in den Einstellungen neu anmelden.")


def stand() -> dict:
    e = _einstellung()
    return {"adresse": e["adresse"], "benutzer": e["benutzer"],
            "angemeldet": bool(e["keks"]), "aktiv": aktiv(),
            # Eingeschaltet, aber ohne gueltige Sitzung: daran haengt die
            # Meldung mit dem Knopf zum Neuanmelden.
            "abgelaufen": bool(aktiv() and not e["keks"]),
            # Wie die Mappe am Server heisst, falls sie dort einen Namen hat.
            # "http://192.168.178.27:8112" sagt einem nichts, wenn man zwei
            # davon hat - der Name der Mappe schon.
            "mappe": e["mappe"],
            "braucht_code": bool(konfig.lesen().get("ferne_halb") and not e["keks"])}


def namen_holen() -> str:
    """Den Namen der Mappe am Server holen und merken.

    Laeuft nach dem Anmelden. Geht es schief - alte Serverfassung, kein Netz
    mehr, Name nicht gesetzt -, bleibt es eben bei der Adresse: ein Name ist
    eine Bequemlichkeit und nichts, woran eine Anmeldung scheitern darf.
    """
    e = _einstellung()
    if not (e["adresse"] and e["keks"]):
        return ""
    try:
        lage, rumpf, _ = _schicken(e["adresse"], "/bereiche", None,
                                   {"Cookie": f"{KEKS}={e['keks']}",
                                    "X-Notizmappe": "1"}, "GET")
        name = str(json.loads(rumpf).get("mappe") or "").strip()[:40] if lage == 200 else ""
    except (FerneFehler, ValueError, AttributeError):
        name = ""
    konfig.aendern(ferne_mappe=name)
    return name


def _adresse_pruefen(roh: str) -> str:
    """Aus dem, was sie eintippt, eine brauchbare Adresse machen."""
    adresse = (roh or "").strip().rstrip("/")
    if not adresse:
        raise FerneFehler("Keine Adresse angegeben")
    if "://" not in adresse:
        adresse = "http://" + adresse          # ohne Angabe: im eigenen Netz
    teile = urllib.parse.urlparse(adresse)
    if teile.scheme not in ("http", "https"):
        raise FerneFehler("Die Adresse muss mit http:// oder https:// anfangen")
    if not teile.netloc:
        raise FerneFehler("In der Adresse fehlt der Rechnername")
    return f"{teile.scheme}://{teile.netloc}{teile.path}".rstrip("/")


def _keks_aus(kopf: dict, name: str) -> str:
    """Einen bestimmten Keks aus den Kopfzeilen holen.

    Mehrere Set-Cookie-Zeilen kommen zusammengefuegt an; der Name muss genau
    passen, sonst haelt man den Zwischen-Keks fuer den richtigen.
    """
    for teil in (kopf.get("set-cookie") or "").split(","):
        for stueck in teil.split(";"):
            stueck = stueck.strip()
            if stueck.startswith(name + "="):
                return stueck[len(name) + 1:]
    return ""


def _kopf(roh) -> dict:
    """Kopfzeilen mit kleingeschriebenen Namen.

    Welche Gross- und Kleinschreibung ein Server waehlt, ist ihm ueberlassen -
    "Location" und "location" sind dasselbe. Wer auf einen davon prueft, baut
    einen Fehler ein, den der eigene Testserver nicht zeigt und der echte
    sofort: die Anmeldung fand ihren Keks nicht und schlug immer fehl.
    """
    aus = {}
    for name, wert in roh.items():
        klein = name.lower()
        aus[klein] = f"{aus[klein]}, {wert}" if klein in aus else wert
    return aus


def _schicken(adresse: str, weg: str, daten: bytes | None, kopf: dict,
              methode: str = "GET") -> tuple[int, bytes, dict]:
    anfrage = urllib.request.Request(adresse + weg, data=daten, method=methode)
    for k, v in kopf.items():
        anfrage.add_header(k, v)
    try:
        # Keine Umleitungen verfolgen: eine Anmeldung, die woandershin zeigt,
        # soll auffallen und nicht stillschweigend woanders landen.
        with _oeffner.open(anfrage, timeout=ZEIT) as antwort:
            return antwort.status, antwort.read(MAX_ANTWORT), _kopf(antwort.headers)
    except urllib.error.HTTPError as f:
        return f.code, f.read(MAX_ANTWORT), _kopf(f.headers)
    except urllib.error.URLError as f:
        grund = getattr(f, "reason", f)
        raise FerneFehler(f"Keine Verbindung zu {adresse}: {grund}")
    except (TimeoutError, OSError) as f:
        raise FerneFehler(f"Keine Verbindung zu {adresse}: {f}")


class _OhneUmleitung(urllib.request.HTTPRedirectHandler):
    """Umleitungen nicht verfolgen.

    Eine Anmeldung, die woandershin zeigt, soll auffallen und nicht
    stillschweigend woanders landen.
    """

    def redirect_request(self, *args, **kwargs):
        return None


# Ein eigener Oeffner, **nicht** per install_opener gesetzt. Das waere
# prozessweit - und hat dem Updater prompt die Downloads zerschossen, weil
# GitHub dabei umleitet ("HTTP Error 302: Found"). Ein Modul, das die
# Voreinstellung des ganzen Programms verstellt, ist eine Falle fuer jedes
# andere Modul.
_oeffner = urllib.request.build_opener(_OhneUmleitung)


def anmelden(adresse: str, benutzer: str, passwort: str) -> dict:
    """Am Server anmelden und das Sitzungs-Kennzeichen merken."""
    adresse = _adresse_pruefen(adresse)
    benutzer = (benutzer or "").strip().lower()
    if not benutzer or not passwort:
        raise FerneFehler("Benutzername und Passwort angeben")

    daten = urllib.parse.urlencode({"name": benutzer, "passwort": passwort}).encode()
    lage, rumpf, kopf = _schicken(
        adresse, "/anmelden", daten,
        {"Content-Type": "application/x-www-form-urlencoded"}, "POST")

    keks = _keks_aus(kopf, KEKS)
    if lage == 303 and keks:
        konfig.aendern(ferne_adresse=adresse, ferne_benutzer=benutzer,
                       ferne_keks=keks, ferne_aktiv=True)
        return {"ok": True, "adresse": adresse, "benutzer": benutzer,
                "mappe": namen_holen()}

    wohin = kopf.get("location") or ""
    # Zwei Schritte: das Passwort hat gestimmt, jetzt fehlt noch der Code aus
    # der App. Der Zwischen-Keks oeffnet nichts, er merkt sich nur, wer gerade
    # dabei ist - deshalb darf er kurz hier liegen.
    halb = _keks_aus(kopf, HALBKEKS)
    if lage == 303 and halb and "zweiter-schritt" in wohin:
        # Ein Kennzeichen von vorher muss weg. Sonst steht nach einer Anmeldung
        # mit einem anderen Namen der neue Name in der Einstellung, gearbeitet
        # wird aber weiter mit der alten Sitzung - und das Fenster sagt
        # "angemeldet", obwohl der zweite Schritt noch offen ist.
        konfig.aendern(ferne_adresse=adresse, ferne_benutzer=benutzer,
                       ferne_halb=halb, ferne_keks=None, ferne_mappe=None)
        return {"braucht_code": True, "adresse": adresse, "benutzer": benutzer}
    if "fehler=" in wohin:
        grund = urllib.parse.unquote_plus(wohin.split("fehler=", 1)[1])
        raise FerneFehler(grund)
    if lage == 200 and b"einrichten" in rumpf:
        raise FerneFehler("Dort ist noch kein Zugang eingerichtet - "
                          "die Adresse einmal im Browser aufrufen und einen anlegen")
    raise FerneFehler(f"Anmeldung abgelehnt (Antwort {lage})")


def code_senden(code: str) -> dict:
    """Den zweiten Schritt abschliessen - mit dem Code aus der App oder einem
    Notfallcode."""
    e = _einstellung()
    halb = str(konfig.lesen().get("ferne_halb") or "")
    if not e["adresse"] or not halb:
        raise FerneFehler("Erst Adresse, Name und Passwort angeben")
    daten = urllib.parse.urlencode({"code": (code or "").strip()}).encode()
    lage, _rumpf, kopf = _schicken(
        e["adresse"], "/zweiter-schritt", daten,
        {"Content-Type": "application/x-www-form-urlencoded",
         "Cookie": f"{HALBKEKS}={halb}"}, "POST")
    keks = _keks_aus(kopf, KEKS)
    if lage == 303 and keks:
        konfig.aendern(ferne_keks=keks, ferne_aktiv=True, ferne_halb=None)
        return {"ok": True, "adresse": e["adresse"], "benutzer": e["benutzer"],
                "mappe": namen_holen()}
    wohin = kopf.get("location") or ""
    if "fehler=" in wohin:
        raise FerneFehler(urllib.parse.unquote_plus(wohin.split("fehler=", 1)[1]))
    if "anmelden" in wohin:
        konfig.aendern(ferne_halb=None)
        raise FerneFehler("Der Zwischenschritt ist abgelaufen - bitte neu anmelden")
    raise FerneFehler(f"Der Code wurde nicht angenommen (Antwort {lage})")


def abmelden() -> dict:
    # Der Name gehoert zur Anmeldung: bleibt er liegen, steht er beim
    # naechsten Server in der Leiste, obwohl der ganz anders heisst.
    konfig.aendern(ferne_keks=None, ferne_aktiv=False, ferne_halb=None,
                   ferne_mappe=None)
    return {"ok": True}


def umschalten(an: bool) -> dict:
    """Zwischen den eigenen Notizen und dem Server wechseln."""
    e = _einstellung()
    if an and not e["keks"]:
        raise FerneFehler("Erst anmelden")
    konfig.aendern(ferne_aktiv=bool(an))
    return stand()


def ruf(methode: str, args: list) -> dict:
    """Eine Brücken-Methode auf dem Server ausführen."""
    e = _einstellung()
    if not e["adresse"]:
        raise FerneFehler("Nicht mit einem Server verbunden")
    if not e["keks"]:
        raise NichtAngemeldet(ABGELAUFEN)
    daten = json.dumps({"args": list(args)}).encode("utf-8")
    lage, rumpf, _ = _schicken(
        e["adresse"], "/bruecke/" + urllib.parse.quote(methode), daten,
        # "Quellen": dieses Fenster kann mehrere Speicher in einer Leiste
        # zeigen. Ohne den Kopf liefert der Server weiter nur den Speicher,
        # in dem gerade geschrieben wird - das war bis 1.2.62 so, weil das
        # Zeichnen der Leiste nur im Browser stand. Es steht laengst in
        # mappe.js (baumQuellen) und damit in beiden Fassungen.
        {"Content-Type": "application/json", "X-Notizmappe": "1",
         "X-Notizmappe-Quellen": "1",
         "Cookie": f"{KEKS}={e['keks']}"}, "POST")
    if lage == 401:
        # Abgelaufen oder das Passwort dort geaendert: nicht stillschweigend
        # weiterwursteln, sondern sagen, dass neu angemeldet werden muss.
        konfig.aendern(ferne_keks=None)
        raise NichtAngemeldet(ABGELAUFEN)
    try:
        antwort = json.loads(rumpf.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise FerneFehler(f"Der Server antwortet nicht verständlich (Antwort {lage})")
    if not isinstance(antwort, dict):
        raise FerneFehler("Der Server antwortet nicht verständlich")
    return antwort


# Seiten des Servers, die keine Brueckenmethode sind: das eigene Profil, der
# zweite Schritt, die Bereiche. Eine feste Liste und keine freie Adresse -
# sonst waere das eine Stelle, mit der sich jede Route des Servers aufrufen
# laesst, und zwar mit dem Kennzeichen des angemeldeten Benutzers.
# Eine feste Liste, kein Durchreichen beliebiger Adressen: was hier nicht
# steht, ruft das Fenster nicht auf. Seit 1.2.29 gehoert die Verwaltung des
# Servers dazu - Benutzer, Einladungen, Projekte, Rollen, Mailversand, Ablage
# und der Name der Mappe. Die Oberflaeche dazu ist dieselbe wie im Browser
# (oberflaeche/verwaltung.js); ob man etwas davon darf, entscheidet weiter
# der Server an seiner Rolle, nicht das Fenster.
SERVERSEITEN = {
    "GET": {"/profil", "/zwei-schritte", "/bereiche", "/verwaltung",
            "/ablage", "/post", "/speicher"},
    "POST": {"/profil/email", "/profil/passwort", "/profil/meldung",
             "/zwei-schritte", "/bereich",
             "/verwaltung/benutzer", "/verwaltung/einladung",
             "/verwaltung/mappe", "/verwaltung/projekt",
             "/ablage", "/ablage/pruefen", "/post", "/post/probe",
             # Eigene Speicher (NAS, Nextcloud, SFTP). Jeder einzelne Weg
             # steht hier - eine Liste, die "/speicher/..." pauschal erlaubt,
             # waere keine Liste mehr.
             "/speicher", "/speicher/standard", "/speicher/abgleichen",
             "/speicher/uebertragen", "/speicher/entfernen"},
}


def serverseite(art: str, weg: str, rumpf=None) -> dict:
    """Eine Seite des Servers aufrufen - fuer das Profil im Fenster."""
    art = (art or "GET").upper()
    if weg not in SERVERSEITEN.get(art, ()):
        raise FerneFehler(f"Diese Seite ruft das Fenster nicht auf: {art} {weg}")
    e = _einstellung()
    if not e["adresse"]:
        raise FerneFehler("Nicht mit einem Server verbunden")
    if not e["keks"]:
        raise NichtAngemeldet(ABGELAUFEN)
    daten = json.dumps(rumpf or {}).encode("utf-8") if art == "POST" else None
    lage, roh, kopf = _schicken(
        e["adresse"], weg, daten,
        {"Cookie": f"{KEKS}={e['keks']}", "X-Notizmappe": "1",
         **({"Content-Type": "application/json"} if daten is not None else {})}, art)
    # Ein neues Passwort wechselt drueben das Sitzungs-Kennzeichen. Ohne das
    # hier waere man nach dem Aendern aus dem eigenen Fenster ausgesperrt.
    neu = _keks_aus(kopf, KEKS)
    if neu:
        konfig.aendern(ferne_keks=neu)
    if lage == 401:
        # Vor dem Lesen des Rumpfes, genau wie in ruf(). Andersherum wurde aus
        # einer abgelaufenen Anmeldung "der Server antwortet nicht
        # verstaendlich", sobald in der Antwort kein JSON stand - und statt des
        # Knopfes zum Neuanmelden stand ein roter Balken da.
        #
        # Nur den Keks wegwerfen, nicht den Serverbetrieb: sonst arbeitet das
        # Fenster ab jetzt im eigenen Ordner weiter, ohne dass es jemand
        # gesagt haette.
        konfig.aendern(ferne_keks=None)
        raise NichtAngemeldet(ABGELAUFEN)
    try:
        antwort = json.loads(roh or b"{}")
    except ValueError:
        raise FerneFehler(f"Der Server antwortet nicht verständlich ({lage})")
    if not isinstance(antwort, dict):
        raise FerneFehler("Der Server antwortet nicht verständlich")
    return antwort


def anhang_holen(notizbuch: str, abschnitt: str, name: str, datei: str) -> bytes:
    """Einen Anhang vom Server holen - zum Öffnen oder Ablegen hier."""
    e = _einstellung()
    if not e["adresse"]:
        raise FerneFehler("Nicht mit einem Server verbunden")
    if not e["keks"]:
        raise NichtAngemeldet(ABGELAUFEN)
    felder = urllib.parse.urlencode({"notizbuch": notizbuch, "abschnitt": abschnitt,
                                     "name": name, "datei": datei})
    lage, rumpf, _ = _schicken(e["adresse"], "/anhang?" + felder, None,
                               {"Cookie": f"{KEKS}={e['keks']}"})
    if lage != 200:
        raise FerneFehler(f"Der Anhang ließ sich nicht holen (Antwort {lage})")
    return rumpf
