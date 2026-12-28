'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

/* Minimal typings for the Web Speech API (not in lib.dom for all TS versions). */
type RecognitionResult = { isFinal: boolean; 0: { transcript: string } };
type RecognitionEvent = { resultIndex: number; results: ArrayLike<RecognitionResult> };
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
}

function getRecognitionCtor(): (new () => Recognition) | null {
  if (typeof window === 'undefined') return null;
  const w = window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

/**
 * Browser voice layer for interviews: text-to-speech for questions and
 * speech-to-text for answers. It only produces text, so the interview
 * business logic is identical for voice and typed answers.
 */
export function useVoice(onTranscript: (finalText: string, interim: string) => void) {
  const [supported, setSupported] = useState({ speak: false, listen: false });
  const [speaking, setSpeaking] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState('');
  const recRef = useRef<Recognition | null>(null);
  const finalRef = useRef('');
  const wantListenRef = useRef(false);
  const cbRef = useRef(onTranscript);
  cbRef.current = onTranscript;

  useEffect(() => {
    setSupported({ speak: typeof window !== 'undefined' && 'speechSynthesis' in window, listen: !!getRecognitionCtor() });
    return () => {
      wantListenRef.current = false;
      recRef.current?.stop();
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel();
    };
  }, []);

  const stopListening = useCallback(() => {
    wantListenRef.current = false;
    recRef.current?.stop();
    setListening(false);
  }, []);

  const speak = useCallback((text: string, onDone?: () => void) => {
    if (!('speechSynthesis' in window)) return onDone?.();
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    const voices = window.speechSynthesis.getVoices();
    u.voice =
      voices.find((v) => /en(-|_)(US|GB|IN)/i.test(v.lang) && /natural|neural|google|online/i.test(v.name)) ??
      voices.find((v) => v.lang.startsWith('en')) ??
      null;
    u.rate = 1;
    u.pitch = 1;
    u.onstart = () => setSpeaking(true);
    u.onend = () => {
      setSpeaking(false);
      onDone?.();
    };
    u.onerror = () => setSpeaking(false);
    window.speechSynthesis.speak(u);
  }, []);

  const stopSpeaking = useCallback(() => {
    if ('speechSynthesis' in window) window.speechSynthesis.cancel();
    setSpeaking(false);
  }, []);

  const startListening = useCallback((existing = '') => {
    const Ctor = getRecognitionCtor();
    if (!Ctor) {
      setError('Speech recognition needs Chrome or Edge. You can type your answer instead.');
      return;
    }
    stopSpeaking();
    setError('');
    // Open the microphone directly first: it triggers the permission prompt and tells us the real cause
    // when audio is unavailable (Windows privacy setting, no device, mic busy) instead of a vague "not-allowed".
    const md = navigator.mediaDevices;
    if (md?.getUserMedia) {
      setListening(true);
      md.getUserMedia({ audio: true }).then(
        (stream) => {
          stream.getTracks().forEach((t) => t.stop());
          beginRecognition(Ctor, existing);
        },
        (err: DOMException) => {
          setListening(false);
          const name = err?.name || '';
          setError(
            name === 'NotFoundError'
              ? 'No microphone was found. Plug one in, or type your answer.'
              : name === 'NotReadableError'
                ? 'The microphone is being used by another app (Zoom, Teams, …). Close it and try again.'
                : name === 'NotAllowedError'
                  ? 'Microphone blocked. Allow it in the address bar, and in Windows Settings > Privacy & security > Microphone turn on access for desktop apps.'
                  : `Could not open the microphone (${name || 'unknown error'}).`
          );
        }
      );
      return;
    }
    beginRecognition(Ctor, existing);
  }, [stopSpeaking]); // eslint-disable-line react-hooks/exhaustive-deps

  function beginRecognition(Ctor: NonNullable<ReturnType<typeof getRecognitionCtor>>, existing: string, keep = false) {
    if (!keep) finalRef.current = existing ? `${existing.trim()} ` : '';
    let pending = ''; // words heard but not yet finalised; committed if Chrome ends the session early
    const rec = new Ctor();
    const nav = typeof navigator !== 'undefined' ? navigator.language : 'en-US';
    rec.lang = /^en-/i.test(nav) ? nav : 'en-IN';
    rec.continuous = true;
    rec.interimResults = true;
    rec.onresult = (e) => {
      let interim = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) finalRef.current += `${r[0].transcript.trim()} `;
        else interim += r[0].transcript;
      }
      pending = interim;
      cbRef.current(finalRef.current, interim);
    };
    rec.onerror = (e) => {
      if (e.error === 'no-speech' || e.error === 'aborted') return;
      wantListenRef.current = false;
      if (e.error === 'service-not-allowed') {
        setError('This browser does not allow speech recognition. Use Chrome or Edge, or type your answer.');
      } else if (e.error === 'not-allowed') {
        // Chrome also reports "not-allowed" when listening starts without a click (e.g. auto-listen),
        // so check the real permission before telling the user it is blocked.
        const blocked = 'Microphone access was blocked. Allow it in the browser address bar.';
        const tap = 'Tap the microphone to start speaking.';
        const perms = (navigator as Navigator & { permissions?: Permissions }).permissions;
        if (perms?.query) {
          perms
            .query({ name: 'microphone' as PermissionName })
            .then((s) => setError(s.state === 'denied' ? blocked : tap))
            .catch(() => setError(tap));
        } else setError(tap);
      } else if (e.error === 'network') {
        setError('Speech service unreachable (check internet). You can type your answer instead.');
      } else {
        setError(`Voice error: ${e.error}`);
      }
    };
    rec.onend = () => {
      if (pending.trim()) {
        finalRef.current += `${pending.trim()} `;
        pending = '';
        cbRef.current(finalRef.current, '');
      }
      // Chrome ends sessions after silence; start a fresh session until the user stops.
      if (wantListenRef.current && recRef.current === rec) {
        setTimeout(() => {
          if (wantListenRef.current && recRef.current === rec) beginRecognition(Ctor, '', true);
        }, 250);
        return;
      }
      if (recRef.current === rec) setListening(false);
    };
    recRef.current = rec;
    wantListenRef.current = true;
    try {
      rec.start();
      setListening(true);
    } catch {
      setListening(false);
      setError('Could not start listening. Tap the microphone again.');
    }
  }

  return { supported, speaking, listening, error, speak, stopSpeaking, startListening, stopListening };
}
