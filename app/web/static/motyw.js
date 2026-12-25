"use strict";
/* Wczytuje się przed stylami, żeby strona nie błysnęła na biało. Bez wyboru w przeglądarce jest ciemno. */
document.documentElement.dataset.motyw = (() => { try { return localStorage.getItem("motyw"); } catch { return null; } })() === "jasny" ? "jasny" : "ciemny";
