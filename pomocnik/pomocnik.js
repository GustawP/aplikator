// Wypełnia formularz oferty, przy której kliknąłeś „Wyślij” w Aplikatorze: pola, CV i zgody, także na kolejnych stronach.
// Przycisku wysyłającego nie klika. Na stronie, która sprawdza, czy jesteś człowiekiem, nic nie robi i czeka na Ciebie.
(() => {
  if (globalThis.aplStart) return globalThis.aplStart();
  const czekaj = ms => new Promise(r => setTimeout(r, ms));
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const pole1 = s => $(s) || apl.wszystkie(s)[0] || null;     // także wewnątrz komponentów strony (shadow DOM)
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
    const cel = e.composedPath()[0];
    if (wypelniam || !z || !e.isTrusted || !cel.getAttribute) return;
    const nr = cel.getAttribute("data-apl"), p = nr === null ? null : pola[parseInt(nr, 10)];
    if (p && !twoje.has(nazwaPola(p))) { twoje.add(nazwaPola(p)); powiedz("stan", { stan: { twoje: [...twoje] } }).catch(() => {}); }
  }, true);

  // --- okienko w rogu strony ---
  function pokaz(opis, lista = [], uwaga = "", sciezka = "") {
    const el = (t, css, tresc) => { const e = document.createElement(t); e.style.cssText = css; if (tresc) e.textContent = tresc; return e; };
    if (!okno || !okno.isConnected) { okno = el("div", "all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483647"); okno.id = "aplikator-pomocnik"; okno.attachShadow({ mode: "open" }); document.documentElement.append(okno); }
    const b = el("section", "box-sizing:border-box;width:320px;max-height:60vh;overflow:auto;padding:14px 16px;border-radius:8px;background:#16202b;color:#fff;font:14px/1.45 'Segoe UI',system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.35)");
    b.setAttribute("role", "status");
    b.append(el("div", "color:#a9b8c8;font-size:12.5px;margin-bottom:6px", `Aplikator. ${z.tytul}, ${z.firma}`), el("div", "", opis));
    if (lista.length) { const ul = el("ul", "margin:8px 0 0;padding-left:18px"); lista.slice(0, 8).forEach(x => ul.append(el("li", "", x))); b.append(ul); }
    if (uwaga) b.append(el("div", "margin-top:8px;padding-top:8px;border-top:1px solid #33424f;color:#f2c56b", uwaga));
    const guzik = t => { const g = el("button", "margin:10px 8px 0 0;padding:4px 10px;border:1px solid #4b5d70;border-radius:5px;background:transparent;color:#dfe7ef;font:inherit;font-size:13px;cursor:pointer", t); b.append(g); return g; };
    if (sciezka) {                                            // w oknie wyboru pliku wystarczy wkleić ścieżkę
      b.append(el("div", "margin-top:8px;font-size:12px;color:#a9b8c8;overflow-wrap:anywhere", sciezka));
      const k = guzik("Kopiuj ścieżkę do CV");
      k.onclick = () => navigator.clipboard.writeText(sciezka).then(() => { k.textContent = "Skopiowane"; }, () => { k.textContent = "Zaznacz i skopiuj ją wyżej"; });
    }
    guzik("Ukryj").onclick = () => okno.remove();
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
  const odcisk = () => [location.href.split("#")[0], ...apl.zbierz().map(p => p.typ + p.nazwa + p.opis.length), ...apl.przyciski().map(b => b.tekst), wybraneCv(), ...wierszeCv().map(tekst), potwierdzone(), apl.sprawdzanie()].join("|");
  async function zmiana(bylo) { while (odcisk() === bylo) await czekaj(700); }

  // --- wypełnianie ---
  async function kliknij(e) { const nr = `${Date.now()}-${++nrKlik}`; e.setAttribute("data-apl-klik", nr); await powiedz("klik", { nr }); }
  const zdarzenia = e => { for (const n of ["input", "change"]) e.dispatchEvent(new Event(n, { bubbles: true, composed: true })); };
  async function ustawPlik(pole) {                            // pole szukane dopiero, gdy plik jest gotowy: strona mogła je w tym czasie narysować od nowa
    if (!plikCv) { const p = await powiedz("plik"); plikCv = new File([Uint8Array.from(atob(p.dane), c => c.charCodeAt(0))], p.nazwa, { type: "application/pdf" }); }
    const e = pole(), dt = new DataTransfer(); dt.items.add(plikCv); e.files = dt.files; zdarzenia(e);
  }
  /* Czy napis mówi o CV z podglądu. Sam początek „CV_Imię_Nazwisko” nie wystarcza, bo tak samo nazywa się zwykle CV zapisane na koncie.
     Portal może skrócić długą nazwę: wtedy musi być widać też początek nazwy firmy */
  const naszPlik = t => t.includes(z.plik) || !!z.plik_od && (t.match(/[^\s…]+(?=…|\.\.\.)/g) || []).some(p => p.length >= z.plik_od && z.plik.startsWith(p));
  const PLIK = /[^\s/\\][^/\\]{0,120}?\.(pdf|docx?|odt|rtf|jpe?g|png)|[^\s…]{6,}(…|\.\.\.)/i;
  const kartaCv = () => $('[data-test="button-selectedCvPrimaryAction"]'), wierszeCv = () => $$("table.uploaded-cv-files tr").filter(w => w.querySelector("a.btn-delete"));
  /* Napis z karty z wybranym CV na Pracuj.pl. Gdzie indziej na stronie mogą być wymienione inne pliki z konta */
  const wybraneCv = () => { for (let p = kartaCv(); p && p !== document.body; p = p.parentElement) if (PLIK.test(tekst(p))) return tekst(p); return ""; };
  let obceCv = "", nieZdjete = false;                         // nazwa innego CV, które teraz jest w formularzu, i czy nie dało się go zdjąć
  async function zapamietaj(stan) { Object.assign(z, stan); await powiedz("stan", { stan }); }
  async function cvGotowe() { obceCv = ""; if (!z.cvDodane) await zapamietaj({ cvDodane: true }); return true; }
  async function wgraj(pole) { await zapamietaj({ cvWgrane: true }); await ustawPlik(pole); }
  /* Zwykłe kliknięcie, a gdy nic nie dało, pełne naciśnięcie: niektóre menu otwierają się już na wciśnięcie przycisku myszy */
  function nacisnij(e, pelne) {
    if (pelne) for (const n of ["pointerdown", "mousedown", "pointerup", "mouseup"]) e.dispatchEvent(new (n[0] === "p" ? PointerEvent : MouseEvent)(n, { bubbles: true, cancelable: true, composed: true, detail: 1, buttons: n.endsWith("down") ? 1 : 0, ...(n[0] === "p" ? { pointerType: "mouse", isPrimary: true } : {}) }));
    e.click();
  }
  /* Pracuj.pl i eRecruiter same dołączają CV zapisane na koncie. Zdejmuje je z tego formularza i dodaje plik z podglądu; na koncie nic się nie zmienia.
     Plik o tej samej nazwie, ale nie wgrany teraz, też wymienia: mógł zostać z wcześniejszej próby, sprzed poprawek w podglądzie.
     true: jest właściwy plik, false: nie udało się, "twoje": właściwy już był, a teraz jest inny, wybrany przez Ciebie, null: zwykłe pole na plik */
  async function ustawCv() {
    obceCv = "";
    if ($('[data-test="input-firstName"]')) {
      const zCv = $('[data-test="radio-withCV"]'), pole = () => $('input[type=file][name^="cvFiles"]');
      if (zCv && !zCv.checked) { zCv.click(); await czekaj(500); }
      await az(() => pole() || wybraneCv(), 10000);
      if (z.cvWgrane && naszPlik(wybraneCv())) return cvGotowe();
      obceCv = (wybraneCv().match(PLIK) || [""])[0];
      if (z.cvDodane && obceCv) return "twoje";
      const napis = (t, skad = document) => [...skad.querySelectorAll("button, a, li, span, div")].find(e => !e.children.length && tekst(e) === t && widoczny(e));
      for (let i = 0; i < 4 && !nieZdjete && !pole() && kartaCv(); i++) {      // po nieudanej próbie już nie klika w menu, żeby nie przeszkadzać Ci w ręcznej zamianie
        let blok = kartaCv(); while (blok.parentElement && !napis("Więcej", blok)) blok = blok.parentElement;      // menu tej karty, a nie inne „Więcej” na stronie
        const w = napis("Więcej", blok); if (!w) break;
        nacisnij(w, i % 2); await az(() => napis("Usuń z formularza"), 2000);
        const u = napis("Usuń z formularza"); if (!u) continue;
        nacisnij(u, i % 2); await az(pole, 1500);
      }
      if (!await az(pole, nieZdjete ? 0 : 5000)) { nieZdjete = true; return false; }
      await wgraj(pole);
      return await az(() => naszPlik(wybraneCv()), 30000) ? cvGotowe() : false;
    }
    const pole = () => $('input[type=file][name$="fuCv"]');
    if (!pole() && !$("table.uploaded-cv-files")) return null;
    for (;;) {                                                // każde dodanie i usunięcie pliku może przeładować stronę: wtedy zaczyna się od nowa
      const w = wierszeCv(), obcy = w.find(x => !z.cvWgrane || !naszPlik(tekst(x)));
      if (w.length === 1 && !obcy) return cvGotowe();
      obceCv = obcy ? (tekst(obcy).match(PLIK) || [""])[0] : "";
      if (z.cvDodane && obcy) return "twoje";
      if (z.proby >= 10) return false;
      await zapamietaj({ proby: z.proby + 1 });
      const zbedny = obcy || w[1];
      if (zbedny) { await kliknij(zbedny.querySelector("a.btn-delete")); await az(() => wierszeCv().length < w.length, 20000); }
      else if (pole()) { await wgraj(pole); await az(() => wierszeCv().length > 0, 30000); }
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
  /* CV na stronie firmy: raz na jedno otwarcie strony, a nazwa pliku na stronie znaczy, że już tam jest */
  let wgranePola = new Set(), bezWyboru = new Set();
  const cvNaStronie = () => apl.wszystkie("*").some(e => !e.children.length && (e.textContent || "").length < 400 && naszPlik(e.textContent || "") || e.type === "file" && [...e.files].some(f => f.name === z.plik));
  async function dodajCv(p, e) {
    const k = p.opis + "|" + p.grupa;
    if (e.files.length || wgranePola.has(k) || cvNaStronie()) return;
    wgranePola.add(k);
    await ustawPlik(() => pole1(`[data-apl="${p.nr}"]`));
    if (!await az(cvNaStronie, 20000)) throw new Error("CV się nie dodało");
    await czekaj(1500);                                       // strona wysyła plik na serwer
    await az(() => !apl.wszystkie("progress, [role=progressbar], [aria-busy=true]").some(widoczny), 30000);
  }
  /* Miasto i podobne pola przyjmują tylko pozycję z listy podpowiedzi. Gdy jej nie ma, pole zostaje puste */
  const zListy = e => e.getAttribute("role") === "combobox" || /list|both/.test(e.getAttribute("aria-autocomplete") || "");
  async function wybierzZListy(p, e, wartosc) {
    const slowa = norm(wartosc) === "warszawa" ? ["warszawa", "warsaw"] : [norm(wartosc)], pasuje = t => slowa.some(s => norm(t).startsWith(s));
    if (pasuje(e.value)) return true;
    if (bezWyboru.has(nazwaPola(p))) return false;
    const opcja = () => apl.wszystkie("[role=option]").find(o => widoczny(o) && pasuje(apl.napis(o)));
    e.focus({ preventScroll: true }); e.value = wartosc; zdarzenia(e);
    await az(opcja, 5000);
    const o = opcja();
    if (o) { nacisnij(o, false); await czekaj(400); const jeszcze = opcja(); if (jeszcze) { nacisnij(jeszcze, true); await czekaj(400); } }
    else { bezWyboru.add(nazwaPola(p)); e.value = ""; zdarzenia(e); }
    e.blur();
    return !!o;
  }
  async function wypelnij(plan, cv) {
    const nieudane = [];
    for (const d of plan.pola) {
      const p = pola[d.nr]; if (!p || twoje.has(nazwaPola(p))) continue;
      const e = pole1(`[data-apl="${d.nr}"]`);
      try {
        if (d.rodzaj === "plik") { if (cv === null && e) await dodajCv(p, e); }
        else if (d.rodzaj === "zaznacz") { if (!e.checked) e.click(); if (!e.checked) nieudane.push(p.opis); }
        else if (d.rodzaj === "wartosc") {
          if (p.typ === "radio" || p.typ === "lista") { const o = pole1(`[data-apl="${d.nr}-${d.i}"]`); if (o && !o.checked) o.click(); }
          else if (p.typ === "select") { const o = [...e.options].find(o => tekst(o) === d.wartosc); if (o && e.value !== o.value) { e.value = o.value; zdarzenia(e); } }
          else if (d.wartosc && zListy(e)) { if (!await wybierzZListy(p, e, d.wartosc) && p.wymagane) nieudane.push(p.opis); }
          else if (d.wartosc && e.value !== d.wartosc) { e.focus({ preventScroll: true }); e.value = d.wartosc; zdarzenia(e); e.blur(); }
        }
      } catch (b) { nieudane.push(p.typ === "file" && p.grupa || p.opis); }
    }
    return nieudane;
  }
  const puste = p => { const e = pole1(`[data-apl="${p.nr}"]`); return p.opcje.length && p.typ !== "select" ? !apl.wszystkie(`[data-apl^="${p.nr}-"]`).some(o => o.checked) : !e || (p.typ === "checkbox" ? !e.checked : p.typ === "file" ? !e.files.length : !e.value); };

  async function pracuj() {
    z = await powiedz("zadanie");
    if (!z) return;
    if (z.program !== chrome.runtime.getManifest().version) { pokaz("Aplikator ma w folderze nową wersję, ale działa jeszcze stara. Zamknij go, uruchom start.bat, odśwież jego stronę i kliknij „Wyślij” przy tej ofercie jeszcze raz."); return; }
    twoje = new Set(z.twoje); plikCv = null; nieZdjete = false; wgranePola = new Set(); bezWyboru = new Set();
    if (/(^|\.)pracuj\.pl$/.test(location.hostname)) z.cvWgrane = z.cvDodane = false;      // odświeżona strona znów ma CV z konta; eRecruiter pamięta wgrane pliki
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
          plan = await powiedz("plan", { pola, przyciski: apl.przyciski(), konto: konto ? konto.value.trim() : "", cv: { true: "właściwe", false: "inne", twoje: "zmienione ręcznie" }[cv] || "" });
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
      for (const q of plan.pytania) { const e = pole1(`[data-apl="${q.nr}"]`) || pole1(`[data-apl="${q.nr}-0"]`); const r = e && (widoczny(e) ? e : e.closest("label, fieldset, div")); if (r) { r.style.outline = "3px solid #e0a020"; r.style.outlineOffset = "2px"; } }
      const napisy = [...brak().map(q => q.opis + (q.wymagane ? "" : " (nieobowiązkowe)")), ...nieudane.map(x => "sprawdź: " + x), ...(cv === false ? [`CV: ${obceCv ? `w formularzu jest „${obceCv}”. Usuń je i dodaj` : "dodaj"} plik ${z.plik}`] : [])];
      const sciezka = cv === false || cv === "twoje" ? z.sciezka || "" : "";
      const uwaga = [cv === "twoje" ? `W formularzu jest teraz CV „${obceCv}”, a nie ${z.plik}. Jeśli to pomyłka, usuń je i dodaj właściwe.` : "", plan.uwaga].filter(Boolean).join(" ");
      const przycisk = nr => nr === null ? null : pole1(`[data-aplb="${nr}"]`);
      const wyslij = przycisk(plan.wyslij), nastepna = przycisk(plan.dalej), bylo = odcisk();
      if (nastepna && !napisy.length && dalej < 12) {
        dalej++; pokaz("Ta strona gotowa, przechodzę dalej…");
        await kliknij(nastepna);
        if (await az(() => odcisk() !== bylo, 8000)) continue;
        pokaz(`Formularz nie przechodzi dalej. Sprawdź zaznaczone pola i kliknij „${apl.napis(nastepna)}”.`);
      } else {
        const cel = nastepna || wyslij, napis = cel ? apl.napis(cel) : "Wyślij";
        if (wyslij && !nastepna) { wyslij.style.outline = "3px solid #2fa35a"; wyslij.style.outlineOffset = "3px"; if (!napisy.length) wyslij.scrollIntoView({ block: "center" }); }
        pokaz(napisy.length ? `Resztę wypełniłem. Uzupełnij, a potem kliknij „${napis}”:` : `Gotowe.${cv === true || cv === null && wgranePola.size ? ` Dołączone CV: ${z.plik}.` : ""} Sprawdź formularz i kliknij „${napis}”.`, napisy, uwaga, sciezka);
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
