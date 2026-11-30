// ---------------------------------------------------------------
// Where is the Python backend?
//
// LOCAL:       leave PRODUCTION_API empty. The site auto-connects to
//              http://localhost:5000
// DEPLOYED:    after you deploy the backend on Railway, paste its URL
//              here (no trailing slash), e.g.
//              const PRODUCTION_API = "https://hirepoint-api.up.railway.app";
//              then deploy the frontend folder to Vercel.
// ---------------------------------------------------------------
const PRODUCTION_API = "https://exciting-mercy-production-c570cb31.up.railway.app";

window.API_BASE = PRODUCTION_API || (
  (location.hostname === "localhost" || location.hostname === "127.0.0.1")
    ? (location.port === "5000" ? "" : "http://localhost:5000")
    : ""
);
