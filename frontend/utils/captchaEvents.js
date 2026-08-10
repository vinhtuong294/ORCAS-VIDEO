export const CAPTCHA_REQUIRED_EVENT = "orcas:captcha-required";
export const MEDIA_RETRY_EVENT = "orcas:media-retry";

export function announceCaptchaRequired(payload = null) {
  window.dispatchEvent(new CustomEvent(CAPTCHA_REQUIRED_EVENT, { detail: payload }));
}

export function announceMediaRetry() {
  window.dispatchEvent(new Event(MEDIA_RETRY_EVENT));
}
