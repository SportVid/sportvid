import axios from 'axios';

// No baseURL: every store prefixes its paths with config.API_LOCATION ("/api").
const api = axios.create({
  withCredentials: true,
  xsrfCookieName: 'csrftoken',
  xsrfHeaderName: 'X-CSRFToken',
  // axios >= 1.6 only sends the CSRF token to the page's own origin by default. The API is
  // same-origin everywhere today; this keeps the token flowing if API_LOCATION ever
  // points at another origin. Every request made with this instance goes to our backend.
  withXSRFToken: true,
});

// Errors come with real HTTP status codes (ADR 0005), so axios rejects them. Stores catch the
// rejection; errorBody() gives what the backend sent ({ status: "error", type, ... }), or a stand-in
// with type "network_error" when no answer came (or one that isn't ours, e.g. a proxy page).
export const errorBody = (error) => {
  const data = error?.response?.data;
  if (data && typeof data === 'object' && data.status) return data;
  return { status: 'error', type: error?.response ? 'internal_error' : 'network_error' };
};

export default api;
