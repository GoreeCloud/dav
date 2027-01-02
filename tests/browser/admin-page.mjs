// SPDX-License-Identifier: GPL-3.0-or-later
// DAV Admin in a real browser, with the real server parts and a made-up family.
// node admin-page.mjs PYTHON [folder for pictures]
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdirSync} from "node:fs";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright-core";

const [,, python, pictures] = process.argv;
const server = spawn(python, ["-B", fileURLToPath(new URL("made_up_server.py", import.meta.url))], {stdio: ["pipe", "pipe", "inherit"]});
const address = await new Promise((found, lost) => { createInterface({input: server.stdout}).once("line", found); server.once("exit", code => lost(new Error("the server ended: " + code))); });
const home = address + "/.goreecloud/app/";
// The made-up server has a made-up certificate.
const browser = await chromium.launch({channel: process.env.BROWSER_CHANNEL || undefined, executablePath: process.env.BROWSER_PATH || undefined, args: ["--ignore-certificate-errors"]});
const faults = [];
let checks = 0;
const ok = (what, name) => { assert.ok(what, name); checks++; console.log("ok -", name); };
if (pictures) mkdirSync(pictures, {recursive: true});

async function open(options = {}) {
  const context = await browser.newContext({ignoreHTTPSErrors: true, viewport: {width: 1280, height: 860}, locale: "en-US", ...options});
  const page = await context.newPage();
  page.on("pageerror", error => faults.push(String(error)));
  page.on("console", message => { if (message.type() === "error" && message.location().url.startsWith(address) && !/status of (401|409)|ERR_INTERNET_DISCONNECTED/.test(message.text())) faults.push(message.text()); });
  page.setDefaultTimeout(15000);
  return {context, page};
}
async function signIn(page) {
  await page.getByRole("button", {name: "Sign in with GoreeCloud Identity"}).click();
  await page.getByRole("link", {name: "I am Anna"}).click();
}
const picture = (page, name) => pictures && page.screenshot({path: `${pictures}/${name}.png`});

try {
  const {context, page} = await open();
  await page.goto(address + "/");
  ok(page.url() === home + "sign-in", "the plain address leads to the sign-in page");
  await picture(page, "sign-in");
  // Yellow and white could not be told apart well enough for text.
  const poor = await page.evaluate(() => [...document.querySelectorAll("*")].filter(one => { const color = getComputedStyle(one).color; return one.childNodes.length && color === "rgb(255, 210, 31)"; }).length);
  ok(poor === 0, "no text is yellow");
  await signIn(page);
  await page.getByRole("dialog", {name: "Tip 1 of 3"}).waitFor();
  ok(page.url().startsWith(home), "signing in leads into the app, with a tip");
  await picture(page, "tip");
  await page.getByRole("button", {name: "Next"}).click();
  await page.getByRole("button", {name: "Next"}).click();
  await page.getByRole("button", {name: "Done"}).click();
  await page.reload();
  await page.getByRole("heading", {name: "Who may see what"}).waitFor();
  ok(await page.locator(".tip").count() === 0, "tips come only once");

  const seen = await page.evaluate(() => ({cookie: document.cookie, local: {...localStorage}, session: {...sessionStorage}}));
  ok(seen.cookie === "" && Object.keys(seen.local).join() === "tips" && Object.keys(seen.session).length === 0, "scripts see no sign-in, and nothing private is kept");
  const cookies = await context.cookies();
  ok(cookies.filter(one => one.name === "__Host-dav-admin" && one.httpOnly && one.secure && one.sameSite === "Lax" && one.path === "/").length === 1, "the browser took the cookie as it was meant");

  // Sharing, with the keyboard only.
  await page.getByRole("button", {name: "Ben, Anna at home: sees nothing"}).focus();
  await page.keyboard.press("Enter");
  await page.getByRole("dialog", {name: "What Ben may do in Anna at home"}).waitFor();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await page.getByRole("button", {name: "Look", pressed: true}).waitFor();
  ok(await page.getByRole("button", {name: "Ben, Anna at home: can only look"}).count() === 1, "giving access works with the keyboard");
  await picture(page, "sharing");
  await page.keyboard.press("Escape");
  ok(await page.evaluate(() => document.activeElement.getAttribute("aria-label")) === "Ben, Anna at home: can only look", "closing leads back to the same circle");

  await page.getByRole("button", {name: "New calendar"}).click();
  await page.getByRole("textbox", {name: "Name"}).fill("Swim <b>club</b> 🏊");
  await page.getByRole("button", {name: "Green"}).click();
  await page.getByRole("button", {name: "Make it"}).click();
  await page.getByRole("heading", {name: "Swim <b>club</b> 🏊"}).waitFor();
  ok(true, "a new calendar, whose name stays text");
  await page.getByRole("button", {name: "Ben: change"}).click();
  await page.getByRole("button", {name: "Ben: change", pressed: true}).waitFor();
  await page.getByRole("button", {name: "Name and color"}).click();
  await page.getByRole("textbox", {name: "Name"}).fill("Swim club");
  await page.getByRole("button", {name: "Save"}).click();
  await page.getByRole("heading", {name: "Swim club", exact: true}).waitFor();
  ok(true, "its name can be changed");

  // Going back and undoing it.
  await page.getByRole("link", {name: "Go back"}).first().click();
  await page.getByRole("link", {name: "Anna at home"}).click();
  await page.getByRole("heading", {name: "2 entries would change"}).waitFor();
  ok(await page.getByText("Changed by Anna Example, ").count() === 1 && await page.getByText("Deleted by Anna Example, ").count() === 1 && await page.getByText("1 newer entry stays.").count() === 1, "the preview says what would change and who did it");
  await picture(page, "back");
  const slider = page.getByRole("slider");
  const before = Number(await slider.getAttribute("aria-valuenow"));
  await slider.focus();
  await page.keyboard.press("PageDown");
  ok(Number(await slider.getAttribute("aria-valuenow")) < before - 80000, "the arrow and page keys move the moment");
  await page.keyboard.press("PageUp");
  await page.getByRole("button", {name: "Go back to this moment", disabled: false}).click();
  await page.getByText("Anna at home is back at").waitFor();
  await page.getByRole("heading", {name: "Nothing would change"}).waitFor();
  ok(true, "going back works");
  await page.getByRole("status").getByRole("button", {name: "Undo"}).click();
  await page.getByRole("dialog").getByRole("button", {name: "Undo"}).click();
  await page.getByText("Undone").waitFor();
  ok(true, "and can be undone");

  // People.
  await page.getByRole("link", {name: "People"}).first().click();
  await page.getByRole("link", {name: "Ben 1 device"}).click();
  await page.getByText("Ben-phone").waitFor();
  await picture(page, "people");
  await page.getByRole("button", {name: "Withdraw Ben-phone"}).click();
  await page.getByRole("dialog").getByRole("button", {name: "Withdraw"}).click();
  await page.getByText("No device yet. It appears here").waitFor();
  ok(true, "a device can be withdrawn");

  // Letting somebody in.
  ok(await page.getByText("2 people would like to use DAV").isVisible(), "it says that somebody waits");
  const long = page.getByRole("button", {name: /^gr grandmother|^grandmother/});
  ok((await long.boundingBox()).height < 70, "a long name stays on one line");
  await page.getByRole("button", {name: "Let someone in"}).click();
  await picture(page, "door-list");
  await page.getByRole("dialog").getByRole("button", {name: /dora/}).click();
  const door = page.getByRole("dialog", {name: "Let dora in?"});
  ok(await door.getByRole("textbox", {name: "Name", exact: true}).inputValue() === "Dora" && await door.getByRole("textbox", {name: "Name in addresses"}).inputValue() === "dora", "both names are proposed");
  await door.getByRole("textbox", {name: "Name in addresses"}).fill("Ben & co");
  await door.getByRole("button", {name: "Let in"}).click();
  ok(await door.getByRole("textbox", {name: "Name in addresses"}).getAttribute("aria-invalid") === "true", "a name that cannot be an address is marked");
  await door.getByRole("textbox", {name: "Name in addresses"}).fill("ben");
  await door.getByRole("button", {name: "Let in"}).click();
  await door.getByText("That name belongs to somebody already.").waitFor();
  await picture(page, "door-taken");
  ok(await page.evaluate(() => { const at = document.querySelector(".toast").getBoundingClientRect(); return document.elementFromPoint(at.x + at.width / 2, at.y + at.height / 2).closest(".toast") !== null; }), "nobody gets the account of Ben, and the message lies on top");
  await door.getByRole("textbox", {name: "Name in addresses"}).fill("dora");
  await picture(page, "door-one");
  ok(await door.getByRole("textbox", {name: "Name in addresses"}).getAttribute("aria-invalid") === null, "the mark goes away with the next letter");
  await door.getByRole("button", {name: "Let in"}).click();
  await page.getByRole("heading", {name: "Dora", exact: true}).waitFor();
  ok(await page.getByText("Owns Home and People.").count() === 1, "somebody is let in, with a calendar and an address book");
  await page.getByRole("button", {name: "Let someone in"}).click();
  await page.getByRole("dialog", {name: /^Let grandmother/}).getByRole("button", {name: "Not now"}).click();
  ok(await long.count() === 1, "not now leaves somebody waiting");
  await long.click();
  await page.getByRole("dialog").getByRole("button", {name: "Turn away"}).click();
  await long.waitFor({state: "detached"});
  await page.getByRole("button", {name: "Let someone in"}).click();
  await page.getByText("Nobody is waiting right now.").waitFor();
  ok(true, "turning somebody away, and nobody is left");
  await picture(page, "door-nobody");
  await page.getByRole("dialog").getByRole("button", {name: "Close"}).click();

  // Look, and what the person chose stays.
  await page.getByRole("link", {name: "Settings"}).first().click();
  await page.getByRole("button", {name: "Dark"}).click();
  await page.reload();
  await page.getByRole("heading", {name: "Settings"}).waitFor();
  ok(await page.evaluate(() => getComputedStyle(document.body).backgroundColor) === "rgb(16, 16, 16)", "the dark look stays chosen");
  ok(await page.locator(".side img.night").isVisible() && !await page.locator(".side img.day").isVisible(), "the black icon stands on the dark page");
  ok(await page.getByText("anna@example.org. Runs this server").count() === 1, "the profile is shown");
  await picture(page, "settings-dark");

  // As an app: installable, and with its own page when the server is away.
  const worker = await page.evaluate(async () => { const one = await navigator.serviceWorker.ready; return {scope: one.scope, state: one.active.state}; });
  ok(worker.scope === home, "the service worker covers the app and nothing else");
  const kept = await page.evaluate(async () => (await Promise.all((await caches.keys()).map(async name => (await (await caches.open(name)).keys()).map(one => new URL(one.url).pathname)))).flat());
  ok(kept.length === 5 && kept.every(one => one.endsWith("/offline") || one.includes("/files/")), "it keeps only the offline page and its files");
  const session = await context.newCDPSession(page);
  const {errors} = await session.send("Page.getAppManifest");
  const {installabilityErrors} = await session.send("Page.getInstallabilityErrors");
  ok(errors.length === 0 && installabilityErrors.filter(one => one.errorId !== "in-incognito").length === 0, "the browser would install it: " + JSON.stringify([errors, installabilityErrors]));
  await page.waitForFunction(() => navigator.serviceWorker.controller !== null);
  await context.setOffline(true);
  await page.goto(home, {waitUntil: "load"});
  await page.getByRole("heading", {name: "Your server cannot be reached"}).waitFor();
  ok(await page.evaluate(() => document.fonts.ready.then(() => document.fonts.check("16px Inter"))), "without a connection its own page comes, with its own letters");
  await picture(page, "offline");
  await context.setOffline(false);
  await page.getByRole("link", {name: "Try again"}).click();
  await page.getByRole("heading", {name: "Who may see what"}).waitFor();
  ok(true, "and then it goes on");

  // On a phone.
  const phone = await open({viewport: {width: 390, height: 844}, hasTouch: true, isMobile: true, storageState: await context.storageState()});
  await phone.page.goto(home);
  await phone.page.getByRole("link", {name: /^Anna at home/}).click();
  await phone.page.getByRole("button", {name: "Ben: change"}).click();
  await phone.page.getByRole("button", {name: "Ben: change", pressed: true}).waitFor();
  for (const where of ["#/sharing", "#/people", "#/people/ben", "#/back/anna/home", "#/settings"]) {
    await phone.page.goto(home + where);
    await phone.page.locator("main h1:visible").first().waitFor();
    await phone.page.waitForTimeout(300);
    ok(await phone.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "nothing is wider than the phone: " + where);
    const small = await phone.page.evaluate(() => [...document.querySelectorAll("button,a.bt,select,input:not([type=hidden])")].filter(one => one.offsetParent && (one.getBoundingClientRect().height < 27 || one.getBoundingClientRect().width < 38)).map(one => one.outerHTML.slice(0, 80)));
    ok(small.length === 0, "nothing is too small to tap: " + where + " " + small);
    await picture(phone.page, "phone-" + where.replaceAll(/[^a-z]+/g, "-"));
  }
  await phone.page.goto(home + "#/people");
  await phone.page.getByRole("button", {name: "Let someone in"}).click();
  ok(await phone.page.getByRole("dialog").evaluate(one => { const at = one.getBoundingClientRect(); return at.left >= 0 && at.right <= innerWidth && at.bottom <= innerHeight; }), "the window for letting in fits the phone");
  await phone.context.close();

  // Signing out ends it everywhere in this browser.
  await page.goto(home + "#/settings");
  await page.getByRole("button", {name: "Sign out"}).click();
  await page.getByText("You are signed out.").waitFor();
  await page.goBack().catch(() => {});
  await page.waitForURL(/sign-in/);
  ok((await context.cookies()).every(one => one.name !== "__Host-dav-admin"), "signing out ends it, and going back in the browser does not open it");
  assert.deepEqual(faults, []);
  console.log("checks:", checks);
} finally {
  await browser.close();
  server.stdin.end();
}
