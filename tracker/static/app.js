(function () {
  "use strict";
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  $$("[data-confirm]").forEach((form) => form.addEventListener("submit", (e) => {
    if (!confirm(form.dataset.confirm)) e.preventDefault();
  }));

  // ---------- opening without a signal: sw.js shows the copy of the workout under way that's kept here ----------
  const canKeep = "caches" in window, offline = "offline" in document.body.dataset;
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  const begin = $("[data-start]");   // the menu's Start button: there when nothing's under way
  if (begin || $("[data-sign-in]")) {   // leave no copy behind, and once it's over nothing else: the next workout can get the same ids
    if (canKeep) caches.delete("workout");
    const old = begin ? /^(saved:|unsaved:|on:|rest$)/ : /^saved:/;
    try { Object.keys(localStorage).filter((k) => old.test(k)).forEach((k) => localStorage.removeItem(k)); } catch (e) { /* storage is off */ }
  }
  // The page for when there's no connection can't ask the server which look was chosen.
  try {
    const root = document.documentElement;
    if (root.dataset.theme) localStorage.setItem("theme", root.dataset.theme);
    else root.dataset.theme = localStorage.getItem("theme") || "auto";
  } catch (e) { /* storage is off: it follows the phone */ }

  if (canKeep && $("[data-copy]")) (async () => {
    const [copy] = await caches.has("workout") ? await (await caches.open("workout")).keys() : [];
    if (!copy) return;
    $("a[data-copy]").href = new URL(copy.url).pathname;
    $$("[data-copy]").forEach((el) => { el.hidden = false; });
    $("[data-no-copy]").hidden = true;
  })();

  // ---------- an update under way: look again until it's done, riding out the restart ----------
  if ($("[data-updating]")) setInterval(async () => {
    try { if ((await fetch(location.href)).ok) location.reload(); } catch (e) { /* still restarting */ }
  }, 10000);

  // ---------- coming back to a page that was left open: show what Claude, or another phone, has changed since ----------
  const parsed = async (page) => new DOMParser().parseFromString(await page.text(), "text/html");
  if (!$("[data-slides]")) {   // a workout looks for itself, in refresh()
    const entered = (page) => $$("input:not([type=hidden], [type=password]), select", page).map((i) => [i.name, i.value, i.checked]).join();
    const words = (page) => {
      $$("script, noscript", page).forEach((el) => el.remove());   // Cloudflare can add the first; the second reads differently here
      return page.body.textContent;
    };
    const was = entered(document), said = words(document);
    document.addEventListener("visibilitychange", async () => {
      if (document.hidden || $(".notice.bad") || entered(document) !== was) return;   // something's half done, so leave it
      try {
        const page = await fetch(location.href), now = page.ok && !page.redirected && await parsed(page);
        if (now && (entered(now) !== was || words(now) !== said)) location.reload();
      } catch (e) { /* no signal: it stays as it is */ }
    });
  }

  // ---------- Stats: the graphs ----------
  $$("[data-choose]").forEach((form) => form.addEventListener("change", () => form.submit()));
  $$("[data-graph]").forEach((graph) => {
    const days = JSON.parse(graph.dataset.graph), marker = $("[data-marker]", graph), section = graph.closest("section");
    let shown = days.length - 1;
    const show = (n) => {
      shown = Math.max(0, Math.min(days.length - 1, n));
      const day = days[shown];
      $$("[data-day]", graph).forEach((dot) => dot.classList.toggle("on", Number(dot.dataset.day) === shown));
      marker.setAttribute("d", marker.getAttribute("d").replace(/^M\S+/, `M${day.x}`));
      $("[data-date]", section).textContent = day.date;
      $$("[data-reading]", section).forEach((el) => { el.textContent = day.text[el.dataset.reading] ?? "–"; });
    };
    const point = (e) => {
      const box = graph.getBoundingClientRect(), x = (e.clientX - box.left) / box.width * 360;
      show(days.reduce((best, day, n) => Math.abs(day.x - x) < Math.abs(days[best].x - x) ? n : best, 0));
    };
    graph.addEventListener("pointerdown", point);
    graph.addEventListener("pointermove", point);
    graph.addEventListener("keydown", (e) => {
      const to = { ArrowLeft: shown - 1, ArrowRight: shown + 1, Home: 0, End: days.length - 1 }[e.key];
      if (to !== undefined) { e.preventDefault(); show(to); }
    });
  });

  // ---------- the menu's Start a workout ----------
  if (begin) {
    const list = $("[data-start-list]");
    begin.addEventListener("click", () => list.showModal());
    list.addEventListener("click", (e) => { if (e.target === list || e.target.closest("[data-close]")) list.close(); });
  }

  // ---------- choosing exercises: the ones loaded, then the chosen focus's and any already ticked ----------
  const pick = $("[data-pick]");
  if (pick) {
    pick.addEventListener("submit", () => { $("[data-pick-go]").disabled = true; });   // one tap, one workout
    const rows = $$("[data-groups]", pick).map((el) => ({ el, box: $("input", el), groups: JSON.parse(el.dataset.groups) }));
    const go = $("[data-pick-go]"), words = go.textContent, saved = JSON.parse(pick.dataset.saved || "[]").join();
    const show = () => {
      const focus = $$("[name=focus]:checked", pick).map((c) => c.value);
      const more = rows.filter((r) => !("keep" in r.el.dataset));
      more.forEach((r) => { r.el.hidden = !r.box.checked && !r.groups.some((g) => focus.includes(g)); });
      $("[data-pick-hint]").hidden = more.some((r) => !r.el.hidden);
      $("[data-pick-more]").hidden = more.every((r) => r.el.hidden);
      const chosen = $$("[name=exercise]:checked", pick).map((box) => box.value), n = chosen.length;   // in the order shown
      $$("[data-update]", pick).forEach((el) => { el.hidden = !n || chosen.join() === saved; });
      go.disabled = !n;
      go.textContent = n ? `${words} (${n})` : words;
    };
    pick.addEventListener("change", show);
    pick.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches(".target input")) { e.preventDefault(); e.target.blur(); } });

    // Editing a workout: don't lose changes by going back.
    if ("editing" in pick.dataset) {
      let changed = pick.dataset.editing === "unsaved";
      ["input", "change", "pointerup", "keydown"].forEach((what) => pick.addEventListener(what, (e) => {
        if (what[0] === "p" || what[0] === "k" ? e.target.closest("[data-move]") : true) changed = true;
      }));
      $(".page-head a").addEventListener("click", (e) => {
        if (changed && !confirm("Leave without saving your changes to this workout?")) e.preventDefault();
      });
    }

    // Drag a row by its handle. The rows it passes are moved, not the row itself, or the drag would be dropped.
    $$("[data-move]", pick).forEach((handle) => {
      const row = handle.parentElement;
      let from = null;
      const moved = (e) => {
        if (from === null) return;
        const by = e.pageY - from, before = row.previousElementSibling, after = row.nextElementSibling;
        if (by > 0 && after?.matches(".movable") && by > after.offsetHeight / 2) { row.before(after); from += after.offsetHeight; }
        else if (by < 0 && before?.matches(".movable") && -by > before.offsetHeight / 2) { row.after(before); from -= before.offsetHeight; }
        row.style.transform = `translateY(${e.pageY - from}px)`;
        if (e.clientY < 90) scrollBy(0, -12);
        if (e.clientY > innerHeight - 170) scrollBy(0, 12);
      };
      const drop = () => { from = null; row.classList.remove("moving"); row.style.transform = ""; show(); };
      handle.addEventListener("pointerdown", (e) => { from = e.pageY; row.classList.add("moving"); handle.setPointerCapture(e.pointerId); });
      handle.addEventListener("pointermove", moved);
      handle.addEventListener("pointerup", drop);
      handle.addEventListener("pointercancel", drop);
      handle.addEventListener("keydown", (e) => {
        const other = { ArrowUp: row.previousElementSibling, ArrowDown: row.nextElementSibling }[e.key];
        if (!other) return;
        e.preventDefault();
        if (!other.matches(".movable")) return;
        if (e.key === "ArrowUp") row.after(other); else row.before(other);
        const list = $$(".movable", pick);
        $("[data-moved]").textContent = `${$(".grow", row).textContent} is number ${list.indexOf(row) + 1} of ${list.length}`;
        show();
      });
    });
    window.addEventListener("pageshow", show);
    show();
  }

  // ---------- alerts when a rest is done: the server sends them (alerts.py), as a page in the background can't ----------
  const canAlert = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const subscription = async () => (canAlert && Notification.permission === "granted"
    ? (await navigator.serviceWorker.ready).pushManager.getSubscription() : null);
  const tell = (path, body) => fetch("/alerts/" + path, { method: "POST", body: JSON.stringify(body), keepalive: true,
    headers: { "Content-Type": "application/json", "X-CSRFToken": $("meta[name=csrf]").content } })
    .then((r) => { if (!r.ok) throw new Error(r.status); });

  const alerts = $("[data-alerts]");
  if (alerts) {
    const say = $("[data-alerts-say]"), button = $("[data-alerts-switch]");
    const show = (text, label) => { say.textContent = text; button.textContent = label || ""; button.hidden = !label; };
    const OFF = "Get “Rest done” on your lock screen or over another app. It needs a signal.";
    const ON = "On for this phone. You'll see “Rest done” when the tracker isn't on your screen.";
    const look = async () => {
      if (!canAlert) return show("To get “Rest done” on your lock screen, open the tracker from your home screen. On an iPhone, choose Share, then Add to Home Screen.");
      if (Notification.permission === "denied") return show("Alerts are blocked for the tracker. Allow them in your phone's notification settings, then come back.");
      const now = await subscription();
      if (!now) return show(OFF, "Turn on alerts");
      await tell("on", now);   // in case the server has lost track of this phone
      show(ON, "Turn off alerts");
    };
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const now = await subscription();
        if (now) {
          await tell("off", { endpoint: now.endpoint });
          await now.unsubscribe();
        } else if (await Notification.requestPermission() === "granted") {
          const key = Uint8Array.from(atob(alerts.dataset.alerts.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
          await tell("on", await (await navigator.serviceWorker.ready).pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }));
        }
        await look();
      } catch (e) {
        show("That didn't work. Check your connection and try again.", button.textContent);
      }
      button.disabled = false;
    });
    look().catch(() => show("Couldn't check this phone's alerts. Check your connection, then open this page again."));
  }

  // ---------- the workout ----------
  const slides = $("[data-slides]");
  if (!slides) return;
  const all = $$(".slide", slides), sheet = $("[data-list]"), csrf = $("meta[name=csrf]").content;
  const smooth = matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  const last = "on:" + location.pathname, finish = $("[data-finish]"), toSummary = $("[data-to-summary]");
  const number = (text) => (text.trim() === "" ? null : Number(text.trim().replace(",", ".")));
  let at = 0;

  // Storage can be off (a private window). The page still saves, it just can't hold on to anything offline.
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* see above */ } },
    drop(k) { try { localStorage.removeItem(k); } catch (e) { /* see above */ } },
  };

  function mark(i) {
    at = i;
    $("[data-position]").textContent = `${i + 1} of ${all.length}`;
    $$("[data-go]").forEach((b, n) => (n === i ? b.setAttribute("aria-current", "true") : b.removeAttribute("aria-current")));
    all.forEach((s, n) => { s.inert = n !== i; });
    if (toSummary) toSummary.classList.toggle("away", i === all.length - 1);
    store.set(last, all[i].dataset.entry);
  }
  function go(i, behavior = smooth) {
    slides.scrollTo({ left: i * slides.clientWidth, behavior });
    if (behavior === "auto") mark(i);
  }
  slides.addEventListener("scroll", () => {
    const i = Math.min(all.length - 1, Math.max(0, Math.round(slides.scrollLeft / slides.clientWidth)));
    if (i !== at) mark(i);
  }, { passive: true });
  window.addEventListener("resize", () => go(at, "auto"));
  document.addEventListener("keydown", (e) => {
    if (sheet.open || e.target.matches("input")) return;
    if (e.key === "ArrowRight" && at < all.length - 1) go(at + 1);
    if (e.key === "ArrowLeft" && at > 0) go(at - 1);
  });

  if (toSummary) toSummary.addEventListener("click", () => go(all.length - 1, "auto"));

  // ---------- the last page: what's been logged, as it stands on this phone. Tap one to go back to it ----------
  function summarise() {
    if (!finish) return;
    let did = 0;
    $$("[data-sum]").forEach((row) => {
      const slide = all[row.dataset.sum], value = (name) => $(`[data-field=${name}]`, slide)?.value.trim();
      const radio = $("input[type=radio]:checked", slide), what = $(".did-what span", row), kg = $(".did-what b", row);
      if (row.dataset.sum === "0") {
        row.hidden = !(radio && value("minutes"));
        $("strong", row).textContent = radio ? radio.value : "";
        what.textContent = "Cardio";
        kg.textContent = `${value("minutes")} min`;
        return;
      }
      const max = value("one_rep_max"), logged = value("weight") || max;
      if (logged) did += 1;
      row.classList.toggle("muted", !logged);
      what.textContent = !logged ? "Not logged" : [`${$(".tile-name", radio.parentElement).textContent} reps`,
        max && `1 rep max ${max} kg`].filter(Boolean).join(", ");
      kg.textContent = !value("weight") ? "" : number(value("weight")) === 0 ? "Body weight" : `${value("weight")} kg`;
    });
    const of = all.length - 2;
    $("[data-total]").textContent = `${did} of ${of} exercise${of === 1 ? "" : "s"}`;
    $("[data-left-out]").hidden = did === of;
  }
  $$("[data-sum]").forEach((row) => row.addEventListener("click", () => go(Number(row.dataset.sum), "auto")));

  const cog = $("[data-cog]"), options = $("#list-options");
  const change = (open) => { options.hidden = !open; cog.setAttribute("aria-expanded", open); };
  const openList = () => { change(false); sheet.showModal(); };
  cog.addEventListener("click", () => change(options.hidden));
  $("[data-open-list]").addEventListener("click", openList);

  // Pull down for the list, from the top of an exercise so it doesn't get in the way of scrolling.
  let pull = null;
  [$(".work-head"), slides].forEach((area) => {
    area.addEventListener("touchstart", (e) => {
      const finger = e.touches[0];
      pull = e.touches.length === 1 && all[at].scrollTop <= 0 ? { x: finger.clientX, y: finger.clientY } : null;
    }, { passive: true });
    area.addEventListener("touchend", (e) => {
      const finger = e.changedTouches[0], down = pull ? finger.clientY - pull.y : 0;
      if (down > 70 && down > 2 * Math.abs(finger.clientX - pull.x) && !sheet.open) openList();
      pull = null;
    }, { passive: true });
    area.addEventListener("touchcancel", () => { pull = null; }, { passive: true });
  });
  $("[data-close]").addEventListener("click", () => sheet.close());
  sheet.addEventListener("click", (e) => {
    const to = e.target.closest("[data-go]");
    if (to || e.target === sheet) sheet.close();
    if (to) go(Number(to.dataset.go), "auto");
  });

  // ---------- the rest timer: it goes by the clock, so it's still right after the phone's been locked ----------
  const rest = $("[data-rest]");
  if (rest) {
    const left = $("[data-rest-left]"), say = $("[data-rest-say]");
    let end = Number(store.get("rest")) || 0, awake = null, ticking = null, told = false;
    // The phone's part of an alert: say when the rest ends, or 0 to call it off. If it can't, the bar still flashes.
    const alertIn = async (ms) => {
      const asked = Date.now();
      told = ms > 0;
      try { const to = await subscription(); if (to) await tell("rest", { endpoint: to.endpoint, seconds: ms / 1000, asked }); } catch (e) { /* no signal */ }
    };
    const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    const sleep = () => { awake?.release().catch(() => {}); awake = null; };
    const stop = () => { if (told) alertIn(0); end = 0; store.drop("rest"); clearInterval(ticking); ticking = null; sleep(); draw(); };
    function draw() {
      const seconds = Math.ceil((end - Date.now()) / 1000), over = end > 0 && seconds <= 0;
      if (over && seconds < -3600) { stop(); return; }   // left over from an earlier workout
      if (told && seconds <= 3 && !document.hidden) alertIn(0);   // you're looking at it, so the bar is enough
      $("[data-rest-choose]").hidden = end > 0;
      $("[data-rest-on]").hidden = !end || over;
      $("[data-rest-done]").hidden = !over;
      rest.classList.toggle("over", over);
      left.textContent = end && !over ? clock(seconds) : "";
      if (over && !say.textContent) say.textContent = "Rest done";
      if (seconds < -120) sleep();   // long enough to see it flash, without running the battery down
    }
    function run() {
      say.textContent = "";
      store.set("rest", end);
      clearInterval(ticking);
      ticking = setInterval(draw, 250);
      draw();
    }
    rest.addEventListener("click", (e) => {
      const button = e.target.closest("button");
      if (!button) return;
      if ("restStop" in button.dataset) { stop(); return; }
      // Keeping the screen on has to begin with a tap.
      if (!awake && navigator.wakeLock) navigator.wakeLock.request("screen").then((lock) => { if (end > Date.now()) awake = lock; else lock.release(); }).catch(() => {});
      end = "restMore" in button.dataset ? Math.max(end, Date.now()) + 30000 : Date.now() + button.dataset.seconds * 1000;
      run();
      alertIn(end - Date.now());
    });
    document.addEventListener("visibilitychange", () => { if (!document.hidden) { awake = null; if (end) draw(); } });
    // Finishing or discarding the workout ends the rest, and its alert.
    [finish, $(".options form")].forEach((form) => form.addEventListener("submit", (e) => { if (!e.defaultPrevented) stop(); }));
    if (end) { told = end > Date.now(); run(); }
  }


  // Each exercise saves itself. What hasn't reached the server is kept on the phone and sent again.
  const savers = all.filter((slide) => slide.dataset.save).map((slide) => {
    const key = (finish ? "unsaved:" : "edit:") + slide.dataset.entry, sent = "saved:" + slide.dataset.entry, status = $("[data-status]", slide);
    let timer = null, sending = null;

    const choice = slide.dataset.choice, inputs = $$("[data-field]:not([data-text])", slide), note = $("[data-text]", slide);
    const chosen = () => { const radio = $("input[type=radio]:checked", slide); return radio && radio.value; };
    const read = () => ({ [choice]: chosen(), ...Object.fromEntries(inputs.map((i) => [i.dataset.field, number(i.value)])),
      ...(note && note.value !== note.defaultValue && { note: note.value }) });   // it belongs to the exercise, so only when changed here
    const say = (text, kind = "") => { status.textContent = text; status.className = "saving " + kind; };

    // Sent with every save, so the server can tell when Claude or another phone has changed this: what it last had,
    // then whatever's been sent since, as that can arrive without its answer getting back.
    const values = (from) => Object.fromEntries([choice, ...inputs.map((i) => i.dataset.field)].map((name) => [name, from[name] ?? null]));
    let known = [values({ [choice]: $$("input[type=radio]", slide).find((r) => r.defaultChecked)?.value,
      ...Object.fromEntries(inputs.map((i) => [i.dataset.field, number(i.defaultValue)])) })];
    const add = (body) => { if (JSON.stringify(known.at(-1)) !== JSON.stringify(values(body))) known.push(values(body)); };

    function saved(answer) {
      $$("[data-best]", slide).forEach((el) => {
        const best = answer.bests[el.dataset.best];
        const text = best === undefined ? "–" : String(best);
        const up = answer.new_best && best !== undefined && Number(el.textContent) < best;
        el.textContent = text;
        if (up) { el.classList.remove("beaten"); void el.offsetWidth; el.classList.add("beaten"); }
      });
      $(`[data-did="${slide.dataset.entry}"]`).hidden = !answer.done;
      say(answer.new_best ? "New personal best" : "Saved", answer.new_best ? "best" : "");
    }

    async function post() {
      const body = store.get(key) || JSON.stringify({ ...read(), was: known });
      let response, answer;
      add(JSON.parse(body));
      try {
        response = await fetch(slide.dataset.save, {
          method: "POST", body, keepalive: true, headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        });
        answer = (response.headers.get("Content-Type") || "").includes("json") ? await response.json() : null;
      } catch (e) {
        say("No connection. Kept on this phone until it's back.", "bad");
        return false;
      }
      if (!answer) {
        say(response.redirected || response.status === 400 ? "You're signed out. Go back and sign in, and this will be saved."
          : "Not saved yet. Trying again in a moment.", "bad");   // the server is restarting
        return false;
      }
      if (response.status === 409 || response.status === 404) {   // changed or taken out by Claude or another phone
        store.drop(key);
        say(answer.error, "bad");
        location.reload();
        return false;
      }
      const changedSince = store.get(key) !== null && store.get(key) !== body;
      if (!changedSince) store.drop(key);
      if (!response.ok) { say(answer.error, "bad"); return false; }
      if (finish) store.set(sent, body);
      known = [values(answer.now)];   // it rounds
      if (changedSince) {
        store.set(key, JSON.stringify({ ...JSON.parse(store.get(key)), was: known }));
        return post();
      }
      saved(answer);
      return true;
    }

    function send() {
      clearTimeout(timer);
      timer = null;
      sending = (sending || Promise.resolve()).then(post);
      return sending;
    }
    function changed(wait) {
      const now = read();
      summarise();
      if (Object.values(now).some(Number.isNaN)) {
        clearTimeout(timer);
        timer = null;
        store.drop(key);
        say("Use numbers only, like 62.5.", "bad");
        return;
      }
      store.set(key, JSON.stringify({ ...now, was: known }));
      clearTimeout(timer);
      timer = setTimeout(send, wait);
    }

    const unsent = store.get(key), arrived = offline && store.get(sent), kept = unsent || arrived;   // the offline copy may be older
    if (arrived) add(JSON.parse(arrived));
    if (kept) {
      const typed = JSON.parse(kept);
      if (unsent && typed.was) known = typed.was;
      $$("input[type=radio]", slide).forEach((r) => { r.checked = r.value === typed[choice]; });
      inputs.forEach((i) => { i.value = typed[i.dataset.field] ?? ""; });
      if (note && typed.note !== undefined) note.value = typed.note;
      if (typed.one_rep_max) $("details", slide).open = true;
      if (inputs.some((i) => i.value)) $(`[data-did="${slide.dataset.entry}"]`).hidden = false;
      if (unsent) send();
    }

    // Where + starts an empty weight, so there's less tapping: last time's in that range, or the best, or failing those the
    // nearest range's. A new exercise goes by its increment: 20 kg if that's 5, 4 if it's 1.
    const NEAREST = { high: ["high", "medium", "low"], medium: ["medium", "high", "low"], low: ["low", "medium", "high"],
      "1rm": ["1rm", "low", "medium", "high"] };
    const startAt = (range, step) => {
      for (const r of NEAREST[range]) {
        const before = ["last", "best"].map((what) => Number($(`[data-${what}="${r}"]`, slide)?.textContent))
          .filter((kg) => kg >= 0);   // a dash isn't
        if (before.length) return before.find((kg) => kg > 0) || step;   // it was body weight
      }
      return 4 * step;
    };

    slide.addEventListener("input", () => changed(600));
    slide.addEventListener("click", (e) => {
      const button = e.target.closest("[data-by]");
      if (!button) return undefined;
      const box = button.closest(".stepper"), input = $("input", box);
      const step = Number(box.dataset.step), by = Number(button.dataset.by), now = number(input.value);
      const weight = input.dataset.field === "weight";
      let next;
      if (now === null || Number.isNaN(now)) {
        if (by < 0 && !weight) return undefined;
        next = by < 0 ? 0 : input.dataset.field === "minutes" ? 10 : startAt(weight ? chosen() : "1rm", step);
      } else next = Math.round((now + by * step) * 100) / 100;
      input.value = next > 0 || (weight && next === 0) ? next : "";
      return changed(600);
    });
    slide.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.matches("[data-field]")) e.target.blur(); });

    return { waiting: () => timer !== null || store.get(key) !== null, send, bad: () => status.classList.contains("bad") };
  });

  const sendWaiting = () => Promise.all(savers.filter((s) => s.waiting()).map((s) => s.send()));
  window.addEventListener("online", sendWaiting);
  setInterval(() => { if (navigator.onLine) sendWaiting(); }, 15000);
  document.addEventListener("visibilitychange", () => { if (document.hidden) sendWaiting(); else if (finish) refresh(true); });

  // Leaving straight after a tap: let it save first, so the next page is right.
  document.addEventListener("click", async (e) => {
    const link = e.target.closest("a[href]");
    if (!link || e.metaKey || e.ctrlKey || !savers.some((s) => s.waiting())) return;
    e.preventDefault();
    await Promise.race([sendWaiting(), new Promise((done) => setTimeout(done, 2000))]);
    location.href = link.href;
  });

  // Fetches the workout again. It's the copy to open without a signal, and on coming back to the app it shows whether
  // Claude, or another phone, has changed anything since.
  async function refresh(back) {
    if (back) await sendWaiting();
    const shown = (root) => $$(".slide[data-save]", root).map((slide) => [slide.dataset.entry, $("input[type=radio]:checked", slide)?.value,
      ...$$("h1, .aim", slide).map((el) => el.textContent), ...$$(".stepper", slide).map((el) => el.dataset.step),
      ...$$("[data-field]", slide).map((i) => number(i.value) || i.value)].join()).join(" ");
    const settled = () => !savers.some((s) => s.waiting() || s.bad()) && shown(document);
    const before = settled(), sent = all.map((s) => "saved:" + s.dataset.entry).map((k) => [k, store.get(k)]);
    try {
      const page = await fetch(location.pathname);
      if (back && page.status === 404) { location.replace("/"); return; }   // deleted
      if (!page.ok || page.redirected) return;
      const now = await parsed(page.clone());
      if (!$("[data-finish]", now)) { location.replace($(".work-head a", now).getAttribute("href")); return; }   // finished
      if (canKeep) {
        await caches.delete("workout");
        await (await caches.open("workout")).put(location.pathname, page);
        sent.forEach(([k, was]) => { if (store.get(k) === was) store.drop(k); });   // the copy has these
      }
      if (back && before && before === settled() && before !== shown(now)) location.reload();
    } catch (e) { /* no signal: the last copy stays */ }
  }
  if (finish && canKeep && !offline) refresh();

  if (finish) finish.addEventListener("submit", async (e) => {
    e.preventDefault();
    await sendWaiting();
    const stuck = savers.findIndex((s) => s.waiting() || s.bad());
    if (stuck >= 0) return go(stuck);   // its message says what's wrong
    store.drop(last);
    return finish.submit();
  });

  const resume = all.findIndex((s) => s.dataset.entry === store.get(last));   // back to the exercise it was left on
  summarise();
  mark(0);
  if (resume > 0) go(resume, "auto");
})();
