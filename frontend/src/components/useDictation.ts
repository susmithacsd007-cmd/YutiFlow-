import { useEffect, useRef, useState } from "react";

interface Recognition {
  lang: string;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
  abort(): void;
}

export function useDictation(language: string, onText: (text: string) => void) {
  const browser = window as Window & { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
  const Engine = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
  const active = useRef<Recognition | null>(null);
  const [listening, setListening] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => () => {
    if (active.current) {
      active.current.onend = active.current.onerror = active.current.onresult = null;
      active.current.abort();
    }
  }, []);
  function toggle() {
    if (active.current) {
      active.current.abort();
      active.current = null;
      setListening(false);
      return;
    }
    if (!Engine) return;
    const recognition = new Engine();
    recognition.lang = language;
    recognition.onresult = (event) => {
      const text = event.results[0]?.[0]?.transcript;
      if (active.current === recognition && text) onText(text);
    };
    recognition.onerror = () => { if (active.current === recognition) setFailed(true); };
    recognition.onend = () => {
      if (active.current === recognition) { active.current = null; setListening(false); }
    };
    setFailed(false);
    try {
      active.current = recognition;
      recognition.start();
      setListening(true);
    } catch {
      active.current = null;
      setFailed(true);
    }
  }
  return { supported: Boolean(Engine), listening, failed, toggle };
}
