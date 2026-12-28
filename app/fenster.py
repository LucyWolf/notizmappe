"""Die Notizmappe als Programm im eigenen Fenster.

Die Oberflaeche ist HTML und laeuft in der Webansicht des Systems; sie wird als
Datei geladen, nicht ueber eine Adresse. Zwischen Fenster und Programm liegt
bruecke.py - ein Funktionsaufruf, kein Netz. Kein Port, keine IP, kein HTTP, und
deshalb auch keine Frage der Firewall.

Traegt die Webansicht nicht, geht kein Fenster auf. Dann wird gesagt, woran es
liegt - frueher ging ersatzweise ein Browser auf, aber ein Browser braucht eine
Adresse, und genau die gibt es hier nicht mehr.
"""
from __future__ import annotations

import os
import re
import base64
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

TITEL = "Notizmappe"


def _oberflaeche() -> Path:
    return Path(__file__).resolve().parent / "oberflaeche/index.html"


KENNUNG = "notizmappe"              # wie notizmappe.desktop heisst
KLASSE = "Notizmappe"               # und was dort unter StartupWMClass steht


def _kennung_setzen() -> str:
    """Dem Fenster unter Linux seinen eigenen Namen geben.

    Ohne das traegt es den Namen, unter dem GTK gerade gestartet wurde - und
    das ist nicht "notizmappe", sondern was in argv[0] steht. Die
    Arbeitsflaeche sucht dazu eine .desktop-Datei, findet keine, und malt
    statt des Symbols einen Buchstaben in einen Kreis.

    Zwei Dinge muessen zusammenpassen:

      X11      WM_CLASS des Fensters und StartupWMClass im Menueeintrag
      Wayland  die Kennung (app_id) und der Dateiname notizmappe.desktop

    Beides kommt aus prgname, also wird der gesetzt - vor Gtk.init(), sonst
    steht die Kennung schon fest. webview.start() ruft es spaeter auf.

    Gibt zurueck, was gesetzt wurde (oder warum nicht) - das steht im
    Protokoll. Beim naechsten "das Symbol fehlt" muss man nicht raten.
    """
    if sys.platform == "win32" or sys.platform == "darwin":
        return "nicht noetig"
    try:
        from gi.repository import GLib                       # noqa: PLC0415
    except Exception as f:                                   # noqa: BLE001
        # Ohne PyGObject laeuft das Fenster ueber Qt oder den Browser. Dort
        # haengt das Symbol an anderen Dingen, und raten hilft hier nicht.
        return f"kein GLib ({f})"
    vorher = GLib.get_prgname()
    GLib.set_prgname(KENNUNG)
    # Hier endet es. Gdk wird nicht angefasst - weder fuer set_program_class
    # noch sonst.
    #
    # "from gi.repository import Gdk" ohne Versionsangabe laedt Gdk 4.0. Kurz
    # darauf verlangt pywebview Gdk 3.0 und bekommt
    #
    #   ValueError: Namespace Gdk is already loaded with version 4.0
    #
    # Damit faellt das GTK-Backend aus, und wo kein Qt daneben liegt, geht gar
    # kein Fenster mehr auf. Genau das war 1.2.34 bis 1.2.36. Ein try/except
    # hilft nicht: der Import hier gelingt ja, geknallt hat es erst drueben.
    #
    # Gebraucht wird Gdk auch nicht. Unter Wayland zaehlt allein die Kennung,
    # und unter X11 leitet GTK die Fensterklasse aus prgname ab.
    return f"{vorher!r} -> {KENNUNG!r}"


def _datenwurzel() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))


def _menueintrag() -> Path:
    return _datenwurzel() / "applications" / f"{KENNUNG}.desktop"


def _symboldatei() -> Path:
    return _datenwurzel() / "icons/hicolor/512x512/apps" / f"{KENNUNG}.png"


def _symbol_pruefen() -> tuple[bool, str]:
    """Findet die Arbeitsflaeche zu diesem Fenster ueberhaupt ein Symbol?

    Sie sucht es nicht am Fenster, sondern im Menueeintrag - und nur in dem,
    dessen Name zur Kennung des Fensters passt. Fehlt der Eintrag, oder zeigt
    sein Icon= ins Leere, bleibt der Platz leer. Das Symbol, das pywebview ans
    Fenster haengt, hilft dort nicht: unter Wayland sieht es niemand.

    Gibt zurueck, ob es sitzt, und was sonst dagegen spricht.
    """
    eintrag = _menueintrag()
    if not eintrag.is_file():
        return False, f"kein Menüeintrag ({eintrag})"
    try:
        text = eintrag.read_text(encoding="utf-8", errors="replace")
    except OSError as f:                                     # noqa: BLE001
        return False, f"Menüeintrag nicht lesbar ({f})"
    treffer = re.search(r"^Icon=(.*)$", text, re.M)
    name = (treffer.group(1).strip() if treffer else "")
    if not name:
        return False, f"Menüeintrag ohne Icon= ({eintrag})"
    if name.startswith("/"):
        da = Path(name).is_file()
        return da, f"Icon={name}" + ("" if da else " - Datei fehlt")
    if name != KENNUNG:
        # Der Notnagel des Installers, wenn im Paket kein Symbol lag. Ob der
        # Name im Symbolthema aufgeht, entscheidet das Thema - und das ist
        # genau die Unsicherheit, die hier nicht stehen bleiben soll.
        return False, f"Icon={name} - fremder Name, nicht unserer"
    da = _symboldatei().is_file()
    return da, f"Icon={name}" + ("" if da else f" - {_symboldatei()} fehlt")


def _symbol_nachlegen() -> str:
    """Fehlt das Symbol, legt das Fenster es sich selbst hin.

    Der Installer tut das auch. Aber wer aus dem Quelltext startet oder mit
    einer alten Fassung installiert hat, hat keinen Eintrag - und unter
    Wayland gibt es keinen zweiten Weg: dort zaehlen allein die Kennung und
    die .desktop-Datei, die so heisst.

    Ein vorhandener Eintrag bleibt stehen; nur seine Icon=-Zeile wird
    geradegerueckt, wenn sie ins Leere zeigt. Wirkt ab dem naechsten Start -
    die Arbeitsflaeche liest ihre Eintraege, wenn das Fenster laengst steht.
    """
    quelle = Path(__file__).resolve().parent / "oberflaeche/icon.png"
    if not quelle.is_file():
        return f"kein Symbol zum Hinlegen ({quelle})"
    getan = []
    ziel = _symboldatei()
    try:
        if not ziel.is_file():
            ziel.parent.mkdir(parents=True, exist_ok=True)
            ziel.write_bytes(quelle.read_bytes())
            getan.append(f"Symbol -> {ziel}")
        eintrag = _menueintrag()
        if eintrag.is_file():
            text = eintrag.read_text(encoding="utf-8", errors="replace")
            neu = re.sub(r"^Icon=.*$", f"Icon={KENNUNG}", text, count=1, flags=re.M)
            if neu != text:
                eintrag.write_text(neu, encoding="utf-8")
                getan.append(f"Icon= auf {KENNUNG} gesetzt")
        else:
            # Hier endet, was dieses Programm tun darf. 1.2.35 hat an dieser
            # Stelle selbst einen Eintrag geschrieben - mit einem Exec, das es
            # sich ausgedacht hat. Im Menue stand dann ein zweites
            # "Notizmappe", das nichts aufmachte. Welcher Weg wirklich
            # startet, weiss nur der Installer; er legt den Eintrag an.
            getan.append("kein Menüeintrag - den legt der Installer an")
    except OSError as f:                                     # noqa: BLE001
        return f"ging nicht ({f})"
    if not getan:
        return "nichts zu tun"
    for befehl in (["gtk-update-icon-cache", "-q", "-t", str(_datenwurzel() / "icons/hicolor")],
                   ["update-desktop-database", str(_menueintrag().parent)]):
        try:
            subprocess.run(befehl, timeout=5, check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass                                             # gibt es nicht ueberall
    return ", ".join(getan) + " - sichtbar ab dem nächsten Start"


def _toten_eintrag_entfernen() -> str:
    """Einen Menueeintrag wegraeumen, der nichts mehr startet.

    1.2.35 hat einen geschrieben, dessen Exec auf einen Startweg zeigte, den
    es auf diesem Rechner nie gab. Er stand im Menue, hiess "Notizmappe" und
    tat nichts. Angefasst wird nur ein Eintrag, der von uns stammt und dessen
    Befehl tatsaechlich ins Leere zeigt - der des Installers haengt an
    TryExec und bleibt stehen.
    """
    eintrag = _menueintrag()
    if not eintrag.is_file():
        return ""
    try:
        text = eintrag.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if f"StartupWMClass={KLASSE}" not in text:
        return ""                                            # nicht unserer
    treffer = re.search(r"^Exec=(.*)$", text, re.M)
    if not treffer:
        return ""
    try:
        teile = shlex.split(treffer.group(1))
    except ValueError:
        return ""
    befehl = teile[0] if teile else ""
    if not befehl or Path(befehl).is_file() or shutil.which(befehl):
        return ""                                            # startet etwas, bleibt
    try:
        eintrag.unlink()
    except OSError as f:                                     # noqa: BLE001
        return f"toter Menüeintrag, ließ sich nicht entfernen ({f})"
    return f"toter Menüeintrag entfernt - {befehl} gibt es hier nicht"


def oberflaeche_bauen() -> str:
    """Die Seite als ein Stueck Text, mit Stil und Skript darin.

    Nicht als Datei uebergeben: pywebview reicht seine Schnittstelle nachtraeglich
    in die geladene Seite hinein, und bei einer Datei-Adresse geht das je nach
    Webansicht daneben - dann steht das Fenster da und das Programm antwortet ihm
    nie. Als Inhalt uebergeben gibt es diesen Zwischenschritt nicht.
    """
    ordner = _oberflaeche().parent
    html = _oberflaeche().read_text(encoding="utf-8")

    # Mit str.replace, nicht mit re.sub: im Skript stehen Backslashes (\d, \n in
    # regulaeren Ausdruecken), und re.sub wuerde sie im Ersatztext deuten.
    stil = (ordner / "stil.css").read_text(encoding="utf-8")
    html = html.replace('<link rel="stylesheet" href="stil.css">',
                        f"<style>\n{stil}\n</style>", 1)

    # Die Seite wird als Inhalt uebergeben, nicht aus einer Datei geladen -
    # ein <script src="..."> fuehrt also nirgendwohin. Jede Skriptdatei muss
    # hinein. Die Reihenfolge bleibt die aus index.html: verwaltung.js
    # benutzt serverHol() und melden() aus mappe.js.
    for name in ("mappe.js", "verwaltung.js"):
        datei = ordner / name
        if not datei.is_file():
            continue
        skript = datei.read_text(encoding="utf-8")
        # Ein "</script>" im Text wuerde den Block hier vorzeitig schliessen.
        skript = skript.replace("</script>", "<\\/script>")
        html = html.replace(f'<script src="{name}"></script>',
                            f"<script>\n{skript}\n</script>", 1)

    symbol = ordner / "icon.png"
    if symbol.is_file():
        daten = base64.b64encode(symbol.read_bytes()).decode("ascii")
        html = html.replace('href="icon.png"', f'href="data:image/png;base64,{daten}"')
    return html


def _datenort() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "notizmappe"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "notizmappe"


PROTOKOLL = _datenort() / "fenster.log"
BEGONNEN = time.monotonic()


def seit_start() -> str:
    return f"[{time.monotonic() - BEGONNEN:5.1f}s]"


def notieren(zeile: str) -> None:
    """Jeder Versuch kommt ins Protokoll. Beim Klick aus dem Menue gibt es kein
    Terminal - ohne Datei weiss hinterher niemand, welcher Weg genommen wurde und
    warum er nicht trug."""
    stempel = time.strftime("%d.%m.%Y %H:%M:%S")
    zeile = f"{seit_start()} {zeile}"
    print(zeile, file=sys.stderr, flush=True)
    try:
        PROTOKOLL.parent.mkdir(parents=True, exist_ok=True)
        with PROTOKOLL.open("a", encoding="utf-8") as f:
            f.write(f"{stempel}  {zeile}\n")
    except OSError:
        pass


def meldung_zeigen(text: str) -> None:
    """Ohne Terminal und ohne Fenster bliebe sonst gar nichts uebrig - dann wenigstens
    ein Hinweisfenster der Arbeitsumgebung."""
    from shutil import which
    if sys.platform == "win32":
        # Ohne Konsole landet print() im Nichts - das Fenster von Windows selbst
        # ist hier die einzige Moeglichkeit, ueberhaupt etwas zu sagen.
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, TITEL, 0x10)
            return
        except Exception:
            pass
    hat_anzeige = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    for werkzeug, befehl in (("kdialog", ["kdialog", "--title", TITEL, "--error", text]),
                             ("zenity", ["zenity", "--error", f"--title={TITEL}", f"--text={text}"])):
        if hat_anzeige and which(werkzeug):
            try:
                subprocess.run(befehl, timeout=120)
                return
            except (OSError, subprocess.TimeoutExpired):
                continue
    print(text, file=sys.stderr, flush=True)


def webview2_lage() -> str:
    """Das Fenster kommt auf Windows von der Edge-WebView2-Laufzeit. Fehlt die,
    geht nichts auf - und das muss dastehen, statt dass man raet."""
    if sys.platform != "win32":
        return ""
    teile = []
    try:
        import winreg
        gefunden = None
        for wurzel, pfad in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        ):
            try:
                with winreg.OpenKey(wurzel, pfad) as k:
                    gefunden = winreg.QueryValueEx(k, "pv")[0]
                    break
            except OSError:
                continue
        teile.append(f"WebView2-Laufzeit: {gefunden}" if gefunden
                     else "WebView2-Laufzeit: FEHLT - zu holen bei Microsoft "
                          "(\"Evergreen Standalone Installer\")")
    except Exception as f:
        teile.append(f"WebView2-Laufzeit: nicht feststellbar ({f})")
    try:
        import clr  # noqa: F401  - pywebview spricht ueber pythonnet mit WebView2
        teile.append("pythonnet: da")
    except Exception as f:
        teile.append(f"pythonnet: FEHLT ({f})")
    return "  ".join(teile)


def unter_wayland() -> bool:
    return bool(os.environ.get("WAYLAND_DISPLAY"))


def webkit_zurechtruecken() -> None:
    """Zwei Dinge, ohne die das Fenster nicht oder nicht richtig aufgeht.

    WebKitGTK rendert standardmaessig ueber DMABUF. Mit NVIDIA unter Wayland bricht
    das die Verbindung zum Display ab ("Error 71, Protokollfehler") - und zwar so
    hart, dass Gdk den Prozess beendet, bevor Python etwas davon mitbekommt. Ohne
    diesen Renderer geht das Fenster auf; die Beschleunigung bleibt an, nur der
    Pufferweg ist ein anderer.

    Und: liegt eine Wayland-Sitzung an, soll GTK auch Wayland sprechen. Sonst nimmt
    es bei gesetztem DISPLAY den Umweg ueber XWayland - mit unscharfer Darstellung
    auf skalierten Bildschirmen und eigenen Eingabe-Macken.
    """
    if not sys.platform.startswith("linux"):
        return
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    if unter_wayland():
        os.environ.setdefault("GDK_BACKEND", "wayland")
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland")   # falls pywebview Qt nimmt
        os.environ.setdefault("MOZ_ENABLE_WAYLAND", "1")


def fenster_zeigen() -> bool:
    """Das Fenster aufmachen. True, wenn es wirklich offen war."""
    webkit_zurechtruecken()
    try:
        import webview
    except ImportError:
        meldung_zeigen("pywebview fehlt - ohne das geht kein Fenster auf.\n"
                       "Unter Linux: python-gobject und webkit2gtk-4.1 installieren.")
        return False

    import bruecke as bruecke_modul
    verbindung = bruecke_modul.Bruecke()

    seite = _oberflaeche()
    if not seite.is_file():
        meldung_zeigen(f"Die Oberfläche fehlt: {seite}")
        return False

    notieren(f"Oberfläche: {seite}")
    if sys.platform == "win32":
        notieren(f"Windows: {webview2_lage()}")

    # Ins Protokoll, nicht nur tun: "das Symbol fehlt" ist sonst wieder eine
    # Frage, die man nur durch Raten beantwortet.
    notieren("Fensterkennung: " + _kennung_setzen())
    # Das Symbol ist eine Nebensache. Geht dabei etwas schief, geht das
    # Fenster trotzdem auf - 1.2.35 hing daran, und ein Programm, das nicht
    # startet, ist schlimmer als eines ohne Bild im Menue.
    if sys.platform not in ("win32", "darwin"):
        try:
            weg = _toten_eintrag_entfernen()
            if weg:
                notieren("Symbol: " + weg)
            sitzt, warum = _symbol_pruefen()
            notieren(f"Symbol: {warum}")
            if not sitzt:
                notieren("Symbol: " + _symbol_nachlegen())
        except Exception as f:                               # noqa: BLE001
            notieren(f"Symbol: übersprungen ({f!r})")

    fenster = webview.create_window(
        TITEL, html=oberflaeche_bauen(), js_api=verbindung,
        width=1280, height=840, min_size=(640, 480),
    )
    # Mit Unterstrich: pywebview laeuft sonst beim Bauen der Methodenliste
    # in das Fenster hinein und von dort in die COM-Objekte von WebView2.
    # Siehe Bruecke.__doc__ - daran hing "reagiert nicht".
    verbindung._fenster = fenster      # fuer die Ordner- und Speichern-Dialoge
    if "--debug" in sys.argv:
        debug_fenster_oeffnen()

    speicher = _datenort() / "webansicht"
    speicher.mkdir(parents=True, exist_ok=True)

    # Das Symbol nur dort mitgeben, wo ein PNG auch eines sein darf. Windows
    # verlangt eine .ico und wirft sonst mitten im Fensterbau
    # "Argument 'picture' must be a picture that can be used as a Icon" - in einem
    # .NET-Thread, der das ganze Programm mitnimmt.
    zusatz = {}
    if sys.platform != "win32":
        symbol = Path(__file__).resolve().parent / "oberflaeche/icon.png"
        if symbol.is_file():
            zusatz["icon"] = str(symbol)

    begonnen = time.monotonic()
    try:
        # private_mode=False: sonst stellt WebKitGTK gar kein localStorage bereit.
        # Ausdruecklich abgeschaltet: pywebview bringt einen kleinen HTTP-Dienst
        # mit und startet ihn, sobald man ihm eine Datei statt fertigem HTML zu
        # laden gibt. Hier wird nie eine Datei geladen, er waere also ohnehin
        # aus - aber "waere ohnehin" ist keine Zusage. So steht es da.
        webview.start(private_mode=False, storage_path=str(speicher),
                      http_server=False, **zusatz)
    except TypeError:
        webview.start(private_mode=False, storage_path=str(speicher), http_server=False)
    dauer = time.monotonic() - begonnen

    if dauer < 2.0:
        # Kam zurueck, ohne dass jemand etwas schliessen konnte: dann ist nie ein
        # Fenster aufgegangen. Ohne diese Pruefung beendet sich das Programm
        # kommentarlos und niemand weiss, warum.
        notieren(f"Das Fenster war nach {dauer:.1f}s schon wieder zu.")
        return False
    notieren(f"Fenster war {dauer:.0f}s offen.")
    return True


DEBUG_SEITE = """<!doctype html><meta charset="utf-8"><title>Debug</title>
<style>
html,body{margin:0;height:100%;background:#141414;color:#d8d8d8;font:13px/1.4 monospace}
#kopf{display:flex;gap:8px;align-items:center;padding:6px 10px;background:#202020;
  border-bottom:1px solid #333}
#kopf span{flex:1;opacity:.6;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
button{background:#333;color:#ddd;border:1px solid #555;border-radius:4px;padding:3px 10px}
#t{margin:0;padding:8px 10px;height:calc(100% - 42px);overflow:auto;white-space:pre-wrap;
  word-break:break-word;box-sizing:border-box}
.f{color:#ff8a80}.e{color:#ffd180}
</style>
<div id="kopf"><b>Notizmappe - Debug</b><span id="ort"></span>
<button id="pause">Pause</button><button id="kopie">Kopieren</button></div>
<pre id="t">wird geholt ...</pre>
<script>
let pause = false, alt = '';
const t = document.getElementById('t');
document.getElementById('pause').onclick = (ev) => {
  pause = !pause; ev.target.textContent = pause ? 'Weiter' : 'Pause';
};
document.getElementById('kopie').onclick = async (ev) => {
  try { await window.pywebview.api.kopieren(t.textContent); ev.target.textContent = 'kopiert'; }
  catch (f) { ev.target.textContent = 'ging nicht'; }
  setTimeout(() => { ev.target.textContent = 'Kopieren'; }, 1500);
};
function zeigen(text) {
  if (text === alt) return;
  alt = text;
  const unten = t.scrollTop + t.clientHeight >= t.scrollHeight - 30;
  t.textContent = '';
  for (const z of text.split('\\n')) {
    const d = document.createElement('div');
    if (/Fehler|Traceback|Exception|FEHL/.test(z)) d.className = 'f';
    else if (/Einf\u00fcgen/.test(z)) d.className = 'e';
    d.textContent = z;
    t.append(d);
  }
  if (unten) t.scrollTop = t.scrollHeight;
}
async function lauf() {
  try {
    if (!pause) {
      const r = await window.pywebview.api.lesen();
      document.getElementById('ort').textContent = r.datei || '';
      zeigen(r.text || '');
    }
  } catch (f) { /* Bruecke noch nicht da */ }
  setTimeout(lauf, 1000);
}
window.addEventListener('pywebviewready', lauf);
</script>"""


class _DebugBruecke:
    """Nur eine Methode: das Protokoll lesen. Mehr braucht das zweite Fenster
    nicht, und es soll auch nicht mehr koennen als die Hauptbruecke."""

    def kopieren(self, text: str) -> bool:
        import bruecke as _b                                 # noqa: PLC0415
        _b.Bruecke().zwischenablage_schreiben(text)
        return True

    def lesen(self) -> dict:
        try:
            alles = PROTOKOLL.read_text(encoding="utf-8", errors="replace")
        except OSError as f:
            return {"datei": str(PROTOKOLL), "text": f"Nicht lesbar: {f}"}
        return {"datei": str(PROTOKOLL),
                "text": "\n".join(alles.rstrip("\n").split("\n")[-400:])}


_debug_fenster = None


def debug_fenster_oeffnen() -> bool:
    """Zweites Fenster, in dem das Protokoll live mitlaeuft.

    Geht vor und nach dem Start des Hauptfensters. Ein zweites Mal gedrueckt,
    kommt kein drittes Fenster, sondern das vorhandene nach vorn.
    """
    global _debug_fenster
    try:
        import webview
        if _debug_fenster is not None:
            try:
                _debug_fenster.show()
                return True
            except Exception:                                # noqa: BLE001
                _debug_fenster = None
        _debug_fenster = webview.create_window(
            "Notizmappe - Debug", html=DEBUG_SEITE, js_api=_DebugBruecke(),
            width=900, height=520, min_size=(420, 240))
        notieren("Debug-Fenster geöffnet")
        return True
    except Exception as f:                                   # noqa: BLE001
        notieren(f"Debug-Fenster ging nicht auf: {f!r}")
        return False


def oeffnen() -> int:
    if os.environ.get("NOTIZMAPPE_OHNE_FENSTER") == "1":
        # Fuer Buildlaeufe: dort gibt es keinen Bildschirm. Nur nachsehen, ob sich
        # alles laden laesst - das Fenster faellt weg.
        import bruecke as bruecke_modul
        b = bruecke_modul.Bruecke()
        e = b.einstellungen()
        print(f"Ohne Fenster. Version {e.get('version')}, Ordner {e.get('ordner')}", flush=True)
        return 0

    if fenster_zeigen():
        return 0

    meldung_zeigen(
        "Das Fenster ließ sich nicht öffnen.\n\n"
        + (webview2_lage() if sys.platform == "win32"
           else "Die Webansicht des Systems steht nicht zur Verfügung.")
        + f"\n\nProtokoll: {PROTOKOLL}"
    )
    return 1


def pruefen() -> int:
    """Sagt, womit das Fenster aufgehen wuerde. Bei "geht nicht" soll man nicht
    raten muessen, woran es liegt."""
    from shutil import which
    print("Notizmappe - was ist fürs Fenster da?\n")

    try:
        import webview
        print(f"  pywebview {getattr(webview, '__version__', '?')}: da")
    except ImportError:
        print("  pywebview: FEHLT (pip install pywebview)")
        webview = None

    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        AESGCM(b"0" * 32)
        print("  cryptography: da  -> die Sperre kann verschlüsseln")
    except Exception as x:                  # noqa: BLE001
        print(f"  cryptography: FEHLT  (pip install cryptography)  [{x}]")

    try:
        from pyOneNote.OneDocument import OneDocment       # noqa: F401
        import cabarchive                                  # noqa: F401
        print("  OneNote-Leser: da  -> .one und .onepkg lassen sich übernehmen")
    except Exception as x:                  # noqa: BLE001
        print(f"  OneNote-Leser: FEHLT  (pip install pyOneNote cabarchive)  [{x}]")

    try:
        import gi
        gi.require_version("Gtk", "3.0")
        print("  PyGObject (gi): da")
        for fassung in ("4.1", "4.0"):
            try:
                gi.require_version("WebKit2", fassung)
                print(f"  WebKit2 {fassung}: da  -> das Fenster geht hiermit auf")
                break
            except ValueError:
                continue
        else:
            print("  WebKit2: FEHLT  (Arch: webkit2gtk-4.1, Debian: gir1.2-webkit2-4.1)")
    except (ImportError, ValueError) as f:
        print(f"  PyGObject (gi): FEHLT  (Arch: python-gobject, Debian: python3-gi)  [{f}]")

    for name, modul in (("PyQt6 WebEngine", "PyQt6.QtWebEngineWidgets"),
                        ("PySide6 WebEngine", "PySide6.QtWebEngineWidgets")):
        try:
            __import__(modul)
            print(f"  {name}: da  -> taugt auch als Fenster")
        except ImportError:
            pass

    if sys.platform.startswith("linux"):
        gesetzt = os.environ.get("WEBKIT_DISABLE_DMABUF_RENDERER")
        print(f"  WEBKIT_DISABLE_DMABUF_RENDERER: {gesetzt or 'wird beim Start auf 1 gesetzt'}"
              f"   (ohne das bricht WebKitGTK mit NVIDIA unter Wayland ab)")
        if unter_wayland():
            print(f"  Sitzung: Wayland ({os.environ['WAYLAND_DISPLAY']}) -> GDK_BACKEND=wayland, "
                  f"kein Umweg über XWayland")
        else:
            print("  Sitzung: kein WAYLAND_DISPLAY gesetzt - es läuft über X11")

    if sys.platform == "win32":
        print(f"  {webview2_lage()}")

    print("\nOhne eine Webansicht geht kein Fenster auf. Es wird dann auch nichts im"
          "\nBrowser geöffnet - dafür gäbe es keine Adresse mehr, das Programm redet"
          "\ndirekt mit seinem Fenster.")
    print(f"\nOberfläche: {_oberflaeche()}  {'da' if _oberflaeche().is_file() else 'FEHLT'}")
    try:
        import bruecke as bruecke_modul
        e = bruecke_modul.Bruecke().einstellungen()
        print(f"Daten:      {e.get('ordner')}  ({e.get('seiten')} Seiten)")
    except Exception as f:
        print(f"Daten:      nicht lesbar ({f})")
    return 0


def update_anstossen() -> int:
    """Update ohne Fenster anstossen - fuer Buildlaeufe und fuer den Fall, dass
    die Oberflaeche nicht mehr aufgeht.

    Die Windows-Fassung ist ohne Konsole gebaut: dort ist sys.stdout leer, und
    ein print() faellt entweder ins Nichts oder bringt das Programm zu Fall.
    Beides sieht von aussen gleich aus - Rueckgabe 1 und keine Zeile Text. Nach
    genau dem habe ich im Buildlauf eine Weile gesucht. Deshalb geht die Antwort
    zuerst ins Protokoll und erst danach, wenn es geht, auf die Ausgabe.
    """
    import json
    import bruecke as bruecke_modul
    import aktualisieren

    try:
        ergebnis = bruecke_modul.Bruecke().update()
    except Exception as f:                      # noqa: BLE001 - nichts soll stumm sterben
        import traceback
        ergebnis = {"fehler": f"{type(f).__name__}: {f}", "spur": traceback.format_exc()}

    zeile = json.dumps(ergebnis, ensure_ascii=False)
    try:
        aktualisieren.PROTOKOLL.parent.mkdir(parents=True, exist_ok=True)
        with aktualisieren.PROTOKOLL.open("a", encoding="utf-8") as f:
            f.write(f"--update: {zeile}\n")
    except OSError:
        pass
    try:
        print(zeile)
    except (AttributeError, ValueError, OSError):
        pass                                    # ohne Konsole gibt es nichts zu drucken
    return 1 if ergebnis.get("fehler") else 0


if __name__ == "__main__":
    if "--pruefen" in sys.argv:
        sys.exit(pruefen())
    if "--update" in sys.argv:
        sys.exit(update_anstossen())
    sys.exit(oeffnen())
