import axios from 'axios';

/** Keep in sync with MAX_UPLOAD_MB in backend/.env (default 30720 = 30 GiB). */
export const MAX_UPLOAD_MB = Number(import.meta.env.VITE_MAX_UPLOAD_MB) || 30720;
/** Chunk size for resumable uploads (16-64 MiB recommended). */
export const UPLOAD_CHUNK_MB = Math.min(64, Math.max(1, Number(import.meta.env.VITE_UPLOAD_CHUNK_MB) || 16));
/** Large datasets take longer to upload and analyse. */
export const LONG_TIMEOUT = 300000;

export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api/v1',
  timeout: 30000,
  headers: { 'Content-Type': 'application/json' },
});

// Temporary tenant context until auth lands (see backend app/api/deps.py).
apiClient.interceptors.request.use((config) => {
  const businessId = import.meta.env.VITE_BUSINESS_ID;
  if (businessId) config.headers['X-Business-ID'] = businessId;
  // Let browser/Axios generate the multipart boundary automatically for FormData.
  if (typeof FormData !== 'undefined' && config.data instanceof FormData) {
    delete config.headers['Content-Type'];
  }
  return config;
});

// Normalise FastAPI error payloads into a readable message.
// detail can be a string, a list of Pydantic errors, or {message, invalid_rows} from /marketing/ingest.
apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    if (axios.isCancel(error) || error.name === 'CanceledError' || error.code === 'ERR_CANCELED') {
      return Promise.reject(Object.assign(new Error('Upload cancelled.'), { cancelled: true }));
    }
    const status = error.response?.status;
    const detail = error.response?.data?.detail;
    let message;
    if (Array.isArray(detail)) {
      message = detail.map((d) => `${(d.loc || []).slice(1).join('.') || 'request'}: ${d.msg}`).join('; ');
    } else if (detail && typeof detail === 'object') {
      message = detail.message || 'Request failed';
    } else if (status === 404 && (!detail || detail === 'Not Found')) {
      const path = error.config?.url || 'endpoint';
      message = `API endpoint not found (${path}). Verify the Vite proxy target matches the running backend port.`;
    } else {
      message = detail || (error.code === 'ECONNABORTED' ? 'The server took too long to respond.' : error.message) || 'Request failed';
    }
    return Promise.reject(Object.assign(new Error(message), { status, detail }));
  },
);
