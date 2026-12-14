import apiClient from "./apiClient";

/**
 * Send ONLY text input (never raw audio) to the backend Gemini extraction endpoint.
 */
export async function extractVisitorDetails({
  text,
  language = "en",
  inputSource = "GEMINI_EXTRACTED",
  voiceProcessingConsent = null,
  existingFields = {},
  existingSources = {},
}) {
  const payload = {
    text,
    language,
    input_source: inputSource,
    existing_fields: existingFields,
    existing_sources: existingSources,
  };
  if (voiceProcessingConsent !== null) {
    payload.voice_processing_consent = voiceProcessingConsent;
  }
  const response = await apiClient.post("/ai/extract-visitor-details/", payload);
  return response.data;
}

/**
 * Submit confirmed guest registration with explicit consent flags to the Django backend.
 */
export async function registerVisitor(registrationPayload) {
  const response = await apiClient.post("/visitors/register/", registrationPayload);
  return response.data;
}

/**
 * Upload a consented single camera frame for privacy-guarded Gemini Vision analysis.
 */
export async function analyzeVisitorImage({
  imageBlob,
  filename = "camera-capture.jpg",
  photoProcessingConsent,
  documentProcessingConsent = false,
  photoStorageConsent = false,
  language = "en",
}) {
  const formData = new FormData();
  formData.append("image", imageBlob, filename);
  formData.append("photo_processing_consent", String(Boolean(photoProcessingConsent)));
  formData.append("document_processing_consent", String(Boolean(documentProcessingConsent)));
  formData.append("photo_storage_consent", String(Boolean(photoStorageConsent)));
  formData.append("language", language);

  const response = await apiClient.post("/ai/analyze-visitor-image/", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return response.data;
}

/**
 * Confirm and save guest-verified details from the camera/OCR onboarding flow.
 */
export async function confirmImageDetails(payload) {
  const response = await apiClient.post("/visitors/confirm-image-details/", payload);
  return response.data;
}

/**
 * Delete a temporary captured camera image from backend temporary storage.
 */
export async function deleteTemporaryImage(targetId, token = "") {
  const headers = token ? { "X-Temporary-Image-Token": token } : {};
  const response = await apiClient.delete(`/visitors/${targetId}/temporary-image/`, {
    headers,
  });
  return response.data;
}

/**
 * Automatic <=120-second consented visitor capture verification pipeline.
 */
export async function processVisitorCapture({
  imageBlob,
  filename = "visitor-capture.jpg",
  photoConsent,
  qrToken = "",
  visitorId = "",
  photoStorageConsent = false,
  signal,
}) {
  const formData = new FormData();
  formData.append("image", imageBlob, filename);
  formData.append("photo_consent", String(Boolean(photoConsent)));
  if (qrToken) {
    formData.append("qr_token", qrToken);
  }
  if (visitorId) {
    formData.append("visitor_id", visitorId);
  }
  formData.append("photo_storage_consent", String(Boolean(photoStorageConsent)));

  const response = await apiClient.post("/ai/process-visitor-capture/", formData, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 120000,
    signal,
  });
  return response.data;
}

/**
 * Query OpenCV person-detection model readiness on the backend.
 */
export async function getPersonDetectorStatus() {
  const response = await apiClient.get("/ai/detect-person-presence/", {
    timeout: 5000,
  });
  return response.data;
}

/**
 * Optional backend OpenCV/Pillow non-identifying person-presence check.
 */
export async function detectPersonPresence({
  imageBlob,
  filename = "presence-frame.jpg",
  signal,
}) {
  const formData = new FormData();
  formData.append("image", imageBlob, filename);
  const response = await apiClient.post("/ai/detect-person-presence/", formData, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 10000,
    signal,
  });
  return response.data;
}
