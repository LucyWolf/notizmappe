/* Einen Server verwalten - in beiden Fassungen dieselbe Oberfläche.
 *
 * Benutzer, Einladungen, Projekte, Rollen, Mailversand, Datenablage und der
 * Name der Mappe. Das gibt es nur, wenn ein Server da ist: im Browser immer,
 * im Fenster, sobald es mit einem verbunden ist.
 *
 * Die Datei lag bis 1.2.28 in shim.js und damit nur im Browser. Wer vom
 * Fenster aus an seinem Server etwas einstellen wollte, musste ihn im
 * Browser aufmachen. Nachbauen wäre die falsche Antwort gewesen - zwei
 * Oberflächen für dieselbe Sache laufen auseinander, sobald eine von beiden
 * angefasst wird. Also liegt sie jetzt hier, bei der übrigen Oberfläche, und
 * beide Fassungen laden dieselbe Datei.
 *
 * Der einzige Unterschied ist der Weg zum Server:
 *
 *   Browser   fetch() auf denselben Rechner, mit dem Sitzungs-Keks.
 *             shim.js legt den Weg unter window.NOTIZMAPPE_HOL ab.
 *   Fenster   über die Brücke: bruecke.server_seite() -> ferne.serverseite().
 *             Dort liegt der Keks, nicht im Fenster. Welche Wege gehen,
 *             steht in ferne.SERVERSEITEN - eine feste Liste, kein
 *             Durchreichen beliebiger Adressen.
 *
 * Geladen wird die Datei **nach** mappe.js: sie benutzt deren api() und
 * melden(). shim.js dagegen wird davor geladen (der Stellvertreter für
 * window.pywebview muss stehen, bevor mappe.js ihn sucht) - deshalb steht
 * hier nichts, was shim.js bräuchte, und hier oben nichts, was erst später
 * entsteht.
 */
(function () {
  'use strict';

  /* Eigene kleine Helfer statt der aus mappe.js: diese Datei soll auch dann
     noch aufgehen, wenn dort etwas umbenannt wird. Es sind vier Zeilen. */
  function el(art, eigenschaften, kinder) {
    const k = document.createElement(art);
    Object.assign(k, eigenschaften || {});
    for (const kind of kinder || []) k.append(kind);
    return k;
  }

  /* Ein Feld mit Namen davor - dieselbe Zeilenform wie im Mailversand.
     Namenlose Kästchen nebeneinander raten sich schlecht. */
  function beschriftet(text, feld) {
    return el('p', { className: 'zeile2' }, [el('span', { textContent: text }), feld]);
  }

  /* Eine Meldung in der Verwaltung - nicht in der Statuszeile: wer hier
     etwas einstellt, schaut hierher. */
  function sagen(text) {
    const p = document.getElementById('v-meldung');
    if (p) p.textContent = text;
  }

  /* Der Weg zum Server. Im Browser legt shim.js ihn hin; im Fenster geht es
     über die Brücke, und ein Aufruf mit Rumpf ist ein POST - genau wie dort. */
  async function hol(weg, rumpf) {
    if (typeof window.NOTIZMAPPE_HOL === 'function') return window.NOTIZMAPPE_HOL(weg, rumpf);
    if (typeof window.serverHol !== 'function') throw new Error('Kein Server verbunden');
    return window.serverHol(rumpf ? 'POST' : 'GET', weg, rumpf || {});
  }

  /* An welchem Server wird hier eigentlich etwas eingestellt?
     Im Browser ist das der, von dem die Seite kommt; im Fenster der, an dem
     es angemeldet ist. Dass beides nicht dasselbe sein muss, war nirgends zu
     sehen: wer zwei Container laufen hat, stellt im Fenster den einen ein und
     schaut im Browser auf den anderen - und haelt das Speichern fuer kaputt.
     Deshalb steht die Adresse jetzt da, wo das Ergebnis gemeldet wird. */
  let serverAdresse = '';

  async function welcherServer() {
    if (serverAdresse) return serverAdresse;
    if (typeof window.NOTIZMAPPE_HOL === 'function') {
      serverAdresse = window.location.origin;
      return serverAdresse;
    }
    try {
      const f = await api('/api/ferne');
      serverAdresse = (f && f.adresse) || '';
    } catch (f) { serverAdresse = ''; }
    return serverAdresse;
  }

  /* --- Zwei Schritte beim Anmelden ---------------------------------------
   *
   * Stand bis 1.2.52 in shim.js und damit nur im Browser - im Fenster blieb
   * der Kasten leer. Jetzt hier, bei der übrigen Verwaltung, aus demselben
   * Grund wie damals der Mailversand: zwei Oberflächen für dieselbe Sache
   * laufen auseinander, sobald eine angefasst wird.
   *
   * Der Ablauf beim Einrichten der App ist absichtlich dreistufig: QR zeigen,
   * Notfallcodes zeigen, und erst einschalten, wenn ein Code stimmt. Wer sein
   * Geheimnis nie in die App bekommen hat, sperrt sich sonst selbst aus - und
   * die Notfallcodes muss man gesehen haben, bevor man sie braucht.
   *
   * Daneben der Code per Mail: eigener Schalter, unabhängig. Beides zusammen
   * geht; dann zählt beim Anmelden, was man gerade zur Hand hat.
   */
  let zweiVorbereitet = null;

  async function zweiLaden() {
    // Ältere Serverfassungen legen die Oberfläche selbst hin. Dann die
    // nehmen, sonst stünde der Kasten zweimal da.
    if (typeof window.NOTIZMAPPE_ZWEI_LADEN === 'function') {
      window.NOTIZMAPPE_ZWEI_LADEN();
      return;
    }
    const wo = document.getElementById('v-zwei');
    if (!wo) return;
    let d;
    try { d = await hol('/zwei-schritte'); } catch (f) { return; }
    wo.textContent = '';
    if (zweiVorbereitet) { zweiEinrichtenZeigen(wo); return; }

    wo.append(el('p', { className: 'zeile2' }, [
      el('span', { textContent: 'Code aus einer App' }),
      el('span', { textContent: d.an ? `an · ${d.codes_uebrig} Notfallcodes übrig` : 'aus' }),
    ]));
    const knopf = el('button', { type: 'button',
      textContent: d.an ? 'Abschalten' : 'Einrichten' });
    knopf.addEventListener('click', async () => {
      if (d.an) {
        if (!confirm('Code aus der App abschalten?')) return;
        try { await hol('/zwei-schritte', { was: 'aus' }); zweiLaden(); verwaltungLaden(); }
        catch (f) { sagen(f.message); }
        return;
      }
      try {
        zweiVorbereitet = await hol('/zwei-schritte', { was: 'vorbereiten' });
        zweiLaden();
      } catch (f) { sagen(f.message); }
    });
    wo.append(el('p', { className: 'knoepfe' }, [knopf]));
    if (!d.an) {
      wo.append(el('p', { className: 'hinweis', textContent:
        'Zusätzlich zum Passwort ein Code aus einer Authenticator-App. '
        + 'Beim Einrichten bekommst du Notfallcodes für den Fall, dass das Telefon weg ist.' }));
    }

    // Der zweite Weg. Ohne Adresse im Profil kommt der Code nirgends an -
    // dann steht hier, was fehlt, statt eines Schalters, der nichts tut.
    const mail = el('input', { type: 'checkbox', id: 'v-zweimail', checked: !!d.mail });
    mail.disabled = !d.mail_moeglich && !d.mail;
    mail.addEventListener('change', async () => {
      try {
        await hol('/zwei-schritte', { was: 'mail', an: mail.checked });
        sagen(mail.checked
          ? 'Beim Anmelden kommt ab jetzt ein Code per Mail - zusätzlich zum Passwort.'
          : 'Der Code per Mail ist aus.');
        zweiLaden(); verwaltungLaden();
      } catch (f) { sagen(f.message); mail.checked = !mail.checked; }
    });
    wo.append(el('p', { className: 'zeile2' }, [
      el('span', { textContent: 'Code per Mail' }), mail,
    ]));
    wo.append(el('p', { className: 'hinweis', textContent: d.mail_moeglich
      ? 'Der Code geht an die Adresse aus deinem Profil und gilt zehn Minuten. '
        + 'Bequemer als die App, aber schwächer: wer dein Postfach hat, kommt hinein.'
      : 'Dafür fehlt die Mailadresse im Profil - ohne sie käme der Code nirgends an.' }));
  }

  function zweiEinrichtenZeigen(wo) {
    const v = zweiVorbereitet;
    const qr = el('div', { className: 'qrkasten' });
    qr.innerHTML = v.qr;                     // kommt vom eigenen Server, kein fremder Inhalt

    const codefeld = el('input', { type: 'text', placeholder: '123456',
                                   inputMode: 'numeric', autocomplete: 'one-time-code' });
    const fertig = el('button', { type: 'button', textContent: 'Einschalten' });
    fertig.addEventListener('click', async () => {
      try {
        await hol('/zwei-schritte', { was: 'einschalten', code: codefeld.value });
        zweiVorbereitet = null;
        sagen('Zwei Schritte sind an. Beim nächsten Anmelden fragt er nach dem Code.');
        zweiLaden();
        verwaltungLaden();
      } catch (f) { sagen(f.message); }
    });
    const abbrechen = el('button', { type: 'button', textContent: 'Abbrechen' });
    abbrechen.addEventListener('click', () => { zweiVorbereitet = null; zweiLaden(); });

    const codes = el('div', { className: 'notfallcodes' });
    for (const c of v.codes) codes.append(el('code', { textContent: c }));
    const kopieren = el('button', { type: 'button', textContent: 'Codes kopieren' });
    kopieren.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(v.codes.join('\n'));
        sagen('Notfallcodes kopiert - sicher ablegen, nicht neben dem Passwort.');
      } catch (f) { sagen('Bitte abschreiben - die Zwischenablage ging nicht.'); }
    });

    wo.append(
      el('h4', { textContent: '1. In der App einlesen' }),
      qr,
      el('p', { className: 'hinweis', textContent:
        'Geht die Kamera nicht, trag dieses Geheimnis von Hand ein:' }),
      el('code', { className: 'geheimnis', textContent: v.geheim }),
      el('h4', { textContent: '2. Notfallcodes aufschreiben' }),
      el('p', { className: 'hinweis', textContent:
        'Jeder gilt genau einmal. Sie sind der Weg hinein, wenn das Telefon weg ist - '
        + 'und sie werden danach nie wieder angezeigt.' }),
      codes,
      el('p', { className: 'knoepfe' }, [kopieren]),
      el('h4', { textContent: '3. Mit einem Code aus der App bestätigen' }),
      el('p', { className: 'hinweis', textContent:
        'Erst damit wird eingeschaltet - so steht fest, dass die App wirklich funktioniert.' }),
      el('p', { className: 'ordnerzeile' }, [codefeld, fertig, abbrechen]),
    );
  }

  /* Die Bereichswahl oben im Band gibt es nur im Browser - im Fenster ist
     der Datenordner der Bereich. Ein neu angelegtes Projekt gehoert aber
     sofort in die Liste, sonst muesste man neu laden. */
  function bereicheFrischen() {
    if (typeof window.NOTIZMAPPE_BEREICHE === 'function') window.NOTIZMAPPE_BEREICHE();
  }

  /* Die Systemseite der Einstellungen. Hieß bis 1.2.0 "konto"; der Schlüssel
     ist "server" geblieben, umbenannt wurde nur die Beschriftung. */
  function systemseite() {
    return document.querySelector('.dateiseite[data-punkt="server"]');
  }

  let verwaltungStand = null;

  async function verwaltungLaden() {
    const abschnitt = document.getElementById('serververwaltung');
    if (!abschnitt) return;
    let d;
    try { d = await hol('/verwaltung'); } catch (f) { sagen(f.message); return; }
    verwaltungStand = d;
    abschnitt.hidden = false;           // "Zwei Schritte" geht jeden etwas an
    for (const id of ['v-benutzer', 'v-rollen', 'v-einladungen']) {
      const k = document.getElementById(id);
      if (k) k.hidden = !d.darf;
    }
    for (const h of abschnitt.querySelectorAll('h3')) {
      const nurVerwalter = ['Benutzer und Rollen', 'Einladen', 'Was die Rollen bedeuten',
                            'Name dieser Mappe']
        .indexOf(h.textContent) >= 0;
      h.hidden = nurVerwalter && !d.darf;
      // Seit die Verwaltung in Reiter zerlegt ist, haengt an jeder
      // Ueberschrift ein ganzer Unterabschnitt. Nur die Ueberschrift zu
      // verstecken liess die Eingabefelder darunter stehen - fuer jemanden,
      // der sie gar nicht benutzen darf.
      const teil = h.parentElement;
      if (teil && teil !== abschnitt && teil.tagName === 'SECTION') {
        teil.hidden = nurVerwalter && !d.darf;
      }
    }
    // Erst hier steht fest, welche Abschnitte sichtbar sind - und nur die
    // bekommen einen Reiter. Die Leiste entsteht in alles() schon vorher,
    // als die Verwaltung noch versteckt war: nach dem Neuladen fehlten
    // deshalb Name, Benutzer, Zwei Schritte, Einladen, Projekte und Rollen,
    // und sie kamen erst wieder, wenn ein Klick die Leiste neu baute.
    optionenReiterBauen();
    const wie = document.getElementById('v-mappe');
    if (wie && document.activeElement !== wie) {
      wie.value = d.mappe || '';
      // Leeres Feld heisst nicht "kein Name", sondern "der Standard" - und
      // der steht dann blass im Feld, damit man weiss, was drinsteht.
      wie.placeholder = d.mappe_jetzt || 'z. B. Servermappe';
    }
    zweiLaden();
    zeichneProjekte(d);
    if (!d.darf) return;            // Projekte darf man auch ohne Benutzerverwaltung sehen
    zeichneBenutzer(d);
    zeichneEinladungen(d);
    zeichneRollen(d);
  }

  function zeichneBenutzer(d) {
    const wo = document.getElementById('v-benutzer');
    wo.textContent = '';
    for (const b of d.benutzer) {
      const auswahl = el('select', { title: 'Rolle' });
      for (const r of d.rollen) {
        auswahl.append(el('option', { value: r.name, textContent: r.name, selected: r.name === b.rolle }));
      }
      auswahl.addEventListener('change', async () => {
        try {
          await hol('/verwaltung/benutzer', { was: 'rolle', name: b.name, rolle: auswahl.value });
          sagen(`${b.name} ist jetzt „${auswahl.value}“.`);
          verwaltungLaden();
        } catch (f) { sagen(f.message); verwaltungLaden(); }
      });
      const raus = el('button', { type: 'button', textContent: 'Entfernen' });
      raus.addEventListener('click', async () => {
        if (!confirm(`Zugang „${b.name}“ entfernen? Die Notizen bleiben liegen.`)) return;
        try {
          await hol('/verwaltung/benutzer', { was: 'entfernen', name: b.name });
          sagen(`Zugang ${b.name} entfernt. Die Notizen liegen weiter im Datenordner.`);
          verwaltungLaden();
        } catch (f) { sagen(f.message); }
      });
      const neuespw = el('button', { type: 'button', textContent: 'Passwort setzen' });
      neuespw.addEventListener('click', async () => {
        const pw = prompt(`Neues Passwort für ${b.name} (mind. 8 Zeichen):`);
        if (!pw) return;
        try {
          await hol('/verwaltung/benutzer', { was: 'passwort', name: b.name, passwort: pw });
          sagen(`Passwort für ${b.name} gesetzt - offene Sitzungen enden damit.`);
        } catch (f) { sagen(f.message); }
      });
      wo.append(el('p', { className: 'zeile2' }, [
        el('span', { textContent: b.name + (b.name === d.ich ? ' (du)' : '')
          + (b.zuletzt ? ' · zuletzt ' + b.zuletzt : ' · noch nie angemeldet') }),
        el('span', {}, [auswahl, neuespw, ...(b.name === d.ich ? [] : [raus])]),
      ]));
    }
  }

  function zeichneEinladungen(d) {
    const wo = document.getElementById('v-einladungen');
    if (!wo) return;
    wo.textContent = '';
    for (const e of d.einladungen || []) {
      const rest = Math.max(0, Math.round(e.bis - Date.now() / 1000));
      const weg = el('button', { type: 'button', textContent: 'zurücknehmen' });
      weg.addEventListener('click', async () => {
        try {
          await hol('/verwaltung/einladung', { was: 'zuruecknehmen', marke: e.marke });
          verwaltungLaden();
        } catch (f) { sagen(f.message); }
      });
      wo.append(el('p', { className: 'zeile2' }, [
        el('span', { textContent: `${e.rolle}${e.projekt ? ' · ' + e.projekt : ''} — `
          + `noch ${Math.floor(rest / 60)}:${String(rest % 60).padStart(2, '0')}` }),
        el('span', {}, [weg]),
      ]));
    }
  }

  function zeichneProjekte(d) {
    const wo = document.getElementById('v-projekte');
    if (!wo) return;
    wo.textContent = '';
    for (const pr of d.projekte || []) {
      const meins = pr.mitglieder[d.ich];
      const darf = d.darf_projekte || meins === 'verwalten';
      const zeilen = Object.entries(pr.mitglieder).map(([wer, recht]) => {
        const auswahl = el('select', {});
        for (const r of d.projektrechte) {
          auswahl.append(el('option', { value: r, textContent: r, selected: r === recht }));
        }
        auswahl.disabled = !darf;
        auswahl.addEventListener('change', async () => {
          try {
            await hol('/verwaltung/projekt', { was: 'mitglied', projekt: pr.name,
                                               benutzer: wer, recht: auswahl.value });
            verwaltungLaden();
          } catch (f) { sagen(f.message); verwaltungLaden(); }
        });
        const raus = el('button', { type: 'button', textContent: 'raus' });
        raus.disabled = !darf;
        raus.addEventListener('click', async () => {
          try {
            await hol('/verwaltung/projekt', { was: 'mitglied-raus', projekt: pr.name, benutzer: wer });
            verwaltungLaden();
          } catch (f) { sagen(f.message); }
        });
        return el('p', { className: 'zeile2' }, [
          el('span', { textContent: wer }), el('span', {}, [auswahl, raus])]);
      });

      const dazu = el('select', {});
      for (const b of d.benutzer || []) {
        if (!(b.name in pr.mitglieder)) dazu.append(el('option', { value: b.name, textContent: b.name }));
      }
      const dazuRecht = el('select', {});
      for (const r of d.projektrechte) dazuRecht.append(el('option', { value: r, textContent: r }));
      const dazuKnopf = el('button', { type: 'button', textContent: 'dazunehmen' });
      dazuKnopf.disabled = !darf;
      dazuKnopf.addEventListener('click', async () => {
        try {
          await hol('/verwaltung/projekt', { was: 'mitglied', projekt: pr.name,
                                             benutzer: dazu.value, recht: dazuRecht.value });
          verwaltungLaden();
        } catch (f) { sagen(f.message); }
      });
      const weg = el('button', { type: 'button', textContent: 'Projekt entfernen' });
      weg.disabled = !darf;
      weg.addEventListener('click', async () => {
        if (!confirm(`Projekt „${pr.name}" entfernen? Die Notizen darin bleiben liegen.`)) return;
        try {
          await hol('/verwaltung/projekt', { was: 'entfernen', projekt: pr.name });
          verwaltungLaden();
        } catch (f) { sagen(f.message); }
      });
      wo.append(el('div', { className: 'rollenkasten' }, [
        el('strong', { textContent: pr.name + (meins ? ` — du: ${meins}` : '') }),
        ...zeilen,
        el('p', { className: 'ordnerzeile' }, [dazu, dazuRecht, dazuKnopf]),
        el('p', { className: 'knoepfe' }, [weg]),
      ]));
    }
  }

  function zeichneRollen(d) {
    // Keine Haken zum Selberbauen mehr: es gibt drei Rollen, und hier steht
    // nur, wofür sie da sind. Wer feiner steuern will, wer was darf, stellt
    // das im Projekt ein - dort gehört es hin.
    const wo = document.getElementById('v-rollen');
    if (!wo) return;
    wo.textContent = '';
    for (const r of d.rollen || []) {
      wo.append(el('p', { className: 'zeile2' }, [
        el('strong', { textContent: r.name }),
        el('span', { className: 'rollenwozu', textContent: r.erklaerung }),
      ]));
    }
  }

  /* Die Server-Einstellungen haben seit 1.2.65 eine eigene Seite.
     Vorher standen sie in derselben Tafel wie "Daten", "Schriften" und
     "Fenster" - und das sind Einstellungen dieses Rechners, die mit dem
     Server nichts zu tun haben. Wer den Ordner des Fensters sucht, will
     nicht durch Rollen und Einladungen blaettern, und umgekehrt.

     Die alte Tafel bleibt die Ausweichstelle: eine aeltere index.html (der
     Browser laedt sie vom Server, das Fenster bringt seine mit) hat die
     neue Seite noch nicht, und dann soll die Verwaltung trotzdem irgendwo
     stehen statt zu verschwinden. */
  function optionentafel() {
    const eigene = document.querySelector('.dateiseite[data-punkt="serveroptionen"] .tafel');
    if (eigene) return eigene;
    const seite = document.querySelector('.dateiseite[data-punkt="optionen"]');
    if (!seite) return null;
    return seite.querySelector('#einstellungen .tafel') || seite;
  }

  /* Eigene Abschnitte kommen vor die der Oberflaeche: was nur dieser Server
     kann, soll vor Daten, Schriften und Fenster stehen. */
  function optionAnhaengen(abschnitt) {
    const tafel = optionentafel();
    if (!tafel) return null;
    abschnitt.dataset.eigen = 'ja';
    const fremd = Array.from(tafel.children).find(
      (k) => k.tagName === 'SECTION' && !k.dataset.eigen);
    tafel.insertBefore(abschnitt, fremd || null);
    return abschnitt;
  }

  /* --------------------------------------------- Reiter in den Einstellungen

     Alles in einer Spalte war ein Band von zwei Metern: Benutzer, zwei
     Schritte, Einladen, Projekte, Rollen, Mailversand, Daten, Schriften,
     Fenster - und dazwischen die Hinweise, warum etwas am Server nicht geht.
     Jetzt steht oben eine Reiterleiste und darunter genau ein Abschnitt.

     Zugedeckt wird mit einer eigenen Klasse, nicht mit hidden. hidden setzen
     hier mehrere Stellen aus eigenem Grund - die Verwaltung erst, wenn die
     Rechte da sind, "Mit einem Server verbinden" ueberhaupt nicht. Wer hidden
     traegt, bekommt keinen Reiter; wer einen bekommt, wird mit der Klasse
     zugedeckt. So treten sich die beiden nicht gegenseitig weg. */
  const REITER_WEG = 'reiterzu';
  const REITER_MERK = 'notizmappe.optionenreiter';
  // Die Ueberschriften sind Saetze, Reiter muessen kurz sein.
  const REITERNAMEN = {
    'Benutzer und Rollen': 'Benutzer',
    'Zwei Schritte beim Anmelden': 'Zwei Schritte',
    'Was die Rollen bedeuten': 'Rollen',
    'Aus OneNote übernehmen': 'OneNote',
    'Mit einem Server verbinden': 'Server',
    'Name dieser Mappe': 'Name',
    'Eigene Speicher': 'Speicher',
  };
  let offenerReiter = null;
  try { offenerReiter = localStorage.getItem(REITER_MERK); } catch (f) { /* ohne eben nicht */ }

  /* Einen langen Abschnitt an seinen Ueberschriften zerlegen, damit jedes
     Thema einen eigenen Reiter bekommen kann. Was vor der ersten Ueberschrift
     steht, bleibt stehen - es gehoert zu keinem Thema. */
  function nachH3Teilen(abschnitt) {
    const kinder = Array.from(abschnitt.children);
    if (!kinder.some((k) => k.tagName === 'H3')) return;
    let teil = null;
    for (const kind of kinder) {
      if (kind.tagName === 'H3') {
        kind.style.marginTop = '';        // der Abstand kam vom langen Band
        teil = el('section', {});
        abschnitt.append(teil);
      }
      if (teil) teil.append(kind);
    }
  }

  /* Ein Blatt ist, was einen Reiter bekommt: ein Abschnitt mit Ueberschrift.
     Stecken in einem Abschnitt weitere, zaehlen die inneren - so bleibt
     #serververwaltung als Ganzes abschaltbar und liefert trotzdem fuenf
     Reiter. */
  function reiterblaetter(tafel) {
    const blaetter = [];
    for (const aussen of Array.from(tafel.children)) {
      if (aussen.tagName !== 'SECTION' || aussen.hidden) continue;
      const innen = Array.from(aussen.children).filter((k) => k.tagName === 'SECTION');
      if (innen.length) {
        for (const i of innen) if (!i.hidden && i.querySelector('h3')) blaetter.push(i);
      } else if (aussen.querySelector('h3')) {
        blaetter.push(aussen);
      }
    }
    return blaetter;
  }

  function optionenReiterBauen() {
    const tafel = optionentafel();
    if (!tafel) return;
    const blaetter = reiterblaetter(tafel);
    // Erst alles aufdecken: was gerade keinen Reiter hat - weil es hidden
    // traegt oder weil ein Abschnitt zerlegt wurde -, darf nicht von einer
    // alten Runde zugedeckt bleiben.
    for (const s of tafel.querySelectorAll('section')) s.classList.remove(REITER_WEG);

    let leiste = document.getElementById('optionenreiter');
    if (!leiste) {
      leiste = el('div', { id: 'optionenreiter' });
      leiste.setAttribute('role', 'tablist');
      tafel.insertBefore(leiste, tafel.children[0] || null);
    }
    leiste.textContent = '';
    leiste.hidden = blaetter.length < 2;
    if (!blaetter.length) return;

    const wie = (s) => s.querySelector('h3').textContent.trim();
    if (!blaetter.some((s) => wie(s) === offenerReiter)) offenerReiter = wie(blaetter[0]);

    for (const blatt of blaetter) {
      const schluessel = wie(blatt);
      const auf = schluessel === offenerReiter;
      if (!auf) blatt.classList.add(REITER_WEG);
      const knopf = el('button', { type: 'button',
                                   textContent: REITERNAMEN[schluessel] || schluessel });
      knopf.setAttribute('role', 'tab');
      knopf.setAttribute('aria-selected', auf ? 'true' : 'false');
      knopf.addEventListener('click', function () {
        offenerReiter = schluessel;
        try { localStorage.setItem(REITER_MERK, schluessel); } catch (f) { /* egal */ }
        optionenReiterBauen();
      });
      leiste.append(knopf);
    }
  }

  function ablageBauen() {
    const seite = systemseite();
    if (!seite || document.getElementById('ablageteil')) return;

    const art = el('select', { id: 'ablage-art' });
    for (const [wert, text] of [['lokal', 'Im Docker-Volume (Standard)'],
                                ['ordner', 'Ordner auf diesem Rechner'],
                                ['smb', 'SMB-Freigabe (NAS, Windows)'],
                                ['nfs', 'NFS-Freigabe']]) {
      art.append(el('option', { value: wert, textContent: text }));
    }
    const wirt = el('input', { type: 'text', id: 'ablage-wirt', placeholder: 'nas.fritz.box' });
    const freigabe = el('input', { type: 'text', id: 'ablage-freigabe', placeholder: 'notizmappe' });
    const pfad = el('input', { type: 'text', id: 'ablage-pfad', placeholder: '/volume1/notizmappe' });
    const benutzer = el('input', { type: 'text', id: 'ablage-benutzer',
                                   placeholder: 'Benutzer auf der NAS', autocapitalize: 'none' });
    const passwort = el('input', { type: 'password', id: 'ablage-passwort',
                                   placeholder: 'Passwort' });
    const sichern = el('button', { type: 'button', textContent: 'Speichern' });
    const stand = el('p', { id: 'ablage-stand', className: 'zeile2' });
    const hinweis = el('p', { id: 'ablage-hinweis', className: 'hinweis' });

    const zeileSmb = el('p', { className: 'ordnerzeile', id: 'ablage-smb' },
                        [freigabe, benutzer, passwort]);
    // Wer eine Freigabe hat, auf der schon anderes liegt, will seine Notizen
    // in einem Unterordner und nicht mitten hinein.
    const unter = el('input', { type: 'text', id: 'ablage-unter',
                                placeholder: 'Unterordner (optional), z. B. notizmappe' });
    const zeileUnter = el('p', { className: 'ordnerzeile', id: 'ablage-unterzeile' }, [unter]);
    const zeileNfs = el('p', { className: 'ordnerzeile', id: 'ablage-nfs' }, [pfad]);

    // Eigener Weg, weil er ohne Sonderrechte auskommt: hier wird nichts
    // eingehängt, der Server schreibt beim nächsten Start einfach dorthin.
    const ordner = el('input', { type: 'text', id: 'ablage-ordner',
                                 placeholder: '/platten/notizen' });
    const ordnerPruefen = el('button', { type: 'button', textContent: 'Ordner prüfen' });
    ordnerPruefen.addEventListener('click', async () => {
      hinweis.textContent = 'wird geprüft …';
      try {
        const d = await hol('/ablage/pruefen', { pfad: ordner.value });
        hinweis.textContent = d.text;
      } catch (f) { hinweis.textContent = f.message; }
    });
    const zeileOrdner = el('p', { className: 'ordnerzeile', id: 'ablage-ordnerzeile' },
                           [ordner, ordnerPruefen]);

    function zeigen() {
      const a = art.value;
      wirt.hidden = a === 'lokal' || a === 'ordner';
      zeileSmb.hidden = a !== 'smb';
      zeileNfs.hidden = a !== 'nfs';
      zeileOrdner.hidden = a !== 'ordner';
      zeileUnter.hidden = a === 'lokal';
    }
    art.addEventListener('change', zeigen);

    sichern.addEventListener('click', async () => {
      hinweis.textContent = 'wird gespeichert …';
      try {
        const d = await hol('/ablage', {
          art: art.value, wirt: wirt.value, freigabe: freigabe.value,
          pfad: art.value === 'ordner' ? ordner.value : pfad.value,
          unterordner: unter.value,
          benutzer: benutzer.value, passwort: passwort.value,
        });
        passwort.value = '';
        hinweis.textContent = d.hinweis || '';
        standZeigen(d);
      } catch (f) { hinweis.textContent = f.message; }
    });

    const teil = el('section', { id: 'ablageteil' }, [
      el('h3', { textContent: 'Wo die Notizen liegen' }),
      stand,
      el('p', { className: 'ordnerzeile' }, [art, wirt]),
      zeileSmb, zeileNfs, zeileOrdner, zeileUnter,
      el('p', { className: 'knoepfe' }, [sichern]),
      hinweis,
      el('p', { className: 'hinweis', textContent:
        'Eingehängt wird beim Start des Containers, nicht sofort - der laufende '
        + 'Server hat die Rechte dafür abgelegt. Nach dem Speichern also '
        + 'docker compose restart notizmappe.' }),
    ]);
    seite.append(teil);
    zeigen();
    ablageLaden();
  }

  function standZeigen(d) {
    const stand = document.getElementById('ablage-stand');
    if (!stand) return;
    stand.textContent = '';
    let text;
    if (d.art === 'lokal') text = 'im Volume ' + d.ziel;
    else if (d.art === 'ordner') text = d.eingehaengt ? d.pfad
                                                      : `${d.pfad} eingestellt, noch nicht aktiv`;
    else if (d.eingehaengt) text = `${d.wirt} ist eingehängt auf ${d.ziel}`;
    else text = `${d.wirt} eingestellt, aber nicht eingehängt`;
    stand.append(el('span', { textContent: 'Gerade' }),
                 el('code', { textContent: text }));
    const h = document.getElementById('ablage-hinweis');
    if (h && d.meldung && !d.eingehaengt && d.art !== 'lokal') h.textContent = d.meldung;
  }

  async function ablageLaden() {
    let d;
    try { d = await hol('/ablage'); } catch (f) { return; }
    const art = document.getElementById('ablage-art');
    if (!art) return;
    art.value = d.art || 'lokal';
    for (const [id, wert] of [['ablage-wirt', d.wirt], ['ablage-freigabe', d.freigabe],
                              ['ablage-pfad', d.art === 'nfs' ? d.pfad : ''],
                              ['ablage-ordner', d.art === 'ordner' ? d.pfad : ''],
                              ['ablage-unter', d.unterordner],
                              ['ablage-benutzer', d.benutzer]]) {
      const k = document.getElementById(id);
      if (k && wert) k.value = wert;
    }
    art.dispatchEvent(new Event('change'));
    standZeigen(d);
  }

  /* --------------------------------------------- Eigene Speicher (NAS)

     Jeder richtet seinen Speicher selbst ein - nicht der Verwalter. Ohne
     Einrichtung bleibt alles im Standardordner am Server. Ein verbundener
     Speicher steht als eigener Abschnitt in der Leiste; hinueber kommt man
     per Ziehen, oder hier mit "alles uebertragen".

     Seit 1.2.63 auch im Fenster. Vorher stand hier "nur im Browser": das
     Fenster zeigte die Speicher nicht in seiner Leiste, und ein Knopf, dessen
     Wirkung man nicht sieht, waere schlimmer als keiner gewesen. Gefehlt hat
     aber nur die Ansage an den Server - das Zeichnen der Leiste steht laengst
     in mappe.js (baumQuellen) und damit in beiden Fassungen. Das Fenster
     schickt den Kopf jetzt mit (ferne.ruf), also bekommt es dieselbe Leiste. */
  // Die Arten, die sich verbinden lassen - je Art die Felder, die sie braucht.
  const SPEICHERARTEN = [
    ['smb', 'NAS / Windows-Freigabe (SMB)'],
    ['webdav', 'Nextcloud / WebDAV'],
    ['sftp', 'SFTP (SSH)'],
  ];

  function speicherBauen() {
    if (!serverDa()) return;            // ortlich gibt es keine Serverspeicher
    if (document.getElementById('speicherteil')) return;

    const liste = el('div', { id: 'speicher-liste' });
    const standard = el('p', { id: 'speicher-standard', className: 'zeile2' });
    const hinweis = el('p', { id: 'speicher-hinweis', className: 'hinweis' });
    const feld = (id, platz, mehr) => el('input', Object.assign(
      { type: 'text', id, placeholder: platz, autocapitalize: 'none', autocomplete: 'off' }, mehr || {}));

    const art = el('select', { id: 'speicher-art' });
    for (const [wert, text] of SPEICHERARTEN) art.append(el('option', { value: wert, textContent: text }));
    const name = feld('speicher-name', 'Name in der Leiste', { maxLength: 40 });
    const wirt = feld('speicher-wirt', 'NAS: Name oder IP, z. B. 192.168.178.20');
    const freigabe = feld('speicher-freigabe', 'Freigabe, z. B. home');
    const adresse = feld('speicher-adresse', 'https://cloud.example.de/remote.php/dav/files/BENUTZER/');
    const anbieter = el('label', { className: 'haken' }, [
      el('input', { type: 'checkbox', id: 'speicher-nextcloud', checked: true }),
      el('span', { textContent: ' Nextcloud' })]);
    const port = feld('speicher-port', 'Port', { value: '22', maxLength: 5, size: 6 });
    const unter = feld('speicher-unter', 'Ordner darin', { value: 'Notizmappe' });
    const benutzer = feld('speicher-benutzer', 'Benutzer');
    const passwort = el('input', { type: 'password', id: 'speicher-passwort', placeholder: 'Passwort',
                                   autocomplete: 'new-password' });
    const verbinden = el('button', { type: 'button', textContent: 'Verbinden' });
    const abbrechen = el('button', { type: 'button', textContent: 'Abbrechen' });

    const zeileSmb = el('p', { className: 'ordnerzeile' }, [wirt, freigabe]);
    const zeileDav = el('p', { className: 'ordnerzeile' }, [adresse, anbieter]);
    // Der Rechner bei SFTP ist dasselbe Feld wie bei SMB (zeileSmb) - zwei
    // Felder fuer dasselbe waeren beim Umschalten zweimal auszufuellen.
    const zeileSftp = el('p', { className: 'ordnerzeile' }, [port]);
    const hilfe = el('p', { className: 'hinweis', id: 'speicher-arthilfe' });

    function artZeigen() {
      const a = art.value;
      zeileSmb.hidden = a !== 'smb' && a !== 'sftp';
      freigabe.hidden = a !== 'smb';
      wirt.placeholder = a === 'sftp' ? 'Rechner: Name oder IP' : 'NAS: Name oder IP, z. B. 192.168.178.20';
      zeileDav.hidden = a !== 'webdav';
      zeileSftp.hidden = a !== 'sftp';
      hilfe.textContent = {
        smb: 'Die Freigabe so, wie sie im Dateimanager heißt (\\\\NAS\\Freigabe → Freigabe).',
        webdav: 'Nextcloud: Einstellungen unten links → WebDAV zeigt die Adresse. Mit zwei '
          + 'Schritten an der Nextcloud braucht es ein App-Passwort.',
        sftp: 'Der Ordner gilt ab dem Heimatordner des Benutzers.',
      }[a] || '';
    }
    art.addEventListener('change', artZeigen);

    const formular = el('div', { id: 'speicher-formular', className: 'speicherformular' }, [
      el('p', { className: 'ordnerzeile' }, [art, name]),
      hilfe,
      zeileSmb, zeileDav, zeileSftp,
      el('p', { className: 'ordnerzeile' }, [el('span', { textContent: 'Ordner darin:' }), unter]),
      el('p', { className: 'ordnerzeile' }, [benutzer, passwort]),
      el('p', { className: 'knoepfe' }, [verbinden, abbrechen]),
    ]);
    formular.hidden = true;
    const plus = el('button', { type: 'button', id: 'speicher-plus', textContent: '＋ Speicher hinzufügen' });
    plus.addEventListener('click', () => {
      formular.hidden = false;
      plus.hidden = true;
      artZeigen();
      wirt.focus();
    });
    function zu() {
      formular.hidden = true;
      plus.hidden = false;
      passwort.value = '';
    }
    abbrechen.addEventListener('click', zu);

    verbinden.addEventListener('click', async () => {
      verbinden.disabled = true;
      hinweis.textContent = 'wird verbunden … (beim ersten Mal wird dafür rclone geladen)';
      try {
        const d = await hol('/speicher', {
          art: art.value, name: name.value, wirt: wirt.value, freigabe: freigabe.value,
          adresse: adresse.value, anbieter: anbieter.querySelector('input').checked ? 'nextcloud' : 'other',
          port: port.value, unterordner: unter.value,
          benutzer: benutzer.value, passwort: passwort.value,
        });
        hinweis.textContent = d.hinweis || 'Verbunden.';
        for (const f of [name, wirt, freigabe, adresse, benutzer]) f.value = '';
        zu();
        speicherZeigen(d);
        leisteNeu();
      } catch (f) {
        hinweis.textContent = f.message;
      } finally {
        verbinden.disabled = false;
      }
    });

    const teil = el('section', { id: 'speicherteil' }, [
      el('h3', { textContent: 'Eigene Speicher' }),
      el('p', { className: 'hinweis', textContent:
        'Ohne eigenen Speicher liegen deine Notizen im Standardordner am Server. Jeder '
        + 'Speicher, den du hier verbindest, steht als eigener Abschnitt in der Leiste - '
        + 'Notizbücher, Abschnitte und Seiten ziehst du einfach hinüber. Der Server '
        + 'gleicht nach dem Speichern und alle paar Minuten ab; ist ein Speicher weg, '
        + 'arbeitest du weiter und es wird später nachgeholt.' }),
      standard,
      liste,
      el('p', { className: 'knoepfe' }, [plus]),
      formular,
      hinweis,
    ]);
    optionAnhaengen(teil);
    speicherLaden();
  }

  /* Wohin ein Speicher zeigt - eine Zeile, je nach Art. */
  function speicherZiel(o) {
    if (o.art === 'webdav') return `${o.adresse}${o.unterordner}`;
    if (o.art === 'sftp') return `sftp://${o.wirt}${o.port && o.port !== '22' ? ':' + o.port : ''}/${o.unterordner}`;
    return `//${o.wirt}/${o.freigabe}/${o.unterordner}`;
  }

  /* Die Leiste neu laden, damit ein neuer oder entfernter Speicher dort
     sofort steht - baumLaden kommt aus mappe.js. */
  function leisteNeu() {
    try { if (typeof window.baumLaden === 'function') window.baumLaden(); } catch (f) { /* egal */ }
  }

  function zeitText(s) {
    return s ? new Date(s * 1000).toLocaleString() : '';
  }

  /* Ein Knopf, der beim ersten Klick fragt und erst beim zweiten tut.
     confirm() gibt es nicht in jeder Ansicht, und eine Frage, die man
     wegklicken muss, liest niemand. */
  function zweimal(text, frage, tun) {
    const k = el('button', { type: 'button', textContent: text });
    let scharf = false;
    k.addEventListener('click', async () => {
      if (!scharf) {
        scharf = true;
        k.textContent = frage;
        k.classList.add('warnknopf');
        setTimeout(() => { scharf = false; k.textContent = text; k.classList.remove('warnknopf'); }, 5000);
        return;
      }
      await tun();
    });
    return k;
  }

  async function speicherSchritt(weg, rumpf) {
    const hinweis = document.getElementById('speicher-hinweis');
    if (hinweis) hinweis.textContent = 'einen Moment …';
    try {
      const d = await hol(weg, rumpf);
      if (hinweis) hinweis.textContent = d.hinweis || '';
      speicherZeigen(d);
      leisteNeu();
    } catch (f) {
      if (hinweis) hinweis.textContent = f.message;
    }
  }

  function speicherZeigen(d) {
    const liste = document.getElementById('speicher-liste');
    const standard = document.getElementById('speicher-standard');
    if (!liste || !standard || !d) return;

    standard.textContent = '';
    standard.append(el('span', { textContent: 'Standard' }),
                    el('span', { textContent: d.standard_aus ? 'ausgeblendet'
                      : (d.standard_leer ? 'am Server, leer' : 'am Server') }));
    if (d.standard_aus) {
      standard.append(el('button', { type: 'button', textContent: 'Wieder einblenden',
        onclick: () => speicherSchritt('/speicher/standard', { aus: false }) }));
    } else if ((d.orte || []).length) {
      const aus = el('button', { type: 'button', textContent: 'Ausblenden',
        title: d.standard_leer ? 'Der Standardordner verschwindet aus der Leiste.'
          : 'Erst alles in einen anderen Speicher übertragen - sonst lägen Notizen unsichtbar herum.',
        onclick: () => speicherSchritt('/speicher/standard', { aus: true }) });
      aus.disabled = !d.standard_leer;
      standard.append(aus);
    }

    liste.textContent = '';
    for (const o of d.orte || []) {
      let zustand;
      if (o.stand === 'ok') zustand = '✓ abgeglichen ' + zeitText(o.zuletzt);
      else if (o.stand === 'fehler') zustand = '⚠ ' + (o.fehler || 'Fehler') + (o.seit ? ` (seit ${zeitText(o.seit)})` : '');
      else zustand = '⟳ wird abgeglichen …';
      const knoepfe = [
        el('button', { type: 'button', textContent: 'Jetzt abgleichen',
          onclick: () => speicherSchritt('/speicher/abgleichen', { kennung: o.kennung }) }),
      ];
      if (!d.standard_aus && !d.standard_leer) {
        knoepfe.push(zweimal('Alles aus Standard hierher', 'Wirklich alles übertragen?',
          () => speicherSchritt('/speicher/uebertragen', { kennung: o.kennung })));
      }
      knoepfe.push(zweimal('Abhängen', 'Wirklich abhängen?',
        () => speicherSchritt('/speicher/entfernen', { kennung: o.kennung })));
      const zeile = el('div', { className: 'speicherort' + (o.stand === 'fehler' ? ' fehler' : '') }, [
        el('p', { className: 'zeile2' }, [
          el('span', { textContent: o.name }),
          el('code', { textContent: speicherZiel(o) }),
        ]),
        el('p', { className: 'hinweis speicherzustand', textContent: zustand }),
        el('p', { className: 'knoepfe' }, knoepfe),
      ]);
      liste.append(zeile);
    }
  }

  async function speicherLaden() {
    try { speicherZeigen(await hol('/speicher')); } catch (f) { /* ohne Recht: Teil bleibt leer */ }
  }

  /* Profilknopf: steht jetzt in der gemeinsamen Oberflaeche (mappe.js) -
     beide Fassungen teilen sie sich, also baut der Shim sie nicht
     mehr dazu. */


  /* Die bekannten Mailanbieter. Das sind veröffentlichte Adressen ihrer
     Mailserver, keine Zugangsdaten von irgendjemandem - sie dürfen hier
     stehen. Alle fünf nehmen STARTTLS auf 587; gäbe es einen mit 465, stünde
     die Verschlüsselung in der Zeile mit dabei. */
  const ANBIETER = {
    gmail:   { server: 'smtp.gmail.com',      port: 587, sicherheit: 'starttls' },
    outlook: { server: 'smtp.office365.com',  port: 587, sicherheit: 'starttls' },
    gmx:     { server: 'mail.gmx.net',        port: 587, sicherheit: 'starttls' },
    webde:   { server: 'smtp.web.de',         port: 587, sicherheit: 'starttls' },
    yahoo:   { server: 'smtp.mail.yahoo.com', port: 587, sicherheit: 'starttls' },
  };
  const ANBIETER_NAMEN = [['gmail', 'Gmail'], ['outlook', 'Outlook / Office 365'],
                          ['gmx', 'GMX'], ['webde', 'Web.de'], ['yahoo', 'Yahoo']];

  /* Mailversand. Steht unter Optionen bei der Verwaltung, nicht im Profil: es
     ist eine Einstellung des Servers, keine des eigenen Zugangs. Nur Verwalter sehen
     sie - fuer alle anderen antwortet /post mit 403, und dann verschwindet
     der ganze Abschnitt wieder. */
  function postBauen() {
    if (!optionentafel() || document.getElementById('postteil')) return;

    const an = el('input', { type: 'checkbox', id: 'po-an' });
    const anbieter = el('select', { id: 'po-anbieter' });
    anbieter.append(el('option', { value: '', textContent: '— von Hand eintragen —' }));
    for (const [wert, text] of ANBIETER_NAMEN) {
      anbieter.append(el('option', { value: wert, textContent: text }));
    }
    const server = el('input', { type: 'text', id: 'po-server', placeholder: 'mail.example.de' });
    const port = el('input', { type: 'number', id: 'po-port', value: '587', min: '1', max: '65535' });
    const sicherheit = el('select', { id: 'po-sicherheit' });
    for (const [wert, text] of [['starttls', 'STARTTLS (meist Port 587)'],
                                ['ssl', 'SSL (meist Port 465)'],
                                ['keine', 'ohne Verschlüsselung']]) {
      sicherheit.append(el('option', { value: wert, textContent: text }));
    }
    const benutzer = el('input', { type: 'text', id: 'po-benutzer',
                                   placeholder: 'Anmeldename beim Mailserver',
                                   autocomplete: 'off' });
    const passwort = el('input', { type: 'password', id: 'po-passwort',
                                   placeholder: 'Passwort', autocomplete: 'new-password' });
    const absender = el('input', { type: 'email', id: 'po-absender',
                                   placeholder: 'leer = wie der Anmeldename' });
    const stelle = el('input', { type: 'text', id: 'po-stelle',
                                 placeholder: 'https://notizen.example.de' });
    const hinweis = el('p', { className: 'hinweis', id: 'po-hinweis' });
    const sichern = el('button', { type: 'button', textContent: 'Speichern' });
    const testen = el('button', { type: 'button', textContent: 'Testnachricht an mich' });

    // Nur Host, Port und Verschlüsselung vorfüllen - alles andere bleibt
    // stehen. "Von Hand eintragen" rührt nichts an: wer schon etwas getippt
    // hat, soll es nicht beim Durchklicken verlieren.
    anbieter.addEventListener('change', () => {
      const a = ANBIETER[anbieter.value];
      if (!a) return;
      server.value = a.server;
      port.value = a.port;
      sicherheit.value = a.sicherheit;
    });

    /* Welches Feld ist gemeint? Der Server schreibt ganze Saetze, keine
       Feldnamen - also an einem Stueck Text erkennen. Trifft nichts zu,
       wird eben nur die Zeile rot; falsch markieren waere schlimmer. */
    const WORAN = [['Adresse des Servers', stelle], ['Absenderadresse', absender],
                   ['Rechnername', server], ['Port', port],
                   ['Verschlüsselung', sicherheit], ['Anmeldename', benutzer]];

    const sauber = () => {
      hinweis.classList.remove('schlecht');
      for (const [, feld] of WORAN) feld.classList.remove('schlecht');
    };

    const abgelehnt = (text) => {
      sauber();
      hinweis.textContent = text;
      hinweis.classList.add('schlecht');
      for (const [wort, feld] of WORAN) {
        if (text.indexOf(wort) >= 0) { feld.classList.add('schlecht'); feld.focus(); break; }
      }
    };

    sichern.addEventListener('click', async () => {
      sauber();
      hinweis.textContent = 'wird gespeichert …';
      try {
        const d = await hol('/post', {
          an: an.checked, server: server.value, port: Number(port.value) || 0,
          sicherheit: sicherheit.value, benutzer: benutzer.value,
          passwort: passwort.value, absender: absender.value, stelle: stelle.value,
        });
        passwort.value = '';
        passwort.placeholder = d.passwort_da ? 'unverändert' : 'Passwort';
        // Mit Adresse: "Gespeichert." allein hilft nicht, wenn man gleich
        // darauf woanders nachschaut und dort nichts steht.
        hinweis.textContent = (d.hinweis || 'Gespeichert.')
          + (serverAdresse ? ` Steht jetzt auf ${serverAdresse}.` : '');
      } catch (f) { abgelehnt(f.message); }
    });
    testen.addEventListener('click', async () => {
      sauber();
      hinweis.textContent = 'wird verschickt … das kann einen Moment dauern.';
      try {
        const d = await hol('/post/probe', {});
        hinweis.textContent = d.hinweis || 'Abgeschickt.';
      } catch (f) { abgelehnt(f.message); }
    });

    /* Ein Haken im Fenster ist noch keine Einstellung am Server. Wer ihn
       setzt und gleich darauf dort nachsieht, haelt das Uebertragen fuer
       kaputt - dabei war es nie abgeschickt. Die Meldezeile sagt es deshalb,
       sobald etwas abweicht, und raeumt sich beim Speichern selbst wieder
       weg. Kein neues Feld, keine neue Farbe: dieselbe Zeile, die danach
       "Gespeichert." sagt. */
    const nichtGespeichert = () => {
      hinweis.textContent = 'Geändert – steht noch nicht am Server. Auf Speichern drücken.';
    };
    for (const feld of [an, anbieter, server, port, sicherheit, benutzer,
                        passwort, absender, stelle]) {
      feld.addEventListener('change', nichtGespeichert);
      feld.addEventListener('input', nichtGespeichert);
    }

    const zeile = (text, feld) => el('p', { className: 'zeile2' },
                                     [el('span', { textContent: text }), feld]);
    optionAnhaengen(el('section', { id: 'postteil' }, [
      el('h3', { textContent: 'Mailversand' }),
      el('p', { className: 'hinweis', textContent:
        'Nur für eines da: einen Link zum Zurücksetzen des Passworts zu '
        + 'verschicken. Das Passwort des Mailkontos liegt dabei im Klartext im '
        + 'Datenordner - der Server muss sich damit anmelden können. Wer an die '
        + 'Datei kommt, hat das Mailkonto.' }),
      zeile('Einschalten', an),
      zeile('Anbieter', anbieter),
      zeile('Mailserver', server),
      zeile('Port', port),
      zeile('Verschlüsselung', sicherheit),
      zeile('Anmeldename', benutzer),
      zeile('Passwort', passwort),
      el('p', { className: 'hinweis', textContent:
        'Gmail, Outlook, GMX und Web.de nehmen hier nicht das Kennwort des '
        + 'Kontos, sondern ein App-Passwort, das man dort einmal anlegt. '
        + 'Leer lassen heißt: das gespeicherte bleibt.' }),
      zeile('Absender', absender),
      zeile('Adresse dieses Servers', stelle),
      el('p', { className: 'hinweis', textContent:
        'Die Adresse steht im Link der Mail. Sie wird hier eingetragen und '
        + 'nicht aus der Anfrage geraten - sonst könnte jemand den Server dazu '
        + 'bringen, einen Link auf seinen eigenen Rechner zu verschicken.' }),
      el('p', { className: 'knoepfe' }, [sichern, testen]),
      hinweis,
    ]));
    postLaden();
  }

  async function postLaden() {
    const teil = document.getElementById('postteil');
    if (!teil) return;
    let d;
    try { d = await hol('/post'); } catch (f) { teil.remove(); optionenReiterBauen(); return; }
    document.getElementById('po-an').checked = !!d.an;
    document.getElementById('po-server').value = d.server || '';
    document.getElementById('po-port').value = d.port || 587;
    document.getElementById('po-sicherheit').value = d.sicherheit || 'starttls';
    document.getElementById('po-benutzer').value = d.benutzer || '';
    document.getElementById('po-passwort').placeholder = d.passwort_da ? 'unverändert' : 'Passwort';
    document.getElementById('po-absender').value = d.absender || '';
    document.getElementById('po-stelle').value = d.stelle || '';
    // Steht dort schon der Server eines bekannten Anbieters, soll das Menü
    // ihn auch zeigen - sonst stünde da "von Hand eintragen", obwohl es
    // Gmail ist.
    const wahl = Object.keys(ANBIETER).find((k) => ANBIETER[k].server === (d.server || ''));
    document.getElementById('po-anbieter').value = wahl || '';
    const wo = await welcherServer();
    const hinweis = document.getElementById('po-hinweis');
    if (wo && hinweis) hinweis.textContent = `Eingestellt wird der Server ${wo}.`;
    // Ist noch keine Adresse eingetragen, steht hier die, mit der gerade
    // geredet wird - im Browser die der Seite, im Fenster die aus der
    // Verbindung. Ohne sie lehnt der Server das Einschalten ab und speichert
    // dann gar nichts; das sah aus, als käme vom Fenster nichts an.
    // Geraten wird nichts: die Adresse steht sichtbar im Feld und wird erst
    // mit dem Speichern verschickt, wie alles andere auch. Der Server nimmt
    // sie weiterhin nur aus dem Formular, nie aus der Anfrage.
    if (wo && !(d.stelle || '')) document.getElementById('po-stelle').value = wo;
  }

  function abschnittBauen() {
    if (!optionentafel() || document.getElementById('serververwaltung')) return;

    const neuerName = el('input', { type: 'text', placeholder: 'Benutzername', autocapitalize: 'none' });
    const neuesPw = el('input', { type: 'password', placeholder: 'Passwort (mind. 8 Zeichen)' });
    const neueRolle = el('select', {});
    const anlegen = el('button', { type: 'button', textContent: 'Benutzer anlegen' });
    anlegen.addEventListener('click', async () => {
      try {
        await hol('/verwaltung/benutzer', { was: 'anlegen', name: neuerName.value,
                                            passwort: neuesPw.value, rolle: neueRolle.value });
        sagen(`Benutzer ${neuerName.value.trim().toLowerCase()} angelegt.`);
        neuerName.value = ''; neuesPw.value = '';
        verwaltungLaden();
      } catch (f) { sagen(f.message); }
    });

    // Einladung: ein Link, der kurz gilt und genau einmal. So muss kein
    // Passwort durch die Gegend geschickt werden - und wenn der Link doch
    // irgendwo liegen bleibt, ist er laengst wertlos.
    const einRolle = el('select', {});
    const einProjekt = el('select', {});
    const einMinuten = el('select', {});
    for (const m of [5, 15, 60]) {
      einMinuten.append(el('option', { value: String(m), textContent: m + ' Minuten' }));
    }
    const einKnopf = el('button', { type: 'button', textContent: 'Einladungslink erzeugen' });
    const einFeld = el('input', { type: 'text', id: 'v-einladungslink', readOnly: true });
    const einKopieren = el('button', { type: 'button', textContent: 'Kopieren' });
    // Die ganze Zeile verschwindet, nicht nur ihr Inhalt: ein leeres Feld,
    // das auf einen Link wartet, sieht aus wie eines, in das man etwas
    // eintragen soll.
    const einZeile = el('p', { className: 'ordnerzeile', id: 'v-einladungslinkzeile',
                               hidden: true }, [einFeld, einKopieren]);
    einKopieren.addEventListener('click', async () => {
      einFeld.select();
      try {
        await navigator.clipboard.writeText(einFeld.value);
        sagen('Link kopiert - er gilt nur kurz, also gleich weitergeben.');
      } catch (f) { sagen('Markiert - mit Strg+C kopieren.'); }
    });
    einKnopf.addEventListener('click', async () => {
      try {
        const r = await hol('/verwaltung/einladung', {
          rolle: einRolle.value, projekt: einProjekt.value,
          recht: 'schreiben', minuten: Number(einMinuten.value),
        });
        einFeld.value = r.link;
        einZeile.hidden = false;
        sagen(`Gilt ${r.minuten} Minuten und genau einmal.`);
        verwaltungLaden();
      } catch (f) { sagen(f.message); }
    });

    const projektName = el('input', { type: 'text', placeholder: 'Name des neuen Projekts' });
    const projektAnlegen = el('button', { type: 'button', textContent: 'Projekt anlegen' });
    projektAnlegen.addEventListener('click', async () => {
      try {
        await hol('/verwaltung/projekt', { was: 'anlegen', name: projektName.value });
        sagen(`Projekt „${projektName.value}" angelegt - du bist darin Verwalter.`);
        projektName.value = '';
        verwaltungLaden();
        bereicheFrischen();
      } catch (f) { sagen(f.message); }
    });

    // Der Name dieser Mappe. Wer zwei Installationen hat, sieht im Fenster
    // sonst nur eine Adresse - und "192.168.178.27:8112" sagt niemandem,
    // ob das die zu Hause oder die in der Firma ist.
    const mappenName = el('input', { type: 'text', id: 'v-mappe',
                                     placeholder: 'z. B. Servermappe', maxLength: 40 });
    const mappenKnopf = el('button', { type: 'button', textContent: 'Namen setzen' });
    mappenKnopf.addEventListener('click', async () => {
      try {
        const r = await hol('/verwaltung/mappe', { name: mappenName.value });
        sagen(r.mappe ? `Diese Mappe heißt jetzt „${r.mappe}".`
                      : 'Der Name ist weg - im Fenster steht wieder die Adresse.');
        verwaltungLaden();
      } catch (f) { sagen(f.message); }
    });

    const abschnitt = el('section', { id: 'serververwaltung', hidden: true }, [
      el('h3', { textContent: 'Name dieser Mappe' }),
      el('p', { className: 'hinweis', textContent:
        'Steht im Fenster der Notizmappe oben in der Leiste, sobald sich jemand '
        + 'von dort hier anmeldet - statt der Adresse. Leer lassen geht auch.' }),
      el('p', { className: 'ordnerzeile' }, [mappenName, mappenKnopf]),
      el('h3', { textContent: 'Benutzer und Rollen', style: 'margin-top:14px' }),
      el('div', { id: 'v-benutzer' }),
      el('p', { className: 'ordnerzeile' }, [neuerName, neuesPw, neueRolle]),
      el('p', { className: 'knoepfe' }, [anlegen]),
      el('h3', { textContent: 'Zwei Schritte beim Anmelden', style: 'margin-top:14px' }),
      el('div', { id: 'v-zwei' }),
      el('h3', { textContent: 'Einladen', style: 'margin-top:14px' }),
      el('p', { className: 'hinweis', textContent:
        'Ein Link, der kurz gilt und genau einmal. Wer ihn öffnet, legt sich Name und '
        + 'Passwort selbst an - so muss kein Passwort durch die Gegend geschickt werden.' }),
      // Drei namenlose Kästchen nebeneinander sagen niemandem, was sie
      // bedeuten - zumal eines davon entscheidet, was der Eingeladene
      // hinterher darf. Also beschriftet, in derselben Zeilenform wie der
      // Mailversand.
      beschriftet('Rolle', einRolle),
      beschriftet('Projekt', einProjekt),
      beschriftet('Gültig', einMinuten),
      el('p', { className: 'knoepfe' }, [einKnopf]),
      einZeile,
      el('div', { id: 'v-einladungen' }),
      el('h3', { textContent: 'Projekte', style: 'margin-top:14px' }),
      el('p', { className: 'hinweis', textContent:
        'Ein Projekt ist ein geteilter Bereich mit eigenen Notizbüchern. Umgeschaltet '
        + 'wird oben im Band. Private Notizen bleiben privat - dort kommt niemand hinein, '
        + 'auch kein Verwalter.' }),
      el('div', { id: 'v-projekte' }),
      el('p', { className: 'ordnerzeile' }, [projektName, projektAnlegen]),
      el('h3', { textContent: 'Was die Rollen bedeuten', style: 'margin-top:14px' }),
      el('div', { id: 'v-rollen' }),
      el('p', { className: 'hinweis', textContent:
        'Mehr Rollen gibt es bewusst nicht. Wer einspringen können soll, wird einfach '
        + 'auch Verwalter; wer in einem Projekt mehr oder weniger darf, wird dort '
        + 'eingestellt.' }),
      el('p', { className: 'hinweis', id: 'v-meldung' }),
      el('p', { className: 'hinweis', textContent:
        'Die Rechte werden am Server durchgesetzt, nicht nur in der Oberfläche. '
        + 'Ein Zugang zu entfernen löscht keine Notizen - die liegen weiter im Datenordner.' }),
    ]);
    optionAnhaengen(abschnitt);
    nachH3Teilen(abschnitt);
    // Die Meldezeile gehoert in keinen Reiter: "Zugang entfernt" soll man auch
    // dann noch lesen, wenn man weiterschaltet - im letzten Unterabschnitt
    // steckte sie sonst fest.
    const meldung = document.getElementById('v-meldung');
    if (meldung) abschnitt.append(meldung);

    // Die Auswahlfelder füllen sich aus dem Stand
    const fuellen = () => {
      if (!verwaltungStand || !verwaltungStand.darf) return;
      neueRolle.textContent = '';
      einRolle.textContent = '';
      for (const r of verwaltungStand.rollen) {
        neueRolle.append(el('option', { value: r.name, textContent: r.name }));
        einRolle.append(el('option', { value: r.name, textContent: r.name,
                                       selected: r.name === 'Benutzer' }));
      }
      einProjekt.textContent = '';
      einProjekt.append(el('option', { value: '', textContent: 'ohne Projekt' }));
      for (const pr of verwaltungStand.projekte || []) {
        einProjekt.append(el('option', { value: pr.name, textContent: 'Projekt: ' + pr.name }));
      }
    };
    const alt = verwaltungLaden;
    verwaltungLaden = async function () {
      await alt();
      fuellen();
      // Erst jetzt steht fest, welche Abschnitte dieser Mensch sehen darf -
      // also erst jetzt stehen die Reiter fest.
      optionenReiterBauen();
    };

    // Eingesetzte Elemente bringen ihre Gestaltung selbst mit. Sonst nehmen sie
    // die Standarddarstellung des Browsers - weisse Felder und Knoepfe in einer
    // dunklen Oberflaeche, und das sieht aus wie hineingefallen.
    const stil = document.createElement('style');
    stil.textContent = `
      #serververwaltung { max-width: 760px; }

      /* Reiterleiste der Einstellungen. Sieht aus wie die Reiter oben im
         Band - derselbe Handgriff, dieselben Farbnamen. */
      #optionenreiter {
        display: flex; flex-wrap: wrap; gap: 2px; margin: 0 0 18px;
        border-bottom: 1px solid var(--linie);
      }
      #optionenreiter button {
        background: none; border: 1px solid transparent; border-bottom: none;
        color: var(--matt); padding: 7px 13px; margin-bottom: -1px;
        border-radius: 8px 8px 0 0; font: inherit; font-size: 13px; cursor: pointer;
      }
      #optionenreiter button:hover { color: var(--schrift); background: var(--flaeche); }
      #optionenreiter button[aria-selected="true"] {
        color: var(--schrift); background: var(--papier);
        border-color: var(--linie); border-bottom-color: var(--papier);
      }
      .reiterzu { display: none !important; }

      /* Der Speicher-Reiter ist eine eigene Seite, kein #einstellungen - die
         Regeln von drueben greifen dort also nicht, und ein nacktes <select>
         nimmt die Browserfarben. Auf dunklem Grund steht dann ein weisser
         Kasten mitten in der Seite. Also dieselben Farben wie die Felder in
         den Einstellungen, ueber dieselben Namen. */
      #ablageteil .ordnerzeile { display: flex; gap: 8px; margin: 10px 0 4px; flex-wrap: wrap; }
      #ablageteil input[type="text"],
      #ablageteil input[type="password"],
      #ablageteil select {
        flex: 1; min-width: 0; padding: 4px 8px;
        border: 1px solid var(--linie); border-radius: 6px;
        background: var(--papier); color: var(--schrift);
        font: inherit; font-size: 13px;
      }
      #ablageteil select { flex: 0 0 auto; min-width: 220px; cursor: pointer; }
      /* Die Liste, die aufklappt, faerbt das Betriebssystem - ohne das steht
         sie wieder weiss da. */
      #ablageteil select option { background: var(--papier); color: var(--schrift); }
      #ablageteil input:focus, #ablageteil select:focus {
        outline: none; border-color: var(--akzent);
      }
      #ablageteil button {
        border: 1px solid var(--linie); background: var(--leiste); color: var(--schrift);
        border-radius: 6px; padding: 5px 10px; cursor: pointer; font-size: 13px;
      }
      #ablageteil button:hover { border-color: var(--akzent); }
      #ablageteil .hinweis { color: var(--matt); font-size: 12px; margin: 8px 0 0; }
      #ablageteil h3 { margin: 0 0 10px; }
      #profilteil .ordnerzeile { display: flex; gap: 8px; margin: 10px 0 4px; flex-wrap: wrap; }
      /* Auch das E-Mail-Feld: die Regel galt nur fuer Passwortfelder, und ein
         weisses Feld in der dunklen Oberflaeche ist genau der Fleck, der hier
         schon zweimal aufgefallen ist. */
      #profilteil input[type="password"], #profilteil input[type="email"] {
        flex: 1; min-width: 0; padding: 4px 8px;
        border: 1px solid var(--linie); border-radius: 6px;
        background: var(--papier); color: var(--schrift);
        font: inherit; font-size: 13px;
      }
      #profilteil input:focus { outline: none; border-color: var(--akzent); }
      #profilteil button {
        border: 1px solid var(--linie); background: var(--leiste); color: var(--schrift);
        border-radius: 6px; padding: 5px 10px; cursor: pointer; font-size: 13px;
      }
      #profilteil button:hover { border-color: var(--akzent); }
      #profilteil .hinweis { color: var(--matt); font-size: 12px; margin: 8px 0 0; }
      #profilteil select {
        padding: 4px 8px; min-width: 220px;
        border: 1px solid var(--linie); border-radius: 6px;
        background: var(--papier); color: var(--schrift);
        font: inherit; font-size: 13px; cursor: pointer;
      }
      #profilteil select option { background: var(--papier); color: var(--schrift); }
      .farbgitter {
        display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
        gap: 8px; margin: 10px 0 0;
      }
      .farbwahl {
        display: flex; align-items: center; gap: 8px;
        padding: 5px 8px; border: 1px solid var(--linie); border-radius: 6px;
        background: var(--flaeche); font-size: 12px; cursor: pointer;
      }
      .farbwahl input[type="color"] {
        width: 30px; height: 24px; padding: 0; border: 1px solid var(--linie);
        border-radius: 4px; background: none; cursor: pointer;
      }
      #ablage-stand code { color: var(--schrift); }
      #serververwaltung h3 {
        margin: 22px 0 8px; font-size: 13px; text-transform: uppercase;
        letter-spacing: .04em; color: var(--matt); font-weight: 600;
      }
      #serververwaltung .zeile2 {
        display: flex; align-items: center; justify-content: space-between;
        gap: 12px; margin: 6px 0; padding-bottom: 6px;
        border-bottom: 1px solid var(--linie);
      }
      #serververwaltung .zeile2 span:last-child { display: flex; gap: 6px; flex: 0 0 auto; }
      #profilteil .zeile2 {
        display: flex; align-items: center; justify-content: space-between;
        gap: 12px; margin: 10px 0 4px;
      }
      #postteil { max-width: 760px; }
      #postteil input[type="text"], #postteil input[type="email"],
      #postteil input[type="password"], #postteil input[type="number"],
      #postteil select {
        border: 1px solid var(--linie); border-radius: 6px; padding: 5px 8px;
        background: var(--flaeche, var(--papier)); color: var(--schrift);
        font: inherit; font-size: 13px; min-width: 220px;
      }
      #postteil option { background: var(--papier); color: var(--schrift); }
      #postteil button {
        border: 1px solid var(--linie); background: var(--leiste); color: var(--schrift);
        border-radius: 6px; padding: 5px 10px; cursor: pointer; font: inherit; font-size: 13px;
      }
      #postteil button:hover { border-color: var(--akzent); }
      #postteil .zeile2 {
        display: flex; align-items: center; justify-content: space-between;
        gap: 12px; margin: 6px 0; padding-bottom: 6px;
        border-bottom: 1px solid var(--linie);
      }
      #postteil .hinweis { color: var(--matt); font-size: 12px; margin: 8px 0 0; }
      #postteil .knoepfe { display: flex; gap: 8px; margin-top: 12px; }
      #serververwaltung .hinweis {
        color: var(--matt); font-size: 12px; margin: 8px 0 0; max-width: 640px;
      }
      #serververwaltung button {
        border: 1px solid var(--linie); background: var(--leiste); color: var(--schrift);
        border-radius: 6px; padding: 5px 10px; cursor: pointer; font: inherit; font-size: 13px;
      }
      #serververwaltung button:hover { border-color: var(--akzent); }
      #serververwaltung button:disabled {
        opacity: .45; cursor: default; border-color: var(--linie);
      }
      #serververwaltung input[type="text"], #serververwaltung input[type="password"],
      #serververwaltung select {
        padding: 5px 8px; height: 28px; border: 1px solid var(--linie); border-radius: 6px;
        background: var(--papier); color: var(--schrift); font: inherit; font-size: 13px;
      }
      #serververwaltung input::placeholder { color: var(--matt); }
      #serververwaltung .ordnerzeile { display: flex; gap: 8px; margin: 10px 0 4px; flex-wrap: wrap; }
      #serververwaltung .ordnerzeile input[type="text"],
      #serververwaltung .ordnerzeile input[type="password"] { flex: 1; min-width: 140px; }
      #serververwaltung .knoepfe { display: flex; gap: 8px; margin: 10px 0 0; flex-wrap: wrap; }
      #serververwaltung .rechte { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 6px 0; }
      #serververwaltung .rollenkasten {
        border: 1px solid var(--linie); border-radius: 8px; background: var(--leiste);
        padding: 10px 12px; margin-bottom: 8px;
      }
      #serververwaltung .rollenkasten strong { display: block; margin-bottom: 6px; }
      #serververwaltung .haken {
        display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--matt);
      }
      #serververwaltung .haken input { accent-color: var(--akzent); }
      /* Der Einladungslink wird abgeschrieben oder kopiert - also breit und
         in gleichmaessiger Schrift, nicht als schmales Eingabefeld. */
      #v-einladungslink {
        flex: 1; min-width: 240px; font-family: ui-monospace, "DejaVu Sans Mono", monospace;
        font-size: 12px; background: var(--flaeche, var(--papier));
      }
      #serververwaltung .rollenwozu { color: var(--matt); font-size: 12px;
        max-width: 430px; text-align: right; }
      #serververwaltung h4 { margin: 14px 0 6px; font-size: 13px; }
      #serververwaltung .qrkasten {
        display: inline-block; background: #fff; padding: 6px; border-radius: 8px;
        border: 1px solid var(--linie); line-height: 0;
      }
      #serververwaltung .qrkasten svg { width: 190px; height: 190px; }
      #serververwaltung .geheimnis {
        display: inline-block; font-family: ui-monospace, monospace; font-size: 13px;
        letter-spacing: .08em; background: var(--flaeche, var(--papier));
        border: 1px dashed var(--linie); border-radius: 6px; padding: 6px 10px; user-select: all;
      }
      #serververwaltung .notfallcodes {
        display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr));
        gap: 6px; margin: 8px 0; max-width: 560px;
      }
      #serververwaltung .notfallcodes code {
        font-family: ui-monospace, monospace; font-size: 13px; letter-spacing: .06em;
        background: var(--flaeche, var(--papier)); border: 1px solid var(--linie);
        border-radius: 6px; padding: 5px 8px; text-align: center; user-select: all;
      }
      #v-meldung { color: var(--matt); font-size: 12px; margin-top: 10px; }
      /* Eine Ablehnung in Grau sieht aus wie ein Hinweis und wird ueberlesen -
         und dann sucht man den Fehler wochenlang woanders. */
      #po-hinweis.schlecht { color: var(--warnung); font-weight: 600; }
      #postteil input.schlecht, #postteil select.schlecht {
        border-color: var(--warnung); box-shadow: 0 0 0 2px
          color-mix(in srgb, var(--warnung) 25%, transparent);
      }
    `;
    document.head.append(stil);
  }

  /* Gibt es überhaupt einen Server zu verwalten?

     Im Browser immer. Im Fenster nur, wenn es mit einem verbunden ist -
     örtlich gibt es keine Benutzer, keine Rollen und keinen Mailversand. */
  function serverDa() {
    // Im Browser legt shim.js den Weg hin - dann ist der Server dieser hier.
    if (typeof window.NOTIZMAPPE_HOL === 'function') return true;
    // Im Fenster sagt es mappe.js, sobald es die Einstellungen gelesen hat.
    return !!window.NOTIZMAPPE_SERVER_DA;
  }

  /* Der Punkt "Servereinstellungen" steht in der Datei-Ebene versteckt und
     kommt erst hervor, wenn eine Verbindung da ist. Ohne Server fuehrte er
     auf eine leere Seite - ein Menuepunkt, hinter dem nichts ist, ist
     schlimmer als keiner. */
  function seiteFreischalten() {
    const knopf = document.querySelector('#dateileiste .dateipunkt[data-punkt="serveroptionen"]');
    if (knopf) knopf.hidden = false;
  }

  async function alles() {
    if (!serverDa()) return;
    seiteFreischalten();
    // verwaltungLaden steht hinter einem Pfeil, nicht als Name: abschnittBauen
    // haengt sich davor (fuellen() plus Reiter), und diese Liste entsteht,
    // bevor der erste Schritt gelaufen ist. Ohne den Pfeil stuende hier fuer
    // immer die alte Fassung - dann fuellen sich die Auswahlfelder bei
    // "Einladen" nie, und die Reiterleiste bleibt halb leer. Genau so war es.
    for (const [name, tun] of [['Verwaltung', abschnittBauen],
                               ['Ablage', ablageBauen],
                               ['Mailversand', postBauen],
                               // Eigene Speicher: im Browser stösst shim.js
                               // das an, im Fenster gab es den Teil gar
                               // nicht. Hier steht er für beide.
                               ['Speicher', speicherBauen],
                               ['Reiter', optionenReiterBauen],
                               ['Verwaltung laden', () => verwaltungLaden()]]) {
      // Jeder Schritt für sich: fällt einer aus, steht der Rest trotzdem da.
      try { await tun(); } catch (f) { console.error('[notizmappe] ' + name + ':', f); }
    }
  }

  window.Verwaltung = {
    bauen: abschnittBauen,
    ablage: ablageBauen,
    speicher: speicherBauen,
    post: postBauen,
    // Auch hier ein Pfeil: dieses Objekt entsteht beim Laden der Datei, also
    // lange bevor abschnittBauen sich vor verwaltungLaden haengt.
    laden: () => verwaltungLaden(),
    reiterBauen: optionenReiterBauen,
    da: serverDa,
    alles: alles,
  };
})();
