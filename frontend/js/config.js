// ---------------------------------------------------------------
// Where is the Python backend?
//
// LOCAL:       when you open the site on localhost / 127.0.0.1 it always uses
//              your own backend (http://localhost:5000), so you can test new
//              backend changes before pushing them.
// DEPLOYED:    on Vercel (any other address) it uses PRODUCTION_API below,
//              the Railway backend URL (no trailing slash).
// ---------------------------------------------------------------
const PRODUCTION_API = "https://exciting-mercy-production-c570cb31.up.railway.app";

const IS_LOCAL = location.hostname === "localhost" || location.hostname === "127.0.0.1";
window.API_BASE = IS_LOCAL
  ? (location.port === "5000" ? "" : "http://localhost:5000")
  : PRODUCTION_API;
