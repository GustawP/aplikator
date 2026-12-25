// Odczyt formularza ze strony. Ten sam plik działa w aplikacji (okno sterowane) i w dodatku (Twoja przeglądarka).
globalThis.apl = {
  // Pola widoczne dla człowieka, z etykietami. Każde dostaje atrybut data-apl z numerem
  zbierz() {
    // Numery z poprzedniego kroku formularza zostałyby na polach, których już nie widać
    document.querySelectorAll('[data-apl]').forEach(e => e.removeAttribute('data-apl'));
    const widoczny = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && (r.width > 0 && r.height > 0); };
    const tekst = e => (e ? (e.innerText || e.textContent || '') : '').replace(/\s+/g, ' ').trim();
    // Pusty albo ukryty dialog (np. po banerze cookies) to nie formularz
    const korzen = [...document.querySelectorAll('[role=dialog], dialog[open]')].find(d => widoczny(d) && [...d.querySelectorAll('input:not([type=hidden]), select, textarea')].some(widoczny)) || document;
    const etykieta = e => {
      let t = '';
      if (e.labels && e.labels.length) t = [...e.labels].map(tekst).join(' ');
      if (!t && e.getAttribute('aria-labelledby')) t = e.getAttribute('aria-labelledby').split(/\s+/).map(i => tekst(document.getElementById(i))).join(' ');
      if (!t) t = e.getAttribute('aria-label') || '';
      // Bez przypisanej etykiety liczy się tekst tuż obok. Cudza etykieta z większego bloku mogłaby zmienić sens zgody
      const kratka = ['checkbox', 'radio'].includes(e.type), ile = p => [...p.querySelectorAll('input:not([type=hidden]), select, textarea')].filter(x => x.name !== e.name || !kratka).length;
      if (!t) { let p = e.parentElement; for (let i = 0; i < 6 && p && !t; i++, p = p.parentElement) {
        if (kratka) { if (ile(p) > 0) break; if (tekst(p).length > 2) t = tekst(p).slice(0, 900); }
        else { if (i > 2 || ile(p) > 3) break; const k = p.querySelector('label, legend, .label, [class*=label]'); if (k && !k.contains(e)) t = tekst(k); } } }
      return t || e.placeholder || '';
    };
    const grupa = e => { const f = e.closest('fieldset, [role=radiogroup], [role=group]'); if (f) { const l = f.querySelector('legend'); if (l) return tekst(l); const a = f.getAttribute('aria-label'); if (a) return a;
        const b = f.getAttribute('aria-labelledby'); if (b) return b.split(/\s+/).map(i => tekst(document.getElementById(i))).join(' '); }
      let p = e.parentElement; for (let i = 0; i < 5 && p; i++, p = p.parentElement) { const s = p.previousElementSibling; if (s && tekst(s) && tekst(s).length < 300) return tekst(s); } return ''; };
    const wym = (e, t) => e.required || e.getAttribute('aria-required') === 'true' || /\*\s*$|\*/.test(t) || /\(wymagane\)|\(required\)/i.test(t);
    const wyn = [], radia = {}, listy = new Map(); let n = 0;
    for (const e of korzen.querySelectorAll('input, select, textarea')) {
      const typ = e.tagName === 'SELECT' ? 'select' : e.tagName === 'TEXTAREA' ? 'textarea' : (e.type || 'text').toLowerCase();
      if (['hidden', 'submit', 'button', 'image', 'reset', 'search', 'password'].includes(typ) || e.disabled || e.readOnly && typ !== 'file') continue;
      // eRecruiter: pola do dopisywania kolejnych szkół liczą się dopiero po „Dodaj”, a wykształcenie jest w CV
      if (/EducationLevels|ShoolTypes|SchoolTypes|Specialization|ctrlDate(Start|Finish|ExpectedFinish)|cbStillStudying/.test(e.name || '')) continue;
      const et = etykieta(e);
      // eRecruiter: lista rozwijana z kratkami jest ukryta, dopóki się jej nie rozwinie
      const rozwijana = typ === 'checkbox' && e.closest('.multiSelectContent');
      if (rozwijana) {
        if (!listy.has(rozwijana)) {
          const opis = tekst(rozwijana.parentElement.querySelector('label'));
          listy.set(rozwijana, {nr: n++, typ: 'lista', opis, nazwa: e.name || '', wymagane: /\*/.test(opis), opcje: [], wartosc: ''}); wyn.push(listy.get(rozwijana));
        }
        const l = listy.get(rozwijana); e.setAttribute('data-apl', l.nr + '-' + l.opcje.length); l.opcje.push(et || e.value); if (e.checked) l.wartosc = et || e.value; continue;
      }
      if (typ === 'file' || typ === 'radio' || typ === 'checkbox') { const l = e.labels && e.labels[0]; if (typ !== 'file' && !widoczny(e) && !(l && widoczny(l))) continue; }
      else if (!widoczny(e)) continue;
      if (typ === 'radio') {
        const k = e.name || grupa(e);
        if (!radia[k]) { radia[k] = {nr: n++, typ, opis: grupa(e), nazwa: e.name || '', wymagane: false, opcje: [], wartosc: ''}; wyn.push(radia[k]); }
        const r = radia[k]; e.setAttribute('data-apl', r.nr + '-' + r.opcje.length); r.opcje.push(et || e.value); r.wymagane = r.wymagane || wym(e, r.opis); if (e.checked) r.wartosc = et || e.value; continue;
      }
      e.setAttribute('data-apl', String(n));
      const p = {nr: n++, typ, opis: et, nazwa: [e.name, e.id, e.autocomplete].filter(Boolean).join(' '), wymagane: wym(e, et), opcje: [], wartosc: typ === 'checkbox' ? (e.checked ? 'tak' : '') : (e.value || ''), podpowiedz: e.placeholder || (typ === 'file' ? e.accept : '') || '', maks: e.maxLength > 0 ? e.maxLength : 0};
      if (typ === 'select') { p.opcje = [...e.options].filter(o => o.value && !o.disabled).map(o => tekst(o)); if (!e.value) p.wartosc = ''; }
      wyn.push(p);
    }
    return wyn;
  },
  // Przyciski, z numerem w atrybucie data-aplb
  przyciski() {
    document.querySelectorAll('[data-aplb]').forEach(e => e.removeAttribute('data-aplb'));
    const korzen = [...document.querySelectorAll('[role=dialog], dialog[open]')].find(d => [...d.querySelectorAll('button, input[type=submit], [role=button]')].some(e => e.getBoundingClientRect().height > 0)) || document;
    return [...korzen.querySelectorAll('button, input[type=submit], input[type=button], a[role=button], [role=button]')].map((e, i) => {
      const r = e.getBoundingClientRect(), s = getComputedStyle(e); e.setAttribute('data-aplb', String(i));
      return {nr: i, tekst: (e.innerText || e.value || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim(), widoczny: r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && !e.disabled};
    }).filter(x => x.widoczny && x.tekst && x.tekst.length < 60);
  },
  // Strona sprawdza, czy odwiedza ją człowiek (np. Cloudflare). Program się na niej zatrzymuje
  sprawdzanie() {
    const t = (document.body ? document.body.innerText : '').slice(0, 4000);
    const pola = [...document.querySelectorAll('input:not([type=hidden]), select, textarea')].some(e => { const r = e.getBoundingClientRect(); return r.width > 30 && r.height > 8; });
    return !pola && (/ray id:/i.test(t) && /cloudflare/i.test(t)
      || /(sprawdzanie, czy|potwierd[zź], że|potwierd[zź] że) jeste[sś] cz[lł]owiekiem|przeprowadzanie weryfikacji zabezpiecze|verify(ing)? (that )?you are (a )?human|just a moment\.\.\.|checking (if the site connection is secure|your browser)|press (&|and) hold|unusual traffic/i.test(t));
  }
};
