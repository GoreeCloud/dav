// SPDX-License-Identifier: GPL-3.0-or-later
// The app of DAV Admin. It holds no keys and keeps nothing private: every answer comes from the server when it is needed.
"use strict";

const SVG = "http://www.w3.org/2000/svg";
const ICONS = {
  share: "M4 5h16v14H4zM4 10h16M10 10v9M15 10v9",
  people: "M12.5 8.500a3.500 3.500 0 1 1-7 0a3.500 3.500 0 1 1 7 0M2.500 19.500c.4-4 3-6 6.500-6s6.100 2 6.500 6M16 5.300a3.500 3.500 0 0 1 0 6.400M18 14c2 .8 3.200 2.700 3.500 5.500",
  back: "M4 5v5h5M4.600 10a8 8 0 1 1-.5 4M12 8v4.500l3 2",
  gear: "M15 12a3 3 0 1 1-6 0a3 3 0 1 1 6 0M12 3v3M12 18v3M3 12h3M18 12h3M5.600 5.600l2.200 2.200M16.200 16.200l2.200 2.200M18.400 5.600l-2.200 2.200M7.800 16.200l-2.200 2.200",
  pen: "M5 19l1-4L16 5l3 3L9 18z", eye: "M2.500 12c2.500-4.500 5.700-6.500 9.500-6.500s7 2 9.500 6.500c-2.500 4.500-5.700 6.500-9.500 6.500s-7-2-9.500-6.500zM14.800 12a2.800 2.800 0 1 1-5.600 0a2.800 2.800 0 1 1 5.600 0",
  plus: "M12 5v14M5 12h14", phone: "M9.500 3h5a2.500 2.500 0 0 1 2.500 2.500v13a2.500 2.500 0 0 1-2.500 2.500h-5a2.500 2.500 0 0 1-2.500-2.500v-13a2.500 2.500 0 0 1 2.500-2.500zM11 18h2",
  right: "M9 5l7 7-7 7", left: "M15 5l-7 7 7 7", bin: "M5 7h14M9.500 7V4.500h5V7M7 7l1 12.500h8L17 7", none: "M7 12h10",
  cal: "M7 5h10a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3zM4 10h16M8.500 3v4M15.500 3v4",
};
const COLORS = [["Orange", "#d9480f"], ["Green", "#2f7d4f"], ["Blue", "#3566b8"], ["Sand", "#a68a7b"], ["Purple", "#8a4bb0"], ["Gold", "#c2860a"], ["Teal", "#1f6f6b"], ["Rose", "#b83b62"]];
const NAV = [["share", "Sharing", "sharing"], ["people", "People", "people"], ["back", "Go back", "back"], ["gear", "Settings", "settings"]];
const DAY = 86400, WEEKS = 14;
const narrow = matchMedia("(max-width: 880px)");

let me = null, data = null, open = null, install = null, drawn = 0;

// ---- Building the page. Text from people only ever becomes text, never markup.

function h(tag, props, ...inside) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (name === "color") node.style.background = value;
    else if (name === "value" || name === "checked") node[name] = value;
    else node.setAttribute(name === "cls" ? "class" : name, value === true ? "" : value);
  }
  node.append(...inside.flat(3).filter(one => one !== null && one !== undefined && one !== false));
  return node;
}
function s(tag, props, ...inside) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(props)) node.setAttribute(name, value);
  node.append(...inside);
  return node;
}
const icon = (name, size = 22, width = 2) => s("svg", {width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": width,
  "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true"}, s("path", {d: ICONS[name]}));
const mark = size => [["day", "app-icon"], ["night", "app-icon-dark"]].map(([cls, name]) => h("img", {cls, src: new URL(`icons/${name}.svg`, import.meta.url).href, width: size, height: size, alt: ""}));

function kept(name, value) {
  try {
    if (value === undefined) return localStorage.getItem(name);
    localStorage.setItem(name, value);
  } catch { /* Then the choice lasts as long as this page. */ }
  return null;
}

// ---- Words

const pad = number => String(number).padStart(2, "0");
const day = (seconds, more) => new Date(seconds * 1000).toLocaleDateString("en-US", more ?? {month: "long", day: "numeric", year: "numeric"});
const clock = seconds => new Date(seconds * 1000).toLocaleTimeString("en-US", {hour: "numeric", minute: "2-digit"});
const moment = seconds => `${day(seconds, {weekday: "long", month: "long", day: "numeric"})}, ${clock(seconds)}`;
const midnight = seconds => new Date(seconds * 1000).setHours(0, 0, 0, 0) / 1000;
const now = () => Math.floor(Date.now() / 1000);
const many = (count, one, more = one + "s") => `${count} ${count === 1 ? one : more}`;
function ago(seconds) {
  const days = Math.round((midnight(now()) - midnight(seconds)) / DAY);
  return days <= 0 ? "today" : days === 1 ? "yesterday" : day(seconds, {month: "long", day: "numeric"});
}
function list(words) {
  return words.flatMap((word, at) => [at === 0 ? "" : at === words.length - 1 ? " and " : ", ", h("b", null, word)]);
}
function until(seconds) {
  const days = Math.ceil((seconds - now()) / DAY);
  return days <= 30 ? `Ends in ${many(days, "day")}` : `Until ${day(seconds, {month: "short", day: "numeric", year: "numeric"})}`;
}
const person = id => data.people.find(one => one.id === id) ?? {id, name: id, devices: 0};
const called = id => person(id).name + (id === data.you ? " (you)" : "");
const belongs = place => "Belongs to " + (place.owner === data.you ? "you" : person(place.owner).name);
const may = (place, id) => place.owner === id ? "owner" : place.access[id]?.may ?? "nothing";
const DOES = {owner: "owner", change: "can change it", look: "can only look", nothing: "sees nothing"};
const users = () => data.people.filter(one => one.uses_dav);
const byKind = kind => data.places.filter(place => place.kind === kind);
const link = place => `${encodeURIComponent(place.owner)}/${encodeURIComponent(place.place)}`;

function face(id, size = "") {
  const words = person(id).name.trim().split(/\s+/u);
  const letters = words.length > 1 ? [...words[0]][0] + [...words.at(-1)][0] : [...words[0]].slice(0, 2).join("");
  return h("span", {cls: "f " + size, "aria-hidden": "true"}, words.length > 1 ? letters.toUpperCase() : letters);
}

// ---- Asking the server

class Problem extends Error {
  constructor(status, word) { super(word); this.status = status; this.word = word; }
}
async function ask(method, path, body) {
  let answer;
  try {
    answer = await fetch(path === "me" ? "me" : "api/" + path, {method, credentials: "same-origin", cache: "no-store", redirect: "error",
      headers: {"X-DAV-Admin": "1", ...(body && {"Content-Type": "application/json"})}, body: body && JSON.stringify(body)});
  } catch { throw new Problem(0, "away"); }
  const found = answer.status === 204 ? null : await answer.json().catch(() => null);
  if (answer.ok) return found;
  throw new Problem(answer.status, found?.error ?? "failed");
}
const SAID = {
  away: "Your server cannot be reached. Nothing was changed.", changed_meanwhile: "Somebody changed this at the same moment. This is how it is now.",
  look_again: "Something changed in the meantime. Please look again.", not_found: "That is not there any more.", temporarily_unavailable: "GoreeCloud Identity does not answer right now. Please try again in a moment.",
  busy: "DAV is busy with another step. Please try again in a moment.", too_many_places: "There are already as many calendars as DAV can keep.", administrator: "Whoever runs this server is not changed here.",
  account_in_use: "That name belongs to somebody already. Please choose another one.",
};
/** Shows what went wrong. Returns true when the person has to sign in first. */
function trouble(problem) {
  if (!(problem instanceof Problem)) throw problem;
  if (problem.word === "signed_out" || problem.word === "invalid_token") { location.replace("sign-in?why=ended"); return true; }
  if (problem.word === "not_an_administrator") { send("sign-out"); return true; }
  if (problem.word === "insufficient_user_authentication") { signAgain(); return true; }
  // Behind an open window nobody would see it.
  say(SAID[problem.word] ?? "That did not work. Nothing was changed.", null, [...document.querySelectorAll("dialog[open]")].at(-1));
  return false;
}
/** Runs one change, then shows how things are now. */
async function change(step, done) {
  try {
    const result = await step();
    await refresh();
    if (done) say(done);
    return result ?? true;
  } catch (problem) {
    if (!trouble(problem) && [404, 409].includes(problem.status)) await refresh().catch(() => {});
    return null;
  }
}
async function refresh() {
  data = await ask("GET", "overview");
  // The small window for one circle stays open while the table behind it changes.
  const held = open;
  open = null;
  draw();
  if (held?.box.isConnected) {
    open = held;
    document.querySelector(`[data-at="${CSS.escape(held.at)}"]`)?.setAttribute("aria-expanded", "true");
  }
}
/** These lead away from the page, so they are ordinary forms. */
function send(where, fields = {}) {
  const form = h("form", {method: "post", action: where, hidden: true}, Object.entries(fields).map(([name, value]) => h("input", {type: "hidden", name, value})));
  document.body.append(form);
  form.submit();
}

// ---- Messages and dialogs

let saying = 0;
function say(text, action, where = document.body) {
  document.querySelector(".toast")?.remove();
  clearTimeout(saying);
  const box = h("div", {cls: "toast", role: "status"}, h("span", null, text), action && h("button", {onclick: () => { box.remove(); action[1](); }}, action[0]));
  where.append(box);
  // One with a button stays until it is used, because time runs out differently for everybody.
  if (action) box.append(h("button", {onclick: () => box.remove()}, "Close"));
  else saying = setTimeout(() => box.remove(), 7000);
}
function dialog(title, body, buttons) {
  const id = "t" + ++drawn, before = document.activeElement;
  const box = h("dialog", {"aria-labelledby": id}, h("h2", {id}, title), body, h("div", {cls: "acts"}, buttons.map(([name, act, cls]) =>
    h("button", {cls: cls ?? "q", type: "button", onclick: async event => {
      if (!act) return box.close();
      event.currentTarget.disabled = true;
      const button = event.currentTarget;
      if (await act(box) !== false) box.close(); else button.disabled = false;
    }}, name))));
  box.addEventListener("close", () => { box.remove(); if (before?.isConnected) before.focus(); });
  document.body.append(box);
  box.showModal();
  return box;
}
const tell = (title, ...body) => dialog(title, h("div", null, body), [["Close", null, "m"]]);
function signAgain() {
  try { sessionStorage.setItem("return", location.hash); } catch { /* Then it begins at the start. */ }
  dialog("Please sign in once more", h("p", {cls: "s"}, "Before a change, DAV Admin makes sure that it is still you. You come back to this place, and nothing has been changed yet."),
    [["Not now", null], ["Sign in", () => { send("sign-in", {again: "yes"}); return false; }, "m"]]);
}

// ---- The frame

function frame(here, inside) {
  const items = () => NAV.map(([sign, name, where]) => h("a", {cls: "bt", href: "#/" + where, "aria-current": where === here ? "page" : null}, icon(sign), name));
  const soon = data.people.filter(one => one.next_end && one.next_end - now() < WEEKS * DAY).length;
  const box = document.getElementById("app"), wait = data.waiting.length;
  const at = [scrollY, document.activeElement?.dataset?.at];
  box.replaceChildren(
    h("div", {cls: "side"}, h("div", {cls: "brand"}, mark(44), "DAV Admin"), h("nav", {"aria-label": "Places"}, items()),
      wait ? h("div", {cls: "well look"}, h("b", null, "Somebody waits"), `${waiters(data.waiting)} would like to use DAV`)
        : h("div", {cls: soon ? "well look" : "well"}, h("b", null, soon ? "Something ends soon" : "All is well"), soon ? `${many(soon, "person has", "people have")} a device that ends within two weeks` : `${many(users().length, "person uses", "people use")} DAV`)),
    h("main", {id: "main", tabindex: "-1"}, inside), h("nav", {cls: "bar", "aria-label": "Places"}, items()));
  document.title = `${NAV.find(one => one[2] === here)[1]} – DAV Admin`;
  if (at[1]) { box.querySelector(`[data-at="${CSS.escape(at[1])}"]`)?.focus({preventScroll: true}); scrollTo(0, at[0]); }
}
const waiters = waits => waits.length === 1 ? waits[0].username : many(waits.length, "person", "people");
const goTo = where => { location.hash = where; };
const backTo = (where, name) => h("a", {cls: "back bt", href: where, "aria-label": name}, icon("left", 26));
const row = (sign, name, detail, end, props) => h(props?.onclick || props?.href ? (props.href ? "a" : "button") : "div", {...props, cls: "r" + (props?.href ? " bt" : "")}, sign,
  h("span", {cls: "t"}, h("span", {cls: "n"}, name), detail && h("span", {cls: props?.warn ? "d warn" : "d s"}, detail)), end);

// ---- Who may see what

const legend = () => h("p", {cls: "legend"}, h("span", null, h("span", {cls: "dot c"}, icon("pen", 14)), "can change it"), h("span", null, h("span", {cls: "dot l"}, icon("eye", 15)), "can only look"));
function placeName(place) {
  return h("a", {cls: "place bt", href: "#/sharing/" + link(place)}, h("i", {color: place.color ?? undefined}), h("span", null, h("span", {cls: "n"}, place.title), h("span", {cls: "d"}, belongs(place))));
}
function cell(place, id) {
  const has = may(place, id), name = `${called(id)}, ${place.title}: ${DOES[has]}`;
  if (has === "owner") return h("span", {cls: "cell o", role: "img", "aria-label": name}, "Owner");
  return h("button", {cls: "cell " + {change: "c", look: "l", nothing: "x"}[has], "aria-label": name, "aria-haspopup": "dialog", "data-at": `${place.owner}/${place.place}/${id}`,
    onclick: event => choose(event.currentTarget, place, id)}, has === "change" ? icon("pen", 20) : has === "look" ? icon("eye", 22) : null);
}
function sharing() {
  const people = users(), groups = [["", byKind("calendar")], ["Contacts", byKind("contacts")]];
  const table = h("table", null, h("thead", null, h("tr", null, h("th", {scope: "col"}, h("span", {cls: "s", hidden: true}, "Calendar")), people.map(one => h("th", {scope: "col"}, h("span", {cls: "who"}, face(one.id), called(one.id)))))),
    h("tbody", null, groups.map(([title, places]) => [title && places.length ? h("tr", {cls: "part"}, h("th", {colspan: people.length + 1, scope: "colgroup"}, title)) : null,
      places.map(place => h("tr", null, h("th", {scope: "row"}, placeName(place)), people.map(one => h("td", null, cell(place, one.id)))))])));
  const phone = groups.map(([title, places]) => places.length ? [h("h2", {cls: "part"}, title || "Calendars"), places.map(place =>
    h("a", {cls: "r bt", href: "#/sharing/" + link(place)}, h("span", {cls: "place t"}, h("i", {color: place.color ?? undefined}), h("span", null, h("span", {cls: "n"}, place.title), h("span", {cls: "d"}, belongs(place)))),
      h("span", {cls: "faces"}, Object.keys(place.access).slice(0, 5).map(id => face(id, "z30")))))] : null);
  frame("sharing", [h("div", {cls: "head"}, h("h1", null, "Who may see what"), h("button", {cls: "m", onclick: newPlace, "aria-label": "New calendar"}, icon("plus"), h("span", null, "New calendar"))),
    data.places.length ? [h("div", {cls: "broad"}, legend(), h("div", {cls: "wide-table"}, table)), h("div", {cls: "narrow"}, phone)]
      : h("p", {cls: "wait"}, "There is no calendar yet. Make the first one with “New calendar”.")]);
}
function three(place, id, words, after) {
  const has = may(place, id);
  return [["nothing", "Nothing", "none", 20], ["look", "Look", "eye", 21], ["change", "Change", "pen", 19]].map(([value, name, sign, size]) =>
    h("button", {"aria-pressed": String(value === has), "aria-label": words ? null : `${called(id)}: ${name.toLowerCase()}`, "data-at": `${place.place}/${id}/${value}`,
      onclick: () => value !== has && allow(place, id, value).then(ok => ok && after?.())}, words ? name : icon(sign, size)));
}
function allow(place, id, value, end) {
  const kept = place.access[id]?.until, year = new Date();
  year.setFullYear(year.getFullYear() + 1);
  return change(() => ask("PUT", "access", {owner: place.owner, place: place.place, person: id, may: value, until: end ?? kept ?? Math.floor(year / 1000), revision: place.revision}));
}
function endField(place, id, after) {
  const has = place.access[id], at = new Date(has.until * 1000), first = new Date(Date.now() + DAY * 1000), last = new Date(Date.now() + 3650 * DAY * 1000);
  const text = date => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  return h("label", {cls: "until"}, "Until", h("span", {cls: "date"}, h("span", {"aria-hidden": "true"}, day(has.until)), h("input", {type: "date", value: text(at), min: text(first), max: text(last), required: true, onclick: event => { try { event.target.showPicker(); } catch { /* This browser opens it by itself. */ } }, "data-at": `${place.place}/${id}/until`, onchange: event => {
    const [year, month, date] = event.target.value.split("-").map(Number);
    if (event.target.validity.valid) allow(place, id, has.may, new Date(year, month - 1, date, 23, 59, 59) / 1000).then(ok => { if (ok) { after(); say(`Until ${day(new Date(year, month - 1, date) / 1000)}`); } });
  }})));
}
function choose(button, place, id) {
  shut();
  const where = [place.owner, place.place, id], spot = button.getBoundingClientRect();
  const box = h("div", {cls: "pop", role: "dialog", "aria-label": `What ${called(id)} may do in ${place.title}`});
  const fill = () => {
    const fresh = data.places.find(one => one.owner === where[0] && one.place === where[1]);
    if (!fresh) return shut();
    box.replaceChildren(h("div", {cls: "to"}, face(id, "z40"), h("div", null, h("h2", null, `${person(id).name} in ${fresh.title}`), h("p", {cls: "s"}, "Counts from the next sync on"))),
      h("div", {cls: "sg wide"}, three(fresh, id, true, () => { fill(); box.querySelector("[aria-pressed=true]")?.focus(); })), fresh.access[id] ? endField(fresh, id, fill) : "");
  };
  fill();
  document.body.append(box);
  const size = box.getBoundingClientRect();
  box.style.left = Math.max(12, Math.min(spot.left + spot.width / 2 - size.width / 2, innerWidth - size.width - 12)) + "px";
  box.style.top = (spot.bottom + 14 + size.height + 60 < innerHeight ? spot.bottom + 14 : Math.max(12, spot.top - size.height - 14)) + "px";
  button.setAttribute("aria-expanded", "true");
  box.querySelector("[aria-pressed=true]").focus();
  open = {box, at: button.dataset.at};
}
function shut(focus) {
  if (!open) return;
  open.box.remove();
  const button = document.querySelector(`[data-at="${CSS.escape(open.at)}"]`);
  button?.removeAttribute("aria-expanded");
  if (focus) button?.focus();
  open = null;
}
addEventListener("pointerdown", event => { if (open && !open.box.contains(event.target)) shut(); }, true);
addEventListener("keydown", event => { if (event.key === "Escape" && open) shut(true); });
addEventListener("focusin", event => { if (open && !open.box.contains(event.target) && event.target.dataset?.at !== open.at) shut(); });
addEventListener("resize", () => shut());
addEventListener("scroll", () => shut(), {passive: true});

function onePlace(owner, name) {
  const place = data.places.find(one => one.owner === owner && one.place === name);
  if (!place) return goTo("#/sharing");
  const others = users().filter(one => one.id !== owner);
  frame("sharing", [backTo("#/sharing", "Back to who may see what"),
    h("div", {cls: "title"}, h("i", {cls: "stripe", color: place.color ?? undefined}), h("div", null, h("h1", null, place.title), h("p", {cls: "s"}, belongs(place)))),
    h("div", {cls: "more"}, others.length ? others.map(one => row(face(one.id, "z40"), called(one.id), place.access[one.id] ? until(place.access[one.id].until) : "Sees nothing", h("div", {cls: "sg small", role: "group", "aria-label": called(one.id)}, three(place, one.id))))
      : h("p", {cls: "s"}, "Nobody else uses DAV yet.")),
    others.length ? legend() : null,
    h("div", {cls: "more"}, h("a", {cls: "q bt", href: "#/back/" + link(place)}, icon("back"), `Take ${place.title} back in time`), h("button", {cls: "q", onclick: () => looks(place)}, icon("pen"), "Name and color"))]);
}
function colors(chosen) {
  const box = h("div", {cls: "colors", role: "group", "aria-label": "Color"}, COLORS.map(([name, value]) => h("button", {type: "button", color: value, "aria-label": name, "aria-pressed": String(value === chosen), onclick: event => {
    for (const one of box.children) one.setAttribute("aria-pressed", String(one === event.currentTarget));
    box.dataset.color = value;
  }})));
  box.dataset.color = chosen ?? "";
  return box;
}
const empty = box => { const field = box.querySelector("input[type=text]"); if (field.value.trim()) return false; field.focus(); field.setAttribute("aria-invalid", "true"); return true; };
function looks(place) {
  const field = h("input", {type: "text", value: place.title, maxlength: "60", autocomplete: "off"}), pick = colors(place.color);
  dialog("Name and color", h("div", null, h("label", null, "Name", field), h("p", {cls: "label"}, "Color"), pick, h("p", {cls: "s note"}, "Everyone who may open it sees both.")),
    [["Cancel", null], ["Save", async box => !empty(box) && await change(() => ask("PATCH", "places/" + link(place), {title: field.value.trim(), ...(pick.dataset.color && {color: pick.dataset.color})}), "Saved") !== null, "m"]]);
}
function newPlace() {
  const field = h("input", {type: "text", maxlength: "60", autocomplete: "off"}), pick = colors(COLORS[data.places.length % COLORS.length][1]);
  const owner = h("select", null, users().map(one => h("option", {value: one.id, selected: one.id === data.you}, called(one.id))));
  const kind = h("div", {cls: "sg wide"}, [["calendar", "Calendar"], ["contacts", "Address book"]].map(([value, name], at) => h("button", {type: "button", value, "aria-pressed": String(at === 0), onclick: event => {
    for (const one of kind.children) one.setAttribute("aria-pressed", String(one === event.currentTarget));
  }}, name)));
  dialog("Something new", h("div", null, h("p", {cls: "label"}, "What is it?"), kind, h("label", null, "Name", field), h("label", null, "Belongs to", owner), h("p", {cls: "label"}, "Color"), pick,
    h("p", {cls: "s note"}, "At first only this person sees it. Then you choose who else may.")),
    [["Cancel", null], ["Make it", async box => {
      if (empty(box)) return false;
      const made = await change(() => ask("POST", "places", {owner: owner.value, kind: kind.querySelector("[aria-pressed=true]").value, title: field.value.trim(), color: pick.dataset.color}));
      if (made) goTo("#/sharing/" + link(made));
      return made !== null;
    }, "m"]]);
  field.focus();
}

// ---- People and their devices

const about = one => one.uses_dav ? one.devices ? many(one.devices, "device") + (one.next_end - now() < WEEKS * DAY ? ", one ends soon" : "") : "No device yet" : "Does not use DAV now";
async function people(id) {
  const chosen = data.people.find(one => one.id === id), shown = chosen ?? data.people[0];
  const box = h("div", {cls: chosen ? "one" : "one gone"}, h("p", {cls: "wait"}, "One moment"));
  frame("people", [h("div", {cls: chosen ? "head broad" : "head"}, h("h1", null, "People"), h("button", {cls: "m", onclick: atTheDoor, "aria-label": "Let someone in"}, icon("plus"), h("span", null, "Let someone in"))), chosen && h("div", {cls: "narrow"}, backTo("#/people", "Back to people")),
    h("div", {cls: "two"}, h("div", {cls: chosen ? "list gone" : "list"}, data.waiting.map(one => h("button", {cls: "pick knock", onclick: () => letIn(one)}, letters(one.username), h("span", null, h("span", {cls: "n"}, one.username), h("span", {cls: "d"}, "Waits for your yes")))), data.people.map(one => h("a", {cls: "pick bt", href: "#/people/" + encodeURIComponent(one.id), "aria-current": one === shown && !(narrow.matches && !chosen) ? "true" : null}, face(one.id, "z40"),
      h("span", null, h("span", {cls: "n"}, called(one.id)), h("span", {cls: "d"}, about(one))))), h("p", {cls: "s hint"}, "Accounts are made in GoreeCloud Identity. Here you decide who may use DAV.")), box)]);
  if (!shown) return;
  let found;
  try { found = await ask("GET", "people/" + encodeURIComponent(shown.id)); } catch (problem) { trouble(problem); return; }
  if (!box.isConnected) return;
  const you = shown.id === data.you, has = value => data.places.filter(place => may(place, shown.id) === value).map(place => place.title);
  const parts = [["Changes ", has("change")], ["Looks at ", has("look")], ["Owns ", has("owner")]].filter(([, names]) => names.length).flatMap(([word, names]) => [word, list(names), ". "]);
  box.replaceChildren(...[h("div", {cls: "who-is"}, face(shown.id, "z64"), h("div", null, h(narrow.matches ? "h1" : "h2", null, shown.name), h("p", {cls: "s"}, `Others see “Shared by ${shown.name}”`)), h("button", {cls: "q", onclick: () => rename(shown)}, "Change name")),
    h("h2", {cls: "part"}, "Devices"), found.devices.length ? found.devices.map(one => {
      const days = Math.ceil((one.expires_at - now()) / DAY), soon = days <= WEEKS;
      return row(icon("phone", 26), one.name, soon ? `Ends in ${many(days, "day")}. ${you ? "Sign" : shown.name + " signs"} in there again to go on` : `${one.access === "read" ? "Only looks. " : ""}Works until ${day(one.expires_at)}`,
        h("button", {cls: "q", "aria-label": `Withdraw ${one.name}`, onclick: () => withdraw(shown, one)}, "Withdraw"), {warn: soon});
    }) : h("p", {cls: "s sum"}, "No device yet. It appears here after signing in with DAV Connect."),
    h("h2", {cls: "part"}, `What ${you ? "you" : shown.name} may see`), h("p", {cls: "sum"}, parts.length ? parts : "Nothing yet. ", h("a", {href: "#/sharing"}, "Change this")),
    you || !shown.uses_dav ? "" : h("div", {cls: "out"}, h("button", {cls: "q edge", onclick: () => takeOut(shown)}, icon("bin"), `Take ${shown.name} out of DAV`), h("p", {cls: "s"}, "All devices stop at once. Calendars stay until you decide."))].flat());
}
const letters = name => h("span", {cls: "f z40", "aria-hidden": "true"}, [...name].slice(0, 2).join(""));
const knocked = one => `Signed in ${ago(one.last)}, ${clock(one.last)}${one.called_before ? `. Was called “${one.called_before}” at first` : one.account ? ". Was here before" : ""}`;
function atTheDoor() {
  if (data.waiting.length === 1) return letIn(data.waiting[0]);
  if (data.waiting.length) {
    const box = dialog("Let someone in", h("div", null, h("p", {cls: "s"}, "They signed in with their account from your GoreeCloud Identity and wait for your yes."),
      h("div", {cls: "more"}, data.waiting.map(one => row(letters(one.username), one.username, knocked(one), h("span", {cls: "go"}, icon("right")), {onclick: () => { box.close(); letIn(one); }})))), [["Close", null]]);
    return;
  }
  dialog("Let someone in", h("div", null, h("p", {cls: "s"}, "Nobody is waiting right now. This is how someone gets in:"),
    h("ol", {cls: "steps"}, h("li", null, "You make an account for them in GoreeCloud Identity."), h("li", null, "They open DAV Connect on their phone and sign in with it."), h("li", null, "They appear here, and you let them in."))), [["Close", null, "m"]]);
}
function letIn(one) {
  // The name for addresses is only a proposal. The server decides what may be used.
  const back = one.account !== null, called = one.username.replace(/@.*$/, "") || one.username, neat = one.username.normalize("NFD").toLowerCase().replace(/@.*$/, "").replace(/[^a-z0-9_-]+/g, "-").replace(/^[-_]+|-+$/g, "").slice(0, 32);
  const name = h("input", {type: "text", value: ([...called][0].toUpperCase() + [...called].slice(1).join("")).slice(0, 60), maxlength: "60", autocomplete: "off", "aria-describedby": "d-name"});
  const account = h("input", {type: "text", value: neat, maxlength: "32", autocomplete: "off", autocapitalize: "none", spellcheck: "false", "aria-describedby": "d-account", oninput: event => event.target.removeAttribute("aria-invalid"), pattern: "[a-z0-9][a-z0-9_\\-]*"});
  dialog(back ? `Let ${one.username} in again?` : `Let ${one.username} in?`, h("div", null, h("div", {cls: "knocker"}, letters(one.username), h("span", {cls: "s"}, knocked(one))),
    h("label", null, "Name", name), h("p", {cls: "s small", id: "d-name"}, "The family sees it next to shared calendars."),
    back ? h("p", {cls: "s note"}, `Gets the earlier calendars back. What others shared has ended, and you can share it again.`)
      : [h("label", null, "Name in addresses", account), h("p", {cls: "s small", id: "d-account"}, "Small letters, digits and hyphens."), h("p", {cls: "s note"}, "Gets an empty calendar and an empty address book, and sees nothing of the others until you share it.")]),
    [["Turn away", async () => await change(() => ask("DELETE", "waiting/" + one.id), `${one.username} does not wait any more. Signing in again asks you again`) !== null, "q first"], ["Not now", null], ["Let in", async box => {
      if (empty(box)) return false;
      if (!account.validity.valid || !back && !account.value) { account.focus(); account.setAttribute("aria-invalid", "true"); return false; }
      const made = await change(() => ask("POST", "waiting/" + one.id, {account: back ? one.account : account.value, name: name.value.trim()}), `${name.value.trim()} is in. The phone can sign in now`);
      if (made) goTo("#/people/" + encodeURIComponent(made.person));
      return made !== null;
    }, "m"]]);
}
function rename(one) {
  const field = h("input", {type: "text", value: one.name, maxlength: "60", autocomplete: "off"});
  dialog("Change name", h("div", null, h("label", null, "Name", field), h("p", {cls: "s note"}, "The family sees it next to shared calendars. The account in GoreeCloud Identity stays as it is.")),
    [["Cancel", null], ["Save", async box => !empty(box) && await change(() => ask("PATCH", "people/" + encodeURIComponent(one.id), {name: field.value.trim()}), "Saved") !== null, "m"]]);
}
function withdraw(one, device) {
  dialog(`Withdraw ${device.name}?`, h("p", {cls: "s"}, "It gets nothing new from this moment. What it already has stays on it. Signing in there again brings it back."),
    [["Cancel", null], ["Withdraw", () => change(() => ask("DELETE", `people/${encodeURIComponent(one.id)}/devices/${device.id}`), `${device.name} is withdrawn`), "m"]]);
}
function takeOut(one) {
  const own = data.places.filter(place => place.owner === one.id).length;
  dialog(`Take ${one.name} out of DAV?`, h("div", null, h("p", {cls: "s"}, `${one.devices ? many(one.devices, "device") + " will stop" : "Signing in stops"} at once, and access to the calendars of others ends.`),
    h("p", {cls: "s"}, own ? `${many(own, "calendar or address book", "calendars and address books")} of ${one.name} will stay, and whoever may open them now still can.` : "", " The account in GoreeCloud Identity stays.")),
    [["Cancel", null], ["Take out", () => change(() => ask("DELETE", "people/" + encodeURIComponent(one.id)), `${one.name} is out of DAV`), "m bad"]]);
}

// ---- Going back in time

function whichPlace() {
  frame("back", [h("h1", null, "Go back in time"), h("p", {cls: "s sum"}, "Which one? You see first what would change."),
    data.places.map(place => h("a", {cls: "r bt", href: "#/back/" + link(place)}, h("span", {cls: "place t"}, h("i", {color: place.color ?? undefined}), h("span", null, h("span", {cls: "n"}, place.title), h("span", {cls: "d"}, belongs(place)))), h("span", {cls: "go"}, icon("right"))))]);
}
function when(text) {
  if (!text) return null;
  const whole = text.length === 10, date = new Date(whole ? text + "T00:00" : text), here = date.getTime() / 1000;
  return Number.isNaN(here) ? null : {day: day(here, {month: "long", day: "numeric"}), clock: whole ? null : clock(here), all: day(here, {weekday: "long", month: "long", day: "numeric"}) + (whole ? "" : ", " + clock(here))};
}
function wouldRow(step) {
  const then = when(step.then?.start), present = when(step.now?.start), named = kept("names") !== "no";
  let text = "Back to how it was";
  if (step.action === "bring_back") text = "Comes back" + (then ? `. ${then.all}` : "");
  else if (step.action === "remove") text = "Goes away again";
  else if (then && present && then.all !== present.all) text = then.day === present.day && then.clock && present.clock ? `Back to ${then.clock}, now ${present.clock}` : `Back to ${then.all}, now ${present.all}`;
  else if (named && step.then?.title && step.now?.title && step.then.title !== step.now.title) text = `Is called “${step.then.title}” again`;
  const did = {changed: "Changed", deleted: "Deleted", new: "Added", restored: "Brought back"}[step.what] ?? "Changed";
  return row(icon(step.action === "bring_back" ? "plus" : step.action === "remove" ? "bin" : "back", 24), named ? step.title || "Without a name" : (then ?? present)?.all ?? "One entry", text,
    step.changed_at ? h("span", {cls: "s broad"}, `${did}${step.by ? ` by ${step.by}` : ""}, ${ago(step.changed_at)}`) : null);
}
async function goBack(owner, name, given) {
  const place = data.places.find(one => one.owner === owner && one.place === name);
  if (!place) return goTo("#/back");
  const days = narrow.matches ? 7 : WEEKS, end = now(), start = midnight(end - (days - 1) * DAY);
  let at = Number(given) || end - DAY, code = null, line = [], since = start, asked = 0, waiting = 0;
  at = Math.min(Math.max(at, start), end);
  const title = h("p", null), result = h("div", {"aria-live": "polite"}), button = h("button", {cls: "m", disabled: true, onclick: go}, "Go back to this moment");
  const rail = s("svg", {class: "rail", role: "slider", tabindex: "0", "aria-label": `The moment to take ${place.title} back to`, "aria-valuemin": start, "aria-valuemax": end});
  frame("back", [h("div", {cls: "narrow"}, backTo("#/back", "Another calendar")), h("div", {cls: "head"}, h("h1", {cls: "calm"}, narrow.matches ? `Take ${place.title} back to` : `Take ${place.title} back in time`), h("a", {cls: "q bt broad", href: "#/back"}, "Another calendar")),
    h("div", {cls: "when"}, title, h("p", {cls: "s"}, "Drag, or use the arrow keys")), rail, h("p", {cls: "days"}, h("span", null, day(start, {month: "long", day: "numeric"})), h("span", null, "Today")), result,
    h("div", {cls: "do"}, button, h("p", {cls: "s"}, "You can undo this. New entries stay."))]);
  const paint = () => {
    const {width, height} = rail.getBoundingClientRect(), floor = height - 34, x = seconds => (seconds - start) / (end - start) * width, bins = Math.max(1, Math.floor(width / 9)), full = Array(bins).fill(0);
    for (const one of line) if (one.at >= start) full[Math.min(bins - 1, Math.floor(x(one.at) / 9))]++;
    const most = Math.max(...full, 4);
    rail.setAttribute("viewBox", `0 0 ${width} ${height}`);
    rail.replaceChildren(s("rect", {x: x(at), y: 0, width: Math.max(0, width - x(at)), height: floor, fill: "var(--ti)", opacity: .8, rx: 10}),
      ...full.flatMap((count, bin) => { const tall = 12 + (floor - 40) * count / most; return count ? [s("rect", {x: bin * 9 + 1, y: floor - tall, width: 6, height: tall, rx: 3, fill: bin * 9 < x(at) ? "var(--so)" : "var(--ln)", opacity: bin * 9 < x(at) ? .45 : 1})] : []; }),
      s("path", {d: `M0 ${floor}H${width}`, stroke: "var(--li)", "stroke-width": 2}), s("path", {d: `M${x(at)} 0V${floor}`, stroke: "var(--ln)", "stroke-width": 3}),
      s("circle", {class: "knob", cx: x(at), cy: floor, r: 12}), s("circle", {cx: x(at), cy: floor, r: 4.5, fill: "var(--on)"}));
    rail.setAttribute("aria-valuenow", at);
    rail.setAttribute("aria-valuetext", moment(at));
    title.textContent = narrow.matches && midnight(end) - midnight(at) < 7 * DAY ? `${day(at, {weekday: "long"})}, ${clock(at)}` : moment(at);
  };
  const move = seconds => {
    at = Math.min(Math.max(Math.round(seconds / 900) * 900, Math.max(start, since)), end);
    paint();
    button.disabled = true;
    clearTimeout(waiting);
    waiting = setTimeout(preview, 450);
  };
  const point = event => { const box = rail.getBoundingClientRect(); move(start + (event.clientX - box.left) / box.width * (end - start)); };
  rail.addEventListener("pointerdown", event => { rail.setPointerCapture(event.pointerId); point(event); });
  rail.addEventListener("pointermove", event => { if (rail.hasPointerCapture(event.pointerId)) point(event); });
  rail.addEventListener("keydown", event => {
    const step = {ArrowLeft: -3600, ArrowDown: -3600, ArrowRight: 3600, ArrowUp: 3600, PageDown: -DAY, PageUp: DAY, Home: start - at, End: end - at}[event.key];
    if (step !== undefined) { event.preventDefault(); move(at + step); }
  });
  new ResizeObserver(() => rail.isConnected && paint()).observe(rail);
  async function preview() {
    const mine = ++asked;
    code = null;
    history.replaceState(null, "", `#/back/${link(place)}/${at}`);
    try {
      const found = await ask("POST", "go-back", {owner, place: name, at});
      if (mine !== asked || !rail.isConnected) return;
      code = found.code;
      button.disabled = !found.would.length;
      result.replaceChildren(h("h2", {cls: "would"}, found.would.length ? `${many(found.would.length, "entry", "entries")} would change` : "Nothing would change"), ...found.would.slice(0, 200).map(wouldRow),
        found.would.length > 200 ? h("p", {cls: "s sum"}, `And ${found.would.length - 200} more`) : "", found.stays ? h("p", {cls: "s sum"}, `${many(found.stays, "newer entry stays", "newer entries stay")}.`) : "");
    } catch (problem) {
      if (mine !== asked || !rail.isConnected) return;
      if (problem.word === "too_long_ago") result.replaceChildren(h("p", {cls: "s sum"}, "DAV does not know everything from so long ago. Choose a later moment.")); else trouble(problem);
    }
  }
  async function go() {
    button.disabled = true;
    try {
      const done = await ask("POST", "go-back", {owner, place: name, at, code});
      say(`${place.title} is back at ${moment(at)}.`, ["Undo", () => undo(place, done.undo)]);
      await load();
    } catch (problem) {
      if (!trouble(problem)) await preview();
      button.disabled = !code;
    }
  }
  async function load() {
    try {
      const found = await ask("GET", `history/${link(place)}/${days}`);
      if (!rail.isConnected) return;
      [line, since] = [found.changes, found.since];
      at = Math.max(at, Math.min(since, end));
      paint();
      await preview();
    } catch (problem) { trouble(problem); }
  }
  paint();
  await load();
}
async function undo(place, run) {
  try {
    const found = await ask("POST", "undo", {owner: place.owner, place: place.place, run});
    dialog(`Undo going back in ${place.title}?`, h("div", null, h("p", {cls: "s"}, found.would.length ? `${many(found.would.length, "entry becomes", "entries become")} again what they were before.` : "Everything is already as it was."), found.would.slice(0, 5).map(wouldRow)),
      [["Cancel", null], found.would.length && ["Undo", async () => { const ok = await change(() => ask("POST", "undo", {owner: place.owner, place: place.place, run, code: found.code}), "Undone"); return ok !== null; }, "m"]].filter(Boolean));
  } catch (problem) { trouble(problem); }
}

// ---- Settings

const onOff = (name, on, set) => h("button", {cls: "w", role: "switch", "aria-checked": String(on), "aria-label": name, onclick: event => { const next = event.currentTarget.getAttribute("aria-checked") !== "true"; event.currentTarget.setAttribute("aria-checked", String(next)); set(next); }});
function setLook(value) {
  kept("look", value);
  if (value === "device") delete document.documentElement.dataset.look; else document.documentElement.dataset.look = value;
}
const glass = on => document.documentElement.classList.toggle("glass", on);
function settings() {
  const go = () => h("span", {cls: "go"}, icon("right")), look = kept("look") ?? "device", alone = matchMedia("(display-mode: standalone)").matches;
  const looks = h("div", {cls: "sg", role: "group", "aria-label": "Look"}, [["device", "Device"], ["light", "Light"], ["dark", "Dark"]].map(([value, name]) => h("button", {"aria-pressed": String(value === look), onclick: event => {
    setLook(value);
    for (const one of looks.children) one.setAttribute("aria-pressed", String(one === event.currentTarget));
  }}, name)));
  const line = (name, detail, act) => row("", name, detail, go(), {onclick: act});
  frame("settings", [h("h1", null, "Settings"),
    h("div", {cls: "me"}, face(data.you, "z76"), h("div", null, h("h2", null, me.name ?? person(data.you).name), h("p", {cls: "s"}, [me.email ?? me.account, "Runs this server"].filter(Boolean).join(". "))),
      me.account_page && h("a", {cls: "q bt", href: me.account_page, target: "_blank", rel: "noopener"}, "My account"), h("button", {cls: "q", onclick: () => send("sign-out")}, "Sign out")),
    row("", "Look", "Follows this device, or always the same", looks), row("", "Frosted glass", "The bar at the bottom of a phone", onOff("Frosted glass", kept("glass") !== "no", on => { kept("glass", on ? "yes" : "no"); glass(on); })),
    row("", "Names of entries when going back", "Off: only the date and time are shown", onOff("Names of entries when going back", kept("names") !== "no", on => kept("names", on ? "yes" : "no"))),
    line("Screenshots", "A browser cannot block them. In DAV Connect you can", () => tell("Screenshots", h("p", {cls: "s"}, "This page can show names of your family and of entries. A browser gives a page no way to block pictures of the screen. The app DAV Connect blocks them until you allow them there."))),
    line("AI", "Off. DAV Admin has no AI features", () => tell("AI", h("p", {cls: "s"}, "DAV Admin has no AI features and sends nothing to one. If that ever changes, it starts turned off, and you decide here."))),
    line("Old versions", `Kept for ${data.kept_days === 365 ? "one year" : many(data.kept_days, "day")}`, () => tell("Old versions", h("p", {cls: "s"}, `Before an entry is changed or deleted, DAV keeps the old version for ${data.kept_days === 365 ? "one year" : many(data.kept_days, "day")}, encrypted. That is what “Go back” uses. The number of days is in the settings file on your server, under “history”.`))),
    line("Install on this device", alone ? "Installed. You are using it now" : "With its own icon and window", putOn),
    line("Tips", "See them again", () => { goTo("#/sharing"); setTimeout(() => tips(0), 60); }),
    line("Help and reporting a problem", "Shows you the text before anything is sent", report),
    line("About", `Version 0.1.0, licenses`, () => tell("About DAV Admin", h("p", {cls: "s"}, `GoreeCloud DAV Admin, version 0.1.0 in development (${me.version.slice(0, 8)}). It is part of GoreeCloud DAV and free software under the GNU General Public License, version 3 or later.`),
      h("p", {cls: "s"}, "The letters are Inter by Rasmus Andersson, under the SIL Open Font License 1.1."), h("p", null, h("a", {href: "https://github.com/GoreeCloud/dav", target: "_blank", rel: "noopener noreferrer"}, "Source code"))))]);
}
async function putOn() {
  if (install) { const asking = install; install = null; await asking.prompt(); return; }
  tell("Install on this device", h("p", {cls: "s"}, matchMedia("(display-mode: standalone)").matches ? "DAV Admin is already installed here." : "Open the menu of your browser and choose “Install” or “Add to Home Screen”. On an iPhone or iPad that is in the Share menu of Safari."));
}
function report() {
  const text = h("textarea", {"aria-label": "Text of the report", spellcheck: "true"});
  text.value = `What happened:\n\nWhat I expected:\n\nDAV Admin 0.1.0 (${me.version.slice(0, 8)}), page ${location.hash.split("/")[1] || "sharing"}\n${navigator.userAgent}, ${innerWidth} × ${innerHeight}`;
  dialog("Report a problem", h("div", null, h("p", {cls: "s"}, "Nothing is sent from here. Copy the text, and take out names of your family first: reports on GitHub are public."), text,
    h("p", {cls: "note"}, h("a", {href: "https://github.com/GoreeCloud/dav/issues/new", target: "_blank", rel: "noopener noreferrer"}, "Open the public reports")),
    h("p", null, h("a", {href: "https://github.com/GoreeCloud/support/security/advisories/new", target: "_blank", rel: "noopener noreferrer"}, "Report a security problem privately"), h("span", {cls: "s"}, " (needs a GitHub account)"))),
    [["Close", null], ["Copy the text", async () => { try { await navigator.clipboard.writeText(text.value); say("Copied"); } catch { text.select(); } return false; }, "m"]]).querySelector("textarea").setSelectionRange(0, 0);
  text.scrollTop = 0;
}

// ---- Tips

const TIPS = [
  [() => document.querySelector(narrow.matches ? ".narrow .r" : ".cell:not(.o)"), () => narrow.matches ? "Tap a calendar to open it" : "Tap a circle to change it", () => narrow.matches ? "There you choose for each person: nothing, look or change." : "Each circle is one person in one calendar. A change counts from the next sync on."],
  [() => [...document.querySelectorAll('a[href="#/people"]')].find(one => one.offsetParent), () => "A lost phone? Withdraw it", () => "Under People you see every device. Withdrawing one works at once, and the others go on."],
  [() => [...document.querySelectorAll('a[href="#/back"]')].find(one => one.offsetParent), () => "Nothing is lost for good", () => "Go back takes a calendar to an earlier moment. You see first what would change, and you can undo it."],
];
function tips(number) {
  document.querySelectorAll(".spot,.tip,.shade").forEach(one => one.remove());
  const found = TIPS[number]?.[0]();
  const end = () => { document.querySelectorAll(".spot,.tip,.shade").forEach(one => one.remove()); kept("tips", "seen"); };
  if (!found) return end();
  found.scrollIntoView({block: "nearest"});
  const box = found.getBoundingClientRect(), room = box.width > 120 ? 6 : 14, spot = h("div", {cls: "spot"});
  // A long line gets a tighter frame than a small circle.
  Object.assign(spot.style, {left: box.left - room + "px", top: box.top - room + "px", width: box.width + 2 * room + "px", height: box.height + 2 * room + "px"});
  const tip = h("div", {cls: "tip", role: "dialog", "aria-modal": "true", "aria-label": `Tip ${number + 1} of ${TIPS.length}`}, h("h2", null, TIPS[number][1]()), h("p", {cls: "s"}, TIPS[number][2]()),
    h("div", {cls: "foot"}, h("span", {cls: "s"}, `${number + 1} of ${TIPS.length}`), h("span", null, number + 1 < TIPS.length && h("button", {cls: "q", onclick: end}, "No tips"), h("button", {cls: "m", onclick: () => tips(number + 1)}, number + 1 < TIPS.length ? "Next" : "Done"))));
  tip.addEventListener("keydown", event => {
    if (event.key === "Escape") end();
    if (event.key === "Tab") { const all = [...tip.querySelectorAll("button")], to = all.indexOf(document.activeElement) + (event.shiftKey ? -1 : 1); event.preventDefault(); all.at(to % all.length).focus(); }
  });
  document.body.append(h("div", {cls: "shade"}), spot, tip);
  const size = tip.getBoundingClientRect();
  tip.style.left = Math.max(14, Math.min(box.left + box.width / 2 - size.width / 2, innerWidth - size.width - 14)) + "px";
  tip.style.top = (box.bottom + room + 16 + size.height < innerHeight ? box.bottom + room + 16 : Math.max(14, box.top - room - 16 - size.height)) + "px";
  tip.querySelector(".m").focus();
}
addEventListener("resize", () => document.querySelectorAll(".spot,.tip,.shade").forEach(one => one.remove()));

// ---- Where we are

function draw() {
  shut();
  const [, where, ...rest] = location.hash.split("/"), [a, b, c] = rest.map(part => { try { return decodeURIComponent(part); } catch { return ""; } });
  if (where === "people") people(a);
  else if (where === "back") a && b ? goBack(a, b, c) : whichPlace();
  else if (where === "settings") settings();
  else a && b ? onePlace(a, b) : sharing();
}
addEventListener("hashchange", () => { if (!data) return; document.querySelectorAll("dialog").forEach(one => one.close()); draw(); scrollTo(0, 0); document.getElementById("main")?.focus({preventScroll: true}); });
narrow.addEventListener("change", () => data && draw());
addEventListener("beforeinstallprompt", event => { event.preventDefault(); install = event; });

async function begin() {
  glass(kept("glass") !== "no");
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => { /* It works without, only not offline. */ });
  try {
    const back = sessionStorage.getItem("return");
    sessionStorage.removeItem("return");
    if (back?.startsWith("#/")) history.replaceState(null, "", back);
  } catch { /* Then it begins at the start. */ }
  try {
    [me, data] = await Promise.all([ask("GET", "me"), ask("GET", "overview")]);
  } catch (problem) {
    if (problem.word === "signed_out" || problem.word === "not_an_administrator" || problem.word === "invalid_token") return void trouble(problem);
    document.querySelector("#app main").replaceChildren(h("h1", null, "That did not work"), h("p", {cls: "s sum"}, SAID[problem.word] ?? "Your server answered with a fault. Its log says more."), h("p", {cls: "do"}, h("button", {cls: "m", onclick: () => location.reload()}, "Try again")));
    return;
  }
  draw();
  if (kept("tips") !== "seen" && data.places.length && !location.hash.includes("/", 2)) tips(0);
}
begin();
