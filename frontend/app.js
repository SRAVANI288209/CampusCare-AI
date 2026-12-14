"use strict";

(function () {
  const byId = function (id) { return document.getElementById(id); };
  const state = { currentRunId: null, pollTimer: null, canApprove: false };
  const agents = ["research", "planning", "writer", "safety", "compliance", "evaluator", "revision"];
  const terminalStatuses = new Set([
    "ready_for_review", "stopped_needs_person", "approved", "rejected", "failed",
  ]);
  const downloadableNames = new Set([
    "crisis_response_sop.pdf", "sop.md", "sop.json", "evaluation_report.json",
    "validation_report.json", "citation_registry.json", "audit_log.json",
    "status.json", "failure_report.json",
  ]);

  function node(tagName, text, className) {
    const item = document.createElement(tagName);
    if (text !== undefined && text !== null) item.textContent = String(text);
    if (className) item.className = className;
    return item;
  }

  function showMessage(text, isError, fix) {
    const target = byId("workspace-message");
    target.replaceChildren();
    target.className = "message" + (isError ? " error" : text ? " success" : "");
    if (text) target.appendChild(node("span", text));
    if (fix) target.appendChild(node("p", "Next step: " + fix));
  }

  async function api(path, options) {
    const response = await fetch(path, options || {});
    const data = await response.json().catch(function () { return {}; });
    if (!response.ok) {
      const detail = data.error || {};
      const error = new Error(
        detail.message || data.detail || "Request failed (" + response.status + ").",
      );
      error.fix = detail.fix || "";
      throw error;
    }
    return data;
  }

  function updateWorkflowStep(activeIndex) {
    Array.from(byId("workflow-steps").children).forEach(function (item, index) {
      item.classList.toggle("active", index === activeIndex);
      item.classList.toggle("complete", index < activeIndex);
    });
  }

  function renderSources(sources, host) {
    host.replaceChildren();
    if (!sources.length) {
      host.appendChild(node("p", "No source records were returned.", "muted"));
      return;
    }
    sources.forEach(function (source) {
      const card = node("article", undefined, "item");
      card.appendChild(node("strong", source.id + " · " + source.title));
      card.appendChild(node(
        "p",
        "Date: " + (source.date || "not recorded") +
          " · Provision: " + (source.provision || "not recorded") +
          " · Page: " + (source.page || "not recorded"),
        "muted",
      ));
      card.appendChild(node(
        "p",
        "Human verification: " + (source.verified_by_human ? "Verified" : "Pending"),
      ));
      const link = node("a", "Open listed source");
      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.appendChild(link);
      host.appendChild(card);
    });
  }

  function renderRunList(runs) {
    const host = byId("run-list");
    host.replaceChildren();
    if (runs.length === 0) {
      host.appendChild(node("p", "No SOP runs have been saved.", "muted"));
      return;
    }
    runs.forEach(function (run) {
      const row = node("article", undefined, "item");
      row.appendChild(node(
        "p",
        (run.college_name || run.run_id) + " · " + run.status +
          (run.total_marks === null ? "" : " · " + run.total_marks + "/100"),
      ));
      const open = node("button", "Open run");
      open.type = "button";
      open.addEventListener("click", function () { loadRun(run.run_id); });
      row.appendChild(open);
      host.appendChild(row);
    });
  }

  function renderAgentProgress(status) {
    const host = byId("agent-progress");
    host.replaceChildren();
    agents.forEach(function (agent) {
      let value = (status.agent_states || {})[agent] || "waiting";
      if (
        agent === "revision" &&
        value === "waiting" &&
        ["ready_for_review", "approved", "rejected"].includes(status.status)
      ) {
        value = "not needed";
      }
      host.appendChild(node("p", agent + ": " + value));
    });
  }

  function renderChapters(chapters) {
    const host = byId("chapters-panel");
    host.replaceChildren();
    chapters.forEach(function (chapter) {
      const details = document.createElement("details");
      details.className = "item";
      details.appendChild(node("summary", chapter.number + ". " + chapter.title));
      details.appendChild(node("p", chapter.purpose));
      chapter.warnings.forEach(function (warning) {
        details.appendChild(node("p", "Warning: " + warning, "muted"));
      });
      chapter.steps.forEach(function (step) {
        const label = step.is_recommendation ? "Good practice suggestion" : "Procedure";
        details.appendChild(node(
          "p",
          step.id + " · " + step.owner_role + " · " + step.time_limit +
            " · " + label + ": " + step.text,
        ));
      });
      host.appendChild(details);
    });
  }

  function renderChecks(result) {
    const host = byId("checks-panel");
    host.replaceChildren();
    const evaluation = result.evaluation;
    host.appendChild(node(
      "h3",
      "Evaluation: " + evaluation.total_marks + "/" + evaluation.max_marks,
    ));
    evaluation.rubric_scores.forEach(function (score) {
      const row = node("div", undefined, "rubric-row");
      row.appendChild(node(
        "span",
        score.label + " · " + score.marks + "/" + score.max_marks,
      ));
      const progress = document.createElement("progress");
      progress.max = score.max_marks;
      progress.value = score.marks;
      progress.setAttribute("aria-label", score.label);
      row.appendChild(progress);
      row.appendChild(node("small", score.reason, "muted"));
      host.appendChild(row);
    });

    host.appendChild(node("h3", "Safety gates and validation"));
    const gates = evaluation.gate_failures || [];
    if (gates.length === 0) host.appendChild(node("p", "No evaluation safety gates failed."));
    gates.forEach(function (gate) { host.appendChild(node("p", gate, "error")); });
    (evaluation.validation_blockers || []).forEach(function (blocker) {
      host.appendChild(node("p", blocker, "error"));
    });
    host.appendChild(node(
      "p",
      "Deterministic validation: " + (result.validation.passed ? "Passed" : "Blocked") +
        " · Critical issues: " + result.validation.critical_count,
    ));
    (result.validation.issues || []).forEach(function (issue) {
      host.appendChild(node(
        "p",
        issue.severity + " · " + issue.code + ": " + issue.message,
        issue.severity === "critical" ? "error" : "muted",
      ));
    });
  }

  function renderDownloads(result) {
    const host = byId("downloads-panel");
    host.replaceChildren();
    const files = result.available_files.filter(function (name) {
      return downloadableNames.has(name);
    });
    if (!files.length) {
      host.appendChild(node("p", "No output files are available yet.", "muted"));
      return;
    }
    files.forEach(function (name) {
      const link = node("a", "Download " + name);
      link.href = "/api/runs/" + encodeURIComponent(result.run_id) +
        "/files/" + encodeURIComponent(name);
      link.download = name;
      host.appendChild(link);
    });
  }

  function renderResult(result) {
    const summary = byId("result-summary");
    summary.replaceChildren();
    summary.classList.remove("is-hidden");
    const evaluation = result.evaluation;
    summary.appendChild(node("strong", evaluation.decision));
    summary.appendChild(node(
      "p",
      "Score: " + evaluation.total_marks + "/" + evaluation.max_marks +
        " · Status: " + result.status,
    ));
    if (evaluation.is_mock && evaluation.demo_label) {
      summary.appendChild(node("p", evaluation.demo_label, "muted"));
    }
    if (evaluation.unverified_sources_label) {
      summary.appendChild(node("p", evaluation.unverified_sources_label, "muted"));
    }
    if (result.approval_block_reason) {
      summary.appendChild(node(
        "p",
        "Approval blocked: " + result.approval_block_reason,
        "error",
      ));
    }

    renderChapters(result.sop.chapters);
    renderChecks(result);
    renderSources(result.sources, byId("sources-panel"));
    renderDownloads(result);
    byId("result-tabs").classList.remove("is-hidden");
    state.canApprove = result.can_approve;
    byId("review-blocker").textContent = result.can_approve
      ? "Automated checks pass. A human must still review this draft."
      : (result.approval_block_reason || "Human review is required.");
    byId("review-decision").querySelector('option[value="approved"]').disabled =
      !result.can_approve;

    const canReview = ["ready_for_review", "stopped_needs_person"].includes(result.status);
    byId("review-section").classList.toggle("is-hidden", !canReview);
    updateWorkflowStep(canReview ? 3 : 2);
  }

  async function refreshRuns() {
    renderRunList((await api("/api/runs")).runs);
  }

  async function loadRun(runId) {
    state.currentRunId = runId;
    if (state.pollTimer) window.clearTimeout(state.pollTimer);
    byId("run-panel").classList.remove("is-hidden");
    byId("result-tabs").classList.add("is-hidden");
    byId("result-summary").classList.add("is-hidden");
    updateWorkflowStep(1);
    await refreshRunStatus(runId);
  }

  async function refreshRunStatus(runId) {
    try {
      const status = await api("/api/runs/" + encodeURIComponent(runId));
      byId("run-status").textContent =
        "Run " + status.run_id + " · " + status.status +
        " · Current step: " + (status.current_step || "unknown") +
        " · Revisions: " + status.revision_count;
      renderAgentProgress(status);
      if (status.error) {
        byId("run-status").appendChild(node("p", status.error.message, "error"));
      }
      if (!terminalStatuses.has(status.status)) {
        state.pollTimer = window.setTimeout(function () {
          refreshRunStatus(runId);
        }, 1000);
        return;
      }
      if (status.status !== "failed") {
        renderResult(await api("/api/runs/" + encodeURIComponent(runId) + "/result"));
      } else {
        updateWorkflowStep(2);
      }
      await refreshRuns();
    } catch (error) {
      showMessage(error.message, true, error.fix);
    }
  }

  async function loadWorkspace() {
    const results = await Promise.all([
      api("/api/config/default"),
      api("/api/sources"),
      api("/api/health"),
      api("/api/runs"),
    ]);
    byId("config-json").value = JSON.stringify(results[0], null, 2);
    const openAiAvailable = results[2].openai_key_set;
    byId("openai-option").disabled = !openAiAvailable;
    byId("provider-health").textContent = openAiAvailable
      ? "OpenAI credentials are configured. Deterministic Mock mode remains available offline."
      : "OpenAI is disabled until credentials are configured. Deterministic Mock mode works offline.";
    renderSources(results[1].sources, byId("sources-panel"));
    renderRunList(results[3].runs);
  }

  byId("provider").addEventListener("change", function (event) {
    byId("scenario").disabled = event.target.value !== "mock";
  });

  byId("generate-form").addEventListener("submit", async function (event) {
    event.preventDefault();
    const button = byId("generate-button");
    button.disabled = true;
    showMessage("", false);
    try {
      const config = JSON.parse(byId("config-json").value);
      const result = await api("/api/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          college: config.college,
          contacts: config.contacts,
          national_contacts: config.national_contacts,
          settings: config.settings,
          provider: byId("provider").value,
          mock_scenario: byId("scenario").value,
        }),
      });
      showMessage("SOP generation started.", false);
      await loadRun(result.run_id);
    } catch (error) {
      showMessage(error.message, true, error.fix);
    } finally {
      button.disabled = false;
    }
  });

  byId("review-form").addEventListener("submit", async function (event) {
    event.preventDefault();
    if (!state.currentRunId) return;
    if (byId("review-decision").value === "approved" && !state.canApprove) {
      showMessage(
        "Approval is blocked because source or safety checks are outstanding.",
        true,
        byId("review-blocker").textContent,
      );
      return;
    }
    try {
      const review = await api(
        "/api/runs/" + encodeURIComponent(state.currentRunId) + "/review",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision: byId("review-decision").value,
            reviewer_role: byId("reviewer-role").value,
            note: byId("review-note").value,
          }),
        },
      );
      showMessage("Human review saved: " + review.status + ".", false);
      await loadRun(review.run_id);
    } catch (error) {
      showMessage(error.message, true, error.fix);
    }
  });

  byId("result-tabs").addEventListener("click", function (event) {
    const tab = event.target.closest("[role='tab']");
    if (!tab) return;
    Array.from(byId("result-tabs").querySelectorAll("[role='tab']")).forEach(function (item) {
      const selected = item === tab;
      item.setAttribute("aria-selected", selected ? "true" : "false");
      byId(item.dataset.panel).classList.toggle("is-hidden", !selected);
    });
  });

  loadWorkspace().catch(function (error) {
    showMessage(error.message, true, error.fix);
  });
})();
