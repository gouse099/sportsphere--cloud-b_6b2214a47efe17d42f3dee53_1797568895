document.addEventListener("DOMContentLoaded", () => {
  // 1. Toast Notification System
  window.showToast = (message, type = "info") => {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = "toast-item";
    const colors = {
      success: "#22c55e",
      danger: "#ef4444",
      warning: "#f59e0b",
      info: "#38bdf8",
    };
    const dot = `<span style="width:9px;height:9px;border-radius:50%;background:${colors[type] || colors.info};flex-shrink:0;"></span>`;
    toast.innerHTML = `<div style="display:flex;align-items:center;gap:0.6rem;">${dot}<span>${message}</span></div>
      <button type="button" style="background:none;border:none;color:#94a3b8;cursor:pointer;font-size:1rem;">&times;</button>`;
    toast.querySelector("button").addEventListener("click", () => toast.remove());
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transition = "opacity 0.25s ease";
      setTimeout(() => toast.remove(), 260);
    }, 4500);
  };

  // Server flash banners are already shown in .flash-stack; avoid duplicate overlapping toast on load

  // 2. Loading overlay for form submissions marked data-loading
  const loadingOverlay = document.getElementById("loading-overlay");
  document.querySelectorAll("form[data-loading]").forEach((form) => {
    form.addEventListener("submit", () => {
      if (loadingOverlay) loadingOverlay.classList.add("active");
    });
  });

  // 3. Mobile sidebar toggle
  const sidebarToggle = document.getElementById("sidebar-toggle");
  const sidebar = document.getElementById("app-sidebar");
  if (sidebarToggle && sidebar) {
    sidebarToggle.addEventListener("click", () => sidebar.classList.toggle("open"));
  }

  // 4. Interactive ticket price calculator on booking / event detail page
  const bookingForm = document.getElementById("booking-form");
  if (bookingForm) {
    const tierSelect = document.getElementById("tier-select");
    const qtyInput = document.getElementById("quantity-input");
    const totalDisplay = document.getElementById("booking-total");

    const recalcTotal = () => {
      if (!tierSelect || !qtyInput || !totalDisplay) return;
      const opt = tierSelect.options[tierSelect.selectedIndex];
      const price = parseFloat(opt?.dataset.price || "0");
      const qty = Math.max(1, Math.min(10, parseInt(qtyInput.value || "1", 10)));
      totalDisplay.textContent = `₹${(price * qty).toFixed(2)}`;
    };

    tierSelect?.addEventListener("change", recalcTotal);
    qtyInput?.addEventListener("input", recalcTotal);
    recalcTotal();

    const qtyMinus = document.getElementById("qty-minus");
    const qtyPlus = document.getElementById("qty-plus");
    qtyMinus?.addEventListener("click", () => {
      if (!qtyInput) return;
      qtyInput.value = String(Math.max(1, parseInt(qtyInput.value || "1", 10) - 1));
      recalcTotal();
    });
    qtyPlus?.addEventListener("click", () => {
      if (!qtyInput) return;
      qtyInput.value = String(Math.min(10, parseInt(qtyInput.value || "1", 10) + 1));
      recalcTotal();
    });

    const eventId = bookingForm.dataset.eventId;
    if (eventId) {
      setInterval(async () => {
        try {
          const res = await fetch(`/api/events/${eventId}/live`);
          if (!res.ok) return;
          const data = await res.json();
          const occText = document.getElementById("live-occupancy-text");
          const occBar = document.getElementById("live-occupancy-bar");
          const availText = document.getElementById("live-available-text");
          if (occText) occText.textContent = `${data.occupancy_pct}% filled`;
          if (occBar) occBar.style.width = `${data.occupancy_pct}%`;
          if (availText) availText.textContent = `${data.available_tickets} / ${data.total_capacity} seats left`;
        } catch (_) {}
      }, 10000);
    }
  }

  // 5. Demo login quick-fill buttons
  document.querySelectorAll("[data-demo-email]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const emailField = document.getElementById("login-email");
      const passField = document.getElementById("login-password");
      if (emailField && passField) {
        emailField.value = btn.dataset.demoEmail;
        passField.value = btn.dataset.demoPassword;
        window.showToast(`Loaded demo credentials for ${btn.dataset.demoEmail}`, "info");
      }
    });
  });

  // 6. Auth Portal tab switcher (Sign In / New User Register)
  const authTabs = document.querySelectorAll("[data-auth-tab]");
  if (authTabs.length) {
    const activateAuthTab = (tabName) => {
      authTabs.forEach((t) => t.classList.toggle("active", t.dataset.authTab === tabName));
      const signInPanel = document.getElementById("panel-signin");
      const signUpPanel = document.getElementById("panel-signup");
      if (signInPanel) signInPanel.style.display = tabName === "signin" ? "block" : "none";
      if (signUpPanel) signUpPanel.style.display = tabName === "signup" ? "block" : "none";
    };

    authTabs.forEach((btn) => {
      btn.addEventListener("click", () => activateAuthTab(btn.dataset.authTab));
    });

    document.querySelectorAll("[data-demo-email]").forEach((btn) => {
      btn.addEventListener("click", () => activateAuthTab("signin"));
    });
  }

  // 7. Interactive Stadium Seat Picker
  const seatCheckoutForm = document.getElementById("seat-checkout-form");
  if (seatCheckoutForm) {
    let selectedTier = null;
    let selectedPrice = 0;
    const selectedSeats = new Set();

    const tierEl = document.getElementById("summary-tier");
    const countEl = document.getElementById("summary-count");
    const seatsEl = document.getElementById("summary-seats");
    const totalEl = document.getElementById("summary-total");
    const alertEl = document.getElementById("seat-picker-alert");
    const hiddenTier = document.getElementById("hidden-tier");
    const hiddenSeats = document.getElementById("hidden-seats");
    const proceedBtn = document.getElementById("proceed-payment-btn");

    const showAlert = (msg) => {
      if (!alertEl) return;
      alertEl.style.display = msg ? "block" : "none";
      alertEl.textContent = msg || "";
    };

    const renderSummary = () => {
      const list = Array.from(selectedSeats);
      if (!list.length) {
        selectedTier = null;
        selectedPrice = 0;
      }
      if (tierEl) tierEl.textContent = selectedTier ? `${selectedTier} (₹${selectedPrice.toFixed(2)} each)` : "None selected";
      if (countEl) countEl.textContent = String(list.length);
      if (seatsEl) seatsEl.textContent = list.length ? list.join(", ") : "Click seats on the map";
      if (totalEl) totalEl.textContent = `₹${(list.length * selectedPrice).toFixed(2)}`;
      if (hiddenTier) hiddenTier.value = selectedTier || "";
      if (hiddenSeats) hiddenSeats.value = list.join(",");
      if (proceedBtn) proceedBtn.disabled = list.length === 0;
    };

    document.querySelectorAll(".seat-btn:not(.booked)").forEach((btn) => {
      btn.addEventListener("click", () => {
        const seatId = btn.dataset.seatId;
        const tier = btn.dataset.tier;
        const price = parseFloat(btn.dataset.price || "0");

        if (selectedSeats.has(seatId)) {
          selectedSeats.delete(seatId);
          btn.classList.remove("selected");
          showAlert("");
          renderSummary();
          return;
        }
        if (selectedTier && selectedTier !== tier) {
          showAlert(`Please select seats within the same tier (${selectedTier}), or deselect current seats to switch.`);
          return;
        }
        if (selectedSeats.size >= 10) {
          showAlert("Maximum 10 seats can be selected per booking.");
          return;
        }

        selectedTier = tier;
        selectedPrice = price;
        selectedSeats.add(seatId);
        btn.classList.add("selected");
        showAlert("");
        renderSummary();
      });
    });
  }

  // 8. Payment Checkout Tabs, Countdown, and Razorpay Standard Checkout Launcher
  const payTabs = document.querySelectorAll("[data-pay-tab]");
  if (payTabs.length) {
    const methodInput = document.getElementById("payment-method-input");
    const rzpPanel = document.getElementById("pay-panel-razorpay");
    const qrPanel = document.getElementById("pay-panel-qr");

    payTabs.forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.payTab;
        payTabs.forEach((b) => b.classList.toggle("active", b.dataset.payTab === mode));
        if (rzpPanel) rzpPanel.style.display = mode === "razorpay" ? "block" : "none";
        if (qrPanel) qrPanel.style.display = mode === "qr" ? "block" : "none";
        if (methodInput) methodInput.value = mode === "qr" ? "QR_UPI" : "RAZORPAY";
      });
    });

    const countdownEl = document.getElementById("payment-countdown");
    if (countdownEl) {
      let secondsLeft = 600;
      setInterval(() => {
        if (secondsLeft <= 0) return;
        secondsLeft -= 1;
        const mins = String(Math.floor(secondsLeft / 60)).padStart(2, "0");
        const secs = String(secondsLeft % 60).padStart(2, "0");
        countdownEl.textContent = `${mins}:${secs}`;
      }, 1000);
    }

    const rzpLaunchBtn = document.getElementById("rzp-checkout-btn");
    if (rzpLaunchBtn) {
      rzpLaunchBtn.addEventListener("click", () => {
        const gatewayMode = rzpLaunchBtn.dataset.gatewayMode;
        const form = document.getElementById("payment-confirm-form");
        const rzpOrderId = rzpLaunchBtn.dataset.orderId;
        const rzpKey = rzpLaunchBtn.dataset.key;
        const amountPaise = parseInt(rzpLaunchBtn.dataset.amount || "0", 10);
        const eventTitle = rzpLaunchBtn.dataset.title || "SportSphere Tickets";
        const userName = rzpLaunchBtn.dataset.name || "";
        const userEmail = document.getElementById("recipient_email")?.value || rzpLaunchBtn.dataset.email || "";

        if (gatewayMode === "razorpay_api" && window.Razorpay) {
          const options = {
            key: rzpKey,
            amount: amountPaise,
            currency: "INR",
            name: "SportSphere Cloud",
            description: eventTitle,
            order_id: rzpOrderId,
            prefill: { name: userName, email: userEmail },
            theme: { color: "#10b981" },
            handler: function (response) {
              document.getElementById("rzp_order_id_input").value = response.razorpay_order_id;
              document.getElementById("rzp_payment_id_input").value = response.razorpay_payment_id;
              document.getElementById("rzp_signature_input").value = response.razorpay_signature;
              document.getElementById("payment-method-input").value = "RAZORPAY";
              if (loadingOverlay) loadingOverlay.classList.add("active");
              form.submit();
            },
            modal: {
              ondismiss: function () {
                window.showToast("Razorpay checkout dismissed.", "warning");
              },
            },
          };
          const rzp = new window.Razorpay(options);
          rzp.open();
        } else {
          // Test Simulation Mode: uses server-issued simulation signature & submits for full verification
          document.getElementById("payment-method-input").value = "RAZORPAY_TEST";
          if (loadingOverlay) loadingOverlay.classList.add("active");
          form.submit();
        }
      });
    }
  }

  // 9. Organizer & Admin Ticket Verification Lookup + Camera QR Scanner
  const verifyBtn = document.getElementById("verify-ticket-btn");
  const codeInput = document.getElementById("checkin-code-input");
  const verifyPreview = document.getElementById("verify-preview");
  if (verifyBtn && codeInput && verifyPreview) {
    verifyBtn.addEventListener("click", async () => {
      const code = codeInput.value.trim();
      if (!code) return;
      verifyPreview.textContent = "Verifying against DynamoDB registry...";
      try {
        const res = await fetch(`/api/tickets/verify/${encodeURIComponent(code)}`);
        const data = await res.json();
        if (!res.ok) {
          verifyPreview.innerHTML = `<span style="color:#fca5a5;">INVALID: ${data.error || "Not found"}</span>`;
          return;
        }
        const t = data.ticket;
        verifyPreview.innerHTML = data.valid
          ? `<span style="color:#6ee7b7;">VALID PASS: ${t.user_name} • ${t.quantity}x ${t.tier} for ${t.event_title}</span>`
          : `<span style="color:#fde68a;">${data.status_label}: ${t.ticket_code} (Checked in: ${t.checked_in ? "Yes" : "No"})</span>`;
      } catch (_) {
        verifyPreview.textContent = "Lookup failed.";
      }
    });
  }

  // 10. Dedicated QR Verification Page (Camera Scanner + Atomic Check-In)
  const scannerRoot = document.getElementById("qr-reader");
  const manualScanForm = document.getElementById("manual-scan-form");
  const verdictBox = document.getElementById("scan-verdict-box");

  const renderVerdict = (statusLabel, title, message, ticket) => {
    if (!verdictBox) return;
    let bannerCls = "qr-verdict-banner";
    let iconChar = "&#10003;";
    if (statusLabel === "ALREADY USED") {
      bannerCls = "qr-verdict-banner used";
      iconChar = "!";
    } else if (statusLabel !== "VALID") {
      bannerCls = "qr-verdict-banner invalid";
      iconChar = "&times;";
    }

    const detailsHtml = ticket
      ? `<div style="margin-top:0.55rem;text-align:left;background:rgba(2,6,23,0.45);padding:0.55rem 0.65rem;border-radius:8px;font-size:0.74rem;line-height:1.4;">
           <div><strong>Code:</strong> <code>${ticket.ticket_code}</code></div>
           <div><strong>Event:</strong> ${ticket.event_title}</div>
           <div><strong>Guest:</strong> ${ticket.user_name}</div>
         </div>`
      : "";

    verdictBox.className = bannerCls;
    verdictBox.innerHTML = `<div style="width:32px;height:32px;border-radius:50%;background:rgba(255,255,255,0.2);display:grid;place-items:center;margin:0 auto 0.35rem;font-weight:900;font-size:1.1rem;">${iconChar}</div>
      <div style="font-size:1.12rem;font-weight:800;line-height:1.15;">${statusLabel === "VALID" ? "Valid Ticket!" : statusLabel}</div>
      <div style="font-size:0.8rem;opacity:0.95;margin-top:0.15rem;">${title}</div>
      ${detailsHtml}`;
  };

  window.performQrCheckin = async (codeValue) => {
    const trimmed = (codeValue || "").trim();
    if (!trimmed) return;
    try {
      const res = await fetch("/api/tickets/checkin", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: trimmed }),
      });
      const data = await res.json();
      if (data.status_label === "VALID") {
        renderVerdict("VALID", "Entry Approved & Marked USED", data.message, data.ticket);
        window.showToast("VALID TICKET — Entry Approved!", "success");
      } else if (data.status_label === "ALREADY USED") {
        renderVerdict("ALREADY USED", "Duplicate Entry Blocked", data.error, data.ticket);
        window.showToast("ALREADY USED — Duplicate entry prevented!", "warning");
      } else {
        renderVerdict("INVALID", "Verification Failed", data.error || "Ticket is invalid.", data.ticket);
        window.showToast("INVALID TICKET", "danger");
      }
    } catch (_) {
      renderVerdict("INVALID", "Network Error", "Could not contact verification server.", null);
    }
  };

  if (manualScanForm) {
    manualScanForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const input = document.getElementById("scanner-code-input");
      if (input) window.performQrCheckin(input.value);
    });
  }

  const startCamBtn = document.getElementById("start-camera-btn");
  if (startCamBtn && scannerRoot) {
    let qrScanner = null;
    startCamBtn.addEventListener("click", async () => {
      if (!window.Html5Qrcode) {
        window.showToast("Camera QR library is loading or offline. Use manual code verification.", "warning");
        return;
      }
      try {
        qrScanner = new window.Html5Qrcode("qr-reader");
        await qrScanner.start(
          { facingMode: "environment" },
          { fps: 10, qrbox: { width: 220, height: 220 } },
          (decodedText) => {
            const input = document.getElementById("scanner-code-input");
            if (input) input.value = decodedText;
            window.performQrCheckin(decodedText);
          },
          () => {}
        );
        startCamBtn.disabled = true;
        startCamBtn.textContent = "Camera Scanner Active";
      } catch (err) {
        window.showToast("Camera access unavailable or denied. Use manual pass code input.", "warning");
      }
    });
  }

  // 11. Live telemetry polling on home & dashboards
  const liveFeedRoot = document.querySelector("[data-live-telemetry]");
  if (liveFeedRoot) {
    setInterval(async () => {
      try {
        const res = await fetch("/api/metrics/live");
        if (!res.ok) return;
        const data = await res.json();
        const soldEl = document.getElementById("live-total-sold");
        if (soldEl) soldEl.textContent = data.total_tickets_sold;
        const checkedEl = document.getElementById("live-total-checked");
        if (checkedEl) checkedEl.textContent = data.total_checked_in;
      } catch (_) {}
    }, 12000);
  }
});
