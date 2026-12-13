"use strict";

let identityScript;
function loadGoogleIdentity() {
  if (window.google?.accounts?.oauth2) return Promise.resolve();
  if (!identityScript) {
    identityScript = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.onload = resolve;
      script.onerror = () => reject(new Error("Could not load Google sign-in. Try again or download the files."));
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
      error_callback: () => reject(new Error("Google sign-in was closed or the pop-up was blocked.")),
    }).requestAccessToken({prompt: "consent"});
  });
}
async function interviewerModal(job) {
  const root = openModal({title: "Email Interviewer", body: loading("Preparing shortlist…")});
  const dialog = $(".modal", root);
  const endpoint = `/jobs/${job.id}/interview-email`;
  try {
    const info = await api(endpoint);
    if (!dialog.isConnected) return;
    const subject = info.subject;
    const body = "Hello,\n\nPlease find the interview shortlist and résumés attached.\n\nThank you.";
    const gmail = "https://mail.google.com/mail/?view=cm&fs=1&su=" + encodeURIComponent(subject) +
      "&body=" + encodeURIComponent(body);
    $(".modal-body", dialog).innerHTML = `<p>${num(info.count)} shortlisted applicant(s). The handoff includes a CSV and their original PDFs.</p>
      <div class="actions">
        ${info.gmail_client_id ? '<button type="button" id="gmail-draft" class="btn btn-primary" disabled>Create draft and open Gmail</button>' : ""}
        <button type="button" id="download-shortlist" class="btn">Download shortlist ZIP</button>
        <a class="btn" href="${esc(gmail)}" target="_blank" rel="noopener noreferrer">Open Gmail compose</a>
        <button type="button" id="share-shortlist" class="btn" hidden>Share ZIP</button>
      </div>
      <p class="sub">Without Google consent, download the ZIP and attach it to Gmail, or use Share ZIP on a supported device.</p>
      <p id="handoff-result" role="status"></p>`;
    const message = $("#handoff-result", dialog);
    const download = $("#download-shortlist", dialog);
    const share = $("#share-shortlist", dialog);
    let file;
    async function prepareZip() {
      if (!file) file = new File([await fetchProtectedFile(endpoint + "?format=zip")],
        "interview_shortlist.zip", {type: "application/zip"});
      return file;
    }
    download.onclick = async () => {
      download.disabled = true;
      try {
        const zip = await prepareZip();
        const url = URL.createObjectURL(zip);
        const link = document.createElement("a");
        link.href = url;
        link.download = zip.name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 20000);
        if (navigator.canShare?.({files: [zip]})) share.hidden = false;
        message.textContent = "Shortlist ZIP ready. Attach it in Gmail, or choose Share ZIP if available.";
      } catch (error) { message.textContent = error.message; }
      finally { download.disabled = false; }
    };
    share.onclick = () => navigator.share({files: [file], title: subject, text: body})
      .catch(error => { if (error.name !== "AbortError") message.textContent = error.message; });
    const draft = $("#gmail-draft", dialog);
    if (draft) {
      loadGoogleIdentity().then(() => { draft.disabled = false; })
        .catch(error => { message.textContent = error.message; });
      draft.onclick = async () => {
        draft.disabled = true;
        message.textContent = "Approve access in Google to create the draft.";
        try {
          const token = await gmailDraftToken(info.gmail_client_id);
          const {raw} = await api(endpoint + "?format=draft");
          const response = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/drafts", {
            method: "POST", headers: {"Content-Type": "application/json", Authorization: "Bearer " + token},
            body: JSON.stringify({message: {raw}}),
          });
          if (!response.ok) throw new Error("Gmail could not create the draft. Try again or download the shortlist ZIP.");
          message.textContent = "Draft created with attachments. Use the same Gmail account to enter the recipient.";
          const link = document.createElement("a");
          link.href = "https://mail.google.com/mail/#drafts";
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = "Open Gmail Drafts";
          message.append(" ", link);
          draft.textContent = "Draft created";
          window.location.assign(link.href);
        } catch (error) { message.textContent = error.message; draft.disabled = false; }
      };
    }
  } catch (error) {
    if (dialog.isConnected) $(".modal-body", dialog).textContent = error.message;
  }
}
