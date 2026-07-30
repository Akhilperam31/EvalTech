// Empty in local dev (Vite proxies /api → localhost:8000).
// On Vercel, set VITE_API_URL to your Render service URL, e.g. https://notebook-grader.onrender.com
export const API_BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");

export const apiUrl = (path) => `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
