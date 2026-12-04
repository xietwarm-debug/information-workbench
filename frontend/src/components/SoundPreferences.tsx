import { useState } from "react";
import { SectionTitle } from "./ui";
import { playReadingSound, readingVolume, saveReadingSound, saveReadingVolume, soundEnabled } from "../lib/readingSound";

export default function SoundPreferences() {
  const [enabled, setEnabled] = useState(soundEnabled);
  const [volume, setVolume] = useState(readingVolume);
  return <section className="card p-4">
    <SectionTitle>交互音效</SectionTitle>
    <div className="sound-controls">
      <label><input type="checkbox" checked={enabled} onChange={event => {
        const on = event.target.checked;
        saveReadingSound(on);
        setEnabled(on);
        playReadingSound(on);
      }}/> 开启音效</label>
      <label>音量 <input type="range" min="0" max="100" value={volume} onChange={event => {
        const value = Number(event.target.value);
        setVolume(value);
        saveReadingVolume(value);
      }}/> <output>{volume}%</output></label>
      <button type="button" className="btn" onClick={() => playReadingSound(true, true)}>试听</button>
    </div>
  </section>;
}
