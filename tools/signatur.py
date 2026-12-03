#!/usr/bin/env python3
"""Releases signieren und Signaturen prüfen - Ed25519.

    tools/signatur.py schluessel <datei>     Schlüsselpaar erzeugen
    tools/signatur.py signieren <datei> …    je eine <datei>.sig daneben legen
    tools/signatur.py pruefen <datei> …      Signaturen prüfen (Rückgabe 0/1)

Wozu: bis 1.2.65 prüfte das Update nur eine SHA256-Summe, die am **selben**
Release hing. Das fängt eine kaputte Leitung, aber keinen gefälschten Release:
wer die Datei austauschen kann, tauscht die Summe gleich mit. Und fehlte die
Summe, wurde trotzdem installiert.

Mit der Signatur zählt nicht mehr, woher die Datei kommt, sondern wer sie
unterschrieben hat. Der öffentliche Schlüssel steht fest im Programm
(app/aktualisieren.py), der private liegt als GitHub-Secret und wird nur im
Release-Workflow benutzt.

Der private Schlüssel steht roh (Base64) in der Umgebungsvariablen
SIGNATUR_SCHLUESSEL oder in der Datei, die "signieren --schluessel" bekommt.
Er wird nie ausgegeben - auch nicht in einer Fehlermeldung.
"""
from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)


def _privat_laden(pfad: str | None) -> Ed25519PrivateKey:
    roh = ""
    if pfad:
        roh = Path(pfad).read_text(encoding="utf-8").strip()
    else:
        roh = os.environ.get("SIGNATUR_SCHLUESSEL", "").strip()
    if not roh:
        raise SystemExit("Kein privater Schlüssel: SIGNATUR_SCHLUESSEL setzen "
                         "oder --schluessel <datei> angeben.")
    try:
        daten = base64.b64decode(roh, validate=True)
    except Exception:
        raise SystemExit("Der private Schlüssel ist kein gültiges Base64.")
    if len(daten) != 32:
        raise SystemExit("Der private Schlüssel hat nicht die erwarteten 32 Bytes.")
    return Ed25519PrivateKey.from_private_bytes(daten)


def schluessel_erzeugen(ziel: str) -> None:
    """Ein Paar erzeugen. Der private Teil geht in die Datei, nie auf die Konsole."""
    p = Path(ziel)
    if p.exists():
        raise SystemExit(f"{p} gibt es schon - ein vorhandener Schlüssel wird "
                         "nicht überschrieben.")
    privat = Ed25519PrivateKey.generate()
    roh = privat.private_bytes_raw()
    p.parent.mkdir(parents=True, exist_ok=True)
    # Erst die Rechte, dann der Inhalt: sonst liegt er einen Augenblick lesbar da.
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(base64.b64encode(roh).decode("ascii") + "\n")
    oeffentlich = base64.b64encode(privat.public_key().public_bytes_raw()).decode("ascii")
    print(f"Privater Schlüssel: {p} (0600, nicht ins Repo)")
    print(f"Öffentlicher Schlüssel: {oeffentlich}")


def signieren(dateien: list[str], schluessel: str | None) -> None:
    privat = _privat_laden(schluessel)
    for name in dateien:
        p = Path(name)
        unterschrift = privat.sign(p.read_bytes())
        ziel = p.with_name(p.name + ".sig")
        ziel.write_bytes(base64.b64encode(unterschrift))
        print(f"{ziel.name} geschrieben ({p.stat().st_size} Bytes signiert)")


def pruefen(dateien: list[str], oeffentlich: str) -> int:
    schluessel = Ed25519PublicKey.from_public_bytes(base64.b64decode(oeffentlich))
    schlecht = 0
    for name in dateien:
        p = Path(name)
        sig = p.with_name(p.name + ".sig")
        if not sig.is_file():
            print(f"FEHLT   {sig.name}")
            schlecht += 1
            continue
        try:
            schluessel.verify(base64.b64decode(sig.read_bytes()), p.read_bytes())
            print(f"ok      {p.name}")
        except (InvalidSignature, ValueError):
            print(f"FALSCH  {p.name}")
            schlecht += 1
    return 1 if schlecht else 0


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    befehl, rest = args[0], args[1:]
    schluessel = None
    if "--schluessel" in rest:
        i = rest.index("--schluessel")
        schluessel = rest[i + 1]
        rest = rest[:i] + rest[i + 2:]
    if befehl == "schluessel" and rest:
        schluessel_erzeugen(rest[0])
        return 0
    if befehl == "signieren" and rest:
        signieren(rest, schluessel)
        return 0
    if befehl == "pruefen" and rest:
        # Geprueft wird gegen genau den Schluessel, den auch das Programm
        # benutzt - sonst prueft das Werkzeug etwas anderes als die App.
        import re                                             # noqa: PLC0415
        quelle = (Path(__file__).resolve().parent.parent
                  / "app" / "aktualisieren.py").read_text(encoding="utf-8")
        treffer = re.search(r'SIGNATUR_SCHLUESSEL_OEFFENTLICH = "([A-Za-z0-9+/=]+)"', quelle)
        if not treffer:
            raise SystemExit("In app/aktualisieren.py steht kein oeffentlicher Schluessel.")
        return pruefen(rest, treffer.group(1))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
