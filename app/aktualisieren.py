"""Nachsehen, ob auf GitHub eine neuere Fassung liegt - und sie einspielen.

Geholt wird das neueste Release und daraus die angehaengte Installationsdatei.
Die bringt alles mit, also ist das Update derselbe Weg wie die Erstinstallation:
herunterladen, Pruefsumme vergleichen, Installer mit --update laufen lassen.

Geprueft wird eine Signatur, nicht nur eine Pruefsumme. Die Summe hing am
**selben** Release wie die Datei: wer die eine austauschen kann, tauscht die
andere gleich mit. Die Signatur kann nur machen, wer den privaten Schluessel
hat - der liegt als GitHub-Secret und wird nur im Release-Workflow benutzt.

Dafuer wird cryptography gebraucht. Das steht ohnehin in requirements.txt
(tresor.py verschluesselt damit die Sperre), ist hier also nichts Neues.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HIER = Path(__file__).resolve().parent
ORDNER = HIER.parent                      # Installationsordner (oder Quellordner)
QUELLE = os.environ.get("NOTIZMAPPE_QUELLE", "https://api.github.com/repos/LucyWolf/notizmappe")

# Der oeffentliche Schluessel, gegen den jede Installationsdatei geprueft wird.
# Nur was damit aufgeht, wird eingespielt - egal, woher es kommt. Wird er
# jemals getauscht, kommen aeltere Installationen nicht mehr an Updates: sie
# kennen den neuen nicht. Dann muss ein Release mit beiden Schluesseln
# dazwischen.
SIGNATUR_SCHLUESSEL_OEFFENTLICH = "lKDn8TyJ4J1PR+AY9HP30JeSqRRBeQJR5YFrNAN6E/k="
# Vier Minuten. Eine Stunde war zu lang: die Oberflaeche sieht alle fuenf
# Minuten nach, bekaeme aber bis zu einer Stunde lang die alte Antwort - und
# waehrend dieser Stunde erfaehrt niemand von einer neuen Fassung. Der Server
# haelt es genauso. Bei GitHub sind das hoechstens 15 Anfragen je Stunde, die
# Grenze ohne Anmeldung liegt bei 60.
FRIST = 240                               # Sekunden, die eine Antwort gilt
NOTIZ = ORDNER / ".update-stand.json"     # letzte Antwort, damit nicht jeder Aufruf fragt
def _eigener_ort() -> Path:
    """Wo Protokoll und Einstellungen liegen.

    Nicht im Programmordner: auf Windows ist das der Ordner, den ein Update
    austauscht - die Einstellungen waeren nach jedem Update weg, und das
    Protokoll des Updates loescht sich selbst mittendrin.
    """
    if sys.platform == "win32":
        ort = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "notizmappe"
        ort.mkdir(parents=True, exist_ok=True)
        return ort
    return ORDNER


PROTOKOLL = _eigener_ort() / ("update.log" if sys.platform == "win32" else ".update.log")
MAX_PAKET = 60 * 1024 * 1024              # Was groesser ist, ist nicht unser Installer


def version_tupel(roh: str) -> tuple[int, ...]:
    """'v1.0.10' -> (1, 0, 10). Stellenweise als Zahl, damit 1.0.9 kleiner als
    1.0.10 ist - ein Zeichenvergleich liegt da falsch."""
    teile = re.findall(r"\d+", str(roh or ""))
    return tuple(int(t) for t in teile[:4]) or (0,)


def installierte_version() -> str:
    try:
        return (HIER / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0"


def aus_installation() -> bool:
    """Laeuft das hier aus einer Installation (dann koennen wir aktualisieren) oder
    aus dem Quellordner (dann macht man das mit git)?

    Auf Windows gibt es keine .einrichtung - dort ist das Merkmal, dass wir als
    gebuendelte exe laufen. Aktualisiert wird dann mit der setup.exe.
    """
    if sys.platform == "win32":
        return bool(getattr(sys, "frozen", False))
    return (ORDNER / ".einrichtung").is_file()


def _windows_setup(r: dict) -> tuple[str | None, str | None]:
    """Setup-Datei und Pruefsumme am Release heraussuchen."""
    return r.get("setup"), r.get("setup_pruefsumme")


# --- Einstellungen zum Update ------------------------------------------------

# NOTIZMAPPE_OPTIONEN: fuer die Tests, damit sie nicht die echten Optionen lesen.
OPTIONEN = Path(os.environ.get("NOTIZMAPPE_OPTIONEN")
                or _eigener_ort() / ("optionen.json" if sys.platform == "win32" else ".optionen.json"))
STANDARD = {"beim_start_pruefen": True, "automatisch_einspielen": False}


def optionen_lesen() -> dict:
    o = dict(STANDARD)
    try:
        gelesen = json.loads(OPTIONEN.read_text(encoding="utf-8"))
        for schluessel in STANDARD:
            if schluessel in gelesen:
                o[schluessel] = bool(gelesen[schluessel])
    except (OSError, ValueError):
        pass
    return o


def optionen_schreiben(neu: dict) -> dict:
    """Liegt bei der Installation, nicht bei den Notizen: es geht um das Programm,
    nicht um den Inhalt - und ein Sync soll das nicht zwischen Rechnern hin- und
    herschieben."""
    o = optionen_lesen()
    for schluessel in STANDARD:
        if schluessel in neu:
            o[schluessel] = bool(neu[schluessel])
    try:
        OPTIONEN.write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as f:
        raise RuntimeError(f"Einstellungen ließen sich nicht sichern: {f}")
    return o


def _token() -> str | None:
    """Nur fuer ein privates Repo noetig. Steht er nicht in der Umgebung, darf er
    in einer Datei liegen - die sollte dann nur dem eigenen Benutzer gehoeren."""
    t = os.environ.get("NOTIZMAPPE_TOKEN", "").strip()
    if t:
        return t
    datei = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "notizmappe/token"
    try:
        return datei.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _abrufen(url: str, roh: bool = False, grenze: int = MAX_PAKET):
    anfrage = urllib.request.Request(url, headers={
        "Accept": "application/octet-stream" if roh else "application/vnd.github+json",
        "User-Agent": f"Notizmappe/{installierte_version()}",
    })
    t = _token()
    if t:
        anfrage.add_header("Authorization", f"Bearer {t}")
    with urllib.request.urlopen(anfrage, timeout=20) as antwort:
        daten = antwort.read(grenze + 1)
    if len(daten) > grenze:
        raise ValueError("Antwort ist groesser als erlaubt")
    return daten if roh else json.loads(daten)


def _signatur_pruefen(rohdaten: bytes, quelle: str | None) -> None:
    """Stammt die Datei von dem, der den privaten Schluessel hat?

    Fehlt die Signatur, wird abgebrochen - nicht durchgewinkt. Ein Update
    ohne Unterschrift ist genau der Fall, gegen den das hier steht: ein
    Release, das jemand anders angelegt hat, haette naemlich auch keine.
    """
    if not quelle:
        raise RuntimeError(
            "Am Release hängt keine Signatur. Eingespielt wird nur, was mit dem "
            "Schlüssel der Notizmappe unterschrieben ist - hier passiert nichts.")
    try:
        roh_sig = _abrufen(quelle, roh=True, grenze=4096)
    except urllib.error.HTTPError as f:
        raise RuntimeError(_httpfehler(f))
    try:
        from cryptography.exceptions import InvalidSignature       # noqa: PLC0415
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: PLC0415
            Ed25519PublicKey,
        )
        schluessel = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(SIGNATUR_SCHLUESSEL_OEFFENTLICH))
        schluessel.verify(base64.b64decode(roh_sig.strip()), rohdaten)
    except InvalidSignature:
        raise RuntimeError(
            "Die Signatur passt nicht zu dieser Datei. Das Update wird nicht "
            "eingespielt - hol die Notizmappe in diesem Fall von Hand aus dem "
            "Repo, statt hier noch einmal zu drücken.")
    except (ValueError, TypeError) as f:
        raise RuntimeError(f"Die Signatur ist unbrauchbar: {f}")


def neuestes_release() -> dict:
    """{'version', 'marke', 'paket', 'pruefsumme', 'notizen'} vom neuesten Release."""
    r = _abrufen(f"{QUELLE}/releases/latest")
    anhaenge = {a.get("name", ""): a for a in r.get("assets") or []}
    # Es haengen zwei gleiche Pakete am Release: eins mit Versionsnummer im Namen
    # (fuer Menschen und fuer hier) und eins ohne (fuer releases/latest/download im
    # Doppelklick-Installer). Das versionierte ist eindeutiger.
    paket = (next((a for n, a in anhaenge.items() if re.search(r"-v[\d.]+-installer\.sh$", n)), None)
             or next((a for n, a in anhaenge.items() if n.endswith("-installer.sh")), None))
    pruef = next((a for n, a in anhaenge.items() if n.endswith("-installer.sh.sha256")), None)
    setup = next((a for n, a in anhaenge.items() if n.endswith("setup.exe")), None)
    setup_summe = next((a for n, a in anhaenge.items() if n.endswith("setup.exe.sha256")), None)
    # Die Signatur heisst wie die Datei plus ".sig" - also wird sie auch so
    # gesucht und nicht nach einem Muster, das zufaellig auf etwas anderes passt.
    def _sig(a):
        if not a:
            return None
        s = anhaenge.get((a.get("name") or "") + ".sig")
        return s and s.get("url")
    return {
        "setup": setup and setup.get("url"),
        "setup_name": setup and setup.get("name"),
        "setup_pruefsumme": setup_summe and setup_summe.get("url"),
        "version": re.sub(r"^v", "", r.get("tag_name") or ""),
        "marke": r.get("tag_name") or "",
        "notizen": (r.get("body") or "")[:4000],
        "paket": paket and paket.get("url"),
        "paket_name": paket and paket.get("name"),
        "pruefsumme": pruef and pruef.get("url"),
        "signatur": _sig(paket),
        "setup_signatur": _sig(setup),
    }


def _wieder_ab(f) -> float:
    """Ab wann GitHub wieder antwortet - 0, wenn das nichts mit einer Bremse zu tun hat."""
    kopf = getattr(f, "headers", None) or {}
    if f.code not in (403, 429):
        return 0.0
    for name in ("x-ratelimit-reset", "X-RateLimit-Reset"):
        try:
            if kopf.get(name) and str(kopf.get("x-ratelimit-remaining", "0")) == "0":
                return float(kopf[name])
        except (TypeError, ValueError):
            pass
    try:
        return time.time() + float(kopf.get("retry-after") or 0)
    except (TypeError, ValueError):
        return 0.0


def _httpfehler(f) -> str:
    """Aus einem HTTP-Fehler einen Satz machen, mit dem jemand etwas anfangen kann.

    "GitHub antwortet mit 403" sagt niemandem etwas. In neun von zehn Faellen
    ist es die Bremse: ohne Anmeldung laesst GitHub 60 Anfragen je Stunde und
    je Adresse zu, und die teilen sich alle Programme im selben Netz. Dann
    gehoert in die Meldung, wann es wieder geht - und dass ein Token das auf
    5000 hebt.
    """
    if f.code == 404:
        return "Repo ist privat - ohne Token kein Zugriff (404)"
    wieder = _wieder_ab(f)
    if wieder:
        wann = time.strftime("%H:%M", time.localtime(wieder))
        return (f"GitHub lässt gerade keine Anfragen mehr zu, nächster Versuch ab {wann} Uhr. "
                "Ohne Anmeldung sind es 60 je Stunde für das ganze Netz; "
                "ein Token in ~/.config/notizmappe/token hebt das auf 5000.")
    if f.code in (401, 403):
        return (f"GitHub antwortet mit {f.code} - sieht nach einem abgelaufenen "
                "oder zu schwachen Token aus (~/.config/notizmappe/token).")
    return f"GitHub antwortet mit {f.code}"


def pruefen(frisch: bool = False) -> dict:
    """Stand melden. Antworten werden FRIST lang wiederverwendet, damit nicht
    jeder Seitenaufruf bei GitHub anklopft (und in die Bremse laeuft)."""
    jetzt = time.time()
    try:
        alt = json.loads(NOTIZ.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        alt = None
    # Sagt GitHub "ab 17:02 wieder", dann hat auch der Knopf keinen Sinn: jede
    # weitere Anfrage waere noch eine, die abgewiesen wird.
    if alt and jetzt < float(alt.get("wieder") or 0):
        alt["installiert"] = installierte_version()
        alt["neuer"] = version_tupel(alt.get("verfuegbar")) > version_tupel(alt["installiert"])
        return alt
    if not frisch and alt and jetzt - alt.get("geprueft", 0) < FRIST:
        alt["installiert"] = installierte_version()
        alt["neuer"] = version_tupel(alt.get("verfuegbar")) > version_tupel(alt["installiert"])
        return alt

    stand = {
        "installiert": installierte_version(),
        "verfuegbar": None,
        "neuer": False,
        "aktualisierbar": aus_installation(),
        "geprueft": jetzt,
        "fehler": None,
    }
    try:
        r = neuestes_release()
        stand["verfuegbar"] = r["version"] or None
        stand["notizen"] = r["notizen"]
        stand["neuer"] = version_tupel(r["version"]) > version_tupel(stand["installiert"])
        noetig = r["setup"] if sys.platform == "win32" else r["paket"]
        if stand["neuer"] and not noetig:
            stand["fehler"] = "Am Release hängt keine Installationsdatei"
            stand["neuer"] = False
    except urllib.error.HTTPError as f:
        stand["fehler"] = _httpfehler(f)
        stand["wieder"] = _wieder_ab(f)
    except (urllib.error.URLError, ValueError, TimeoutError) as f:
        stand["fehler"] = f"GitHub nicht erreichbar: {f}"
    try:
        NOTIZ.write_text(json.dumps(stand), encoding="utf-8")
    except OSError:
        pass
    return stand


def _erwartete_summe(url: str) -> str | None:
    try:
        text = _abrufen(url, roh=True, grenze=4096).decode("utf-8", "ignore")
    except Exception:
        return None
    treffer = re.search(r"\b([0-9a-f]{64})\b", text)
    return treffer.group(1) if treffer else None


def einspielen() -> dict:
    """Paket holen, pruefen, Installer starten.

    Der Installer beendet das laufende Programm und wuerde damit diesen Prozess abschiessen -
    mitten im eigenen Update. Deshalb laeuft er abgekoppelt in einer eigenen Sitzung
    und schreibt sein Protokoll in eine Datei, die wir danach auslesen koennen.
    """
    if not aus_installation():
        raise RuntimeError("Läuft aus dem Quellordner - hier wird mit git aktualisiert.")

    # Denselben Klartext wie beim Nachsehen. Ohne das steht beim Knopf
    # "HTTPError: HTTP Error 403: rate limit exceeded" - richtig, aber
    # niemand erfaehrt daraus, dass es die Bremse ist und ab wann es
    # wieder geht.
    try:
        r = neuestes_release()
    except urllib.error.HTTPError as f:
        raise RuntimeError(_httpfehler(f))
    if version_tupel(r["version"]) <= version_tupel(installierte_version()):
        raise RuntimeError(f"Nichts Neueres da (installiert {installierte_version()}, "
                           f"im Release {r['version'] or '?'})")
    fenster = sys.platform == "win32"
    quelle = r["setup"] if fenster else r["paket"]
    summenquelle = r["setup_pruefsumme"] if fenster else r["pruefsumme"]
    name = (r["setup_name"] if fenster else r["paket_name"]) or ("setup.exe" if fenster else "installer.sh")
    if not quelle:
        raise RuntimeError("Am Release hängt keine Installationsdatei")

    try:
        rohdaten = _abrufen(quelle, roh=True)
    except urllib.error.HTTPError as f:
        raise RuntimeError(_httpfehler(f))
    echt = hashlib.sha256(rohdaten).hexdigest()
    soll = _erwartete_summe(summenquelle) if summenquelle else None
    if soll and soll != echt:
        raise RuntimeError(f"Prüfsumme passt nicht (erwartet {soll}, geladen {echt})")
    # Und jetzt die Unterschrift. Ohne gueltige wird nichts eingespielt - auch
    # dann nicht, wenn die Pruefsumme stimmt: die haengt am selben Release.
    _signatur_pruefen(rohdaten, r["setup_signatur"] if fenster else r["signatur"])

    ziel = Path(tempfile.mkdtemp(prefix="notizmappe-update-")) / name
    ziel.write_bytes(rohdaten)
    if not fenster:
        ziel.chmod(0o700)

    with PROTOKOLL.open("w", encoding="utf-8") as log:
        log.write(f"{time.strftime('%d.%m.%Y %H:%M:%S')}  "
                  f"{installierte_version()} -> {r['version']}  ({echt[:12]})\n")
        log.flush()

        if fenster:
            # Das Setup beendet die laufende Notizmappe selbst und startet sie
            # danach wieder. Wir haengen uns ab, damit es nicht auf uns wartet -
            # und beenden uns gleich darauf, sonst sieht der Anwender ein Fenster,
            # das waehrend der Installation weggeraeumt wird.
            # Als Stapeldatei, nicht als Befehlszeile: cmd zerlegt eine Zeile mit
            # mehreren Anfuehrungszeichen nach eigenen Regeln und verschluckt
            # dabei Teile des Pfades. In einer Datei steht jeder Befehl fuer sich.
            #
            # Das Setup beendet uns selbst; der Nachlauf wartet danach und startet
            # die frisch installierte Fassung, sonst steht der Anwender vor nichts.
            # Ohne "start": das braucht eine Konsole, und dieser Prozess laeuft
            # bewusst abgekoppelt ohne eine - der Befehl verpufft dann einfach.
            # Direkt aufgerufen wartet cmd ohnehin auf das Ende.
            #
            # Die Datei schreibt ihr eigenes Protokoll: die geerbten Handles sind
            # weg, sobald wir uns beenden, und das passiert gleich.
            stapel = ziel.with_suffix(".cmd")
            mitschrift = _eigener_ort() / ("update-lauf.log" if sys.platform == "win32"
                                           else ".update-lauf.log")
            stapel.write_text(
                "@echo off\r\n"
                f'echo Setup laeuft: {ziel}>"{mitschrift}"\r\n'
                # /SILENT statt /VERYSILENT: ein Fortschrittsfenster gehoert zu
                # einem normalen Update dazu. Ohne eines verschwindet das Programm
                # kommentarlos und kommt irgendwann wieder - das sieht kaputt aus.
                f'"{ziel}" /SILENT /SUPPRESSMSGBOXES /NORESTART '
                f'/LOG="{mitschrift.with_name("update-setup.log")}" >>"{mitschrift}" 2>&1\r\n'
                f'echo Rueckgabe %ERRORLEVEL%>>"{mitschrift}"\r\n'
                # Kurz warten, bis das Setup die Dateien freigegeben hat.
                "timeout /t 3 /nobreak >nul\r\n"
                f'echo Starte neu: {sys.executable}>>"{mitschrift}"\r\n'
                f'"{sys.executable}"\r\n',
                encoding="ascii", errors="replace")
            log.write(f"Stapeldatei: {stapel}\nMitschrift: {mitschrift}\n")
            log.flush()
            subprocess.Popen(["cmd", "/c", str(stapel)],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                             # CREATE_NO_WINDOW: ohne das blitzt waehrend des Updates
                             # ein schwarzes Konsolenfenster auf.
                             creationflags=0x08000000 | 0x00000200,
                             cwd=str(ziel.parent))
            threading.Timer(1.5, lambda: os._exit(0)).start()
            return {"von": installierte_version(), "nach": r["version"], "pruefsumme": echt}

        subprocess.Popen(
            ["bash", str(ziel), "--update"],
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,   # ueberlebt den Neustart des Programms
            cwd=str(ziel.parent),
            env={**os.environ, "NOTIZMAPPE_ZIEL": str(ORDNER)},
        )
    return {"von": installierte_version(), "nach": r["version"], "pruefsumme": echt}


def neu_starten() -> dict:
    """Das Programm hinter sich neu aufmachen und sich beenden.

    Unter Windows erledigt das die Stapeldatei aus einspielen(): sie wartet
    auf das Setup und ruft danach das Programm wieder auf. Unter Linux lief
    der Installer bisher einfach durch, und die neue Fassung lag danach auf
    der Platte, waehrend die alte weiterlief - im Fenster blieb "Version x
    ist installiert" stehen, und erst wer von Hand schloss, bekam sie
    tatsaechlich.

    Gestartet wird der Weg, der auch im Menue steht, nicht dieser Prozess
    noch einmal: nach dem Update ist sys.argv von gestern.
    """
    starter = ORDNER / "notizmappe"
    if starter.is_file() and os.access(starter, os.X_OK):
        befehl = [str(starter)]
    else:
        # Aus dem Quellordner gestartet - dann wieder von dort, mit
        # demselben Python.
        befehl = [sys.executable, str(HIER / "fenster.py")]
    subprocess.Popen(befehl, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True,   # ueberlebt unser Ende
                     cwd=str(ORDNER),
                     env={**os.environ, "NOTIZMAPPE_NEUSTART": "1"})
    # Zeit genug, damit die Antwort noch durch die Bruecke kommt und das
    # Fenster "wird neu gestartet" zeigen kann.
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return {"gestartet": " ".join(befehl)}


def protokoll() -> dict:
    try:
        text = PROTOKOLL.read_text(encoding="utf-8")[-4000:]
    except OSError:
        return {"laeuft": False, "text": "", "fertig": False}
    return {
        "laeuft": True,
        "text": text,
        "fertig": "Fertig." in text,
        "fehler": "Fehler:" in text,
        "version": installierte_version(),
    }


if __name__ == "__main__":
    # Von Hand: python3 aktualisieren.py [--jetzt]
    if "--jetzt" in sys.argv:
        print(json.dumps(einspielen(), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(pruefen(frisch=True), ensure_ascii=False, indent=1))
