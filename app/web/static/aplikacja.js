"use strict";
const TOKEN = document.querySelector('meta[name="aplikator-token"]').content;
const $ = s => document.querySelector(s);
const S = { status: "czeka_na_decyzje", oferty: [], stan: null, otwarte: new Map(), szukajka: "" };
const WYSLANE = ["wyslana", "dostarczona", "obejrzana", "wymaga_dzialania", "nabor_zamkniety", "odmowa"];
const DO_WYSLANIA = ["czeka_na_decyzje", "do_recznego", "blad"];

/* --- drobne narzędzia --- */
function h(tag, atr = {}, ...dzieci) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(atr || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k === "html") e.innerHTML = v;            // tylko HTML z serwera, już zabezpieczony
    else if (k in e && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const d of dzieci.flat(3)) if (d != null && d !== false) e.append(d.nodeType ? d : document.createTextNode(d));
  return e;
}
async function api(sciezka, cialo) {
  const o = cialo === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json", "X-Aplikator": TOKEN }, body: JSON.stringify(cialo) };
  let r;
  try { r = await fetch("/api" + sciezka, o); } catch { throw new Error("Aplikacja nie odpowiada. Sprawdź, czy jej okno jest otwarte"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.blad || "Coś poszło nie tak");
  return d;
}
let zegarDymka;
function dymek(t, zle) {
  const d = $("#dymek"); d.textContent = t; d.className = "dymek widac" + (zle ? " zle" : "");
  clearTimeout(zegarDymka); zegarDymka = setTimeout(() => d.className = "dymek", Math.max(zle ? 7000 : 4200, t.length * 70));
}
const probuj = f => async (...a) => { try { return await f(...a); } catch (e) { dymek(e.message, true); } };
function data(iso, z_godzina) {
  if (!iso) return "";
  const d = naDate(iso); if (isNaN(d)) return "";
  const dz = new Date(), w = new Date(dz - 864e5), g = d.toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit" });
  const ten = x => x.toDateString() === d.toDateString();
  const t = ten(dz) ? "dzisiaj" : ten(w) ? "wczoraj" : d.toLocaleDateString("pl-PL", { day: "numeric", month: "short", year: d.getFullYear() === dz.getFullYear() ? undefined : "numeric" });
  return z_godzina ? `${t}, ${g}` : t;
}
const naDate = iso => /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(iso + "T12:00") : new Date(iso);
/* Ile dni do końca naboru: 0 = dzisiaj, null = ogłoszenie nie podaje terminu */
function zostalo(iso) {
  const d = iso ? naDate(iso) : NaN; if (isNaN(d)) return null;
  const dz = new Date(), polnoc = x => new Date(x.getFullYear(), x.getMonth(), x.getDate());
  return Math.round((polnoc(d) - polnoc(dz)) / 864e5);
}
function termin(iso) {
  const n = zostalo(iso); if (n == null) return null;
  const kiedy = n < 0 ? "Nabór zakończony" : n === 0 ? "Nabór tylko do dziś" : n === 1 ? "Nabór do jutra" : "Nabór do " + naDate(iso).toLocaleDateString("pl-PL", { day: "numeric", month: "short" });
  return h("span", { class: "termin" + (n <= 3 ? " pilny" : "") }, kiedy);
}
const TRYB = { "praca zdalna": "zdalnie", "praca hybrydowa": "hybrydowo", "praca stacjonarna": "stacjonarnie", "praca mobilna": "praca w terenie" };
function miejsce(o) {
  const m = /^(?:.*,\s*)?([^,]+),\s*(Warszawa)$/.exec(o.lokalizacja || ""), l = m ? `${m[2]}, ${m[1]}` : o.lokalizacja;
  const t = (o.tryb || "").replace(/ stacjonarnie\)/g, " w biurze)").replace(/praca (zdalna|hybrydowa|stacjonarna|mobilna)/g, x => TRYB[x]);
  return [l, t].filter(Boolean).join(", ") || "Miejsce niepodane";
}
const wielka = s => s ? s[0].toUpperCase() + s.slice(1) : s;

/* --- kto to napisał: model językowy (Gemini, Claude, GPT), automat z gotowych zdań Master CV czy Ty --- */
const OPIS_AUTORA = { model: n => `Napisał ${n} pod to ogłoszenie, a program sprawdził z Master CV`, automat: () => "Automat wybrał gotowe zdania z Master CV", ty: () => "Twoja poprawka" };
const znaczek = (kto, a) => h("span", { class: "autor " + kto, title: OPIS_AUTORA[kto](a.model) }, { model: a.model, automat: "automat", ty: "Ty" }[kto]);
const autorzyCv = a => ["model", "ty", "automat"].filter(k => a.podsumowanie === k || a.punkty[k]);
function pisal(a) {
  if (!a) return null;
  const cv = autorzyCv(a), lista = k => k.map(x => [" ", znaczek(x, a)]);
  if (cv.length === 1 && cv[0] === a.wiadomosc) return h("p", { class: "pisal" }, h("span", {}, "Wiadomość i CV:", lista(cv)));
  return h("p", { class: "pisal" }, h("span", {}, "Wiadomość:", lista([a.wiadomosc])), h("span", {}, "CV:", lista(cv)));
}
function ktoNapisal(p) {
  if (!p.autorzy) return null;
  const a = p.autorzy, jacy = ["model", "ty", "automat"].filter(k => a.punkty[k]);
  const ile = jacy.map((k, i) => [i ? ", " : "", znaczek(k, a), jacy.length > 1 ? ` ${a.punkty[k]}` : ""]);
  return h("section", { class: "kto" }, h("h3", {}, "Kto to napisał"),
    h("dl", {}, h("div", {}, h("dt", {}, "Wiadomość"), h("dd", {}, znaczek(a.wiadomosc, a))), h("div", {}, h("dt", {}, "Podsumowanie w CV"), h("dd", {}, znaczek(a.podsumowanie, a))), h("div", {}, h("dt", {}, "Punkty CV"), h("dd", {}, ile))),
    a.powod ? h("p", { class: "uwaga-autora" }, a.powod) : a.odpadlo.length ? h("p", { class: "uwaga-autora" }, `Wiadomość od ${a.model} odpadła w kontroli, bo były w niej słowa bez pokrycia w Master CV: ${a.odpadlo.map(x => `„${x}”`).join(", ")}.`) : null,
    h("p", { class: "legenda" }, `Automat niczego nie wymyśla: wybiera gotowe zdania z Master CV${a.zdania ? ` (autor: ${a.zdania})` : ""}.`));
}

/* --- pasek boczny i stan --- */
async function odswiezStan() {
  const st = S.stan = await api("/stan");
  S.doRestartu = !st.wersja || st.wersja.dziala !== st.wersja.w_folderze;       // pliki są nowsze niż działający program
  st.okno ??= ""; st.pomocnik ??= null;                                          // strona nowsza niż działający program
  const grupy = [["czeka_na_decyzje", "do_recznego", "blad"], ["wyslana", "dostarczona", "obejrzana", "wymaga_dzialania", "nabor_zamkniety", "odmowa"], ["nie_wysylaj", "odfiltrowana"]];
  const ul = $("#statusy"); const poz = [];
  const guzik = (k, nazwa, ile, przerwa) => h("li", { class: przerwa ? "przerwa" : null }, h("button", { type: "button", "aria-current": S.status === k ? "true" : null, onclick: () => pokaz(k) },
    h("span", {}, nazwa), h("span", { class: "ile" + (ile ? "" : " zero") }, String(ile))));
  grupy.forEach((g, i) => {
    g.forEach((k, j) => poz.push(guzik(k, st.statusy[k], st.liczniki[k], i && !j)));
    if (i === 1) poz.push(guzik("maile", "Maile do sprawdzenia", st.do_sprawdzenia));
  });
  ul.replaceChildren(...poz);
  $("#postep").textContent = st.postep.trwa ? st.postep.opis + "…" : "";
  $("#szukaj").disabled = st.postep.trwa;
  $("#szukaj").textContent = st.postep.trwa && !["cv", "kontrola"].includes(st.postep.rodzaj) ? "Szukam…" : "Szukaj ofert teraz";
  document.title = (st.liczniki.czeka_na_decyzje ? `(${st.liczniki.czeka_na_decyzje}) ` : "") + "Aplikator";
  lacza(st); komunikaty(st); przyciskCv(st);
  return st;
}
/* Przepisanie przez model wszystkich CV, które ułożyły reguły */
const PRZEPISYWANIE = st => st.postep.trwa && st.postep.rodzaj === "cv";
function przyciskCv(st) {
  const b = $("#przepisz"), n = st.do_przepisania || 0, trwa = PRZEPISYWANIE(st), m = st.llm.model || "";
  const kto = m.startsWith("gemini") ? "Gemini" : m.startsWith("claude") ? "Claude" : "model językowy";
  b.hidden = S.status !== "czeka_na_decyzje" || !(trwa || n && st.llm.gotowy && !st.postep.trwa);
  if (trwa) { b.textContent = "Zatrzymaj przepisywanie"; b.disabled = S.zatrzymuje; }
  else { b.textContent = `Przepisz CV przez ${kto} (${n})`; b.disabled = false; S.zatrzymuje = false; }
  b.onclick = probuj(async () => {
    if (trwa) { S.zatrzymuje = b.disabled = true; await api("/przepisz/zatrzymaj", {}); return dymek("Kończę zaczęte CV i przestaję"); }
    const zl = m === "gemini-3.8-flash" ? Math.ceil(n * (new Date() < new Date(2027, 0, 1) ? 0.08 : 0.15)) : 0;
    if (!confirm(`Przepisać przez ${m} CV i wiadomości do ${n} ofert?\n\nZacznę od tych, których nabór zaraz się kończy.${zl ? ` Na płatnym koncie zejdzie na to szacunkowo ok. ${zl} zł.` : ""} Ofert z Twoimi poprawkami nie ruszę i niczego nie wyślę.`)) return;
    await api("/przepisz", {}); await odswiezStan(); dymek("Przepisuję CV. Możesz w tym czasie przeglądać oferty");
  });
  if (S.przepisywal && !trwa) {
    const w = st.ostatnie.cv && st.ostatnie.cv.wynik || {};
    dymek(`Przepisane CV: ${w.przepisane || 0} z ${w.wszystkie || 0}. Przy każdej ofercie widać, kto napisał tekst`, !!w.przerwane);
  }
  S.przepisywal = trwa;
}
function lacza(st) {
  const godz = iso => iso ? new Date(iso).toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit" }) : "";
  const p = st.poczta, ost = st.ostatnie;
  const dl = [];
  const para = (t, ...d) => dl.push(h("dt", {}, t), h("dd", {}, ...d));
  para("Szukanie ofert", ost.szukanie ? `Ostatnio: ${data(ost.szukanie.koniec, true)}. ` : "Jeszcze nie szukałem. ", st.nastepne.szukanie ? `Następne: ${godz(st.nastepne.szukanie)}` : "");
  if (st.autostart.dostepny) para("Start z Windowsem", st.autostart.wlaczony ? "Włączony. " : "Wyłączony. ", h("button", { type: "button", onclick: probuj(async () => {
    const a = await api("/autostart", { wlacz: !st.autostart.wlaczony });
    dymek(a.wlaczony ? "Aplikacja będzie startować razem z Windowsem, w zminimalizowanym oknie" : "Aplikacja nie będzie już startować razem z Windowsem"); await odswiezStan();
  }) }, st.autostart.wlaczony ? "Wyłącz" : "Włącz"));
  if (st.pomocnik) para("Pomocnik w przeglądarce", POMOCNIK() ? `Działa, wersja ${POMOCNIK()}${POMOCNIK() === st.pomocnik.wersja ? "" : `. W folderze jest nowsza (${st.pomocnik.wersja}): wejdź na chrome://extensions i kliknij przy nim strzałkę odświeżania`}` : "Nie ma go w tej przeglądarce. ", POMOCNIK() ? "" : h("button", { type: "button", onclick: jakDodac }, "Jak go dodać"));
  if (p.gotowa) para("Poczta", ost.poczta ? `Sprawdzona: ${data(ost.poczta.koniec, true)}. ` : "Podłączona. ", h("button", { type: "button", onclick: probuj(sprawdzPoczte) }, "Sprawdź teraz"));
  else if (p.gmail_api) para("Poczta", "Niepołączona. ", h("a", { href: "/gmail/polacz" }, "Połącz Gmail"));
  else para("Poczta", "Niepodłączona. Wpisz GMAIL_HASLO_APLIKACJI w pliku .env");
  para("Model językowy", st.llm.gotowy ? `${st.llm.model}. ${st.llm.blad || st.llm.uwaga || ""}` : st.llm.blad || "Brak klucza (LLM_DOSTAWCA i LLM_KLUCZ w .env). CV układają reguły z Master CV");
  para("Powiadomienia na telefon", (st.powiadomienia || []).length ? "Włączone: " + st.powiadomienia.join(", ") : "Brak. Wpisz DISCORD_WEBHOOK w pliku .env");
  para("Jooble", st.jooble ? "Klucz wpisany" : "Brak klucza (JOOBLE_KLUCZ w .env)");
  $("#lacza").replaceChildren(...dl);
}
/* Dodatek, który wypełnia formularze w tej przeglądarce (folder pomocnik). Sam zgłasza się stronie */
const POMOCNIK = () => document.documentElement.dataset.pomocnik || "";
new MutationObserver(() => { if (S.stan) { lacza(S.stan); komunikaty(S.stan); } }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-pomocnik"] });
const kopiuj = (t, co) => probuj(async () => { try { await navigator.clipboard.writeText(t); } catch { throw new Error("Przeglądarka nie pozwoliła skopiować"); } dymek(`${co}: skopiowane`); });
const guzikKopiuj = (t, co, napis) => h("button", { type: "button", class: "zwykly", onclick: kopiuj(t, co) }, napis);
function jakDodac() {
  const f = S.stan.pomocnik.folder, d = h("dialog", { class: "okno" }, h("h3", {}, "Pomocnik formularzy"),
    h("p", {}, "Wpisuje w formularzu dane, które zatwierdziłeś: pola, CV i zgody, także na kolejnych stronach. Przycisk wysyłający klikasz Ty."),
    h("ol", {}, h("li", {}, "Skopiuj adres strony z dodatkami i wklej go w pasku przeglądarki. ", guzikKopiuj("chrome://extensions", "Adres", "Kopiuj chrome://extensions")),
      h("li", {}, "Włącz „Tryb dewelopera” w prawym górnym rogu."), h("li", {}, "Skopiuj adres folderu. ", guzikKopiuj(f, "Folder", "Kopiuj adres folderu"), h("code", {}, f)),
      h("li", {}, "Kliknij „Załaduj rozpakowane”, wklej adres folderu i potwierdź."), h("li", {}, "Wróć tutaj. Gdy wszystko jest gotowe, w „Połączeniach” zobaczysz, że pomocnik działa.")),
    h("button", { type: "button", class: "glowny", onclick: () => d.close() }, "Zamknij"));
  d.addEventListener("close", () => d.remove()); document.body.append(d); d.showModal();
}
function komunikaty(st) {
  const k = [], pasek = (...d) => k.push(h("div", { class: "komunikat" }, ...d));
  if (S.doRestartu) pasek(h("p", {}, "W folderze jest nowa wersja aplikacji. Zamknij czarne okno i uruchom start.bat, żeby zaczęła działać."));
  if (st.przyklad) pasek(h("p", {}, st.proba ? "Ogłoszenia i osoba w CV są wymyślone. Żeby szukać naprawdę, uruchom start.bat i wpisz swoje dane w plikach config.yaml i master_cv.yaml."
    : "CV i dane do formularzy opisują wymyśloną osobę. Wpisz swoje w plikach config.yaml i master_cv.yaml, usuń w nich wiersz „przyklad: true” i uruchom aplikację ponownie. Do tego czasu nic nie zostanie wysłane."));
  if (st.okno === "w_tle") pasek(h("p", {}, "Okno Chrome tej aplikacji działa jeszcze w tle. Zamykam je, to potrwa około pół minuty."));
  else if (st.okno) pasek(h("p", {}, "Otwarte jest okno Chrome tej aplikacji. Gdy skończysz, zamknij je całe, ze wszystkimi kartami. Nie widzisz go? Naciśnij Ctrl+Shift+Esc i w części „Procesy w tle” zakończ „Google Chrome”."));
  if (st.pomocnik && st.pomocnik.oferty && !POMOCNIK() && !st.proba) pasek(h("p", {}, "Formularze z Pracuj.pl i ze stron firm otwierają się teraz w Twojej przeglądarce. Dodaj do niej pomocnika, a wypełni je za Ciebie razem z CV i zgodami."), h("button", { type: "button", class: "zwykly", onclick: jakDodac }, "Dodaj pomocnika"));
  const w = st.ostatnie.szukanie && st.ostatnie.szukanie.wynik || {};
  for (const i of w.interwencje || []) k.push(h("div", { class: "komunikat" }, h("p", {}, `${i.zrodlo}: ${i.opis}.`),
    h("button", { type: "button", class: "zwykly", onclick: probuj(async () => { await api("/przegladarka", { adres: i.adres }); dymek("Otwieram okno przeglądarki. Po potwierdzeniu zamknij je i uruchom szukanie ponownie"); }) }, "Otwórz w przeglądarce")));
  if ((w.bledy || []).length) k.push(h("div", { class: "komunikat" }, h("p", {}, "Ostatnie szukanie: " + w.bledy.slice(0, 3).join("; ") + (w.bledy.length > 3 ? ` i ${w.bledy.length - 3} więcej` : ""))));
  const b = st.ostatnie.poczta && st.ostatnie.poczta.wynik && st.ostatnie.poczta.wynik.blad;
  if (b) k.push(h("div", { class: "komunikat" }, h("p", {}, "Poczta: " + b)));
  const cv = st.ostatnie.cv && st.ostatnie.cv.wynik;
  if (cv && cv.przerwane && st.do_przepisania && !st.postep.trwa && cv.przerwane !== st.llm.blad) k.push(h("div", { class: "komunikat" }, h("p", {}, `Przepisywanie CV stanęło po ${cv.przepisane} z ${cv.wszystkie}. ${cv.przerwane}`)));
  if (st.llm.blad) k.push(h("div", { class: "komunikat" }, h("p", {}, "Model językowy: " + st.llm.blad)));
  if (!st.poczta.gotowa && !st.przyklad && S.status === "czeka_na_decyzje") k.push(h("div", { class: "komunikat" }, h("p", {}, "Podłącz pocztę, żeby nie dostawać ofert, na które już aplikowałeś, i widzieć odpowiedzi firm.")));
  $("#komunikaty").replaceChildren(...k);
}
async function sprawdzPoczte() {
  dymek("Sprawdzam pocztę…");
  const w = await api("/poczta", {});
  if (w.blad) throw new Error(w.blad);
  dymek(w.juz_trwa ? "Sprawdzanie poczty już trwa" : `Poczta sprawdzona. Zmienione statusy: ${w.zmiany}, dodane aplikacje: ${w.dodane}, do sprawdzenia: ${w.do_sprawdzenia}`);
  await odswiezStan(); await wczytajListe();
}

/* --- lista --- */
async function pokaz(status) {
  S.status = status; S.otwarte.clear(); history.replaceState(null, "", "#" + status);
  await probuj(odswiezStan)(); await wczytajListe(); window.scrollTo(0, 0);
}
const wczytajListe = probuj(async () => {
  if (S.status === "maile") return pokazMaile();
  $("#szukajka").hidden = false;
  $("#tytul-listy").textContent = S.stan ? S.stan.statusy[S.status] : "";
  S.oferty = await api(`/oferty?status=${S.status}&q=${encodeURIComponent(S.szukajka)}`);
  rysujListe();
});
function rysujListe() {
  const l = $("#lista");
  if (!S.oferty.length) return l.replaceChildren(pusto());
  const rzad = o => { const e = wiersz(o); if (S.otwarte.has(o.id)) dolozSrodek(e, o); return e; };
  if (S.status !== "czeka_na_decyzje") return l.replaceChildren(...S.oferty.map(rzad));
  const kupki = GRUPY.map(() => []);
  for (const o of S.oferty) kupki[GRUPY.findIndex(([, pasuje]) => pasuje(o))].push(o);
  kupki[0].sort((a, b) => zostalo(a.wygasa) - zostalo(b.wygasa) || b.punkty - a.punkty);
  l.replaceChildren(...kupki.flatMap((k, i) => k.length ? [h("h3", { class: "grupa" }, GRUPY[i][0], h("span", { class: "ile" }, String(k.length))), ...k.map(rzad)] : []));
}
/* Kolejność na liście do decyzji. Oferta trafia do pierwszej grupy, do której pasuje */
const GRUPY = [
  ["Nabór kończy się w ciągu 3 dni", o => { const n = zostalo(o.wygasa); return n != null && n <= 3; }],
  ["Tylko dla studentów", o => o.student],
  ["Pozostałe", o => o.priorytet !== 3],
  ["Staże z innych branż", () => true],
];
function policzGrupy() {
  document.querySelectorAll("#lista .grupa").forEach(g => {
    let n = 0; for (let e = g.nextElementSibling; e && !e.classList.contains("grupa"); e = e.nextElementSibling) n++;
    if (n) g.querySelector(".ile").textContent = n; else g.remove();
  });
}
function pusto() {
  if (S.szukajka) return h("div", { class: "pusto" }, h("h3", {}, "Nic nie pasuje"), h("p", {}, `Na tej liście nie ma pozycji z „${S.szukajka}”.`));
  const n = S.stan && S.stan.nastepne.szukanie;
  const t = {
    czeka_na_decyzje: ["Nie ma ofert do decyzji", n ? `Następne szukanie o ${new Date(n).toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit" })}. Możesz też poszukać od razu.` : "Uruchom szukanie, żeby zebrać oferty."],
    do_recznego: ["Nic nie czeka na ręczne wysłanie", "Trafią tu oferty, których formularz musisz dokończyć sam."],
    odfiltrowana: ["Filtr niczego jeszcze nie odrzucił", "Każda odrzucona oferta będzie tu z powodem i przyciskiem przywracania."],
    nie_wysylaj: ["Nie odrzuciłeś żadnej oferty", "Oferty, przy których klikniesz „Nie wysyłaj”, trafią tutaj."],
    blad: ["Nie ma błędów", "Trafią tu aplikacje, przy których wysyłka się nie udała albo nie ma pewności, czy doszła."],
  }[S.status] || ["Pusto", "Nie ma teraz aplikacji z tym statusem."];
  return h("div", { class: "pusto" }, h("h3", {}, t[0]), h("p", {}, t[1]), S.status === "czeka_na_decyzje" ? h("button", { class: "glowny", type: "button", onclick: szukaj }, "Szukaj ofert teraz") : null);
}
function wiersz(o) {
  const e = h("article", { class: "oferta" + (!o.obejrzane_przeze_mnie && o.status === "czeka_na_decyzje" ? " nowa" : ""), id: "o" + o.id });
  const otw = S.otwarte.has(o.id);
  const b = h("button", { type: "button", class: "otworz", "aria-expanded": String(otw), onclick: () => przelacz(e, o) },
    h("span", { class: "punkty", title: "Dopasowanie do Twojego profilu, od 1 do 99" }, o.punkty ? String(o.punkty) : ""),
    h("span", {}, h("span", { class: "tytul" }, o.tytul), h("span", { class: "firma" }, o.firma || "Firma niepodana"),
      DO_WYSLANIA.includes(o.status) && (o.wygasa || o.student) ? h("span", { class: "znaki" }, termin(o.wygasa), o.student ? h("span", {}, "Tylko dla studentów") : null) : null, o.powod ? h("span", { class: "powod" }, o.powod) : null),
    h("span", { class: "meta" }, h("span", { class: "firma" }, miejsce(o)),
      h("span", { class: "firma cicho" }, wielka((o.umowa || []).join(", ")) || "Umowa niepodana"), o.stawka ? h("span", { class: "firma stawka" }, o.stawka) : null),
    h("span", { class: "kiedy cicho" }, h("span", { class: "firma" }, o.portal), WYSLANE.includes(o.status) ? data(o.zmiana_statusu) : "znaleziona " + data(o.znaleziono)));
  e.append(h("div", { class: "wiersz" }, b, szyna(o, e)));
  return e;
}
function szyna(o, e) {
  if (o.wysylka) return h("div", { class: "szyna" }, h("button", { class: "wyslij", disabled: true }, "Wysyłam…"), h("button", { class: "nie", disabled: true }, "Nie wysyłaj"), pisal(o.autorzy));
  if (DO_WYSLANIA.includes(o.status)) return h("div", { class: "szyna" },
    h("button", { type: "button", class: "wyslij", onclick: ev => wyslij(o, e, ev.currentTarget) }, "Wyślij"), h("button", { type: "button", class: "nie", onclick: () => nieWysylaj(o) }, "Nie wysyłaj"), pisal(o.autorzy));
  const d = h("div", { class: "szyna jedna" }, h("p", { class: "status s-" + o.status }, S.stan.statusy[o.status]));
  if (o.mail_url) d.append(h("a", { href: o.mail_url, target: "_blank", rel: "noopener" }, `Mail z ${data(o.zmiana_statusu)}`));
  if (["odfiltrowana", "nie_wysylaj"].includes(o.status)) d.append(h("button", { type: "button", class: "zwykly", onclick: probuj(async () => { await api(`/oferty/${o.id}/przywroc`, {}); dymek("Oferta wróciła na listę do decyzji"); await odswiezStan(); await wczytajListe(); }) }, "Przywróć na listę"));
  return d;
}
async function przelacz(e, o, wymus) {
  const b = e.querySelector(".otworz"), byl = e.querySelector(".srodek");
  if (byl && !wymus) {
    if (S.otwarte.get(o.id)?.zmiany.size && !confirm("Masz niezapisane zmiany w tej ofercie. Zamknąć bez zapisywania?")) return;
    byl.remove(); S.otwarte.delete(o.id); e.classList.remove("rozwinieta"); b.setAttribute("aria-expanded", "false"); return;
  }
  b.setAttribute("aria-expanded", "true"); e.classList.remove("nowa"); o.obejrzane_przeze_mnie = 1;
  await pobierzSrodek(e, o);
}
const pobierzSrodek = probuj(async (e, o) => { ustawSrodek(e, o, await api("/oferty/" + o.id)); });
function ustawSrodek(e, o, d) { S.otwarte.set(o.id, { d, zmiany: new Map(), karta: S.otwarte.get(o.id)?.karta || "zmiany" }); dolozSrodek(e, o); }
function dolozSrodek(e, o) {
  const x = S.otwarte.get(o.id);
  e.querySelector(".srodek")?.remove(); e.append(srodek(e, o, x)); e.classList.add("rozwinieta");
  if (DO_WYSLANIA.includes(o.status)) odswiezSzyne(e, o);
  if (!x.d.paczka && !x.d.wyslana) czekajNaCv(o, x);
}
/* CV powstaje w tle: podgląd pojawia się sam, gdy będzie gotowe */
async function czekajNaCv(o, x) {
  if (x.czeka) return; x.czeka = true;
  while (S.otwarte.get(o.id) === x) {
    await new Promise(r => setTimeout(r, 1500));
    let d; try { d = await api("/oferty/" + o.id); } catch { continue; }
    const e = $("#o" + o.id);
    if (d.paczka && e && S.otwarte.get(o.id) === x) return ustawSrodek(e, o, d);
  }
}

/* --- rozwinięta oferta --- */
function srodek(e, o, x) {
  const { oferta: f, historia, pytania, paczka } = x.d, s = f.sekcje || {}, k = f.fakty || {};
  const lista = a => a && a.length ? skracana(a) : h("p", { class: "brak" }, "brak informacji");
  const fakty = pary => h("dl", { class: "fakty" }, pary.map(([t, v]) => h("div", {}, h("dt", {}, t), h("dd", { class: v ? null : "brak" }, v || "brak informacji"))));
  const d = h("div", { class: "srodek" });
  if ((f.za || []).length || (f.ryzyka || []).length) d.append(h("div", { class: "uwagi" }, (f.za || []).length ? h("p", { class: "plus" }, f.za.join(", ")) : null, (f.ryzyka || []).map(r => h("p", { class: "minus" }, r))));
  d.append(h("div", { class: "trzy" },
    h("section", {}, h("h3", {}, "Czego wymaga"), lista(s.wymaga), h("h4", {}, "Mile widziane"), lista(s.mile_widziane), k.student ? fakty([["Status studenta", "wymagany"]]) : null),
    h("section", {}, h("h3", {}, "Czego oczekuje"), lista(s.oczekuje), fakty([["Godziny", k.godziny || (f.wymiar || []).join(", ")], ["Dyspozycyjność", k.dyspozycyjnosc], ["Start", k.start], ["Okres", k.okres]])),
    h("section", {}, h("h3", {}, "Co oferuje"), lista(s.oferuje), fakty([["Umowa", (f.umowa || []).join(", ")], ["Stawka", k.stawka && !k.stawka.includes(f.stawka) ? f.stawka : k.stawka || f.stawka], ["Po stażu", k.po_stazu], ["Zaliczenie praktyk", k.praktyki_studenckie]]))));
  d.append(h("p", { class: "odnosniki" }, h("a", { href: f.adres, target: "_blank", rel: "noopener noreferrer" }, "Zobacz oryginalne ogłoszenie"), (f.linki || []).map(l => h("a", { href: l.adres, target: "_blank", rel: "noopener noreferrer" }, "Też na: " + l.portal)),
    f.wygasa ? h("span", { class: "cicho" }, "Ważne do " + data(f.wygasa)) : null));
  if (f.tresc) d.append(h("details", { class: "pelna" }, h("summary", {}, "Pełna treść ogłoszenia"), h("pre", {}, f.tresc)));
  d.append(x.d.wyslana ? wyslaneInfo(f, historia, paczka) : podglad(e, o, x, f, historia, pytania, paczka));
  return d;
}
const punkt = t => h("li", { class: /:$/.test(t) && t.length < 70 ? "pod" : null }, t);
function skracana(a, ile = 8) {
  const ul = h("ul", {}, a.slice(0, ile).map(punkt));
  if (a.length <= ile) return ul;
  const b = h("button", { type: "button", class: "wiecej", onclick: () => { ul.append(...a.slice(ile).map(punkt)); b.remove(); } }, `Pokaż pozostałe (${a.length - ile})`);
  return h("div", {}, ul, b);
}
function historiaLista(hist) {
  return h("ol", { class: "historia" }, [...hist].reverse().map(w => h("li", {}, h("time", {}, data(w.czas, true)), h("span", {}, h("b", {}, S.stan.statusy[w.na] || w.na), w.opis ? ". " + w.opis + " " : " ", w.mail_url ? h("a", { href: w.mail_url, target: "_blank", rel: "noopener" }, "Otwórz mail") : null))));
}
function wyslaneInfo(f, hist, p) {
  return h("section", { class: "podglad" }, h("header", {}, h("h3", {}, "Co poszło do firmy"), f.pdf_wyslany && p ? pisal(p.autorzy) : null),
    f.pdf_wyslany ? h("div", { class: "dwa" }, h("iframe", { class: "pdf", title: "Wysłane CV", src: `/api/oferty/${f.id}/wyslane.pdf#navpanes=0&view=FitH` }), h("div", { class: "blok" }, h("h3", {}, "Historia"), historiaLista(hist)))
      : h("div", {}, h("p", { class: "cicho" }, "Ta aplikacja została wysłana poza tym programem, więc nie ma tu pliku CV."), h("div", { class: "blok" }, h("h3", {}, "Historia"), historiaLista(hist))));
}
function poUlozeniu(o, d) {
  if (!d.paczka.autorzy) return;
  const a = d.paczka.autorzy, n = a.punkty.model;
  const model = [a.wiadomosc === "model" && "wiadomość", a.podsumowanie === "model" && "podsumowanie", n && `${n} ${n === 1 ? "punkt" : n % 10 > 1 && n % 10 < 5 && (n < 12 || n > 14) ? "punkty" : "punktów"} CV`].filter(Boolean);
  dymek(a.powod || (model.length ? `${a.model} napisał: ${model.join(", ")}. Resztę ułożył automat` : "Ułożył automat z gotowych zdań Master CV"), !!a.powod);
}
/* Podpis przy przyciskach ma się zgadzać z treścią, którą właśnie widać */
function odswiezSzyne(e, o) {
  const p = S.otwarte.get(o.id)?.d.paczka; if (!p?.autorzy) return;
  o.autorzy = p.autorzy; const stary = e.querySelector(".szyna .pisal"), nowy = pisal(p.autorzy);
  stary ? stary.replaceWith(nowy) : e.querySelector(".szyna")?.append(nowy);
}
function podglad(e, o, x, f, hist, pytania, p) {
  if (!p) return h("section", { class: "podglad" }, h("header", {}, h("h3", {}, "Co zostanie wysłane")), h("p", { class: "cicho" }, "CV do tej oferty czeka w kolejce i pokaże się tu samo."),
    h("button", { type: "button", class: "zwykly", onclick: probuj(async ev => { ev.target.disabled = true; ev.target.textContent = "Przygotowuję…"; const d = await api(`/oferty/${o.id}/przygotuj`, {}); poUlozeniu(o, d); ustawSrodek(e, o, d); odswiezSzyne(e, o); }) }, "Przygotuj teraz"));
  const pasek = h("div", { class: "zapis", hidden: !x.zmiany.size }, h("p", {}, "Masz niezapisane zmiany. Zapisz je, żeby wysłać."),
    h("button", { type: "button", class: "zwykly", onclick: () => { x.zmiany.clear(); dolozSrodek(e, o); blokuj(false); } }, "Cofnij"), h("button", { type: "button", class: "glowny", onclick: probuj(zapisz) }, "Zapisz zmiany"));
  const blokuj = t => { const w = e.querySelector(".szyna .wyslij"); if (w && !o.wysylka) { w.disabled = t; w.title = t ? "Najpierw zapisz zmiany" : ""; } };
  const zmiana = (kl, v, org) => { v === org ? x.zmiany.delete(kl) : x.zmiany.set(kl, v); pasek.hidden = !x.zmiany.size; blokuj(!!x.zmiany.size); };
  async function zapisz(ev) { const b = ev.currentTarget; b.disabled = true; b.textContent = "Zapisuję…"; try { ustawSrodek(e, o, await api(`/oferty/${o.id}/edytuj`, { zmiany: Object.fromEntries(x.zmiany) })); blokuj(false); dymek("Zmiany zapisane, PDF odświeżony"); } finally { b.disabled = false; b.textContent = "Zapisz zmiany"; } }

  const temat = h("input", { type: "text", id: "t" + o.id, value: x.zmiany.get("temat") ?? p.temat, oninput: ev => zmiana("temat", ev.target.value, p.temat) });
  const licznik = h("p", { class: "legenda" }), policz = () => {           // formularz liczy nowy wiersz jako dwa znaki
    const n = tresc.value.length + tresc.value.split("\n").length - 1; licznik.textContent = `${n} z ${p.limit} znaków, tyle przyjmuje Pracuj.pl`; licznik.classList.toggle("za-dlugo", n > p.limit);
  };
  const tresc = h("textarea", { id: "w" + o.id, oninput: ev => { zmiana("wiadomosc", ev.target.value, p.wiadomosc); if (p.limit) policz(); } }); tresc.value = x.zmiany.get("wiadomosc") ?? p.wiadomosc;
  if (p.limit) policz();
  blokuj(!!x.zmiany.size);
  return h("section", { class: "podglad" },
    h("header", {}, h("h3", {}, "Co zostanie wysłane"), h("p", { class: "cicho" }, `${f.sposob.opis}.`), h("p", { class: "cicho" }, p.jezyk === "pl" ? "Wersja polska." : "Wersja angielska.")),
    ktoNapisal(p),
    pytania.length ? h("div", { class: "blok" }, h("h3", {}, "Pytania z formularza"), pytania.map(q => pytanie(e, o, q))) : null,
    h("div", { class: "dwa" },
      h("div", {}, karty(x, o, p, zmiana)),
      h("div", {},
        h("div", { class: "blok" }, h("label", { for: "t" + o.id }, "Temat e-maila"), temat),
        h("div", { class: "blok" }, h("label", { for: "w" + o.id }, "Wiadomość ", p.autorzy ? znaczek(p.autorzy.wiadomosc, p.autorzy) : null), tresc, p.limit ? licznik : null,
          p.nowe_w_wiadomosci.length ? h("p", { class: "legenda" }, "Słowa spoza Master CV: ", p.nowe_w_wiadomosci.map((w, i) => [i ? ", " : "", h("mark", {}, w)])) : null),
        p.braki.length ? h("div", { class: "blok" }, h("h3", {}, "W ogłoszeniu, a nie ma w Twoim CV"), h("p", { class: "legenda", style: "margin:0 0 .4rem" }, "„Znam to” dopisuje umiejętność do CV. „Chcę się nauczyć” wspomina o niej w wiadomości."), p.braki.map(n => h("div", { class: "umiejetnosc" }, h("b", {}, n), h("span", {}, umiej(e, o, n, "znam", "Znam to"), " ", umiej(e, o, n, "ucze_sie", "Chcę się nauczyć"))))) : null,
        f.sposob.tryb === "przegladarka" || o.status === "do_recznego" ? h("div", { class: "blok" }, h("h3", {}, "Do formularza"), h("p", { class: "legenda", style: "margin:0 0 .5rem" }, POMOCNIK() ? "Pomocnik wpisze wszystko sam. Gdyby czegoś zabrakło, skopiuj to stąd." : "Skopiuj i wklej w formularzu. Portal dołącza zwykle CV z konta: usuń je i dodaj to stąd. W oknie wyboru pliku wklej ścieżkę w polu „Nazwa pliku”."),
          h("div", { class: "przyciski" }, h("button", { type: "button", class: "zwykly", onclick: () => kopiuj(tresc.value, "Wiadomość")() }, "Kopiuj wiadomość"), guzikKopiuj(p.sciezka_pdf, "Ścieżka do CV", "Kopiuj ścieżkę do CV"))) : null,
        h("div", { class: "blok" }, h("h3", {}, "Odpowiedzi w formularzu"), h("dl", { class: "pary" }, p.odpowiedzi.map(q => h("div", {}, h("dt", {}, q.pytanie), h("dd", {}, q.odpowiedz))))),
        h("div", { class: "blok" }, h("h3", {}, "Historia"), historiaLista(hist)),
        h("div", {}, h("button", { type: "button", class: "zwykly", onclick: probuj(async ev => { const b = ev.currentTarget; if (x.zmiany.size || p.autor === "edycja") if (!confirm("Ułożyć CV i wiadomość od nowa? Twoje poprawki do tej oferty znikną.")) return; b.disabled = true; b.textContent = "Układam…"; try { const d = await api(`/oferty/${o.id}/przygotuj`, {}); poUlozeniu(o, d); ustawSrodek(e, o, d); odswiezSzyne(e, o); } finally { b.disabled = false; b.textContent = "Ułóż od nowa"; } }) }, "Ułóż od nowa"), " ",
          h("button", { type: "button", class: "zwykly", onclick: probuj(async () => { await api(`/oferty/${o.id}/wyslana-recznie`, {}); dymek("Oznaczona jako wysłana"); await odswiezStan(); await wczytajListe(); }) }, "Oznacz jako wysłaną")))),
    pasek);
}
function umiej(e, o, nazwa, stan, napis) {
  return h("button", { type: "button", class: "maly", onclick: probuj(async ev => { if (S.otwarte.get(o.id)?.zmiany.size) throw new Error("Najpierw zapisz zmiany w CV i wiadomości"); ev.currentTarget.disabled = true; ustawSrodek(e, o, await api("/umiejetnosci", { nazwa, stan, oferta_id: o.id })); dymek(stan === "znam" ? `${nazwa}: dopisane do umiejętności w CV` : `${nazwa}: wspomniane w wiadomości`); }) }, napis);
}
function karty(x, o, p, zmiana) {
  const ram = h("div", {}), cel = h("div", { role: "tabpanel" });
  const pokazKarte = k => {
    x.karta = k; pas.querySelectorAll("button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.k === k)));
    cel.replaceChildren(k === "pdf" ? h("iframe", { class: "pdf", title: "CV w PDF", src: `/api/oferty/${o.id}/cv.pdf?w=${p.wersja}#navpanes=0&view=FitH` }) : arkusz(x, p, zmiana));
  };
  const pas = h("div", { class: "karty", role: "tablist" }, [["zmiany", "Treść CV"], ["pdf", "PDF, który pójdzie"]].map(([k, t]) => h("button", { type: "button", role: "tab", "data-k": k, onclick: () => pokazKarte(k) }, t)));
  ram.append(pas, cel); pokazKarte(x.karta); return ram;
}
function arkusz(x, p, zmiana) {
  const pole = (f, punkt) => {
    const kl = "cv:" + f.src, zmienione = x.zmiany.get(kl);
    const e = h("span", { class: "edyt" + (punkt ? " punkt" : ""), contenteditable: "true", role: "textbox", "aria-label": f.nazwa || "Fragment CV", spellcheck: "true" });
    if (zmienione !== undefined) e.textContent = zmienione; else e.innerHTML = f.html;
    e.addEventListener("input", () => zmiana(kl, e.textContent.trim(), f.tekst));
    e.addEventListener("keydown", ev => { if (ev.key === "Enter") { ev.preventDefault(); e.blur(); } });
    e.addEventListener("paste", ev => { ev.preventDefault(); document.execCommand("insertText", false, ev.clipboardData.getData("text/plain").replace(/\s+/g, " ")); });
    return !f.kto || f.kto === "automat" ? e : h("div", { class: "podpisany" }, e, znaczek(f.kto, p.autorzy));
  };
  return h("div", {}, h("div", { class: "arkusz" }, p.sekcje.map(s => [h("h4", {}, s.tytul), s.pozycje.map(z => z.naglowek
    ? h("div", { class: "poz" }, h("div", { class: "nagl" }, h("span", {}, h("b", {}, z.naglowek), z.dopisek ? ", " + z.dopisek : ""), h("span", { class: "cicho" }, z.okres)), z.punkty.map(f => pole(f, true)))
    : h("div", { class: "poz" }, z.punkty.map(f => s.rodzaj === "grupy" ? h("div", {}, h("b", {}, f.nazwa + ": "), pole(f)) : pole(f, s.rodzaj === "lista" && f.src !== "podsumowanie"))))])),
    h("p", { class: "legenda" }, "Kliknij tekst, żeby go poprawić. ", h("mark", {}, "Żółte"), " słowa nie występują w Master CV, a ", h("span", { class: "zmienione" }, "podkreślone"), " zdania są przeredagowane. Punkty bez podpisu z boku wybrał automat. Pusty punkt zniknie z CV."));
}
function pytanie(e, o, q) {
  const id = "q" + q.id;
  const pole = q.opcje.length ? h("select", { id }, h("option", { value: "" }, "Wybierz"), q.opcje.map(a => h("option", { value: a, selected: a === q.odpowiedz }, a)))
    : q.typ === "dlugi" ? h("textarea", { id, style: "min-height:6rem" }) : h("input", { type: "text", id });
  if (!q.opcje.length) pole.value = q.odpowiedz;
  const pam = h("input", { type: "checkbox", id: id + "z" });
  return h("div", { class: "pytanie" }, h("label", { for: id }, q.tresc + (q.wymagane ? "" : " (nieobowiązkowe)")), pole,
    h("div", { class: "wiersz-p" }, h("button", { type: "button", class: "zwykly", onclick: probuj(async () => { await api(`/oferty/${o.id}/pytania/${q.id}`, { odpowiedz: pole.value, zapamietaj: pam.checked }); dymek("Odpowiedź zapisana"); await pobierzSrodek(e, o); }) }, "Zapisz odpowiedź"), pam, h("label", { for: id + "z" }, "Używaj też w innych formularzach")));
}

/* --- decyzje --- */
const wyslij = probuj(async (o, e, b) => {
  const x = S.otwarte.get(o.id);
  if (!x || !x.d.paczka) {               // nic nie wychodzi bez podglądu
    await przelacz(e, o, true);
    e.querySelector(".podglad")?.scrollIntoView({ behavior: "smooth", block: "start" });
    return dymek(S.otwarte.get(o.id)?.d.paczka ? "Sprawdź, co zostanie wysłane, i kliknij „Wyślij” jeszcze raz" : "CV do tej oferty jeszcze się przygotowuje. Pokaże się tu za chwilę");
  }
  if (x.zmiany.size) return dymek("Najpierw zapisz zmiany", true);
  if (o.mogla_dojsc && !confirm("Ta aplikacja mogła już dojść do firmy. Sprawdź pocztę, zanim wyślesz ją drugi raz.\n\nWysłać jeszcze raz?")) return;
  const nie = e.querySelector(".szyna .nie"), odblokuj = () => { b.disabled = nie.disabled = false; b.textContent = "Wyślij"; };
  b.disabled = nie.disabled = true; b.textContent = "Wysyłam…";
  let r;
  try { r = await api(`/oferty/${o.id}/wyslij`, { wersja: x.d.paczka.wersja }); }
  catch (er) {                            // treść mogła się zmienić w tle: pokazujemy aktualny podgląd, a decyzja zostaje Twoja
    odblokuj();
    if (S.otwarte.get(o.id) === x) await pobierzSrodek(e, o);
    throw er;
  }
  if (!r.otworz) { o.wysylka = "w_toku"; return sledz(o.id, o.tytul); }
  odblokuj();                             // formularz kończysz w nowej karcie, tu zostają dane do skopiowania
  if (POMOCNIK()) document.dispatchEvent(new CustomEvent("aplikator-otworz", { detail: JSON.stringify({ adres: r.otworz, oid: o.id }) }));
  else otworzKarte(r.otworz);
  o.status = "do_recznego"; await pobierzSrodek(e, o); await odswiezStan();
  if (POMOCNIK()) dymek("Formularz otwarty w nowej karcie. Pomocnik go wypełni, a Ty klikniesz „Wyślij”");
  czekajNaPotwierdzenie(o.id, o.tytul);
});
function otworzKarte(adres) {
  const k = window.open(adres, "_blank");
  if (k) k.opener = null;
  dymek(k ? "Formularz otwarty w nowej karcie. Jeśli jest w nim CV z konta, zamień je na to stąd: wiadomość i ścieżkę do CV skopiujesz z „Do formularza”" : "Przeglądarka zablokowała nową kartę. Zezwól tej stronie na wyskakujące okna i kliknij „Wyślij” jeszcze raz", !k);
}
document.addEventListener("aplikator-nie-otwarto", ev => otworzKarte(ev.detail));
/* Status zmienia pomocnik, gdy zobaczy podziękowanie, albo mail od portalu */
async function czekajNaPotwierdzenie(id, tytul) {
  for (let i = 0; i < 900; i++) {
    await new Promise(r => setTimeout(r, 3000));
    let d; try { d = await api("/oferty/" + id); } catch { continue; }
    if (d.oferta.status === "do_recznego") continue;
    if (WYSLANE.includes(d.oferta.status)) dymek(`Wysłana: ${tytul}`);
    S.otwarte.delete(id); await odswiezStan(); await wczytajListe();
    return;
  }
}
async function sledz(id, tytul) {
  for (let i = 0; i < 2400; i++) {
    await new Promise(r => setTimeout(r, i < 20 ? 700 : 2000));
    let d; try { d = await api("/oferty/" + id); } catch { continue; }
    if (d.oferta.wysylka) continue;
    const st = d.oferta.status, ost = d.historia[d.historia.length - 1];
    dymek(st === "wyslana" ? `Wysłana: ${tytul}` : `${tytul}: ${ost.opis || S.stan.statusy[st]}`, st === "blad");
    S.otwarte.delete(id); await odswiezStan(); await wczytajListe();
    if (DO_WYSLANIA.includes(st)) $("#o" + id)?.scrollIntoView({ block: "center" });      // przy ofercie jest napisane, co dalej
    return;
  }
}
const nieWysylaj = probuj(async o => {
  await api(`/oferty/${o.id}/nie-wysylaj`, {}); S.otwarte.delete(o.id);
  const e = $("#o" + o.id); let nast = e?.nextElementSibling;
  while (nast && !nast.classList.contains("oferta")) nast = nast.nextElementSibling;
  e?.remove(); policzGrupy(); S.oferty = S.oferty.filter(x => x.id !== o.id);
  dymek(`Nie wysyłam: ${o.tytul}`); await odswiezStan();
  if (!S.oferty.length) rysujListe(); else nast?.querySelector(".otworz")?.focus({ preventScroll: true });
});

/* --- maile do sprawdzenia --- */
async function pokazMaile() {
  $("#tytul-listy").textContent = "Maile do sprawdzenia"; $("#szukajka").hidden = true;
  const { maile, aplikacje } = await api("/maile"), l = $("#lista");
  if (!maile.length) return l.replaceChildren(h("div", { class: "pusto" }, h("h3", {}, "Wszystkie maile są rozpoznane"), h("p", {}, "Trafią tu wiadomości, przy których nie mam pewności, której aplikacji dotyczą.")));
  l.replaceChildren(...maile.map(m => {
    const kf = (m.firma || "").toLowerCase().split(/\s+/)[0];
    const apl = h("select", { "aria-label": "Aplikacja" }, h("option", { value: "" }, "Wybierz aplikację"), aplikacje.map(a => h("option", { value: a.id, selected: a.id === m.oferta_id || (kf.length > 2 && a.firma.toLowerCase().includes(kf)) }, `${a.firma}: ${a.tytul}`.slice(0, 95))));
    const st = h("select", { "aria-label": "Nowy status" }, WYSLANE.slice(1).map(s => h("option", { value: s, selected: s === m.klasa }, S.stan.statusy[s])));
    const zrob = cialo => probuj(async () => { await api("/maile/" + encodeURIComponent(m.id), cialo()); await odswiezStan(); await pokazMaile(); });
    return h("article", { class: "mail" }, h("div", {}, h("h3", { class: "tytul" }, m.temat || "(bez tematu)"), h("p", { class: "cicho" }, `${m.nadawca}, ${data(m.czas, true)}`), h("p", {}, m.fragment), h("a", { href: m.url, target: "_blank", rel: "noopener" }, "Otwórz w Gmailu")),
      h("div", { class: "akcje" }, apl, st, h("div", {}, h("button", { type: "button", class: "glowny", onclick: probuj(async () => { if (!apl.value) throw new Error("Wybierz aplikację, której dotyczy ten mail"); await zrob(() => ({ oferta_id: +apl.value, status: st.value }))(); }) }, "Przypisz"),
        h("button", { type: "button", class: "zwykly", onclick: zrob(() => ({ oferta_id: null })) }, "Pomiń"))));
  }));
}

/* --- jasny i ciemny tryb (motyw.js ustawia go przed narysowaniem strony) --- */
const IKONY = {
  jasny: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.5 1.5M17.2 17.2l1.5 1.5M5.3 18.7l1.5-1.5M17.2 6.8l1.5-1.5"/></svg>',
  ciemny: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.2A8.4 8.4 0 0 1 9.8 4a8.4 8.4 0 1 0 10.2 10.2z"/></svg>',
};
function przyciskMotywu() {
  const inny = document.documentElement.dataset.motyw === "ciemny" ? "jasny" : "ciemny", b = $("#motyw"), t = `Włącz ${inny} tryb`;
  b.innerHTML = IKONY[inny]; b.title = t; b.setAttribute("aria-label", t);
  b.onclick = () => { document.documentElement.dataset.motyw = inny; try { localStorage.setItem("motyw", inny); } catch { /* prywatne okno: tryb wróci po odświeżeniu */ } przyciskMotywu(); };
}
przyciskMotywu();

/* --- góra strony --- */
const szukaj = probuj(async () => { await api("/szukaj", {}); await odswiezStan(); dymek("Szukam ofert. Nowe pojawią się na liście same"); });
$("#szukaj").addEventListener("click", szukaj);
$("#dodaj").addEventListener("submit", probuj(async ev => {
  ev.preventDefault(); const p = $("#link"), b = ev.target.querySelector("button"); if (!p.value) return p.focus();
  b.disabled = true; b.textContent = "Czytam…";
  try { const r = await api("/dodaj", { adres: p.value.trim() }); p.value = ""; await pokaz(r.status); dymek(r.znana ? `Ta oferta już jest na liście: ${S.stan.statusy[r.status]}` : "Oferta dodana"); $("#o" + r.id)?.scrollIntoView({ block: "center" }); }
  finally { b.disabled = false; b.textContent = "Dodaj ofertę"; }
}));
let zegarSz; $("#szukajka").addEventListener("input", ev => { clearTimeout(zegarSz); zegarSz = setTimeout(() => { S.szukajka = ev.target.value.trim(); S.otwarte.clear(); wczytajListe(); }, 250); });

/* --- odświeżanie w tle; nie rusza listy, gdy coś czytasz albo edytujesz --- */
let ostatnia = "";
async function tik() {
  try {
    const przed = ostatnia, st = await odswiezStan(); ostatnia = JSON.stringify([st.liczniki, st.do_sprawdzenia]);
    if (przed && przed !== ostatnia && !S.otwarte.size) await wczytajListe();
  } catch (e) { $("#postep").textContent = e.message; }
  setTimeout(tik, S.stan && (S.stan.postep.trwa || S.stan.okno) ? 2500 : 12000);
}
window.addEventListener("beforeunload", ev => { if ([...S.otwarte.values()].some(x => x.zmiany.size)) ev.preventDefault(); });
(async () => { const s = location.hash.slice(1); if (s) S.status = s; try { await odswiezStan(); if (s !== "maile" && !S.stan.statusy[S.status]) S.status = "czeka_na_decyzje"; await odswiezStan(); } catch (e) { dymek(e.message, true); } await wczytajListe(); tik(); })();
