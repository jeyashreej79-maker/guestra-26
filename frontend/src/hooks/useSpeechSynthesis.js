import { useCallback, useEffect, useState } from "react";
import { LANGUAGES } from "../types/voiceAssistant";

function pickVoice(voices, language) {
  if (!Array.isArray(voices) || voices.length === 0) return null;
  if (language === LANGUAGES.TA) {
    return (
      voices.find((v) => v.lang?.toLowerCase().startsWith("ta")) ||
      null
    );
  }
  return (
    voices.find((v) => v.lang?.toLowerCase() === "en-in") ||
    voices.find((v) => v.lang?.toLowerCase().startsWith("en")) ||
    null
  );
}

/**
 * Browser Speech Synthesis hook with pause, resume, replay, and safe fallback.
 */
export function useSpeechSynthesis({ language = LANGUAGES.EN } = {}) {
  const isSupported =
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof window.SpeechSynthesisUtterance !== "undefined";

  const [isSpeaking, setIsSpeaking] = useState(false);
  const [isPaused, setIsPaused] = useState(false);

  const cancel = useCallback(() => {
    if (!isSupported || !window?.speechSynthesis) return;
    window.speechSynthesis.cancel();
    setIsSpeaking(false);
    setIsPaused(false);
  }, [isSupported]);

  const speak = useCallback(
    (text) => {
      if (!isSupported || !window?.speechSynthesis || !text) return false;
      window.speechSynthesis.cancel();

      const utterance = new window.SpeechSynthesisUtterance(text);
      utterance.lang = language === LANGUAGES.TA ? "ta-IN" : "en-IN";
      const voices = window.speechSynthesis.getVoices?.() || [];
      const chosen = pickVoice(voices, language);
      if (chosen) {
        utterance.voice = chosen;
      }

      utterance.onstart = () => {
        setIsSpeaking(true);
        setIsPaused(false);
      };
      utterance.onend = () => {
        setIsSpeaking(false);
        setIsPaused(false);
      };
      utterance.onerror = () => {
        setIsSpeaking(false);
        setIsPaused(false);
      };

      window.speechSynthesis.speak(utterance);
      return true;
    },
    [isSupported, language]
  );

  const pause = useCallback(() => {
    if (!isSupported || !window?.speechSynthesis) return;
    if (window.speechSynthesis.speaking && !window.speechSynthesis.paused) {
      window.speechSynthesis.pause();
    }
    setIsPaused(true);
  }, [isSupported]);

  const resume = useCallback(() => {
    if (!isSupported || !window?.speechSynthesis) return;
    if (window.speechSynthesis.paused) {
      window.speechSynthesis.resume();
    }
    setIsPaused(false);
  }, [isSupported]);

  useEffect(() => {
    return () => {
      window?.speechSynthesis?.cancel();
    };
  }, []);

  return {
    isSupported,
    isSpeaking,
    isPaused,
    speak,
    pause,
    resume,
    cancel,
  };
}
