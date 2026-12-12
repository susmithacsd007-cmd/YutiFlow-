import { useEffect, useRef, useState } from "react";

interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: {
    resultIndex?: number;
    results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal?: boolean }>;
  }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  abort(): void;
  stop?(): void;
}

interface DictationSession {
  recognition: Recognition | null;
  timer: ReturnType<typeof setTimeout> | null;
  stopping: boolean;
  quickEnds: number;
}

function releaseRecognition(session: DictationSession, abort: boolean) {
  if (session.timer !== null) clearTimeout(session.timer);
  session.timer = null;
  const recognition = session.recognition;
  session.recognition = null;
  if (!recognition) return;
  recognition.onresult = recognition.onerror = recognition.onend = null;
  if (abort) {
    // Some prefixed implementations throw if start() failed before capture began.
    try { recognition.abort(); } catch { /* The session is already detached. */ }
  }
}

export function useDictation(language: string, onText: (text: string) => void, { continuous = false } = {}) {
  const browser = window as Window & {
    SpeechRecognition?: new () => Recognition;
    webkitSpeechRecognition?: new () => Recognition;
  };
  const Engine = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
  const active = useRef<DictationSession | null>(null);
  const latestTextHandler = useRef(onText);
  const [listening, setListening] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => { latestTextHandler.current = onText; }, [onText]);
  useEffect(() => () => {
    const session = active.current;
    active.current = null;
    if (session) releaseRecognition(session, true);
  }, []);

  function finish(session: DictationSession, failure = false, abort = false) {
    if (active.current !== session) return;
    active.current = null;
    releaseRecognition(session, abort);
    setListening(false);
    if (failure) setFailed(true);
  }

  function listen(session: DictationSession) {
    if (!Engine || active.current !== session || session.stopping) return;
    session.timer = null;
    try {
      const recognition = new Engine();
      session.recognition = recognition;
      recognition.lang = language;
      recognition.continuous = continuous;
      recognition.interimResults = false;
      const startedAt = Date.now();
      let nextResult = 0;
      let receivedSpeech = false;
      const isCurrent = () => active.current === session && session.recognition === recognition;

      recognition.onresult = ({ resultIndex = 0, results }) => {
        if (!isCurrent()) return;
        for (let index = Math.max(nextResult, resultIndex); index < results.length; index++) {
          const result = results[index];
          if (result.isFinal === false) break;
          nextResult = index + 1;
          const text = result[0]?.transcript.trim();
          if (text) {
            receivedSpeech = true;
            latestTextHandler.current(text);
          }
          if (!continuous || !isCurrent()) break;
        }
      };
      recognition.onerror = ({ error }) => {
        if (!isCurrent() || (continuous && !session.stopping && error === "no-speech")) return;
        finish(session, !session.stopping, true);
      };
      recognition.onend = () => {
        if (!isCurrent()) return;
        if (!continuous || session.stopping) {
          finish(session);
          return;
        }
        // Browsers may end recognition during pauses despite continuous mode.
        // Stop retrying if the engine repeatedly disconnects before it can listen.
        session.quickEnds = !receivedSpeech && Date.now() - startedAt < 1000 ? session.quickEnds + 1 : 0;
        if (session.quickEnds >= 3) {
          finish(session, true);
          return;
        }
        releaseRecognition(session, false);
        session.timer = setTimeout(() => listen(session), 300);
      };
      recognition.start();
    } catch {
      finish(session, true, true);
    }
  }

  function toggle() {
    const session = active.current;
    if (session) {
      if (session.stopping) return;
      const recognition = session.recognition;
      if (!continuous || !recognition?.stop) {
        finish(session, false, true);
        return;
      }
      session.stopping = true;
      // Give the browser a chance to finish the phrase already spoken.
      session.timer = setTimeout(() => finish(session, false, true), 2000);
      try { recognition.stop(); } catch { finish(session, false, true); }
      return;
    }
    if (!Engine) return;
    const next = { recognition: null, timer: null, stopping: false, quickEnds: 0 };
    active.current = next;
    setFailed(false);
    setListening(true);
    listen(next);
  }

  return { supported: Boolean(Engine), listening, failed, toggle };
}
