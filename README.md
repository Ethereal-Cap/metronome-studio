# Apex Metronome Studio ⏱️

**Apex Metronome Studio** is a high-precision, standalone metronome and rhythm training web application built with HTML5, Vanilla CSS, and the Web Audio API. 

It is engineered with sub-millisecond lookahead scheduling, zero backend dependencies, and works 100% offline or hosted online across any device (PC, Mac, iPhone, iPad, Android).

---

## 🌟 Key Features

* **🔊 Sub-Millisecond Precision**: Powered by the Web Audio API lookahead scheduler (20–300 BPM).
* **📲 Installable & Offline**: A web manifest and service worker let you install it to your home screen; the app shell and every pattern dataset you have used keep working with no network at all.
* **🔄 Progress Syncing**: Completed tempos and completed batches save to `completed_tempos.json` and `completed_batches.json`, merged against what is already there and committed to GitHub only when something really changed.
* **🎨 Studio Emerald Theme**: Sleek, glassmorphic dark mode design fitted for single-page viewports.
* **🎯 Mute / Gap Trainer**: Set *Bars Played* vs *Bars Muted* (e.g. 1 Played / 3 Muted). Synchronized text and color transitions to **Golden Yellow** on Beat 1 when muted to build your internal clock.
* **📈 Independent Tempo Ramp**:
  * **Time Mode**: Start BPM to End/Max BPM (*e.g. 100 ➔ 135 BPM, +10 BPM every 1 min*).
  * **Bar Mode**: Increment tempo starting on Bar 5 or every N measures.
* **🔄 Routine Presets with Silent Rest Breaks**:
  * **`Full Hand`**: 120 ➔ 160 BPM, 3 Runs, 1-Minute Silent Break Countdowns between sets.
  * **`Full Leg`**: 100 ➔ 135 BPM, 3 Runs, 1-Minute Silent Break Countdowns between sets.
  * **`Hand Single`**: 120 ➔ 160 BPM single 5-minute run.
  * **`Leg Single`**: 100 ➔ 135 BPM single 5-minute run.
* **⏸️ Pause & Resume**: Freeze audio and all timers (*Bar counter, stopwatch, session limit, break timers*) at any instant and resume right where you left off.
* **🎚️ Mouse Scroll-Wheel Controls**: Scroll your mouse wheel directly over the Tempo Slider or Master Volume Bar to adjust values smoothly.
* **⏱️ All-in-One Main Panel Status**: All time readouts (*Bar Number, Elapsed Stopwatch, Session Limits, Break Countdowns*) consolidated under the main BPM display.

---

## 📱 Online Deployment & Mobile Usage

Because Apex Metronome Studio runs entirely client-side, it can be hosted online for **100% free** with unlimited bandwidth.

### Method 1: GitHub Pages (Recommended)

1. Create a repository on [GitHub.com](https://github.com) (*e.g.* `metronome-studio`).
2. Push the app shell, its install metadata and the pattern datasets:
   - `index.html`
   - `metronome.html`
   - `styles.css`
   - `metronome.js`
   - `manifest.webmanifest`
   - `sw.js`
   - `icons/` (`icon-192.png`, `icon-512.png`)
   - `voice/` (`neerja.mp3`, `prabhat.mp3`, `aria.mp3`, `guy.mp3`, `neerja_fast.mp3`, `prabhat_fast.mp3`, `aria_fast.mp3`, `guy_fast.mp3`, `voice_manifest.json`)
   - `eighths_adv_batches.json`
   - `triplets_adv_batches.json`
   - `sixteenths_adv_batches.json`

   The three `*_adv_batches.json` files hold the pattern data the advanced routines fetch on demand — without them those routines fail with a 404. `manifest.webmanifest`, `sw.js` and `icons/` are what make the app installable and offline-capable. `completed_tempos.json` and `completed_batches.json` are optional on Pages: the local launcher writes them, and on a hosted copy they are only read (the app falls back silently and keeps progress in `localStorage` when they are absent).
3. Go to **Settings ➔ Pages** in your GitHub repository.
4. Select `main` branch under **Source** and click **Save**.
5. Your live URL will be:
   ```text
   https://<your-username>.github.io/metronome-studio/
   ```

### Method 2: Netlify Drop (Instant 30-Second Hosting)

1. Go to [Netlify Drop](https://app.netlify.com/drop).
2. Drag and drop the project folder onto the dropzone — it must contain the same files as the GitHub Pages list above (the app shell, `manifest.webmanifest`, `sw.js`, `icons/` and the three `*_adv_batches.json`).
3. Open the generated live HTTPS URL on your phone or tablet immediately!

---

## 📲 Add to Phone Home Screen (Mobile App Mode)

Open your live web link on your mobile browser and add it to your home screen to launch full-screen like a native app:

* **iPhone (Safari)**: Tap the **Share icon** (square with arrow) ➔ Tap **"Add to Home Screen"**.
* **Android (Chrome)**: Tap the **3-dots menu (⋮)** ➔ Tap **"Add to Home Screen"** or **"Install App"**.

---

## 🖥️ Local PC Execution

Run locally on Windows, macOS, or Linux using Python:

```bash
python run_metronome.py
```

This launches a zero-dependency HTTP server on port **8520** and opens `http://localhost:8520/metronome.html` in your web browser.

The launcher serves this machine only (`127.0.0.1`, nothing on the Wi-Fi can reach it), refuses dot-paths such as `.git` and `.env`, and validates every progress save before writing it. On exit it syncs `completed_tempos.json` to GitHub only when the file actually changed, printing git's error if the push fails.

---

## ⌨️ Keyboard Shortcuts

| Key | Action |
| :--- | :--- |
| **`Space`** | Start / Pause / Resume |
| **`Ctrl + Space`** | Stop (back to a plain metronome) |
| **`P`** | Pause / Resume |
| **`T`** | Tap Tempo |
| **`↑ / ↓`** | Adjust BPM (+1 / -1) |
| **`Shift + ↑ / ↓`** | Adjust BPM (+5 / -5) |
| **`Scroll Wheel`** | Smooth BPM / Volume adjustment |
| **`M`** | Mute / Unmute Master Volume |
