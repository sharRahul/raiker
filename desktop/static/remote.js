// SPDX-License-Identifier: Apache-2.0
// The "another computer" page (src/remote.ts). Values are set with textContent,
// never as markup.
"use strict";

const field = (id) => document.getElementById(id);
field("target").value = new URLSearchParams(window.location.search).get("target") ?? "";

field("form").addEventListener("submit", (event) => {
  event.preventDefault();
  field("connect").disabled = true;
  field("message").textContent = "Connecting…";
  window.raikerRemote.connect(field("target").value, field("port").value);
});

window.raikerRemote.onState((state) => {
  field("connect").disabled = false;
  field("message").textContent = typeof state?.message === "string" ? state.message : "";
});
