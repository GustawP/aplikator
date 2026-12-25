// Wypełnia formularz oferty, przy której kliknąłeś „Wyślij” w Aplikatorze: pola, CV i zgody, także na kolejnych stronach.
// Przycisku wysyłającego nie klika. Na stronie, która sprawdza, czy jesteś człowiekiem, nic nie robi i czeka na Ciebie.
(() => {
  if (globalThis.aplStart) return globalThis.aplStart();
  const czekaj = ms => new Promise(r => setTimeout(r, ms));
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const tekst = e => (e ? e.innerText || e.textContent || "" : "").replace(/\s+/g, " ").trim();
  const norm = s => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[łŁ]/g, "l").toLowerCase().replace(/\s+/g, " ").trim();
  const widoczny = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return s.visibility !== "hidden" && s.display !== "none" && r.width > 0 && r.height > 0; };
  const nazwaPola = p => (p.nazwa + "|" + p.opis).slice(0, 200);
  async function powiedz(typ, dane = {}) {
    const r = await chrome.runtime.sendMessage({ typ, adres: location.href, ...dane });
    if (r && r.blad) throw new Error(r.blad);
    return r;
  }
  async function az(warunek, ms) { for (const koniec = Date.now() + ms; Date.now() < koniec; await czekaj(250)) if (warunek()) return true; return !!warunek(); }

  let z = null, pola = [], twoje = new Set(), wypelniam = false, dziala = false, okno = null, plikCv = null, nrKlik = 0;

  // Co poprawisz sam, tego pomocnik już nie zmienia
  for (const n of ["input", "change"]) addEventListener(n, e => {
    if (wypelniam || !z || !e.isTrusted || !e.target.getAttribute) return;
    const nr = e.target.getAttribute("data-apl"), p = nr === null ? null : pola[parseInt(nr, 10)];
    if (p && !twoje.has(nazwaPola(p))) { twoje.add(nazwaPola(p)); powiedz("stan", { stan: { twoje: [...twoje] } }).catch(() => {}); }
  }, true);

  // --- okienko w rogu strony ---
  function pokaz(opis, lista = [], uwaga = "") {
    const el = (t, css, tresc) => { const e = document.createElement(t); e.style.cssText = css; if (tresc) e.textContent = tresc; return e; };
    if (!okno || !okno.isConnected) { okno = el("div", "all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483647"); okno.id = "aplikator-pomocnik"; okno.attachShadow({ mode: "open" }); document.documentElement.append(okno); }
    const b = el("section", "box-sizing:border-box;width:320px;max-height:60vh;overflow:auto;padding:14px 16px;border-radius:8px;background:#16202b;color:#fff;font:14px/1.45 'Segoe UI',system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)");
    b.setAttribute("role", "status");
    b.append(el("div", "color:#a9b8c8;font-size:12.5px;margin-bottom:6px", `Aplikator. ${z.tytul}, ${z.firma}`), el("div", "", opis));
    if (lista.length) { const ul = el("ul", "margin:8px 0 0;padding-left:18px"); lista.slice(0, 8).forEach(x => ul.append(el("li", "", x))); b.append(ul); }
    if (uwaga) b.append(el("div", "margin-top:8px;padding-top:8px;border-top:1px solid #33424f;color:#f2c56b", uwaga));
    const x = el("button", "margin-top:10px;padding:4px 10px;border:1px solid #4b5d70;border-radius:5px;background:transparent;color:#dfe7ef;font:inherit;font-size:13px;cursor:pointer", "Ukryj");
    x.onclick = () => okno.remove(); b.append(x);
    okno.shadowRoot.replaceChildren(b);
  }

  // --- czekanie na stronę ---
  async function spokoj() {
    let ostatnio = Date.now();
    const m = new MutationObserver(() => { ostatnio = Date.now(); });
    m.observe(document.documentElement, { childList: true, subtree: true });
    for (const koniec = Date.now() + 8000; Date.now() - ostatnio < 600 && Date.now() < koniec;) await czekaj(150);
    m.disconnect();
  }
  function potwierdzone() {
    if (!z.wypelniona || apl.zbierz().some(p => ["file", "email", "textarea"].includes(p.typ))) return "";
    const m = norm(document.body.innerText).match(new RegExp(z.potwierdzenie));
    return m ? m[0] : new RegExp(z.adres_potwierdzenia, "i").test(location.pathname) ? "strona z podziękowaniem" : "";
  }
  const odcisk = () => [location.href.split("#")[0], ...apl.zbierz().map(p => p.typ + p.nazwa + p.opis.length), ...apl.przyciski().map(b => b.tekst), potwierdzone(), apl.sprawdzanie()].join("|");
  async function zmiana(bylo) { while (odcisk() === bylo) await czekaj(700); }

  // --- wypełnianie ---
  async function kliknij(e) { const nr = `${Date.now()}-${++nrKlik}`; e.setAttribute("data-apl-klik", nr); await powiedz("klik", { nr }); }
  const zdarzenia = e => { for (const n of ["input", "change"]) e.dispatchEvent(new Event(n, { bubbles: true })); };
  async function ustawPlik(e) {
    if (!plikCv) { const p = await powiedz("plik"); plikCv = new File([Uint8Array.from(atob(p.dane), c => c.charCodeAt(0))], p.nazwa, { type: "application/pdf" }); }
    const dt = new DataTransfer(); dt.items.add(plikCv); e.files = dt.files; zdarzenia(e);
  }
  /* Pracuj.pl i eRecruiter same dołączają CV zapisane na koncie. Zdejmuje je z tego formularza i dodaje plik z podglądu; na koncie nic się nie zmienia.
     true: jest właściwy plik, false: nie udało się, null: zwykłe pole na plik */
  async function ustawCv() {
    const poczatek = z.plik.slice(0, 14), jest = () => document.body.innerText.includes(poczatek);
    if ($('[data-test="input-firstName"]')) {
      const zCv = $('[data-test="radio-withCV"]'), pole = () => $('input[type=file][name^="cvFiles"]'), karta = () => $('[data-test="button-selectedCvPrimaryAction"]');
      if (zCv && !zCv.checked) { zCv.click(); await czekaj(500); }
      await az(() => pole() || karta(), 10000);
      if (karta() && jest()) return true;
      const napis = t => $$("button, a, li, span, div").find(e => !e.children.length && tekst(e) === t && widoczny(e));
      for (let i = 0; i < 4 && !pole() && karta(); i++) {
        const w = napis("Więcej"); if (!w) break;
        w.click(); await az(() => napis("Usuń z formularza"), 2000);
        const u = napis("Usuń z formularza"); if (!u) break;
        u.click(); await czekaj(700);
      }
      if (!await az(pole, 5000)) return false;
      await ustawPlik(pole());
      return az(jest, 30000);
    }
    const pole = () => $('input[type=file][name$="fuCv"]'), wiersze = () => $$("table.uploaded-cv-files tr").filter(w => w.querySelector("a.btn-delete"));
    if (!pole() && !$("table.uploaded-cv-files")) return null;
    for (;;) {                                                // każde dodanie i usunięcie pliku może przeładować stronę: wtedy zaczyna się od nowa
      const w = wiersze();
      if (w.length === 1 && tekst(w[0]).includes(poczatek)) return true;
      if (++z.proby > 10) return false;
      await powiedz("stan", { stan: { proby: z.proby } });
      const obcy = w.find(x => !tekst(x).includes(poczatek)) || w[1];
      if (obcy) { await kliknij(obcy.querySelector("a.btn-delete")); await az(() => wiersze().length < w.length, 20000); }
      else if (pole()) { await ustawPlik(pole()); await az(() => wiersze().length > 0, 30000); }
      else return false;
      await spokoj();
    }
  }
  /* Ucięta zgoda: rozwija jej treść, żeby było widać, czego dotyczy */
  async function rozwinZgody() {
    let ile = 0;
    for (const c of $$("input[type=checkbox]")) for (let p = c.parentElement, i = 0; p && i < 5; p = p.parentElement, i++) {
      if (p.querySelectorAll("input[type=checkbox]").length > 1 || p.querySelector("input[type=file], textarea, input[type=email]")) break;
      const b = [...p.querySelectorAll("button, a, [role=button]")].find(e => /^(wiecej|pokaz wiecej|rozwin|czytaj (dalej|wiecej)|(show |read )?more)$/.test(norm(tekst(e))) && !e.dataset.aplWiecej);
      if (b) { b.dataset.aplWiecej = "1"; b.click(); ile++; break; }
    }
    if (ile) await czekaj(500);
  }
  async function wypelnij(plan, cv) {
    const nieudane = [];
    for (const d of plan.pola) {
      const p = pola[d.nr]; if (!p || twoje.has(nazwaPola(p))) continue;
      const e = $(`[data-apl="${d.nr}"]`);
      try {
        if (d.rodzaj === "plik") { if (cv === null && e && !e.files.length) await ustawPlik(e); }
        else if (d.rodzaj === "zaznacz") { if (!e.checked) e.click(); if (!e.checked) nieudane.push(p.opis); }
        else if (d.rodzaj === "wartosc") {
          if (p.typ === "radio" || p.typ === "lista") { const o = $(`[data-apl="${d.nr}-${d.i}"]`); if (o && !o.checked) o.click(); }
          else if (p.typ === "select") { const o = [...e.options].find(o => tekst(o) === d.wartosc); if (o && e.value !== o.value) { e.value = o.value; zdarzenia(e); } }
          else if (d.wartosc && e.value !== d.wartosc) { e.focus({ preventScroll: true }); e.value = d.wartosc; zdarzenia(e); e.blur(); }
        }
      } catch (b) { nieudane.push(p.opis); }
    }
    return nieudane;
  }
  const puste = p => { const e = $(`[data-apl="${p.nr}"]`); return p.opcje.length && p.typ !== "select" ? !$$(`[data-apl^="${p.nr}-"]`).some(o => o.checked) : !e || (p.typ === "checkbox" ? !e.checked : p.typ === "file" ? !e.files.length : !e.value); };

  async function pracuj() {
    z = await powiedz("zadanie");
    if (!z) return;
    twoje = new Set(z.twoje);
    let dalej = 0;
    for (;;) {
      await spokoj();
      if (apl.sprawdzanie()) { pokaz("Strona sprawdza, czy jesteś człowiekiem. Przejdź to sam, a potem wypełnię formularz."); await zmiana(odcisk()); continue; }
      const dowod = potwierdzone();
      if (dowod) { await powiedz("wyslana", { dowod }); pokaz("Wysłane. Aplikator już to zapisał."); return; }
      pola = apl.zbierz();
      if (!pola.length && !apl.przyciski().length) { await zmiana(odcisk()); continue; }

      wypelniam = true;
      let plan, nieudane = [], cv = null;
      try {
        if (pola.length) pokaz("Wypełniam formularz…");
        cv = await ustawCv();
        for (let i = 0; i < 5; i++) {                         // odpowiedź potrafi odsłonić kolejne pola
          await rozwinZgody();
          pola = apl.zbierz();
          const konto = $('[data-test="input-email"], input[name$="tbMail"]');
          plan = await powiedz("plan", { pola, przyciski: apl.przyciski(), konto: konto ? konto.value.trim() : "" });
          nieudane = await wypelnij(plan, cv);
          await czekaj(400);
          if (apl.zbierz().length === pola.length) break;
        }
      } finally { wypelniam = false; }

      if (plan.firma) { pokaz("Ta firma zbiera aplikacje na swojej stronie. Kliknij „Kontynuuj aplikowanie”, a na stronie firmy ikonę pomocnika (Alt+A). Wypełnię, co się da."); await zmiana(odcisk()); continue; }
      if (!plan.pola.some(d => d.rodzaj !== "pomin" && d.rodzaj !== "pytanie")) {
        if (z.reczna && !z.wypelniona) pokaz("Nie widzę tu formularza. Kliknij „Aplikuj” na stronie firmy, a potem jeszcze raz ikonę pomocnika (Alt+A).");
        if (!plan.pytania.length) { await zmiana(odcisk()); continue; }
      }
      if (!z.wypelniona) { z.wypelniona = true; await powiedz("stan", { stan: { wypelniona: true } }); }

      const brak = () => plan.pytania.filter(q => pola[q.nr] && puste(pola[q.nr]));
      for (const q of plan.pytania) { const e = $(`[data-apl="${q.nr}"]`) || $(`[data-apl="${q.nr}-0"]`); const r = e && (widoczny(e) ? e : e.closest("label, fieldset, div")); if (r) { r.style.outline = "3px solid #e0a020"; r.style.outlineOffset = "2px"; } }
      const napisy = [...brak().map(q => q.opis + (q.wymagane ? "" : " (nieobowiązkowe)")), ...nieudane.map(x => "sprawdź: " + x), ...(cv === false ? [`CV: usuń stare i dodaj plik ${z.plik}`] : [])];
      const przycisk = nr => nr === null ? null : $(`[data-aplb="${nr}"]`);
      const wyslij = przycisk(plan.wyslij), nastepna = przycisk(plan.dalej), bylo = odcisk();
      if (nastepna && !napisy.length && dalej < 12) {
        dalej++; pokaz("Ta strona gotowa, przechodzę dalej…");
        await kliknij(nastepna);
        if (await az(() => odcisk() !== bylo, 8000)) continue;
        pokaz(`Formularz nie przechodzi dalej. Sprawdź zaznaczone pola i kliknij „${tekst(nastepna) || nastepna.value}”.`);
      } else {
        const cel = nastepna || wyslij, napis = cel ? tekst(cel) || cel.value : "Wyślij";
        if (wyslij && !nastepna) { wyslij.style.outline = "3px solid #2fa35a"; wyslij.style.outlineOffset = "3px"; if (!napisy.length) wyslij.scrollIntoView({ block: "center" }); }
        pokaz(napisy.length ? `Resztę wypełniłem. Uzupełnij, a potem kliknij „${napis}”:` : `Gotowe. Sprawdź formularz i kliknij „${napis}”.`, napisy, plan.uwaga);
      }
      await zmiana(bylo);
    }
  }
  globalThis.aplStart = async () => {
    if (dziala) return;
    dziala = true;
    try { await pracuj(); }
    catch (e) { if (z && chrome.runtime?.id) pokaz(`Nie dokończę tego formularza (${e.message}). Dokończ go sam, dane skopiujesz z Aplikatora.`); }
    finally { dziala = false; }
  };
  globalThis.aplStart();
})();
