export type Lang = "en" | "hi";
export type VoicePrefs = { lang: Lang; voice: string; engine: "neural" | "browser" | "off" };
/** Gemini's female voices. The first is the default. */
export const VOICES: { id: string; note: string }[] = [{ id: "Aoede", note: "Breezy and warm" }, { id: "Kore", note: "Clear and steady" }, { id: "Leda", note: "Young and bright" }, { id: "Zephyr", note: "Soft and calm" }];
const KEY = "convertiq-voice-prefs";
export const DEFAULT_PREFS: VoicePrefs = { lang: "en", voice: "Aoede", engine: "neural" };

export function loadPrefs(): VoicePrefs {
  try { const j = JSON.parse(localStorage.getItem(KEY) || "{}"); return { lang: j.lang === "hi" ? "hi" : "en", voice: VOICES.some((v) => v.id === j.voice) ? j.voice : "Aoede", engine: j.engine === "browser" || j.engine === "off" ? j.engine : "neural" }; } catch { return DEFAULT_PREFS; }
}
export function savePrefs(p: VoicePrefs) { try { localStorage.setItem(KEY, JSON.stringify(p)); } catch { /* ignore */ } }
export const speechLang = (l: Lang) => (l === "hi" ? "hi-IN" : "en-US");

/** The browser voice used when the neural voice is off or unavailable: a female voice in the chosen language if the device has one. */
export function browserVoice(lang: Lang): SpeechSynthesisVoice | undefined {
  if (typeof window === "undefined" || !window.speechSynthesis) return undefined;
  const vs = window.speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith(lang));
  const female = /female|woman|samantha|victoria|karen|moira|tessa|fiona|lekha|kalpana|aditi|heera|zira|google (uk english female|हिन्दी|hindi)/i;
  return vs.find((v) => female.test(v.name)) ?? vs[0];
}
