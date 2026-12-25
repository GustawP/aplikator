// Odczyt formularza ze strony. Ten sam plik działa w aplikacji (okno sterowane) i w dodatku (Twoja przeglądarka).
globalThis.apl = {
  // Elementy pasujące do selektora, także wewnątrz komponentów, z których zbudowana jest strona (shadow DOM). Banery cookies pomija
  wszystkie(selektor, korzen = document) {
    const w = [], idz = k => { for (const e of k.querySelectorAll('*')) { if (e.matches(selektor)) w.push(e); if (e.shadowRoot && !/cookie|usercentrics|onetrust|didomi|cmp-/i.test(e.id + ' ' + e.tagName)) idz(e.shadowRoot); } };
    if (korzen.shadowRoot) idz(korzen.shadowRoot);
    idz(korzen);
    return w;
  },
  // Element o poziom wyżej, także ponad granicą komponentu
  wyzej: e => e.parentElement || (e.getRootNode() instanceof ShadowRoot ? e.getRootNode().host : null),
  // Pola widoczne dla człowieka, z etykietami. Każde dostaje atrybut data-apl z numerem
  zbierz() {
    const wszystkie = globalThis.apl.wszystkie, wyzej = globalThis.apl.wyzej;
    // Numery z poprzedniego kroku formularza zostałyby na polach, których już nie widać
    wszystkie('[data-apl]').forEach(e => e.removeAttribute('data-apl'));
    const widoczny = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && (r.width > 0 && r.height > 0); };
    const tekst = e => (e ? (e.innerText || e.textContent || '') : '').replace(/\s+/g, ' ').trim();
    // Pusty albo ukryty dialog (np. po banerze cookies) to nie formularz
    const korzen = [...document.querySelectorAll('[role=dialog], dialog[open]')].find(d => widoczny(d) && wszystkie('input:not([type=hidden]), select, textarea', d).some(widoczny)) || document;
    const wKomponencie = e => e.getRootNode() instanceof ShadowRoot, poId = (e, i) => (wKomponencie(e) && e.getRootNode().getElementById(i)) || document.getElementById(i);
    // Najbliższy tekst przed polem, np. tytuł części formularza
    const nad = (e, wzor, pomin = '') => { for (let p = e, i = 0; p && i < 9; p = wyzej(p), i++) { const t = p.previousElementSibling ? tekst(p.previousElementSibling) : ''; if (t && t !== pomin && t.length < 300 && wzor.test(t)) return t; } return ''; };
    const etykieta = e => {
      let t = '';
      if (e.labels && e.labels.length) t = [...e.labels].map(tekst).join(' ');
      if (!t && e.getAttribute('aria-labelledby')) t = e.getAttribute('aria-labelledby').split(/\s+/).map(i => tekst(poId(e, i))).join(' ');
      if (!t) t = e.getAttribute('aria-label') || '';
      // Bez przypisanej etykiety liczy się tekst tuż obok. Cudza etykieta z większego bloku mogłaby zmienić sens zgody
      const kratka = ['checkbox', 'radio'].includes(e.type), ile = p => [...p.querySelectorAll('input:not([type=hidden]), select, textarea')].filter(x => x.name !== e.name || !kratka).length;
      if (!t) { let p = e.parentElement; for (let i = 0; i < 6 && p && !t; i++, p = p.parentElement) {
        if (kratka) { if (ile(p) > 0) break; if (tekst(p).length > 2) t = tekst(p).slice(0, 900); }
        else { if (i > 2 || ile(p) > 3) break; const k = p.querySelector('label, legend, .label, [class*=label]'); if (k && !k.contains(e)) t = tekst(k); } } }
      // Komponent ma podpis poza samym polem: w atrybucie, w swojej treści (zgody) albo w etykiecie obok
      if (!t && wKomponencie(e)) for (let p = e, i = 0; p && i < 12 && !t; p = wyzej(p), i++) {
        if (p.shadowRoot) t = p.getAttribute('label') || (kratka && wszystkie('input:not([type=hidden]), select, textarea', p).length === 1 && tekst(p).length > 2 ? tekst(p).slice(0, 900) : '');
        for (let s = p.previousElementSibling; s && !t && !kratka; s = s.previousElementSibling) if (s.matches('label, legend, [class*=label]')) t = tekst(s);
      }
      return t || e.placeholder || '';
    };
    const blok = e => { for (let p = e; p; p = wyzej(p)) if (p.matches('fieldset, [role=radiogroup], [role=group]')) return p; return null; };
    const grupa = e => { const f = blok(e); if (f) { const l = f.querySelector('legend'); if (l) return tekst(l); const a = f.getAttribute('aria-label'); if (a) return a;
        const b = f.getAttribute('aria-labelledby'); if (b) return b.split(/\s+/).map(i => tekst(poId(f, i))).join(' '); }
      let p = wyzej(e); for (let i = 0; i < (wKomponencie(e) ? 9 : 5) && p; i++, p = wyzej(p)) { if (wKomponencie(e) && p.getAttribute('label') && p.querySelectorAll('*').length > 1) return p.getAttribute('label'); const s = p.previousElementSibling; if (s && tekst(s) && tekst(s).length < 300) return tekst(s); } return ''; };
    const wym = (e, t) => e.required || e.getAttribute('aria-required') === 'true' || /\*\s*$|\*/.test(t) || /\(wymagane\)|\(required\)/i.test(t);
    const wyn = [], radia = {}, listy = new Map(); let n = 0;
    for (const e of wszystkie('input, select, textarea', korzen)) {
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
      const kierunkowy = typ === 'tel' ? nad(e, /^\+\s?\d{1,3}$/) : '';
      const p = {nr: n++, typ, opis: et, nazwa: [e.name, e.id, e.autocomplete, wKomponencie(e) ? e.getRootNode().host.id : ''].filter(Boolean).join(' '), wymagane: wym(e, et), opcje: [], wartosc: typ === 'checkbox' ? (e.checked ? 'tak' : '') : (e.value || ''), podpowiedz: [e.placeholder, typ === 'file' ? e.accept : '', kierunkowy && 'kierunkowy ' + kierunkowy].filter(Boolean).join(' '), grupa: ['file', 'textarea'].includes(typ) ? nad(e, /./, et) : '', maks: e.maxLength > 0 ? e.maxLength : 0};
      if (typ === 'select') { p.opcje = [...e.options].filter(o => o.value && !o.disabled).map(o => tekst(o)); if (!e.value) p.wartosc = ''; }
      wyn.push(p);
    }
    // Lista rozwijana zrobiona z przycisku, a nie z <select>. Program jej nie ustawi, ale powie, że obowiązkowa czeka na wybór
    for (const e of wszystkie('button[aria-haspopup=listbox], [role=combobox]:not(input):not(select):not(textarea)', korzen)) {
      if (!widoczny(e) || e.disabled) continue;
      const et = etykieta(e), w = tekst(e) || (wKomponencie(e) ? tekst(e.getRootNode().host) : '');
      e.setAttribute('data-apl', String(n));
      wyn.push({nr: n++, typ: 'wybor', opis: et, nazwa: [e.name, e.id].filter(Boolean).join(' '), wymagane: wym(e, et), opcje: [], wartosc: !w || w === et || /^(select|choose|please|wybierz|proszę|-)/i.test(w) ? '' : w, podpowiedz: '', maks: 0});
    }
    return wyn;
  },
  // Napis na przycisku. Przycisk w komponencie ma go w treści komponentu, a nie w sobie
  napis: e => (e.innerText || e.value || e.getAttribute('aria-label') || (e.getRootNode() instanceof ShadowRoot ? e.getRootNode().host.innerText : '') || '').replace(/\s+/g, ' ').trim(),
  // Przyciski, z numerem w atrybucie data-aplb
  przyciski() {
    const { wszystkie, napis } = globalThis.apl;
    wszystkie('[data-aplb]').forEach(e => e.removeAttribute('data-aplb'));
    const korzen = [...document.querySelectorAll('[role=dialog], dialog[open]')].find(d => wszystkie('button, input[type=submit], [role=button]', d).some(e => e.getBoundingClientRect().height > 0)) || document;
    return wszystkie('button, input[type=submit], input[type=button], a[role=button], [role=button]', korzen).map((e, i) => {
      const r = e.getBoundingClientRect(), s = getComputedStyle(e); e.setAttribute('data-aplb', String(i));
      return {nr: i, tekst: napis(e), widoczny: r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && !e.disabled};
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
