"use strict";

(function () {
  const state = { token: null, user: null };
  const byId = function (id) { return document.getElementById(id); };

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  }

  function message(text, isError) {
    const node = byId("student-message");
    node.textContent = text || "";
    node.className = "message" + (isError ? " error" : text ? " success" : "");
  }

  async function api(path, options) {
    const request = options || {};
    request.headers = Object.assign({}, request.headers || {});
    if (state.token) request.headers.Authorization = "Bearer " + state.token;
    if (request.body) request.headers["Content-Type"] = "application/json";
    const response = await fetch("/api" + path, request);
    const data = await response.json().catch(function () { return {}; });
    if (!response.ok) {
      const error = data.error || {};
      throw new Error(error.message || data.detail || "Request failed (" + response.status + ").");
    }
    return data;
  }

  function renderGuidance(report, container) {
    container.appendChild(element("h3", "Brief summary"));
    container.appendChild(element("p", report.summary));
    container.appendChild(element("h3", "Guidance steps"));
    const steps = document.createElement("ol");
    report.guidance.steps.forEach(function (step) {
      steps.appendChild(element("li", step));
    });
    container.appendChild(steps);
    const notice = element("p", report.guidance.notice, "muted");
    container.appendChild(notice);
    container.appendChild(element("p", report.guidance.diagnosis_notice, "muted"));
    if (report.guidance.immediate_assistance_required) {
      container.appendChild(element(
        "p",
        "Immediate assistance is necessary. Seek human or emergency assistance now; do not wait for AI processing.",
        "safety-result immediate",
      ));
    }
  }

  function formatDate(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
  }

  function renderReport(report) {
    const card = element("article", undefined, "item");
    card.appendChild(element("strong", "Report created: " + formatDate(report.created_at)));
    card.appendChild(element("h3", "Original behaviour report"));
    card.appendChild(element("p", report.description));
    renderGuidance(report, card);
    card.appendChild(element(
      "p",
      "10-day follow-up due date: " + formatDate(report.follow_up_due_at),
    ));
    const status = report.follow_up_status === "completed" ? "Completed" : "Pending";
    card.appendChild(element("p", "10-day follow-up status: " + status));
    if (report.review_due && report.follow_up_status === "pending") {
      card.appendChild(element("h3", "10-day review"));
      card.appendChild(element("p", "How is your friend or the other student doing now? This update does not assume recovery or resolution."));
      const form = document.createElement("form");
      const input = document.createElement("textarea");
      input.required = true;
      input.maxLength = 5000;
      input.rows = 4;
      input.setAttribute("aria-label", "How is your friend or the other student doing now?");
      form.appendChild(input);
      const submit = element("button", "Save follow-up");
      submit.type = "submit";
      form.appendChild(submit);
      form.addEventListener("submit", async function (event) {
        event.preventDefault();
        try {
          await api("/students/reports/" + encodeURIComponent(report.report_id) + "/follow-up", {
            method: "POST",
            body: JSON.stringify({ response: input.value }),
          });
          message("Follow-up saved. The report is marked Completed; no recovery or resolution is assumed.", false);
          await refreshReports();
        } catch (error) {
          message(error.message, true);
        }
      });
      card.appendChild(form);
    }
    if (report.follow_up_review) {
      card.appendChild(element("h3", "Follow-up review"));
      card.appendChild(element(
        "p",
        "Review submitted: " + formatDate(report.follow_up_review.created_at),
      ));
      card.appendChild(element("p", report.follow_up_review.response));
    }
    return card;
  }

  async function refreshReports() {
    const result = await api("/students/reports");
    const host = byId("student-reports");
    host.replaceChildren();
    if (result.reports.length === 0) {
      host.appendChild(element("p", "No reports yet.", "muted"));
      return;
    }
    result.reports.forEach(function (report) {
      host.appendChild(renderReport(report));
    });
  }

  async function enterSession(result) {
    if (!result.user || result.user.role !== "student") {
      state.token = result.access_token;
      try {
        await api("/auth/logout", { method: "POST" });
      } finally {
        state.token = null;
      }
      throw new Error("This page is for student accounts.");
    }
    state.token = result.access_token;
    state.user = result.user;
    byId("student-auth").classList.add("is-hidden");
    byId("student-dashboard").classList.remove("is-hidden");
    byId("student-welcome").textContent =
      "Student Dashboard — " + (result.user.name || result.user.email);
    await refreshReports();
    message("Signed in.", false);
  }

  byId("student-login-form").addEventListener("submit", async function (event) {
    event.preventDefault();
    try {
      const result = await api("/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: byId("student-login-email").value,
          password: byId("student-login-password").value,
        }),
      });
      await enterSession(result);
    } catch (error) {
      message(error.message, true);
    }
  });

  byId("student-registration-form").addEventListener("submit", async function (event) {
    event.preventDefault();
    try {
      await api("/students/register", {
        method: "POST",
        body: JSON.stringify({
          name: byId("student-name").value,
          email: byId("student-email").value,
          password: byId("student-password").value,
        }),
      });
      event.target.reset();
      message("Student account created. You can now log in.", false);
    } catch (error) {
      message(error.message, true);
    }
  });

  byId("behaviour-form").addEventListener("submit", async function (event) {
    event.preventDefault();
    const submit = event.submitter;
    if (submit) submit.disabled = true;
    try {
      await api("/students/reports", {
        method: "POST",
        body: JSON.stringify({ description: byId("behaviour-description").value }),
      });
      event.target.reset();
      message("Guidance generated. Seek immediate human or emergency assistance now if anyone is in immediate danger.", false);
      await refreshReports();
    } catch (error) {
      message(error.message, true);
    } finally {
      if (submit) submit.disabled = false;
    }
  });

  byId("student-logout").addEventListener("click", async function () {
    try {
      await api("/auth/logout", { method: "POST" });
    } catch (error) {
      message(error.message, true);
      return;
    }
    state.token = null;
    state.user = null;
    byId("student-dashboard").classList.add("is-hidden");
    byId("student-auth").classList.remove("is-hidden");
    message("Signed out.", false);
  });
})();
