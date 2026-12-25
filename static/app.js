const $ = (id) => document.getElementById(id);

let fileId = null;
let fileName = "";
let jobId = null;
let timer = null;
let startedAt = null;

const fmtNum = (n) => {
  if (n === null || n === undefined) return "0";
  const s = String(n);
  if (/^-?\d+$/.test(s)) {
    // format big integers safely as strings
    const neg = s.startsWith("-");
    const d = neg ? s.slice(1) : s;
    return (neg ? "-" : "") + d.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }
  const num = Number(n);
  return Number.isFinite(num) ? num.toLocaleString("en-US") : String(n);
};

function fmtBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB"];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** i).toFixed(i ? 1 : 0)} ${units[i]}`;
}

function fmtEta(seconds) {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${Math.ceil(seconds)} sec`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${Math.ceil(seconds % 60)} sec`;
  return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
}

function fmtElapsed(ms) {
  const total = Math.max(0, Math.floor(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function updateElapsed() {
  if (!startedAt) return;
  $("elapsedText").textContent = fmtElapsed(Date.now() - startedAt);
}

function showError(message) {
  $("errorBox").textContent = message;
  $("errorBox").hidden = false;
}

function clearError() {
  $("errorBox").hidden = true;
  $("errorBox").textContent = "";
}

// CPU workers dropdown
(function initWorkers() {
  const cores = Math.max(1, Math.min(navigator.hardwareConcurrency || 4, 16));
  const select = $("workerCount");
  for (let i = 1; i <= cores; i++) {
    const option = document.createElement("option");
    option.value = i;
    option.textContent = `${i}${i === cores ? " (max)" : ""}`;
    select.appendChild(option);
  }
  select.value = String(cores);
})();

["rangeStart", "rangeEnd"].forEach((id) => {
  $(id).addEventListener("input", () => {
    $(id).value = $(id).value.replace(/\D/g, "").slice(0, 1000);
  });
});

// File selection + upload
function resetForNewFile() {
  stopPolling();
  jobId = null;
  startedAt = null;
  $("progressCard").hidden = true;
  $("resultBox").hidden = true;
  $("startBtn").hidden = false;
  $("startBtn").disabled = true;
  $("cancelBtn").hidden = true;
  $("elapsedText").textContent = "0:00";
  clearError();
}

async function uploadFile(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    showError("Sirf .pdf file select karein.");
    return;
  }
  resetForNewFile();
  $("dropZone").classList.add("drag");
  const form = new FormData();
  form.append("file", file);

  try {
    const response = await fetch("/api/upload", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Upload fail ho gaya.");

    fileId = data.file_id;
    fileName = data.name;
    $("fileName").textContent = fileName;
    $("fileMeta").textContent =
      `${fmtBytes(data.size)}` + (data.pages ? ` • ${data.pages} pages` : "");
    const lock = $("fileLock");
    lock.textContent = data.encrypted ? "🔒 Password protected" : "🔓 No password";
    lock.classList.toggle("open", !data.encrypted);
    $("fileInfo").hidden = false;
    $("startBtn").disabled = false;
  } catch (error) {
    showError(error.message);
  } finally {
    $("dropZone").classList.remove("drag");
  }
}

$("fileInput").addEventListener("change", (event) => uploadFile(event.target.files[0]));

const dropZone = $("dropZone");
["dragenter", "dragover"].forEach((type) =>
  dropZone.addEventListener(type, (event) => {
    event.preventDefault();
    dropZone.classList.add("drag");
  })
);
["dragleave", "drop"].forEach((type) =>
  dropZone.addEventListener(type, (event) => {
    event.preventDefault();
    dropZone.classList.remove("drag");
  })
);
dropZone.addEventListener("drop", (event) => {
  const file = event.dataTransfer.files[0];
  if (file) {
    $("fileInput").files = event.dataTransfer.files;
    uploadFile(file);
  }
});

// Start / cancel
$("startBtn").addEventListener("click", async () => {
  clearError();
  const start = ($("rangeStart").value || "0").trim();
  const end = ($("rangeEnd").value || "0").trim();
  if (!/^\d+$/.test(start) || !/^\d+$/.test(end)) {
    showError("Start aur end sirf digits hone chahiye.");
    return;
  }
  if (start.length > 1000 || end.length > 1000) {
    showError("Range bohot bari hai (max 1000 digits).");
    return;
  }
  if (start.length === end.length ? start > end : start.length > end.length) {
    showError("Start end se bara nahi ho sakta.");
    return;
  }
  if (!fileId) {
    showError("Pehle PDF upload karein.");
    return;
  }

  try {
    const response = await fetch("/api/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_id: fileId,
        name: fileName,
        start,
        end,
        workers: Number($("workerCount").value),
      }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Job start nahi hua.");

    jobId = data.job_id;
    startedAt = Date.now();
    $("startBtn").hidden = true;
    $("cancelBtn").hidden = false;
    $("progressCard").hidden = false;
    $("resultBox").hidden = true;
    $("statusText").textContent = "Brute force chal raha hai...";
    $("progressFill").style.width = "0%";
    $("elapsedText").textContent = "0:00";
    poll();
  } catch (error) {
    showError(error.message);
  }
});

$("cancelBtn").addEventListener("click", async () => {
  if (!jobId) return;
  try {
    await fetch(`/api/cancel/${jobId}`, { method: "POST" });
  } catch (_) {
    /* UI abhi bhi update ho jayega */
  }
  stopPolling();
  $("statusText").textContent = "Rok diya gaya.";
  $("startBtn").hidden = false;
  $("cancelBtn").hidden = true;
  $("spinner").hidden = true;
});

function stopPolling() {
  if (timer) clearInterval(timer);
  timer = null;
}

async function poll() {
  stopPolling();
  const tick = async () => {
    if (!jobId) return;
    try {
      const response = await fetch(`/api/status/${jobId}`);
      if (!response.ok) return;
      const data = await response.json();
      const pct = data.total ? (data.checked / data.total) * 100 : 0;
      $("progressFill").style.width = `${Math.min(100, pct).toFixed(2)}%`;
      $("checkedText").textContent = `${fmtNum(data.checked)} / ${fmtNum(data.total)}`;
      $("speedText").textContent = `${fmtNum(data.speed)} /s`;
      $("etaText").textContent = fmtEta(data.eta);
      updateElapsed();

      const terminal = ["found", "not_found", "not_protected", "cancelled", "error"].includes(data.status);
      if (data.status === "found" || data.status === "not_protected") {
        showResult(data);
        if (data.ready) finishPolling();
      } else if (terminal) {
        stopPolling();
        $("spinner").hidden = true;
        $("startBtn").hidden = false;
        $("cancelBtn").hidden = true;
        $("statusText").textContent =
          data.status === "not_found"
            ? "Is range me password nahi mila. Range badal kar dobara try karein."
            : data.status === "error"
              ? data.error || "Ek error aaya."
              : "Job khatam.";
        if (data.status === "error") showError(data.error || "Ek error aaya.");
      }
    } catch (_) {
      /* agla poll try karega */
    }
  };
  await tick();
  if (timer === null && jobId && $("resultBox").hidden) {
    timer = setInterval(tick, 400);
  }
}

function finishPolling() {
  updateElapsed();
  stopPolling();
  $("spinner").hidden = true;
  $("startBtn").hidden = false;
  $("cancelBtn").hidden = true;
}

function showResult(data) {
  $("statusText").textContent = "Password mil gaya!";
  $("resultBox").hidden = false;
  const unlocked = data.status === "not_protected";
  $("resultIcon").textContent = unlocked ? "🔓" : "✅";
  $("resultTitle").textContent = unlocked ? "PDF pehle se hi open hai" : "Password mil gaya!";
  $("resultSub").textContent = unlocked
    ? "Is PDF par password tha hi nahi."
    : `${fmtNum(data.checked)} attempts me unlock ho gaya.`;
  $("passwordBox").textContent = unlocked ? "NO PASSWORD" : data.password;
  const link = $("downloadLink");
  link.href = `/api/download/${jobId}`;
  link.classList.toggle("disabled", !data.ready);
  link.textContent = data.ready ? "⬇ Unlocked PDF Download Karein" : "⏳ File tayyar ho rahi hai...";
}
