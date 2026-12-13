"use strict";

let identityScript;
function loadGoogleIdentity() {
  if (window.google?.accounts?.oauth2) return Promise.resolve();
  if (!identityScript) {
    identityScript = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.onload = () => {
        if (window.google?.accounts?.oauth2) resolve();
        else reject(new Error("Google sign-in is unavailable. Close this dialog and try again."));
      };
      script.onerror = () => reject(new Error("Google sign-in could not load. Check your connection and try again."));
      document.head.append(script);
    }).catch((error) => { identityScript = null; throw error; });
  }
  return identityScript;
}

function gmailDraftToken(clientId) {
  return new Promise((resolve, reject) => {
    window.google.accounts.oauth2.initTokenClient({
      client_id: clientId,
      scope: "https://www.googleapis.com/auth/gmail.compose",
      callback: (result) => result.access_token
        ? resolve(result.access_token) : reject(new Error(result.error_description || "Gmail consent was not completed.")),
      error_callback: (error) => reject(new Error(error.type === "popup_failed_to_open"
        ? "Google sign-in could not open. Allow pop-ups for this site and try again."
        : `Google sign-in did not finish. If Google showed origin_mismatch, add ${location.origin} to Authorized JavaScript origins on your Web OAuth client.`)),
    }).requestAccessToken({prompt: "select_account"});
  });
}

async function interviewerModal(job) {
  const root = openModal({title: "Email Interviewer", body: loading("Preparing shortlist…")});
  const dialog = $(".modal", root);
  const endpoint = `/jobs/${job.id}/interview-email`;
  try {
    const info = await api(endpoint);
    if (!dialog.isConnected) return;
    $(".modal-body", dialog).innerHTML = `
      <p>Gmail will attach the overall screening CSV (${num(info.report_count)} applicants)
        and ${num(info.count)} shortlisted résumé(s). You can review the draft before sending.</p>
      <div class="actions">
        <button type="button" id="gmail-draft" class="btn btn-primary" disabled>Open Gmail compose</button>
        <button type="button" id="download-shortlist" class="btn">Download shortlist ZIP</button>
      </div>
      <p id="handoff-result" class="sub" role="status"></p>`;

    const message = $("#handoff-result", dialog);
    const download = $("#download-shortlist", dialog);
    download.onclick = async () => {
      download.disabled = true;
      try {
        await downloadFile(endpoint + "?format=zip", "interview_shortlist.zip");
      } catch (error) { message.textContent = error.message; }
      finally { download.disabled = false; }
    };

    if (!info.gmail_client_id) {
      message.textContent = "Gmail setup is required. Set GMAIL_OAUTH_CLIENT_ID on the HirePoint backend to enable this button.";
      return;
    }
    const draft = $("#gmail-draft", dialog);
    if (location.protocol === "file:") {
      message.textContent = "Open frontend/index.html with VS Code Live Server, then try again.";
      return;
    }
    void loadGoogleIdentity().then(() => { draft.disabled = false; })
      .catch(error => { message.textContent = error.message; });
    draft.onclick = async () => {
      draft.disabled = true;
      message.textContent = "Choose your Gmail account and approve access to create the draft.";
      try {
        const token = await gmailDraftToken(info.gmail_client_id);
        if (!dialog.isConnected) return;
        message.textContent = "Adding the overall CSV and shortlisted résumés to your draft…";
        const {raw} = await api(endpoint + "?format=draft");
        if (!dialog.isConnected) return;
        const response = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/drafts", {
          method: "POST", headers: {"Content-Type": "application/json", Authorization: "Bearer " + token},
          body: JSON.stringify({message: {raw}}),
        });
        if (!response.ok) {
          const detail = await response.json().catch(() => null);
          throw new Error(detail?.error?.message || "Gmail could not create the draft. Try again.");
        }
        const result = await response.json();
        if (!result.id) throw new Error("Gmail did not confirm the draft. Check your Drafts before trying again.");
        if (!dialog.isConnected) return;
        const link = document.createElement("a");
        link.href = "https://mail.google.com/mail/#drafts";
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = "Open Gmail Drafts";
        message.textContent = "Draft created with attachments. Select the newest draft in the Gmail account you approved.";
        message.append(" ", link);
        draft.textContent = "Draft created";
        window.location.assign(link.href);
      } catch (error) { message.textContent = error.message; draft.disabled = false; }
    };
  } catch (error) {
    if (dialog.isConnected) $(".modal-body", dialog).textContent = error.message;
  }
}
