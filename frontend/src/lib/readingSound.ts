const key = "iw-reading-sound";
let audio: AudioContext | undefined;

export function soundEnabled() {
  try { return localStorage.getItem(key) === "on"; } catch { return false; }
}

export function saveReadingSound(on: boolean) {
  try { localStorage.setItem(key, on ? "on" : "off"); } catch { /* Storage can be unavailable. */ }
}

export function playReadingSound(on: boolean, saved = false) {
  if (!on) return;
  try {
    audio ??= new AudioContext();
    const ctx = audio;
    void ctx.resume().then(() => {
      const t = ctx.currentTime;
      const tone = ctx.createOscillator();
      const gain = ctx.createGain();
      tone.frequency.setValueAtTime(saved ? 600 : 410, t);
      tone.frequency.exponentialRampToValueAtTime(saved ? 810 : 325, t + 0.07);
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.exponentialRampToValueAtTime(0.035, t + 0.008);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.09);
      tone.connect(gain).connect(ctx.destination);
      tone.start(t);
      tone.stop(t + 0.1);
      tone.onended = () => { tone.disconnect(); gain.disconnect(); };
    }).catch(() => {});
  } catch { /* Reading also works without an audio device. */ }
}
