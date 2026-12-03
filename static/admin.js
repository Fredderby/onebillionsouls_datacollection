/* Admin dialogs, printing, and live submission notifications. */

function initDeleteDialog() {
  const dialog = document.getElementById("deleteDialog");
  if (!dialog) return;

  const form = document.getElementById("deleteForm");
  const target = document.getElementById("deleteTarget");
  const cancel = document.getElementById("cancelDeleteBtn");
  const confirm = document.getElementById("confirmDeleteBtn");

  document.querySelectorAll(".delete-trigger").forEach((trigger) => {
    trigger.addEventListener("click", () => {
      const label = trigger.dataset.deleteLabel || "this division";
      form.action = trigger.dataset.deleteAction;
      target.textContent = label;

      if (typeof dialog.showModal === "function") {
        dialog.showModal();
        confirm.focus();
      } else if (window.confirm(`Permanently delete the report for ${label}?`)) {
        form.submit();
      }
    });
  });

  cancel.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
}

function initReportDialog() {
  const dialog = document.getElementById("reportDialog");
  if (!dialog) return;

  const summary = document.getElementById("reportDialogSummary");
  const printSummary = document.getElementById("printReportSummary");
  const close = document.getElementById("closeReportBtn");
  const print = document.getElementById("printReportBtn");
  const fields = [...dialog.querySelectorAll("[data-report-field]")];
  let currentReport = null;

  const setField = (name, value) => {
    const element = fields.find((el) => el.dataset.reportField === name);
    if (element) element.textContent = value === null || value === undefined ? "" : String(value);
  };

  document.querySelectorAll(".admin-report-trigger").forEach((trigger) => {
    trigger.addEventListener("click", () => {
      let report;
      try {
        report = JSON.parse(trigger.dataset.report || "{}");
      } catch (error) {
        return;
      }

      currentReport = report;
      const location = `${report.division || ""} · ${report.zone || ""} / ${report.region || ""}`;
      summary.textContent = location;
      printSummary.textContent = location;
      Object.entries(report).forEach(([name, value]) => setField(name, value));

      const inPerson =
        Number(report.adults_male || 0) +
        Number(report.adults_female || 0) +
        Number(report.youths_male || 0) +
        Number(report.youths_female || 0) +
        Number(report.ypf_male || 0) +
        Number(report.ypf_female || 0) +
        Number(report.children_boys || 0) +
        Number(report.children_girls || 0);
      const online = Number(report.online_male || 0) + Number(report.online_female || 0);
      setField("in_person", inPerson);
      setField("online_total", online);
      setField("grand_total", inPerson + online);

      if (typeof dialog.showModal === "function") {
        dialog.showModal();
        dialog.scrollTop = 0;
        close.focus({ preventScroll: true });
      } else {
        dialog.setAttribute("open", "");
        dialog.scrollTop = 0;
      }
    });
  });

  close.addEventListener("click", () => dialog.close());
  print.addEventListener("click", () => {
    const previousTitle = document.title;
    if (currentReport) {
      document.title = `Membership Report - ${currentReport.division || ""}`;
    }
    window.print();
    document.title = previousTitle;
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
}

function initSummaryPrint() {
  const button = document.getElementById("printSummaryBtn");
  if (!button) return;

  button.addEventListener("click", () => {
    const previousTitle = document.title;
    document.title = "Consolidated Membership Report";
    window.print();
    document.title = previousTitle;
  });
}

function initBreakdownPrint() {
  const button = document.getElementById("printBreakdownBtn");
  if (!button) return;

  button.addEventListener("click", () => {
    const previousTitle = document.title;
    document.title = "Executive Membership Breakdown";
    window.print();
    document.title = previousTitle;
  });
}

function initCombinedPrint() {
  const button = document.getElementById("printCombinedBtn");
  if (!button) return;

  button.addEventListener("click", () => {
    const previousTitle = document.title;
    document.title = "Combined Membership Report";
    window.print();
    document.title = previousTitle;
  });
}

function initAdminPanel() {
  initDeleteDialog();
  initReportDialog();
  initSummaryPrint();
  initBreakdownPrint();
  initCombinedPrint();
}

window.initAdminPanel = initAdminPanel;
initAdminPanel();

/* Live submissions: poll a cursor endpoint, toast new divisions, refresh in place. */

(() => {
  const body = document.body;
  const toasts = document.getElementById("adminToasts");
  if (!body || !toasts) return;

  let afterId = Number(body.dataset.latestReportId || 0);
  let pendingRefresh = false;
  let polling = false;

  const showToast = (report) => {
    const toast = document.createElement("div");
    toast.className = "admin-toast";

    const icon = document.createElement("span");
    icon.className = "admin-toast-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "✓";

    const copy = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `${report.division} just submitted`;
    const meta = document.createElement("span");
    meta.textContent = `${report.zone} / ${report.region}`;
    copy.append(title, meta);

    toast.append(icon, copy);
    toasts.prepend(toast);
    while (toasts.children.length > 3) toasts.lastElementChild.remove();

    window.setTimeout(() => {
      toast.classList.add("is-leaving");
      window.setTimeout(() => toast.remove(), 300);
    }, 6000);
  };

  const safeToRefresh = () => {
    if (document.querySelector("dialog[open]")) return false;
    const active = document.activeElement;
    if (!active || !active.closest(".admin-panel")) return true;
    return !["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName);
  };

  const refreshPanel = async () => {
    const response = await fetch(window.location.href, {
      cache: "no-store",
      headers: { "X-Requested-With": "admin-live" },
    });
    if (!response.ok) return;

    const html = await response.text();
    const next = new DOMParser().parseFromString(html, "text/html").querySelector(".admin-panel");
    const current = document.querySelector(".admin-panel");
    if (!next || !current) return;

    current.replaceWith(next);
    window.initAdminPanel();
  };

  const poll = async () => {
    if (polling) return;
    polling = true;
    try {
      const response = await fetch(`/admin/updates?after_id=${encodeURIComponent(afterId)}`, {
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (response.redirected || !response.ok) return;

      const data = await response.json();
      if (!data.ok) return;

      afterId = Number(data.latest_id || afterId);
      if (Array.isArray(data.reports) && data.reports.length) {
        data.reports.forEach(showToast);
        pendingRefresh = true;
      }

      if (pendingRefresh && safeToRefresh()) {
        await refreshPanel();
        pendingRefresh = false;
      }
    } catch (error) {
      /* Keep polling silently; the next cycle may succeed. */
    } finally {
      polling = false;
    }
  };

  window.setInterval(poll, 4000);
})();
