import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  detectPersonPresence,
  getPersonDetectorStatus,
  processVisitorCapture,
} from "../../services/visitorService";
import { CAMERA_STATUS } from "../../utils/cameraCopy";
import { createStreamPresenceDetector } from "../../utils/personPresence";
import { Button } from "../common";
import { CameraPermissionStatus } from "./CameraPermissionStatus";
import { CameraPreview } from "./CameraPreview";

const MAX_PROCESSING_MS = 120000;

const PERSON_STATUS_LABELS = {
  ready: "READY",
  waiting_consent: "Person detected — Waiting for consent",
  confirming: "Person detected — Confirming presence...",
  confirmed: "Person confirmed — Capturing automatically",
  multiple_people: "Multiple people detected — Please step forward one at a time",
  waiting_exit: "Waiting for previous visitor to exit frame",
  paused: "Camera monitoring paused during processing",
};

const AI_STATUS_LABELS = {
  idle: "READY",
  capturing: "Capturing & uploading photograph...",
  processing: "Running AI & database verification...",
  completed: "Completed — Visitor verified",
  not_found: "Completed — Not found",
  timeout: "PROCESSING TIMEOUT",
  failed: "PROCESSING FAILED",
};

/**
 * White-theme fully automatic camera-only visitor reception interface.
 * Initializes cleanly in READY state, runs live person-presence + OpenCV verification,
 * captures once after explicit consent, processes automatically within 120s,
 * and resets capture lock to READY after visitor exits.
 */
export function AutoCameraKiosk({
  confirmationDurationMs = 1000,
  exitConfirmationDurationMs = 1000,
  maxExitWaitMs = 15000,
  cooldownMs = 3000,
  resultDisplayDurationMs = 7000,
  pollIntervalMs = 250,
  backendPresenceIntervalMs = 2000,
  presenceDetector = null,
  verifyPresenceWithBackend = null,
} = {}) {
  const useBackendPresence = verifyPresenceWithBackend ?? !presenceDetector;

  const previewRef = useRef(null);
  const processingRef = useRef(false);
  const abortControllerRef = useRef(null);
  const detectorInstance = useMemo(
    () => presenceDetector || createStreamPresenceDetector(),
    [presenceDetector]
  );

  // Explicit initial startup state: no previous visitor lock, no stale timers.
  const presenceStartRef = useRef(null);
  const exitStartRef = useRef(null);
  const exitWaitStartedRef = useRef(0);
  const awaitingExitRef = useRef(false);
  const cooldownUntilRef = useRef(0);
  const lastBackendProbeRef = useRef(0);
  const backendPresenceInFlightRef = useRef(false);
  const lastBackendResultRef = useRef(null);

  const [cameraStatus, setCameraStatus] = useState(CAMERA_STATUS.STARTING);
  const [retryNonce, setRetryNonce] = useState(0);
  const [photoConsent, setPhotoConsent] = useState(false);
  const [personStatus, setPersonStatus] = useState("ready");
  const [aiStatus, setAiStatus] = useState("idle");
  const [isProcessing, setIsProcessing] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [result, setResult] = useState(null);
  const [modelReadyLabel, setModelReadyLabel] = useState("Checking OpenCV detector...");

  // Keep fresh refs so consent or status toggles do not tear down camera polling.
  const photoConsentRef = useRef(photoConsent);
  photoConsentRef.current = photoConsent;
  const cameraStatusRef = useRef(cameraStatus);
  cameraStatusRef.current = cameraStatus;
  const resultRef = useRef(result);
  resultRef.current = result;

  useEffect(() => {
    let active = true;
    getPersonDetectorStatus()
      .then((info) => {
        if (!active) return;
        if (info?.cv2_available) {
          setModelReadyLabel(`OpenCV ${info.cv2_version || ""} loaded`);
        } else {
          setModelReadyLabel("Presence detector ready");
        }
      })
      .catch(() => {
        if (active) {
          setModelReadyLabel("Local stream presence monitor");
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const resetDetectionStateToReady = useCallback(() => {
    awaitingExitRef.current = false;
    processingRef.current = false;
    presenceStartRef.current = null;
    exitStartRef.current = null;
    lastBackendResultRef.current = null;
    detectorInstance.resetBaseline?.();
    setPersonStatus("ready");
  }, [detectorInstance]);

  const handleStatusChange = useCallback(
    (nextStatus) => {
      setCameraStatus(nextStatus);
      cameraStatusRef.current = nextStatus;
      if (nextStatus === CAMERA_STATUS.ACTIVE) {
        resetDetectionStateToReady();
      } else {
        presenceStartRef.current = null;
        exitStartRef.current = null;
        detectorInstance.resetBaseline?.();
      }
    },
    [detectorInstance, resetDetectionStateToReady]
  );

  useEffect(() => {
    if (!isProcessing) {
      setElapsedSeconds(0);
      return undefined;
    }
    const timer = setInterval(() => {
      setElapsedSeconds((prev) => Math.min(120, prev + 1));
    }, 1000);
    return () => clearInterval(timer);
  }, [isProcessing]);

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
    };
  }, []);

  const triggerAutomaticCapture = useCallback(
    async (detectedQrToken = "") => {
      if (
        processingRef.current ||
        !photoConsentRef.current ||
        cameraStatusRef.current !== CAMERA_STATUS.ACTIVE
      ) {
        return;
      }

      processingRef.current = true;
      awaitingExitRef.current = true;
      presenceStartRef.current = null;
      exitStartRef.current = null;
      lastBackendResultRef.current = null;

      setPersonStatus("confirmed");
      setIsProcessing(true);
      setAiStatus("capturing");
      setResult(null);

      const controller = new AbortController();
      abortControllerRef.current = controller;
      const deadlineTimer = setTimeout(() => controller.abort("timeout"), MAX_PROCESSING_MS);

      try {
        const imageBlob = await previewRef.current?.captureSingleFrame();
        if (!imageBlob) {
          throw new Error("Unable to capture frame.");
        }

        setAiStatus("processing");
        const response = await processVisitorCapture({
          imageBlob,
          filename: "auto-kiosk-capture.jpg",
          photoConsent: true,
          qrToken: detectedQrToken,
          photoStorageConsent: false,
          signal: controller.signal,
        });

        setResult(response);
        if (response?.status === "SUCCESS") {
          setAiStatus("completed");
        } else if (response?.status === "NOT_FOUND") {
          setAiStatus("not_found");
        } else if (response?.status === "TIMEOUT") {
          setAiStatus("timeout");
        } else {
          setAiStatus("failed");
        }
      } catch (err) {
        const statusCode = err?.response?.status;
        const backendData = err?.response?.data;

        if (backendData && backendData.status) {
          setResult(backendData);
          setAiStatus(backendData.status === "TIMEOUT" ? "timeout" : "failed");
        } else if (
          err?.name === "CanceledError" ||
          err?.code === "ECONNABORTED" ||
          controller.signal.aborted ||
          statusCode === 504
        ) {
          setAiStatus("timeout");
          setResult({
            status: "TIMEOUT",
            visitor_found: false,
            visitor_id: null,
            visitor_name: null,
            organization: null,
            visit_purpose: null,
            registration_status: null,
            approval_status: null,
            expected_host: null,
            verification_source: null,
            processing_status: "TIMEOUT",
            ai_summary: "PROCESSING TIMEOUT: Processing exceeded the 120-second deadline.",
          });
        } else {
          setAiStatus("failed");
          setResult({
            status: "PROCESSING_FAILED",
            visitor_found: false,
            visitor_id: null,
            visitor_name: null,
            organization: null,
            visit_purpose: null,
            registration_status: null,
            approval_status: null,
            expected_host: null,
            verification_source: null,
            processing_status: "PROCESSING_FAILED",
            ai_summary:
              "Automatic verification could not complete due to a network or AI service error.",
          });
        }
      } finally {
        clearTimeout(deadlineTimer);
        abortControllerRef.current = null;
        processingRef.current = false;
        const finishedAt = Date.now();
        cooldownUntilRef.current = finishedAt + cooldownMs;
        exitWaitStartedRef.current = finishedAt;
        setIsProcessing(false);
        setPersonStatus("waiting_exit");
      }
    },
    [cooldownMs]
  );

  // Automatically clear previous visitor result after display duration so camera becomes READY.
  useEffect(() => {
    if (!result || isProcessing) {
      return undefined;
    }
    const timer = setTimeout(() => {
      const wasError = result.status === "PROCESSING_FAILED" || result.status === "TIMEOUT";
      setResult(null);
      setAiStatus("idle");
      if (wasError) {
        awaitingExitRef.current = false;
        exitStartRef.current = null;
        presenceStartRef.current = null;
        detectorInstance.resetBaseline?.();
        setPersonStatus("ready");
      }
    }, resultDisplayDurationMs);
    return () => clearTimeout(timer);
  }, [result, isProcessing, resultDisplayDurationMs, detectorInstance]);

  const probeBackendOpenCVPresence = useCallback(async () => {
    if (backendPresenceInFlightRef.current || processingRef.current) {
      return lastBackendResultRef.current;
    }
    const now = Date.now();
    if (now - lastBackendProbeRef.current < backendPresenceIntervalMs) {
      return lastBackendResultRef.current;
    }
    backendPresenceInFlightRef.current = true;
    lastBackendProbeRef.current = now;
    try {
      const blob = await previewRef.current?.captureSingleFrame();
      if (!blob) return null;
      const res = await detectPersonPresence({ imageBlob: blob });
      const mapped = {
        personDetected: Boolean(res?.person_detected),
        personCount: Number(res?.person_count || 0),
        multiplePeople: Boolean(res?.multiple_people),
        fromBackend: true,
      };
      lastBackendResultRef.current = mapped;
      return mapped;
    } catch {
      return null;
    } finally {
      backendPresenceInFlightRef.current = false;
    }
  }, [backendPresenceIntervalMs]);

  // Continuous live camera stream monitoring for person presence, exit detection, and QR detection.
  useEffect(() => {
    if (cameraStatus !== CAMERA_STATUS.ACTIVE || isProcessing) {
      return undefined;
    }

    let cancelled = false;
    let qrDetector = null;
    if (typeof window !== "undefined" && typeof window.BarcodeDetector === "function") {
      try {
        qrDetector = new window.BarcodeDetector({ formats: ["qr_code"] });
      } catch {
        qrDetector = null;
      }
    }

    const tick = async () => {
      if (cancelled || processingRef.current) return;
      const video = previewRef.current?.getVideoElement?.();
      if (!video) return;

      const now = Date.now();
      let presence = await detectorInstance.detect(video);
      if (cancelled) return;

      // Also check OpenCV on backend when running on a real camera stream so stationary visitors
      // or lighting shifts are accurately distinguished from empty rooms.
      if (useBackendPresence && !(resultRef.current && now < cooldownUntilRef.current)) {
        const backendCheck = await probeBackendOpenCVPresence();
        if (cancelled) return;
        if (backendCheck) {
          presence = {
            personDetected: backendCheck.personDetected,
            personCount: backendCheck.personCount,
            multiplePeople: backendCheck.multiplePeople,
          };
        }
      }

      // 1. Visitor exit state machine after previous capture
      if (awaitingExitRef.current) {
        if (now < cooldownUntilRef.current) {
          setPersonStatus("waiting_exit");
          return;
        }
        if (
          maxExitWaitMs > 0 &&
          !resultRef.current &&
          now - exitWaitStartedRef.current >= maxExitWaitMs
        ) {
          resetDetectionStateToReady();
          return;
        }
        if (!presence.personDetected) {
          if (exitStartRef.current === null) {
            exitStartRef.current = now;
          }
          if (now - exitStartRef.current >= exitConfirmationDurationMs) {
            resetDetectionStateToReady();
          } else {
            setPersonStatus("waiting_exit");
          }
        } else {
          exitStartRef.current = null;
          setPersonStatus("waiting_exit");
        }
        return;
      }

      if (resultRef.current) {
        return;
      }

      // 2. Automatic QR detection (when browser BarcodeDetector is supported)
      if (qrDetector && photoConsentRef.current && (!video.readyState || video.readyState >= 2)) {
        try {
          const codes = await qrDetector.detect(video);
          const token = codes?.[0]?.rawValue?.trim();
          if (token && !cancelled && !processingRef.current) {
            triggerAutomaticCapture(token);
            return;
          }
        } catch {
          // Ignore single-frame barcode detection failure cleanly.
        }
      }

      // 3. Empty frame -> READY
      if (!presence.personDetected) {
        presenceStartRef.current = null;
        setPersonStatus("ready");
        return;
      }

      // 4. Multiple people guard
      if (presence.multiplePeople) {
        presenceStartRef.current = null;
        setPersonStatus("multiple_people");
        return;
      }

      // 5. Consent gate (capture strictly blocked until explicit consent)
      if (!photoConsentRef.current) {
        presenceStartRef.current = null;
        setPersonStatus("waiting_consent");
        return;
      }

      if (now < cooldownUntilRef.current) {
        setPersonStatus("ready");
        return;
      }

      // 6. Multi-frame detection confirmation -> Automatic single-frame capture
      if (presenceStartRef.current === null) {
        presenceStartRef.current = now;
        setPersonStatus("confirming");
        return;
      }

      if (now - presenceStartRef.current >= confirmationDurationMs) {
        triggerAutomaticCapture("");
      } else {
        setPersonStatus("confirming");
      }
    };

    const intervalId = setInterval(tick, pollIntervalMs);
    tick();

    return () => {
      cancelled = true;
      clearInterval(intervalId);
    };
  }, [
    cameraStatus,
    isProcessing,
    confirmationDurationMs,
    exitConfirmationDurationMs,
    maxExitWaitMs,
    pollIntervalMs,
    detectorInstance,
    useBackendPresence,
    probeBackendOpenCVPresence,
    resetDetectionStateToReady,
    triggerAutomaticCapture,
  ]);

  const handleRetryCamera = () => {
    setResult(null);
    setAiStatus("idle");
    resetDetectionStateToReady();
    cooldownUntilRef.current = 0;
    setRetryNonce((prev) => prev + 1);
  };

  const formatDuration = (ms) => {
    if (ms === null || ms === undefined) return "—";
    return `${(Number(ms) / 1000).toFixed(2)}s`;
  };

  return (
    <section
      aria-label="GUESTRA Smart Camera Reception"
      className="mx-auto max-w-4xl space-y-6 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
        <div>
          <p className="text-xs font-bold uppercase tracking-wider text-slate-500">
            iGrid Laboratory • {modelReadyLabel}
          </p>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            GUESTRA Smart Camera Reception
          </h1>
        </div>

        <span
          data-testid="consent-indicator"
          className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ${
            photoConsent
              ? "bg-emerald-100 text-emerald-900"
              : "bg-rose-100 text-rose-900"
          }`}
        >
          {photoConsent ? "Consent Granted" : "Consent Not Granted"}
        </span>
      </div>

      {/* Live Status Grid */}
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="sm:col-span-1">
          <CameraPermissionStatus status={cameraStatus} language="en" />
        </div>

        <div
          data-testid="person-detection-status"
          role="status"
          aria-live="polite"
          className="rounded-2xl border border-slate-200 bg-slate-50 p-4"
        >
          <p className="text-xs font-bold uppercase tracking-wider text-slate-500">
            Person Detection Status
          </p>
          <p className="mt-1 text-sm font-bold text-slate-900">
            {isProcessing ? PERSON_STATUS_LABELS.paused : PERSON_STATUS_LABELS[personStatus]}
          </p>
        </div>

        <div
          data-testid="ai-processing-status"
          role="status"
          aria-live="polite"
          className="rounded-2xl border border-slate-200 bg-slate-50 p-4"
        >
          <p className="text-xs font-bold uppercase tracking-wider text-slate-500">
            AI Processing Status
          </p>
          <p className="mt-1 text-sm font-bold text-slate-900">
            {AI_STATUS_LABELS[aiStatus]}
          </p>
        </div>
      </div>

      {/* Large Primary Live Camera Preview */}
      <div className="space-y-3">
        <CameraPreview
          ref={previewRef}
          status={cameraStatus}
          onStatusChange={handleStatusChange}
          retryNonce={retryNonce}
        />

        {cameraStatus !== CAMERA_STATUS.ACTIVE && cameraStatus !== CAMERA_STATUS.STARTING && (
          <div className="flex justify-end">
            <Button type="button" variant="secondary" onClick={handleRetryCamera}>
              Retry Camera
            </Button>
          </div>
        )}
      </div>

      {/* Consent Gate */}
      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
        <label className="flex cursor-pointer items-start gap-3 text-sm text-slate-900">
          <input
            type="checkbox"
            checked={photoConsent}
            disabled={isProcessing}
            onChange={(e) => setPhotoConsent(e.target.checked)}
            className="mt-1 h-5 w-5 rounded border-slate-300"
          />
          <span>
            <span className="block font-semibold text-slate-900">
              I give explicit photo consent for automatic reception verification when I step before the camera.
            </span>
            <span className="mt-0.5 block text-xs text-slate-600">
              Presence detection monitors only whether a visitor is in frame—never facial recognition or identity guessing. No photo is captured without your consent.
            </span>
          </span>
        </label>
      </div>

      {/* Automatic Processing Screen */}
      {isProcessing && (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-sky-200 bg-sky-50 p-5"
        >
          <div className="flex items-center gap-3">
            <div className="h-7 w-7 animate-spin rounded-full border-4 border-sky-200 border-t-sky-900" />
            <div>
              <p className="text-base font-bold text-sky-950">{AI_STATUS_LABELS[aiStatus]}</p>
              <p className="text-xs text-sky-900">
                Camera: {cameraStatus} • Elapsed: {elapsedSeconds}s / 120s target
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Automatic Result Screen */}
      {!isProcessing && result && (
        <div
          role="region"
          aria-label="Verification Result"
          className={`space-y-4 rounded-2xl border-2 p-6 ${
            result.status === "SUCCESS"
              ? "border-emerald-300 bg-emerald-50"
              : "border-rose-300 bg-rose-50"
          }`}
        >
          {result.status === "SUCCESS" ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span className="inline-block h-3.5 w-3.5 rounded-full bg-emerald-600" />
                  <h2 className="text-xl font-bold text-emerald-950">SUCCESS</h2>
                </div>
                <span className="rounded-full bg-emerald-200 px-3 py-1 text-xs font-bold text-emerald-950">
                  {result.processing_status || "COMPLETED"} •{" "}
                  {formatDuration(result.processing_time_ms)}
                </span>
              </div>

              <dl className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">Visitor Name</dt>
                  <dd className="mt-0.5 font-bold text-slate-900">{result.visitor_name}</dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">Visitor ID</dt>
                  <dd className="mt-0.5 font-mono text-xs font-semibold text-slate-900">
                    {result.visitor_id}
                  </dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">Organization</dt>
                  <dd className="mt-0.5 font-medium text-slate-900">
                    {result.organization || "—"}
                  </dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">Visit Purpose</dt>
                  <dd className="mt-0.5 font-medium text-slate-900">{result.visit_purpose}</dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">
                    Registration Status
                  </dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {result.registration_status || "—"}
                  </dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">Approval Status</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {result.approval_status || "—"}
                  </dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">Expected Host</dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {result.expected_host || "—"}
                  </dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">
                    Verification Source
                  </dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {result.verification_source}
                  </dd>
                </div>
                <div className="rounded-xl bg-white p-3">
                  <dt className="text-xs font-semibold uppercase text-slate-500">
                    Processing Time
                  </dt>
                  <dd className="mt-0.5 font-semibold text-slate-900">
                    {formatDuration(result.processing_time_ms)}
                  </dd>
                </div>
              </dl>

              {result.ai_summary && (
                <div className="rounded-xl bg-white p-3.5 text-sm text-slate-800">
                  <span className="font-semibold text-slate-900">AI Processing Summary: </span>
                  {result.ai_summary}
                </div>
              )}
            </>
          ) : result.status === "NOT_FOUND" ? (
            <div className="space-y-2">
              <div className="flex items-center gap-2.5">
                <span className="inline-block h-3.5 w-3.5 rounded-full bg-rose-600" />
                <h2 className="text-xl font-bold text-rose-950">NOT FOUND</h2>
              </div>
              <p className="text-sm font-medium text-rose-900">
                No matching visitor record was found.
              </p>
            </div>
          ) : result.status === "TIMEOUT" ? (
            <div className="space-y-2">
              <div className="flex items-center gap-2.5">
                <span className="inline-block h-3.5 w-3.5 rounded-full bg-rose-600" />
                <h2 className="text-xl font-bold text-rose-950">PROCESSING TIMEOUT</h2>
              </div>
              <p className="text-sm text-rose-900">{result.ai_summary}</p>
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex items-center gap-2.5">
                <span className="inline-block h-3.5 w-3.5 rounded-full bg-rose-600" />
                <h2 className="text-xl font-bold text-rose-950">PROCESSING FAILED</h2>
              </div>
              <p className="text-sm text-rose-900">{result.ai_summary}</p>
            </div>
          )}

          <p className="text-xs font-medium text-slate-600">
            Camera will automatically clear and return to READY once the visitor exits the frame.
          </p>
        </div>
      )}
    </section>
  );
}
