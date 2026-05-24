/**
 * Voice AI Agent — Frontend Script
 * Handles call form submission, toast notifications, status polling,
 * and dynamic UI rendering for the call dashboard.
 */

document.addEventListener("DOMContentLoaded", () => {
    const callForm = document.getElementById("call-form");
    const callBtn = document.getElementById("call-btn");
    const callBtnText = document.getElementById("call-btn-text");
    const statusContainer = document.getElementById("call-status-container");
    const toastContainer = document.getElementById("toast-container");

    // Map of status labels and colors
    const statusConfig = {
        queued: { label: "Queued", class: "queued" },
        ringing: { label: "Ringing", class: "ringing" },
        "in-progress": { label: "In Call", class: "in-progress" },
        ended: { label: "Completed", class: "ended" },
        failed: { label: "Failed", class: "error" },
        error: { label: "Error", class: "error" }
    };

    // Active polling interval ID
    let pollIntervalId = null;

    // --- Default Form Values ---
    // Set date to tomorrow
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    const yyyy = tomorrow.getFullYear();
    const mm = String(tomorrow.getMonth() + 1).padStart(2, '0');
    const dd = String(tomorrow.getDate()).padStart(2, '0');
    document.getElementById("appointment-date").value = `${yyyy}-${mm}-${dd}`;
    // Set time to 2:00 PM
    document.getElementById("appointment-time").value = "14:00";

    // --- Toast Notifications ---
    function showToast(message, type = "info") {
        const toast = document.createElement("div");
        toast.className = `toast ${type}`;
        toast.innerHTML = `
            <span>${type === 'success' ? '✅' : type === 'error' ? '❌' : 'ℹ️'}</span>
            <div>${message}</div>
        `;
        toastContainer.appendChild(toast);

        // Auto remove
        setTimeout(() => {
            toast.classList.add("toast-exit");
            toast.addEventListener("animationend", () => toast.remove());
        }, 4000);
    }

    // --- Format Date to Friendly Text ---
    function formatFriendlyDate(dateStr) {
        if (!dateStr) return "";
        const date = new Date(dateStr + "T00:00:00");
        return date.toLocaleDateString("en-US", {
            weekday: 'long',
            year: 'numeric',
            month: 'long',
            day: 'numeric'
        });
    }

    // --- Format Time to 12-hour format ---
    function formatFriendlyTime(timeStr) {
        if (!timeStr) return "";
        const [hours, minutes] = timeStr.split(":");
        const h = parseInt(hours, 10);
        const ampm = h >= 12 ? "PM" : "AM";
        const formattedHours = h % 12 || 12;
        return `${formattedHours}:${minutes} ${ampm}`;
    }

    // --- Update Call Status HTML ---
    function renderCallStatus(data) {
        const conf = statusConfig[data.status] || { label: data.status, class: "queued" };
        const dateFormatted = formatFriendlyDate(data.appointment_date) || data.appointment_date || "";
        const timeFormatted = formatFriendlyTime(data.appointment_time) || data.appointment_time || "";

        let summaryHTML = "";
        if (data.status === "ended") {
            summaryHTML = `
                <div class="call-summary">
                    <div class="call-summary-title">Call Summary</div>
                    <p class="call-summary-text">${data.summary || "Call concluded. Awaiting Vapi processing or no summary generated."}</p>
                </div>
            `;
        }

        let transcriptHTML = "";
        if (data.transcript) {
            // Process transcript lines if available
            // Format: "role: text\nrole: text"
            const messages = data.transcript.split("\n").filter(line => line.trim().includes(":"));
            if (messages.length > 0) {
                const messageLines = messages.map(line => {
                    const idx = line.indexOf(":");
                    const role = line.substring(0, idx).trim().toLowerCase();
                    const text = line.substring(idx + 1).trim();
                    const displayRole = role === "assistant" ? "Sarah" : "Patient";
                    return `
                        <div class="transcript-message">
                            <span class="role ${role}">${displayRole}:</span>
                            <span class="content">${text}</span>
                        </div>
                    `;
                }).join("");

                transcriptHTML = `
                    <div class="transcript-section">
                        <div class="transcript-title">Call Transcript</div>
                        ${messageLines}
                    </div>
                `;
            }
        }

        statusContainer.innerHTML = `
            <div class="call-status-card">
                <div class="call-status-header">
                    <div>
                        <div class="call-patient-name">${data.patient_name}</div>
                        <div class="call-phone">${data.phone_number}</div>
                    </div>
                    <span class="status-badge ${conf.class}">
                        <span class="status-dot"></span>
                        ${conf.label}
                    </span>
                </div>

                <div class="call-details">
                    <div class="call-detail-row">
                        <span class="call-detail-label">Doctor</span>
                        <span class="call-detail-value">Dr. ${data.doctor_name}</span>
                    </div>
                    <div class="call-detail-row">
                        <span class="call-detail-label">Appointment</span>
                        <span class="call-detail-value">${data.appointment_type}</span>
                    </div>
                    <div class="call-detail-row">
                        <span class="call-detail-label">Scheduled Time</span>
                        <span class="call-detail-value">${dateFormatted} at ${timeFormatted}</span>
                    </div>
                    ${data.duration ? `
                    <div class="call-detail-row">
                        <span class="call-detail-label">Duration</span>
                        <span class="call-detail-value">${data.duration} seconds</span>
                    </div>
                    ` : ""}
                </div>

                ${summaryHTML}
                ${transcriptHTML}
            </div>
        `;
    }

    // --- Poll Call Status ---
    function startPolling(callId) {
        if (pollIntervalId) clearInterval(pollIntervalId);

        // Poll immediately and then every 2.5 seconds
        const poll = async () => {
            try {
                const response = await fetch(`/api/call-status/${callId}`);
                if (!response.ok) {
                    throw new Error("Failed to fetch call status");
                }
                const data = await response.json();
                renderCallStatus(data);

                // Stop polling if call has ended or failed
                if (data.status === "ended" || data.status === "failed" || data.status === "error") {
                    clearInterval(pollIntervalId);
                    pollIntervalId = null;
                    setFormLoading(false);
                    showToast(`Call ended with status: ${data.status}`, data.status === "ended" ? "success" : "error");
                }
            } catch (err) {
                console.error("Polling error:", err);
            }
        };

        poll();
        pollIntervalId = setInterval(poll, 2500);
    }

    // --- Set Form Loading State ---
    function setFormLoading(isLoading) {
        if (isLoading) {
            callBtn.disabled = true;
            callBtnText.textContent = "Placing Call...";
            callBtn.querySelector(".btn-icon").className = "spinner";
            callBtn.querySelector(".spinner").textContent = ""; // clear emoji
        } else {
            callBtn.disabled = false;
            callBtnText.textContent = "Place Call";
            const icon = callBtn.querySelector(".spinner") || callBtn.querySelector(".btn-icon");
            icon.className = "btn-icon";
            icon.textContent = "📞";
        }
    }

    // --- Form Submission ---
    callForm.addEventListener("submit", async (e) => {
        e.preventDefault();

        // Clear any active polling
        if (pollIntervalId) {
            clearInterval(pollIntervalId);
            pollIntervalId = null;
        }

        const formData = new FormData(callForm);
        const rawDate = formData.get("appointment_date");
        const rawTime = formData.get("appointment_time");

        // Format Date to long string for the AI's convenience
        const dateFriendly = formatFriendlyDate(rawDate);
        const timeFriendly = formatFriendlyTime(rawTime);

        const payload = {
            patient_name: formData.get("patient_name"),
            phone_number: formData.get("phone_number"),
            doctor_name: formData.get("doctor_name"),
            appointment_date: dateFriendly,
            appointment_time: timeFriendly,
            appointment_type: formData.get("appointment_type")
        };

        setFormLoading(true);
        statusContainer.innerHTML = `
            <div class="status-empty">
                <div class="status-empty-icon" style="animation: pulse 1s infinite">📡</div>
                <p>Initiating outbound call request...</p>
            </div>
        `;

        try {
            const response = await fetch("/api/trigger-call", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify(payload)
            });

            const result = await response.json();

            if (response.ok && result.success) {
                showToast("Outbound call successfully queued!", "success");
                // Initial render with queued state
                renderCallStatus({
                    status: "queued",
                    patient_name: payload.patient_name,
                    phone_number: payload.phone_number,
                    doctor_name: payload.doctor_name,
                    appointment_type: payload.appointment_type,
                    appointment_date: payload.appointment_date,
                    appointment_time: payload.appointment_time
                });
                // Start polling Vapi status updates
                startPolling(result.call_id);
            } else {
                throw new Error(result.message || "Failed to trigger outbound call");
            }
        } catch (err) {
            console.error("Submission error:", err);
            showToast(err.message || "A server error occurred. Please try again.", "error");
            setFormLoading(false);
            statusContainer.innerHTML = `
                <div class="status-empty">
                    <div class="status-empty-icon">❌</div>
                    <p style="color: var(--status-error)">${err.message || "Failed to trigger outbound call."}</p>
                </div>
            `;
        }
    });
});
