// ==UserScript==
// @name         FaucetPayz AutoClaimer (Cobalt)
// @namespace    fpz.cobalt
// @version      1.0.0
// @description  Mints Turnstile naturally in the WebView (no bot flags), solves the antibot puzzle client-side (41 embedded templates + on-device learning), claims the faucet on an auto loop. Built for the Cobalt browser; works in any userscript host.
// @match        https://faucetpayz.com/*
// @match        https://www.faucetpayz.com/*
// @run-at       document-idle
// ==/UserScript==
(function () {
  "use strict";
  if (location.pathname !== "/faucet") return;

  /* ============================ ENGINE ============================ */
  /* Pure port of the repo's antibot.py (norm48, largest-CC, soft-Dice, */
  /* blob segmentation, thresholds 0.34/0.04, 2<->3 auto-correct).      */

  var TPL = {"words":{"2":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAPAAAAAAAfAAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAPgAAAAAAfgAAAAAAfgAAAAAA/gAAAAAA/gAAAAAB/gAAAAAH/gAAAAAP/AAAAAAP/AAAAAAf+AAAAAA/8A8AAAD/4A+AAAH/wA/AAAH/gA/AAAP/AA/wAA/+AA/////8AA/////4AA/////wAA/////wAA/////gAAB///4AAAAH/+AAAAAD/8AAAAAB/4AAAAAA/wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"9":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAPAAAAAAAfAAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAPgAAAAAAfgAAAAAAfgAAAAAAfgAAAAAAfgAAAAAAfgAAAAAAfgAAAAAAfgAAAAAAfgAAAAAAfAAAAAAB8A8AAAAHwA+AAAAPwA/AAAAfwA/AAAAfwA/wAAB/wA//////wA//////wA//////gA//////gA//////AAB////wAAAH//8AAAAD//4AAAAB//wAAAAA//gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"1":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAAAAA8AAAAAAA+AAAAAAA+AAAAAAA+AAAAAAC8AAAAAAH8AAAAAAPuAAAAAAfHAAAAAA/HgAAAAB/HwAAAAD/H4AAAAH/H8AAAAP4D+AAAAfwB/AAAA/gA//////AAf////+AAP////8AAH////4AACd//uQAAAA//AAAAAAf+AAAAAANsAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/AAAAAAD/AAAAAAH/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAP/AAAAAAf/AAAAAA//AAAAAB////////////////////////////////////////////////////////////////////////////////////////gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"5":["AAAAAAAAAAAAAAAAIAAAAAAA/AAAAAAA/gAAAAAA/gAAAAAA/gAAAAAA/wAAAAAA/8AAAAAA/8AAAAAAP+AAAAAAP/AAAAAAH/AAAAAAB/AAAAAfB/AAAAAfAfAAAAAfAfAAAAAfAfAAAAAfAD8AAAAfAD+AAAAfAD+AAAAfAD+AAAAfAD+AAAAfAD+AAAAfAD+AAAAfAD+AAAAfAB8AAAAfAA+AAAAfAAH4AAPgAAH8AAPgAAH8AA/gAAD8AA/gAAB+AA/gAAA/gA/gAAAfgA/gAAAHwA/gAAAD8A/gAAAD8A/gAAAD///AAAAD//+AAAAD//wAAAAH//gAAAAD//AAAAAB//AAAAAA//AAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8AAAAAAP+AAAAAAf+AAAAAA//AAAAAA//gAAAAD//wAAAAH//4AAAAPw/8AAAAfw/+AAAAfg//AAAA/Av/gAAD+AH/wAAH8AD/4AAPwAB/8AAfwAA/+AAfgAAf/g//AAAP///+AAAH///4AAAD///wAAAB///wAAAA///gAAAAD//AAAAABvyAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAGADAAAAAHAHgAAAAHAHgAAAAHAHgAAAB//4fAAAB//4fAAAB//gfAAAB//AfAAAB4AAAAAAD4AAAAAAH4AAAAAAP4AAAAAAfwAAAwAA+AAAAwAB+AAAA8AD+AAAA///8AAAA///4AAAAH//wAAAAD//gAAAAB//AAAAAA/+AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA//AAAAAD//AAAAAH//AAAAAP//AAAAAP//AAAAAf//AAAAA///AAAAB///AAAAH///AAAAP//AAAAAf/+AAAAAf/8AAAAA//4AAAAB//wAAAAD//wAAAA///gAAB///+AAAD///8AAAH///4AAAH///wAAAP///wAAAf///gAAA////AAA////+AAA///+AAAA///AAAAA//+AAAAA//8AAAAA//8AAAAA//4AAAAA//wAAAAA//AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"8":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAABwAwAAGAD4f4AAPAB4f4AAfgT/w4AD/w//gHA/z/+AAHh/h/8AAHz/A/4AAD+eAAAAAAcEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAOAAAAAAAOAAAAwAA/AAgA4AA/gBwA8AB/wD4A///x/H8A///x/H+AD/8AH8f/B/4AD4P/A/wABwH/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"10":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA4AAAAAAA8AAAAAAA+AAAAAAA+AAAAAAA+AAAAAAA8AAAAAAA8AAAAAAAvgAAAAACHwAAAAAHDgAAAAAPBwAAAAAfD4AAAAAfB8AAAAP/D+AAAAf/B/AAAA//A//gAH//Af///v/9AP/////4AH/////wAD///+dgAA///8AAAAAf/wAAAAAP/wAAAAAH/gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHAAAAAAAPAAAAAAAPAAAAAAAP4AAAAAAP8AAAAAAP+AAAAAAf/AAAAAA//gAAAAB//wAAAAD//wAAAAD/H//////4D//////wD//////wA//////AAf////+AAf////+AAP////8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"6":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB8AAAAAAD+AAAAAAD/AAAAAAH/gAAAAAP/wAAAAA//4AAAAA//8AAAAB/j+AAA4H/B/AAA4H+A/gAA8P8AfwAA+f4AP4AA//wAH8AA//gAD+AA//AAB/AA/+AAA/gA/sAAAfz/AAAAAP//AAAAAH//AAAAAD//AAAAAB//AAAAAA//AAAAAAf/AAAAAAP/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAwAAAAAAA4AAAAAAA8AAAAAAA8AAAAAAA4AAAAAAH8AAAAAAP8AAAAAAP/AAAAAAP/gAAAAAP/gAAAAAPfgAAAAAfHgAAAAA/HgAAAAB/HwAAAAD/H/gAAB/4D/wAAD/4D/wAAD/wB///uH/gA//////AAf////+AAP////8AAAD//+AAAAB//8AAAAA//8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"3":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAA4AAAAAAA8AAAAAAP8AAAAAAf+AAAAAAf/4AAA///////////B///////D///////B///////A//////gAf///wAAAP///gAAAH///AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"4":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAA4AAAAAAA8AAAAAAA+AAAAAAA/AAAAAAAHgAAAAAHDwAAAAAPB4AAAAAfB8AAAAA/D+AAAAB/D/AAAAD/D/gAAAH/B/zsBvv9AP/+D//4Af//B//wAP//v//gAH/////AAAAf/4AAAAAP/wAAAAAH/gAAAAAA4AAAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"7":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAfAAAAAAA/AAAAAAB/AAAAAAB/AAAAAAD/AAAAAAH/AAAAP///+AAB/////AAD/////gAH/////wAP/////4Af/////8A////////////g/////AAA////8AAA////8AAA////4AAA////wAAA////gAAAA//4AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"]},"nums":{"2":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAADAAAAAAAHAAAAAAAP8AAAAAAf////////////////////////P//////4H//////4D//////wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"9":["AAAAAAA8AAAAAAA8AAAAAAA8AAAAAAA8AAAAAAA8AAAAAAA8AAAAAAA8AAAAAAB4AAAAAAHgAAAAAAPAAAAAAAfAAAAAAAfAAAAAAB/AAAAAAD/AAAAAAD/AAAAAAD+AAAAAAD4AAAAAAD4AAAAAADwAAAAAAHgAAAAAAeAAAAAAA8AAAAAAB8AAAAAAB8AAAAAAH8AAAAAAP8AAAAAAP8AAAAAAf4AAAAAB/gAAAAAD/AAAAAAD/AAAAAAD+AAAAAAD4AAAAAAD4AAAAAADwAAAAAAHgAAAAAAeAAAAAAA8AAAAAAB8AAAAAAB8AAAAP//8AAAAP//8AAAAP//8AAAAP//4AAAAP//gAAAAP//AAAAAP//AAAAAP//AAAAA"],"8":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAADAAAAAAAHAAAAAAAPAAAAAAAP4AAAAAAP8AAAAAAP8AAAAAAP8AAAAAA48AAAAAB48AAAAAB4sAAAAAB4HgAAAAB4HgAAAAB4HgAAAADwHgAAAB/AHgAAAD+ADgAAAD+AA/AAAH8AAfgAAfwAAfwAAfgAAP4AB/AAAH///+AAAD///8AAAB///8AAAAP//gAAAAAPgAAAAAAHAAAAAAACAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA4AAAAAAH4AAAAAAH4AAAAAAP4AAAAAA44AAAAAB44AAAAAB4HAAAAAB4HgAAAAB4HgAAAAB4H+AAAAfgH/AAAA/AD/gAAB+AB/8AAP+AA/////4AAf////wAAf////gAAAH//4AAAAD//wAAAAB//gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"1":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/AAAAAAB/AAAAAAD/AAAAAAH/AAAAAAP/AAAAAAf/AAAAAAf/AAAAAA///gAAAB/////////////////////////////////////////////////////////////////////////////////////////AAf////8AAP////8AAH////4AAD////wAAB////gAAA////gAAAf///AAAAP//8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"5":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAADAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAABwAAAAAADwAAAAAAD4AAAAAAD4AAAAAAD4AAAAAADwAAAAAADwwAAAAAPA8AAAAAeA8AAAAA+A+AAAAB+A/AAAA/+A/gAAA/+A/wAAB/8AP/8H//wAH////8AAD////4AAB////wAAAN//2AAAAAP+AAAAAAH8AAAAAAD4AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA4AAAAAAB4AAAAAAB8AAAAAAB/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAB8AAAAAAB4AAAAAAB4AAAAAAfgAAAAAA/AAAAAAB/AAAAAAD/AAAADwP/AAAADwP/AAAAH4f/A///////A///////A//////+AP/////AAH////+AAD////+AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHAAAAAAAPAAAAAAAPwAAAAAAP4AAAAAAP8AAAAAAP8AAAAAAd8AAAAAB48AAAAAB48AAAAAD4H4AAAB/4D8AAAD/wD+AAAD/wB//d///AA//////AAf////+AAP////8AAAf//wAAAAP//gAAAAP//AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"10":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAB4AAAAAADwAAAAAAD4AAAAAAD4AAAAAAD4AAAAAADwAAAAAADwAAAAAAPAAAAAAAeAAAAAAA+AAAAAAA+A4AAAAD+A8AAAAH+A8AAAAH8A+AAAAP4A/gAAA/gA/gAAA/gA/wAAB/AAH////8AAH////8AAD////4AAB////wAAAD//4AAAAB//wAAAAA//gAAAAAePAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"202":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAD/AAAAAAH/AAAAAAH/AAAAD///AAP/////AAf/////AAf/////AA////////////wA////4AAA////wAAA////gAAA//4AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAA4AAAAAAA4AAAAAAA4AAAAAAB4AAAAAAD4AAAAAAH8AAAAAAP+AAAAAAf/AAAAAA//gAAAAB//wAAAAD/H4AAAAH4D8AAAAPwB+AAAAfgA/AAAP/AAfgAAf+AAPwAAf8AAH////4AAD////wAAB////gAAD////wAAAP//8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"101":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA4AAAAAAA+AAAAAAA/AAAAAAA/AAAAAAA/gAAAAAA/AAAAAAH/AAAAAAf/AAAAAA//AAAAAA//AAAAAA//AAAAAB//gAAAAD/B+AAAAf4A/AAAA/gA/AAAA/AA/gAAB/AA/gAAB/AA/gAAD/AA/gAAP/AA/gAAf/AA/gAA//AA/gAA/+AA/gAB/+AAP4AH/8AAD////wAAB////gAAA////AAAA////AAAAf//+AAAAf//8AAAAH/8AAAAAD/wAAAAAB/gAAAAAA/AAAAAAAeAAAAAAAMAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAA4AAAAAAA4AAAAAAA4AAAAAAB4AAAAAAD4AAAAAAH8AAAAAAP+AAAAAAf/AAAAAA//gAAAAB//wAAAAD/H8AAAAH4D8AAAAPwB+AAAAfgAHgAAP/AADgAAP+AABwAAf8AAB////4AAD////wAAD///BgAAD///BgAABv/yAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"500":["AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAB/AAAAAAPgAAAAAAfgAAAAAAfgAAAAAA/gAAAAAA/gAAAAAD/gAAAAAH/gAAAAAP/AAAAAAP/AAAAAAf+AAAAAB/4AAAAAD/wAAAAAH/wAAAAAP/gAAAAAP/AAAAAAf+AAAAAB/4AAAAAD/wAAAAAH/wAAAAAP/gAAAAAf/AAAAA//8AAAAB//4AAAAB//4AAAAD//wAAAAH//gAAA///8AAAA//+AAAAA//8AAAAA//8AAAAA//4AAAAA//AAAAAA/gAAAAAA/AAAAAAA+AAAAAAA+AAAAAAA+AAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAA4AAAAAAA4AAAAAAA4AAAAAAB4AAAAAAD4AAAAAAH8AAAAAAP+AAAAAAf/AAAAAA//gAAAAB//wAAAAD/H4AAAAH4D8AAAAPwB+AAAAfgA/AAAP/AAfgAAf+AAPwAAf8AAH////4AAD////wAAB////gAAD////wAAAP//8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"50":["AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAB/AAAAAAPgAAAAAAfgAAAAAAfgAAAAAA/gAAAAAA/gAAAAAD/gAAAAAH/gAAAAAP/AAAAAAP/AAAAAAf+AAAAAB/4AAAAAD/wAAAAAH/wAAAAAP/gAAAAAP/AAAAAAf+AAAAAB/4AAAAAD/wAAAAAH/wAAAAAP/gAAAAAf/AAAAA//8AAAAB//4AAAAB//4AAAAD//wAAAAH//gAAA///8AAAA//+AAAAA//8AAAAA//8AAAAA//4AAAAA//AAAAAA/gAAAAAA/AAAAAAA+AAAAAAA+AAAAAAA+AAAAAAA"],"3":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/AAAAAA//gAAAAB//gAAAAB//wAAAAD////////////////////////////////4///////4///////wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"6":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/AAAAAAA/gAAAAAA/wAAAAAA/4AAAAAA/8AAAAAA/+AAAAAA//AAAAAA//gAAAA///wAAAB///wAAAD/A///////Af//////Af//////Af//////Af//////Af//////AP//////AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"4":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB9wf/AfwD///////D///////H///////////////////////////////////////H/4//A/4D/4f/AfwD/wf+AfwB/gP8AHgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"505":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHAAAAAAAPAAAAAAAP4AAAAAAf8AAAAAB/8AAAAAB/8AAAAAD/P8AAAD/4D+AAAD/wD+AAAH/wB/hgIP/gA/////+AAf////+AAP////8AAD///8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA4AAAAAAA4AAAAAAA4AAAAAAA/AAAAAAB/gAAAAADHwAAAAAHHgAAAAAPH8AAAAAfH+AAAAA/D8AAAAB/B+MAABz9A/+AAD/4Af/AAB/wAP/v///gAH/////AAD////+AAB////8AAA////4AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"]},"numw":{"101":["PAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPAAAAAAAPgAAAAAAN8AAAABwA+AAAAD4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4A/AAAAH4AHgAAAPAADwAAAeAAB+AAD8AAB8AAB8AAD+AAD+AAD/AAH+AAD/gAP+AAB/wAf8AAA/4A/4AAAf8B/wAAAP+T/gAAAH///AAAAD//+AAAAB//8AAAAD//+AA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA4AAAAAAA8AAAAAAA+AAAAAAA/AAAAAAA/gAAAAAA/wAAAAAA/4AAAAAAv99gAABvH//wAAD/D//gAAB/B///////A///////Af//////AP//////AH//////AAAH//4AAAACf+QAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"500":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAQAAAAAAA4AAAAAAA4AAAAAAA4AAAAAAA4AAAAAAA4AAAAAAA8AAAAAAA+AAAAAAAHgAAAAAHHgAAAAAPHwAAAAAfH4AAAAA/D8AAAAB/B+AAAAD/A//////4Af/////4AP/////4AH/////wACf////gAAP////AAAH///+AAACf//sAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8AAAAAAP+AAAAAAf/AAAAAA//AAAAAA//gAAAAB//wAAAAD//8AAAAP//+AAAAf///AAAA////AAAA////wAAD////4AAH//D//////wB//////gA//////AA//////AAf////+AAP////8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8AAAAAAP+AAAAAAf/AAAAAA//gAAAAB//gAAAAB//wAAAAD//8AAAP///+AAAf////AAA/////AAA/////gAB/////4AH///D//////wB//////gA//////AAf////+AAf////+AAP////8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"202":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAN///+AAAf///8AAA////+AAB/////AAD//////////+A//////8A//////4A//////wA/////9gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/AAAAAAA/8AAAAAA/+AAAAAA//AAAAAA//AAAAAA//AAAAAA//AAAAAA//AAAAAA//AAAAAA//AAAAAA//AAAAAA///////9z///////g///////A///////A///////A///////A/v////8AAH////4AAD////wAAB////gAAA////AAAAAAAAAAAAAAAAAAAAAAAAAA"],"50":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA//4AAAAA//4AAAAA//44AAAHH//4AAAHH//4AAAHH//4AAA/AAA4AAA/AAA4AAA/AAAHAAH4AAAHgAH4AAAHwAH4AAAH///AAAAH///AAAAH///AAAAAH/AAAAAAH/AAAAAAH/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHAAAAAAAPAAAAAAAPwAAAAAAP4AAAAAAP8AAAAAAP+AAAAAAd/AAAAAB4/gAAAAB4/wAAAAD4H4AAAAH4D8AAAAPwD+AAAAPwB/AAAIPgA/+AAcPAAf+AA8OAAP/hh/OAAD////wAAD////wAAB////gAAAA//BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"],"505":["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAB4AAAAAAD8AAAHAAH/4AAPAAOH/AAcAAcAHAD44A4AA//w/HwAA//gPvgAA//AH/AAAHwAD+AAADgABEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA","AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAHAAAAAAAHAAAAAAAPAAAAAAAPAAAAAAB4AAAAAAB4AAAAAAB4AAAAAAB4AAAAAAB4AAAAAABwAAAAAADgAAAAAAPAAAAAAAeAAAAAAAeA4AAAAB+A8AAAAD+A8AAAAD+A8AAAAH4A8AAAAfwA8AAAAfgA8AAAA/AAH4AAD+AAD8AAD8AAD+AAH8AAB////wAAA////gAAAf///gAAAP//+AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"]}};

  var WORD2NUM = { zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10 };
  var VALUES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 50, 101, 202, 500, 505];

  // ---- image -> gray (PIL-compatible: alpha ignored, composite over black)
  function grayFromImage(img) {
    var c = document.createElement("canvas");
    c.width = img.naturalWidth || img.width; c.height = img.naturalHeight || img.height;
    var ctx = c.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(img, 0, 0);
    var d = ctx.getImageData(0, 0, c.width, c.height).data;
    var g = new Uint8Array(c.width * c.height);
    for (var i = 0, j = 0; j < g.length; i += 4, j++) g[j] = (0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2]) | 0;
    return { g: g, w: c.width, h: c.height };
  }

  function threshold140(g) { // ink where dark (<140)
    var m = new Uint8Array(g.length);
    for (var i = 0; i < g.length; i++) m[i] = g[i] < 140 ? 1 : 0;
    return m;
  }

  function majorityFlip(m) { // keep ink as minority
    var ink = 0; for (var i = 0; i < m.length; i++) ink += m[i];
    if (ink > m.length / 2) for (var j = 0; j < m.length; j++) m[j] = m[j] ? 0 : 1;
    return m;
  }

  function largestCC(m, w, h) { // 8-connectivity, keep biggest component
    var seen = new Uint8Array(w * h), best = [], stack = [];
    for (var y = 0; y < h; y++) for (var x = 0; x < w; x++) {
      var idx = y * w + x;
      if (m[idx] && !seen[idx]) {
        stack.length = 0; stack.push(idx); seen[idx] = 1;
        var comp = [];
        while (stack.length) {
          var cur = stack.pop(); comp.push(cur);
          var cx = cur % w, cy = (cur / w) | 0;
          for (var dy = -1; dy <= 1; dy++) for (var dx = -1; dx <= 1; dx++) {
            var nx = cx + dx, ny = cy + dy;
            if (nx < 0 || ny < 0 || nx >= w || ny >= h) continue;
            var ni = ny * w + nx;
            if (m[ni] && !seen[ni]) { seen[ni] = 1; stack.push(ni); }
          }
        }
        if (comp.length > best.length) best = comp;
      }
    }
    var out = new Uint8Array(w * h);
    for (var k = 0; k < best.length; k++) out[best[k]] = 1;
    return out;
  }

  function bbox(m, w, h) {
    var x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (var y = 0; y < h; y++) for (var x = 0; x < w; x++)
      if (m[y * w + x]) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    return x1 < 0 ? null : [x0, y0, x1 + 1, y1 + 1]; // [x,y,x2,y2) like PIL crop box
  }

  function resizeMask(m, w, h, sw, sh) { // area-ish resample to 48x48 via coverage
    var out = new Uint8Array(48 * 48);
    for (var ry = 0; ry < 48; ry++) {
      var sy0 = ry * h / 48, sy1 = (ry + 1) * h / 48;
      for (var rx = 0; rx < 48; rx++) {
        var sx0 = rx * w / 48, sx1 = (rx + 1) * w / 48;
        var cov = 0, tot = 0;
        for (var y = Math.floor(sy0); y < Math.min(h, Math.ceil(sy1)); y++)
          for (var x = Math.floor(sx0); x < Math.min(w, Math.ceil(sx1)); x++) {
            var ix0 = Math.max(x, sx0), ix1 = Math.min(x + 1, sx1);
            var iy0 = Math.max(y, sy0), iy1 = Math.min(y + 1, sy1);
            var a = (ix1 - ix0) * (iy1 - iy0);
            tot += a; cov += a * m[y * w + x];
          }
        out[ry * 48 + rx] = tot > 0 && cov / tot > 0.5 ? 1 : 0;
      }
    }
    return out;
  }

  function norm48(gray, w, h) { // returns Uint8Array(2304), ink=1, or null
    var m = threshold140(gray);
    m = majorityFlip(m);
    m = largestCC(m, w, h);
    var bb = bbox(m, w, h);
    if (!bb) return null;
    var cw = bb[2] - bb[0], ch = bb[3] - bb[1];
    var side = Math.max(cw, ch);
    var pad = new Uint8Array(side * side);
    var ox = (side - cw) >> 1, oy = (side - ch) >> 1;
    for (var y = 0; y < ch; y++) for (var x = 0; x < cw; x++)
      pad[(y + oy) * side + (x + ox)] = m[(y + bb[1]) * w + (x + bb[0])];
    return resizeMask(pad, side, side, 48, 48);
  }

  function blur48(m) { // 2x box blur r=1 ~ gaussian 0.8, floats
    var a = new Float32Array(48 * 48), b = new Float32Array(48 * 48);
    for (var i = 0; i < m.length; i++) a[i] = m[i];
    for (var p = 0; p < 2; p++) {
      for (var y = 0; y < 48; y++) for (var x = 0; x < 48; x++) {
        var s = 0, n = 0;
        for (var d = -1; d <= 1; d++) { var xx = x + d; if (xx >= 0 && xx < 48) { s += a[y * 48 + xx]; n++; } }
        b[y * 48 + x] = s / n;
      }
      for (var y2 = 0; y2 < 48; y2++) for (var x2 = 0; x2 < 48; x2++) {
        var s2 = 0, n2 = 0;
        for (var d2 = -1; d2 <= 1; d2++) { var yy = y2 + d2; if (yy >= 0 && yy < 48) { s2 += b[yy * 48 + x2]; n2++; } }
        a[y2 * 48 + x2] = s2 / n2;
      }
    }
    return a;
  }

  function dist(a, b) { // soft Dice distance on blurred masks
    var fa = blur48(a), fb = blur48(b);
    var sa = 0, sb = 0, inter = 0;
    for (var i = 0; i < 2304; i++) { sa += fa[i]; sb += fb[i]; inter += Math.min(fa[i], fb[i]); }
    return sa + sb === 0 ? 1 : 1 - (2 * inter) / (sa + sb);
  }

  function segmentBlobs(m, w, h, minGap, minWidth) { // ink columns -> blobs
    var cols = [];
    for (var x = 0; x < w; x++) {
      var cnt = 0;
      for (var y = 0; y < h; y++) cnt += m[y * w + x];
      cols[x] = cnt >= 2;
    }
    var blobs = [], start = null, gap = 0;
    for (var i = 0; i < w; i++) {
      if (cols[i]) { if (start === null) start = i; gap = 0; }
      else if (start !== null) { gap++; if (gap >= minGap) { blobs.push([start, i - gap]); start = null; gap = 0; } }
    }
    if (start !== null) blobs.push([start, w - 1]);
    return blobs.filter(function (b) { return b[1] - b[0] + 1 >= minWidth; });
  }

  function decodeTpl(b64) {
    var bytes = atob(b64), m = new Uint8Array(2304);
    for (var i = 0; i < 2304; i++) m[i] = (bytes.charCodeAt(i >> 3) >> (7 - (i & 7))) & 1;
    return m;
  }

  function loadBanks() { // embedded bank + localStorage learning overlay
    var banks = { words: {}, nums: {}, numw: {} };
    ["words", "nums", "numw"].forEach(function (g) {
      var grp = TPL[g] || {};
      Object.keys(grp).forEach(function (v) { banks[g][v] = grp[v].map(decodeTpl); });
    });
    try {
      var learned = JSON.parse(localStorage.getItem("fpz_tpl_v1") || "{}");
      ["words", "nums", "numw"].forEach(function (g) {
        Object.keys(learned[g] || {}).forEach(function (v) {
          var arr = learned[g][v].map(decodeTpl);
          banks[g][v] = (banks[g][v] || []).concat(arr);
        });
      });
    } catch (e) {}
    return banks;
  }

  function bestVal(g, bank) { // [[dist, value], ...] sorted
    var out = [];
    Object.keys(bank).forEach(function (v) {
      var d = 1;
      bank[v].forEach(function (t) { d = Math.min(d, dist(g, t)); });
      out.push([d, +v]);
    });
    out.sort(function (p, q) { return p[0] - q[0]; });
    return out;
  }

  function cropGray(src, x0, y0, x1, y1) { // PIL-style crop box
    var out = new Uint8Array((x1 - x0) * (y1 - y0));
    for (var y = y0; y < y1; y++) for (var x = x0; x < x1; x++)
      out[(y - y0) * (x1 - x0) + (x - x0)] = (x < src.w && y < src.h) ? src.g[y * src.w + x] : 0;
    return { g: out, w: x1 - x0, h: y1 - y0 };
  }

  function solvePuzzle(phraseSrc, wordSrcs, banks) { // -> {codes:[..], values:[..]} | {error}
    var pm = majorityFlip(threshold140(phraseSrc.g));
    // NOTE: no largest-CC here — Python segments the raw polarity-fixed mask
    var pb = pm;
    var blobs = segmentBlobs(pb, phraseSrc.w, phraseSrc.h, 6, 4);
    if (blobs.length !== wordSrcs.length) blobs = segmentBlobs(pb, phraseSrc.w, phraseSrc.h, 4, 3);
    if (blobs.length > wordSrcs.length) {
      var wide = blobs.filter(function (b) { return b[1] - b[0] + 1 >= 10; });
      if (wide.length === wordSrcs.length) blobs = wide;
    }
    if (blobs.length !== wordSrcs.length)
      return { error: "segmentation " + blobs.length + " vs " + wordSrcs.length + " — label below" };
    var values = [], phraseAlts = [];
    for (var i = 0; i < blobs.length; i++) {
      var a = Math.max(0, blobs[i][0] - 1), b = Math.min(phraseSrc.w, blobs[i][1] + 2);
      var g = norm48(cropGray(phraseSrc, a, 0, b, phraseSrc.h).g, b - a, phraseSrc.h);
      if (!g) return { error: "phrase blob " + i + " blank" };
      var ranked = bestVal(g, banks.nums);
      if (!ranked.length || ranked[0][0] > 0.34)
        return { error: "phrase blob " + i + " unreadable (" + (ranked[0] ? ranked[0][1] + ":" + ranked[0][0].toFixed(3) : "?") + ") — label below", blobIndex: i };
      values.push(ranked[0][1]);
      var pAlts = [];
      for (var pi = 0; pi < ranked.length && pAlts.length < 4; pi++) if (ranked[pi][0] <= 0.40) pAlts.push(ranked[pi][1]);
      phraseAlts.push(pAlts);
    }
    var mapping = [];
    for (var wi = 0; wi < wordSrcs.length; wi++) {
      var g2 = norm48(wordSrcs[wi].g, wordSrcs[wi].w, wordSrcs[wi].h);
      if (!g2) return { error: "word " + wordSrcs[wi].code + " blank" };
      var r2 = bestVal(g2, banks.words).concat(bestVal(g2, banks.numw), bestVal(g2, banks.nums));
      r2.sort(function (p, q) { return p[0] - q[0]; });
      var d0 = r2[0][0];
      if (d0 <= 0.34) {
        var alts = [];
        for (var ai = 0; ai < r2.length && alts.length < 4; ai++) if (r2[ai][0] <= 0.40) alts.push({ v: r2[ai][1], d: r2[ai][0] });
        mapping.push({ code: wordSrcs[wi].code, value: r2[0][1], alts: alts });
      } else return { error: "word " + wordSrcs[wi].code + " unreadable (" + r2[0][1] + ":" + d0.toFixed(3) + ") — label below", wordIndex: wi };
    }
    var wordVals = mapping.map(function (m) { return m.value; });
    var sv = values.slice().sort(function (a, b) { return a - b; });
    var swv = wordVals.slice().sort(function (a, b) { return a - b; });
    if (sv.join(",") !== swv.join(",")) {
      // phrase-constrained repair: search ranked alternatives for the unique
      // assignment whose multiset equals the phrase values (min total dist)
      var best = null, bestCost = null;
      function recurse(i, combo, cost) {
        if (best !== null && cost > bestCost) return;
        if (i === mapping.length) {
          var cs = combo.slice().sort(function (a, b) { return a - b; });
          if (cs.join(",") === sv.join(",")) { best = combo.slice(); bestCost = cost; }
          return;
        }
        var alts = mapping[i].alts || [{ v: mapping[i].value, d: 1 }];
        for (var k = 0; k < alts.length; k++) {
          combo.push(alts[k].v);
          recurse(i + 1, combo, cost + alts[k].d);
          combo.pop();
        }
      }
      recurse(0, [], 0);
      if (!best) {
        // phrase-side repair: the phrase blobs themselves can be misread
        var pBest = null;
        function pRecurse(i, combo) {
          if (pBest) return;
          if (i === values.length) {
            var cs = combo.slice().sort(function (a, b) { return a - b; });
            if (cs.join(",") === swv.join(",")) pBest = combo.slice();
            return;
          }
          var alts = (phraseAlts[i] && phraseAlts[i].length) ? phraseAlts[i] : [values[i]];
          for (var k = 0; k < alts.length; k++) { combo.push(alts[k]); pRecurse(i + 1, combo); combo.pop(); }
        }
        pRecurse(0, []);
        if (!pBest) return { error: "phrase " + values + " vs words " + wordVals + " mismatch (no alt assignment)" };
        values = pBest;
      } else {
        for (var fi = 0; fi < mapping.length; fi++) mapping[fi].value = best[fi];
      }
    }
    var used = {}, codes = [];
    for (var oi = 0; oi < values.length; oi++) {
      var hit = null;
      for (var mi = 0; mi < mapping.length; mi++)
        if (mapping[mi].value === values[oi] && !used[mapping[mi].code]) { hit = mapping[mi].code; break; }
      if (hit === null) return { error: "value " + values[oi] + " has no word image" };
      used[hit] = 1; codes.push(hit);
    }
    return { codes: codes, values: values };
  }

  /* ============================ UI ============================ */
  var panel = document.createElement("div");
  panel.style.cssText = "position:fixed;bottom:8px;left:8px;z-index:999999;background:#0b1220;color:#cfe3ff;font:12px monospace;padding:10px;border-radius:10px;box-shadow:0 4px 16px rgba(0,0,0,.5);max-width:92vw;opacity:.95";
  document.body.appendChild(panel);
  function status(msg, extra) {
    panel.innerHTML = "<b style='color:#7fd3ff'>AutoClaimer</b> — " + msg + (extra ? "<br>" + extra : "");
  }

  /* ============================ FLOW ============================ */
  var banks = loadBanks();
  var running = true;
  var btn = document.createElement("button");
  btn.textContent = "⏸"; btn.style.cssText = "margin-left:8px;background:#1c2f4a;color:#cfe3ff;border:0;border-radius:6px;padding:2px 8px";
  btn.onclick = function () { running = !running; btn.textContent = running ? "⏸" : "▶"; };
  panel.querySelector("b").appendChild(btn);

  function imgFromDataURI(uri, code) {
    return new Promise(function (res) {
      var im = new Image();
      im.onload = function () {
        var g = grayFromImage(im);
        g.code = code;
        if (code) g.img = im; else g.img = im;
        res(g);
      };
      im.src = uri;
    });
  }

  function askLabels(kind, items, done) { // manual labeler for unknown glyphs
    var row = document.createElement("div");
    row.style.cssText = "margin-top:6px";
    row.innerHTML = "<b>Label the " + kind + ":</b>";
    items.forEach(function (it) {
      var card = document.createElement("span");
      card.style.cssText = "display:inline-block;margin:4px;text-align:center";
      var thumb = it.img ? it.img.cloneNode() : null;
      if (thumb) { thumb.style.cssText = "height:36px;image-rendering:pixelated;border:1px solid #2a4a7a;border-radius:4px;display:block"; }
      var sel = document.createElement("select");
      VALUES.forEach(function (v) { var o = document.createElement("option"); o.value = v; o.textContent = v; sel.appendChild(o); });
      sel.onchange = function () { it.value = +sel.value; card.style.outline = "2px solid #2ecc71"; };
      card.appendChild(thumb); card.appendChild(sel); row.appendChild(card);
    });
    var ok = document.createElement("button");
    ok.textContent = "✓ learn + retry"; ok.style.cssText = "margin-top:4px;background:#2ecc71;border:0;border-radius:6px;padding:3px 10px;color:#032";
    ok.onclick = function () {
      var learned = {};
      items.forEach(function (it) {
        if (it.value == null) return;
        var grp = it.kind === "phrase" ? "nums" : (it.value >= 50 ? "numw" : "words");
        var g = norm48(it.g, it.w, it.h);
        if (!g) return;
        var bits = new Uint8Array(288);
        for (var i = 0; i < 2304; i++) if (g[i]) bits[i >> 3] |= 0x80 >> (i & 7);
        var b64 = btoa(String.fromCharCode.apply(null, bits));
        (learned[grp] = learned[grp] || {})[it.value] = (learned[grp][it.value] || []).concat(b64);
      });
      var store = JSON.parse(localStorage.getItem("fpz_tpl_v1") || "{}");
      ["words", "nums", "numw"].forEach(function (grp) {
        Object.keys(learned[grp] || {}).forEach(function (v) {
          store[grp] = store[grp] || {};
          store[grp][v] = (store[grp][v] || []).concat(learned[grp][v]);
        });
      });
      localStorage.setItem("fpz_tpl_v1", JSON.stringify(store));
      row.remove(); done();
    };
    panel.appendChild(row);
    status("New art style — label it once (stored on device)");
  }

  function claim(codes, csrf, token) {
    var body = new URLSearchParams();
    body.append("csrf_token", csrf);
    body.append("antibotlinks", codes.join(" "));
    body.append("cf-turnstile-response", token);
    return fetch("/faucet", { method: "POST", body: body, redirect: "follow", credentials: "same-origin" })
      .then(function (r) { return r.url; })
      .then(function (u) {
        return fetch("/account", { credentials: "same-origin" }).then(function (r2) { return r2.text(); }).then(function (t) {
          var m = t.match(/([\d,\.]+)\s*Tokens/i);
          return { url: u, balance: m ? m[1] : "?" };
        });
      });
  }

  function cycle() {
    if (!running) { setTimeout(cycle, 3000); return; }
    var tokenInput = document.querySelector('input[name="cf-turnstile-response"]');
    var csrfInput = document.querySelector('input[name="csrf_token"]');
    if (!tokenInput || !csrfInput) { status("waiting for faucet page…"); setTimeout(cycle, 4000); return; }
    var token = tokenInput.value;
    if (!token) { status("minting Turnstile naturally (WebView)…<br>keep this tab visible a few seconds"); setTimeout(cycle, 5000); return; }
    status("token minted (" + token.length + " chars) — solving puzzle…");
    var codes = [].slice.call(document.querySelectorAll("[data-js-antibot]")).map(function (el) { return el.getAttribute("data-js-antibot"); });
    var uris = [].slice.call(document.querySelectorAll("img[src^='data:image/png']")).map(function (im) { return im.src; });
    if (codes.length !== 4 || uris.length < 5) { status("page structure unexpected — reload in 10s"); setTimeout(function () { location.reload(); }, 10000); return; }
    Promise.all([
      imgFromDataURI(uris[0], null),
      imgFromDataURI(uris[1], codes[0]),
      imgFromDataURI(uris[2], codes[1]),
      imgFromDataURI(uris[3], codes[2]),
      imgFromDataURI(uris[4], codes[3])
    ]).then(function (ims) {
      var phrase = ims[0], words = ims.slice(1);
      var result = solvePuzzle(phrase, words, banks);
      if (result.error) {
        var parts = result.error.split(" ");
        var item = null, kind = null;
        if (result.blobIndex != null) { kind = "phrase"; item = { g: phrase.g, w: phrase.w, h: phrase.h, img: phrase.img, kind: "phrase" }; }
        else if (result.wordIndex != null) { var wsrc = words[result.wordIndex]; kind = "glyph"; item = { g: wsrc.g, w: wsrc.w, h: wsrc.h, img: wsrc.img, kind: "word" }; }
        status("⚠ " + result.error);
        if (item) askLabels(kind, [item], function () { banks = loadBanks(); cycle(); });
        else setTimeout(function () { location.reload(); }, 60000);
        return;
      }
      status("solved " + JSON.stringify(result.values) + " → codes " + result.codes.join(" ") + " — claiming…");
      claim(result.codes, csrfInput.value, token).then(function (res) {
        status("claimed — balance now " + res.balance + " Tokens ✓<br>next claim when cooldown clears…");
        setTimeout(function () { location.reload(); }, 45000);
      }).catch(function (e) {
        status("claim POST failed: " + e);
        setTimeout(function () { location.reload(); }, 60000);
      });
    });
  }

  setTimeout(cycle, 1500);
})();
