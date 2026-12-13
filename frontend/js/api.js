// Small fetch wrapper that talks to the Flask backend.
const TOKEN_KEY = "hirepoint_token";

function getToken() { return localStorage.getItem(TOKEN_KEY); }
function setToken(t) { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY); }

class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function api(path, { method = "GET", body, form } = {}) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = "Bearer " + token;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }

  let res;
  try {
    res = await fetch(window.API_BASE + "/api" + path, { method, headers, body: payload });
  } catch (e) {
    throw new ApiError("Cannot reach the server. Make sure the backend is running.", 0);
  }
  let data = null;
  try { data = await res.json(); } catch (e) { /* no body */ }
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/auth/login") && !path.startsWith("/auth/register")) {
      window.dispatchEvent(new Event("hirepoint:unauthorized"));
    }
    throw new ApiError((data && data.error) || "Request failed (" + res.status + ")", res.status);
  }
  return data;
}

async function fetchProtectedFile(path) {
  const res = await fetch(window.API_BASE + "/api" + path, { headers: { Authorization: "Bearer " + getToken() } });
  if (!res.ok) {
    let msg = "Download failed.";
    try { const d = await res.json(); if (d && d.error) msg = d.error; } catch (e) { /* no body */ }
    throw new ApiError(msg, res.status);
  }
  return res.blob();
}

async function downloadFile(path, filename) {
  const url = URL.createObjectURL(await fetchProtectedFile(path));
  const a = document.createElement("a");
  a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
