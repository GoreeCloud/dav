// SPDX-License-Identifier: GPL-3.0-or-later
// Runs before the page is drawn, so that a chosen look does not flash.
try {
  const look = localStorage.getItem("look");
  if (look === "light" || look === "dark") document.documentElement.dataset.look = look;
} catch { /* The device keeps nothing for this page. Then it follows the device. */ }
